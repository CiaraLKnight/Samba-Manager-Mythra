import unittest

from app.dashboard_data import (
    _count_json_items,
    _parse_findmnt_result,
    _parse_df_usage,
    parse_share_config,
)


class DashboardDataTests(unittest.TestCase):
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

    def test_findmnt_parser_returns_first_filesystem(self):
        payload = (
            '{"filesystems": [{"target": "/srv/mythra/shared", '
            '"source": "10.0.0.254:/mythra-media/shared", "fstype": "nfs4"}]}'
        )
        self.assertEqual(
            _parse_findmnt_result(payload)["fstype"],
            "nfs4",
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
            "1B-blocks Used Available Use%\\n"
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
        self.assertIsNone(_parse_df_usage("header\\nnot-a-valid-row"))


if __name__ == "__main__":
    unittest.main()
