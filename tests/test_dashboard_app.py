import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from flask import request
from werkzeug.security import generate_password_hash

from app import create_app


class DashboardApplicationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.user_store = os.path.join(self.temp_dir.name, "users.json")
        with open(self.user_store, "w", encoding="utf-8") as user_file:
            json.dump(
                {
                    "cici": {
                        "password_hash": generate_password_hash("correct-horse-battery"),
                    }
                },
                user_file,
            )

        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-only-secret",
                "USER_STORE": self.user_store,
                "WTF_CSRF_ENABLED": False,
                "SESSION_COOKIE_SECURE": False,
                "RATELIMIT_STORAGE_URI": "memory://",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    @staticmethod
    def dashboard_data():
        return {
            "host": "mythra-test",
            "uptime_seconds": 3600,
            "samba": {
                "installed": True,
                "smbd": "active",
                "nmbd": "active",
            },
            "shares": {
                "status": "available",
                "items": [
                    {"name": "Cici", "path": "/srv/mythra/users/ciarak"},
                    {"name": "Household", "path": "/srv/mythra/shared/household-documents"},
                ],
                "message": "",
            },
            "share_count": 2,
            "sessions": {"status": "unavailable", "count": None},
            "storage": {
                "status": "available",
                "mounted_count": 7,
                "mount_count": 7,
                "mounts": [],
            },
            "activity": {
                "status": "not-configured",
                "message": "Audit logging is not configured.",
            },
        }

    def _login(self):
        return self.client.post(
            "/login",
            data={"username": "cici", "password": "correct-horse-battery"},
            follow_redirects=True,
        )


    def test_secret_key_loads_from_systemd_credential_file(self):
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", delete=False
        ) as credential_file:
            credential_file.write("credential-only-signing-key")
            credential_path = credential_file.name

        try:
            with patch.dict(
                os.environ,
                {"MYTHRA_STORAGE_MANAGER_SECRET_KEY_FILE": credential_path},
            ):
                app = create_app({"TESTING": True})

            self.assertEqual(
                app.config["SECRET_KEY"],
                "credential-only-signing-key",
            )
        finally:
            os.unlink(credential_path)

    def test_secret_key_loads_from_systemd_credentials_directory(self):
        with tempfile.TemporaryDirectory() as credential_directory:
            credential_path = os.path.join(credential_directory, "flask-secret")
            with open(credential_path, "w", encoding="utf-8") as credential_file:
                credential_file.write("systemd-credentials-signing-key")

            with patch.dict(
                os.environ,
                {"CREDENTIALS_DIRECTORY": credential_directory},
            ):
                app = create_app({"TESTING": True})

            self.assertEqual(
                app.config["SECRET_KEY"],
                "systemd-credentials-signing-key",
            )

    def test_missing_systemd_secret_credential_fails_startup(self):
        missing_path = os.path.join(self.temp_dir.name, "missing-secret")
        with patch.dict(
            os.environ,
            {"MYTHRA_STORAGE_MANAGER_SECRET_KEY_FILE": missing_path},
        ):
            with self.assertRaisesRegex(RuntimeError, "credential is unavailable"):
                create_app({"TESTING": True})

    def test_production_rate_limit_defaults_use_local_redis_and_fail_closed(self):
        with patch.dict(
            os.environ,
            {"MYTHRA_STORAGE_MANAGER_REDIS_URL": "redis://127.0.0.1:6379/0"},
        ):
            app = create_app(
                {
                    "TESTING": True,
                    "SECRET_KEY": "test-only-secret",
                }
            )

        self.assertEqual(
            app.config["RATELIMIT_STORAGE_URI"],
            "redis://127.0.0.1:6379/0",
        )
        self.assertEqual(
            app.config["RATELIMIT_STRATEGY"],
            "sliding-window-counter",
        )
        self.assertFalse(app.config["RATELIMIT_IN_MEMORY_FALLBACK_ENABLED"])
        self.assertFalse(app.config["RATELIMIT_SWALLOW_ERRORS"])

    def test_only_dashboard_and_authentication_routes_are_registered(self):
        routes = {rule.rule for rule in self.app.url_map.iter_rules()}
        self.assertEqual(
            routes,
            {
                "/static/<path:filename>",
                "/",
                "/shares",
                "/login",
                "/logout",
            },
        )

    def test_legacy_blueprints_are_not_imported(self):
        self.assertNotIn("app.routes", sys.modules)
        self.assertNotIn("app.auth", sys.modules)

    def test_legacy_management_endpoints_are_not_registered(self):
        forbidden_paths = (
            "/global-settings",
            "/add-share",
            "/edit-share",
            "/delete-share",
            "/users",
            "/users/add",
            "/groups",
            "/groups/add",
            "/setup",
            "/quick-setup",
            "/fix-permissions",
            "/restart",
            "/start-service",
            "/stop-service",
            "/edit-config",
            "/enable",
            "/backups",
            "/create-backup",
            "/connections",
            "/disk-usage",
            "/api/browse-directory",
            "/register",
        )
        for path in forbidden_paths:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_trusted_reverse_proxy_forwards_only_client_ip_and_https_scheme(self):
        self.app.add_url_rule(
            "/_proxy-test",
            view_func=lambda: f"{request.remote_addr}|{request.scheme}|{request.host}",
        )

        response = self.client.get(
            "/_proxy-test",
            headers={
                "X-Forwarded-For": "192.0.2.44",
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "spoofed.invalid",
            },
            environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_data(as_text=True),
            "192.0.2.44|https|localhost",
        )

    def test_dashboard_requires_authentication(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    @patch("app.dashboard_routes.get_dashboard_data")
    def test_authenticated_user_can_view_dashboard(self, get_data):
        get_data.return_value = self.dashboard_data()
        self._login()

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Mythra Storage Manager", response.data)
        self.assertIn(b"Storage locations", response.data)

    @patch("app.dashboard_routes.get_dashboard_data")
    def test_dashboard_html_is_not_cacheable(self, get_data):
        get_data.return_value = self.dashboard_data()
        self._login()

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    @patch("app.dashboard_routes.get_dashboard_data")
    def test_shares_page_is_read_only(self, get_data):
        get_data.return_value = self.dashboard_data()
        self._login()

        response = self.client.get("/shares")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Configured shares", response.data)
        self.assertIn(b"Household", response.data)
        self.assertEqual(self.client.post("/shares").status_code, 405)

    def test_login_rejects_invalid_password(self):
        response = self.client.post(
            "/login",
            data={"username": "cici", "password": "incorrect"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Invalid username or password", response.data)

    def test_login_rejects_external_redirect_target(self):
        response = self.client.post(
            "/login?next=https://example.invalid/",
            data={"username": "cici", "password": "correct-horse-battery"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")

    def test_registration_endpoint_does_not_exist(self):
        self.assertEqual(self.client.get("/register").status_code, 404)


if __name__ == "__main__":
    unittest.main()
