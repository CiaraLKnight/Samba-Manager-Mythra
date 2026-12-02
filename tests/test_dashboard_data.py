import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.dashboard_data import (
    STORAGE_MOUNTS,
    _count_json_items,
    _parse_findmnt_result,
    _samba_binary_installed,
    _parse_df_usage,
    _get_mount_status,
    parse_share_config,
)


class DashboardDataTests(unittest.TestCase):
    def test_storage_inventory_includes_all_parent_and_nested_mounts(self):
        self.assertEqual(
            STORAGE_MOUNTS,
            (
                ("Users (parent export)", "/srv/mythra/users"),
                ("Cici (private export)", "/srv/mythra/users/ciarak"),
                ("David (private export)", "/srv/mythra/users/davidb"),
                ("Shared (parent export)", "/srv/mythra/shared"),
                (
                    "Shared Photos (nested export)",
                    "/srv/mythra/shared/shared-photos",
                ),
                ("Public", "/srv/mythra/public"),
                ("Family", "/srv/mythra/family"),
            ),
        )

    @patch("app.dashboard_data.shutil.which")
    def test_samba_binary_search_includes_sbin_directories(self, which):
        which.return_value = "/usr/sbin/smbd"

        self.assertTrue(_samba_binary_installed())
        which.assert_called_once_with(
            "smbd",
            path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        )

    @patch("app.dashboard_data.shutil.which")
    def test_samba_binary_is_missing_when_not_found(self, which):
        which.return_value = None

        self.assertFalse(_samba_binary_installed())

    def test_parse_share_config_ignores_global_and_special_shares(self):
        config = """
[global]
    workgroup = WORKGROUP

[homes]
    browseable = no

[Documents]
    path = /srv/mythra/shared/documents
    read only = yes

[Media]
    path = /srv/mythra/shared/media
"""
        self.assertEqual(
            parse_share_config(config),
            [
                {"name": "Documents", "path": "/srv/mythra/shared/documents"},
                {"name": "Media", "path": "/srv/mythra/shared/media"},
            ],
        )

    def test_parse_share_config_accepts_comments_and_case_insensitive_path(self):
        config = """
; Comment
[Private]
    PATH = /srv/mythra/users/example
"""
        self.assertEqual(
            parse_share_config(config),
            [{"name": "Private", "path": "/srv/mythra/users/example"}],
        )

    def test_findmnt_parser_returns_nfs_filesystem(self):
        payload = (
            '{"filesystems": [{"target": "/srv/mythra/shared", '
            '"source": "10.0.0.254:/mythra-media/shared", "fstype": "nfs4"}]}'
        )
        self.assertEqual(
            _parse_findmnt_result(payload)["fstype"],
            "nfs4",
        )

    def test_findmnt_parser_prefers_nfs_over_autofs_layer(self):
        payload = (
            '{"filesystems": ['
            '{"target": "/srv/mythra/family", "source": "systemd-1", '
            '"fstype": "autofs"},'
            '{"target": "/srv/mythra/family", '
            '"source": "10.0.0.254:/mythra-media/family", "fstype": "nfs4"}'
            ']}'
        )
        mount = _parse_findmnt_result(payload)
        self.assertEqual(mount["fstype"], "nfs4")
        self.assertEqual(
            mount["source"],
            "10.0.0.254:/mythra-media/family",
        )

    def test_findmnt_parser_handles_invalid_or_empty_payload(self):
        self.assertIsNone(_parse_findmnt_result("not-json"))
        self.assertIsNone(_parse_findmnt_result('{"filesystems": []}'))

    def test_session_counter_distinguishes_empty_from_missing_data(self):
        self.assertEqual(_count_json_items([]), 0)
        self.assertEqual(_count_json_items({"session-1": {}}), 1)
        self.assertIsNone(_count_json_items(None))

    def test_df_parser_returns_byte_counts_and_percentage(self):
        usage = _parse_df_usage(
            "1B-blocks Used Available Use%\n"
            "1000000 250000 750000 25%"
        )
        self.assertEqual(
            usage,
            {
                "total_bytes": 1000000,
                "used_bytes": 250000,
                "available_bytes": 750000,
                "percent_used": 25.0,
            },
        )

    def test_df_parser_rejects_incomplete_output(self):
        self.assertIsNone(_parse_df_usage(""))
        self.assertIsNone(_parse_df_usage("header\nnot-a-valid-row"))

    @patch("app.dashboard_data._run_read_only")
    def test_nfs_mount_remains_mounted_when_capacity_is_permission_denied(
        self, run_command
    ):
        mount_path = "/srv/mythra/shared/shared-photos"
        run_command.side_effect = [
            SimpleNamespace(
                returncode=0,
                stdout=(
                    '{"filesystems": [{"target": "/srv/mythra/shared/shared-photos", '
                    '"source": "10.0.0.254:/mythra-media/shared/shared-photos", '
                    '"fstype": "nfs4"}]}'
                ),
            ),
            SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="df: Permission denied",
            ),
        ]

        mount = _get_mount_status("Shared Photos", mount_path)

        self.assertEqual(mount["status"], "mounted")
        self.assertEqual(mount["filesystem"], "nfs4")
        self.assertEqual(
            mount["source"],
            "10.0.0.254:/mythra-media/shared/shared-photos",
        )
        self.assertIsNone(mount["total_bytes"])
        self.assertIsNone(mount["percent_used"])

        findmnt_command = run_command.call_args_list[0].args[0]
        self.assertEqual(
            findmnt_command,
            [
                "findmnt",
                "--kernel",
                "--json",
                "--mountpoint",
                mount_path,
                "--output",
                "TARGET,SOURCE,FSTYPE,OPTIONS",
            ],
        )

    @patch("app.dashboard_data._run_read_only")
    def test_non_nfs_path_does_not_report_disk_capacity(self, run_command):
        run_command.return_value = SimpleNamespace(
            returncode=0,
            stdout=(
                '{"filesystems": [{"target": "/", "source": "/dev/vda1", '
                '"fstype": "ext4"}]}'
            ),
        )

        mount = _get_mount_status("Shared storage", "/srv/mythra/shared")

        self.assertEqual(mount["status"], "unexpected-filesystem")
        self.assertIsNone(mount["total_bytes"])
        run_command.assert_called_once()


if __name__ == "__main__":
    unittest.main()
