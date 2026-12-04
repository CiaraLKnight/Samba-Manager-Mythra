"""Flask application factory for the isolated Mythra dashboard.

Only read-only dashboard routes and dashboard login/logout are registered.
The inherited Samba Manager administration blueprints are intentionally not
imported or registered here.
"""

import os

from flask import Flask
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix


def _load_secret_key():
    """Load the signing key from systemd credentials, with dev-only fallbacks."""
    credential_directory = os.environ.get("CREDENTIALS_DIRECTORY")
    credential_path = (
        os.path.join(credential_directory, "flask-secret")
        if credential_directory
        else os.environ.get("MYTHRA_STORAGE_MANAGER_SECRET_KEY_FILE")
    )
    if credential_path:
        try:
            with open(credential_path, "r", encoding="utf-8") as credential_file:
                secret_key = credential_file.read().strip()
        except OSError as exc:
            raise RuntimeError(
                "The configured dashboard signing-key credential is unavailable."
            ) from exc
        if not secret_key:
            raise RuntimeError("The dashboard signing-key credential is empty.")
        return secret_key

    return os.environ.get("MYTHRA_STORAGE_MANAGER_SECRET_KEY")


def create_app(test_config=None):
    app = Flask(__name__)

    cookie_secure = os.environ.get(
        "MYTHRA_STORAGE_MANAGER_COOKIE_SECURE", "1"
    ).strip().lower() not in {"0", "false", "no"}

    app.config.from_mapping(
        SECRET_KEY=_load_secret_key(),
        USER_STORE=os.environ.get(
            "MYTHRA_STORAGE_MANAGER_USERS_FILE",
            "/var/lib/mythra-storage-manager/users.json",
        ),
        SESSION_COOKIE_NAME="mythra_storage_manager_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=cookie_secure,
        SESSION_COOKIE_SAMESITE="Lax",
        REMEMBER_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_SECURE=cookie_secure,
        WTF_CSRF_ENABLED=True,
        MAX_CONTENT_LENGTH=1024 * 1024,
        # Production rate-limit state is shared across Gunicorn workers and
        # persists across application restarts. Tests explicitly override this.
        RATELIMIT_STORAGE_URI=os.environ.get(
            "MYTHRA_STORAGE_MANAGER_REDIS_URL",
            "redis://127.0.0.1:6379/0",
        ),
        RATELIMIT_STORAGE_OPTIONS={
            "socket_connect_timeout": 2,
            "socket_timeout": 2,
            "health_check_interval": 30,
        },
        RATELIMIT_STRATEGY="sliding-window-counter",
        RATELIMIT_IN_MEMORY_FALLBACK_ENABLED=False,
        RATELIMIT_SWALLOW_ERRORS=False,
    )

    if test_config:
        app.config.update(test_config)

    # Gunicorn is reachable only through local Caddy on loopback. Trust exactly
    # one proxy's client-IP and scheme headers; do not trust forwarded host or
    # arbitrary proxy chains.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    if not app.config.get("SECRET_KEY"):
        if app.config.get("TESTING"):
            app.config["SECRET_KEY"] = "test-only-secret-key"
        else:
            raise RuntimeError(
                "A dashboard signing-key credential must be configured before startup."
            )

    limiter = Limiter(
        app=app,
        key_func=get_remote_address,
        default_limits=["200 per day", "50 per hour"],
        storage_uri=app.config["RATELIMIT_STORAGE_URI"],
        storage_options=app.config["RATELIMIT_STORAGE_OPTIONS"],
        strategy=app.config["RATELIMIT_STRATEGY"],
        in_memory_fallback_enabled=app.config[
            "RATELIMIT_IN_MEMORY_FALLBACK_ENABLED"
        ],
        swallow_errors=app.config["RATELIMIT_SWALLOW_ERRORS"],
    )
    app.limiter = limiter

    login_manager = LoginManager()
    login_manager.init_app(app)
    login_manager.login_view = "dashboard_auth.login"
    login_manager.session_protection = "strong"

    from .dashboard_auth import DashboardUser, bp as dashboard_auth_bp
    from .dashboard_routes import bp as dashboard_bp

    app.register_blueprint(dashboard_bp)
    app.register_blueprint(dashboard_auth_bp)

    # Login gets a tighter limit than the general authenticated dashboard.
    app.view_functions["dashboard_auth.login"] = limiter.limit(
        "5 per minute; 30 per hour"
    )(app.view_functions["dashboard_auth.login"])

    @login_manager.user_loader
    def load_user(user_id):
        return DashboardUser.get(user_id)

    CSRFProtect(app)

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")

        # Authenticated dashboard pages must not be stored in browser or
        # intermediary caches. The inherited service worker is not registered.
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"

        return response
    return app
