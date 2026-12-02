"""Authentication endpoints for the read-only Mythra dashboard.

This module intentionally provides login and logout only. Account creation
and password changes are performed administratively, outside the web app.
"""

import json
from urllib.parse import urljoin, urlsplit

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import UserMixin, current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash


bp = Blueprint("dashboard_auth", __name__)


class DashboardUser(UserMixin):
    """Minimal dashboard identity loaded from the administrator-managed store."""

    def __init__(self, username):
        self.id = username
        self.username = username

    @staticmethod
    def _users():
        path = current_app.config["USER_STORE"]
        try:
            with open(path, "r", encoding="utf-8") as user_file:
                users = json.load(user_file)
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeError, json.JSONDecodeError):
            current_app.logger.exception("Unable to read dashboard user store")
            return {}

        return users if isinstance(users, dict) else {}

    @classmethod
    def get(cls, username):
        user_data = cls._users().get(username)
        if not isinstance(user_data, dict):
            return None
        if not isinstance(user_data.get("password_hash"), str):
            return None
        return cls(username)

    @classmethod
    def verify_password(cls, username, password):
        user_data = cls._users().get(username)
        if not isinstance(user_data, dict):
            return False

        password_hash = user_data.get("password_hash")
        if not isinstance(password_hash, str):
            return False

        try:
            return check_password_hash(password_hash, password)
        except (TypeError, ValueError):
            return False


def _safe_next_target(target):
    """Accept only redirects that remain on this application's host."""
    if not target:
        return None

    base = urlsplit(request.host_url)
    candidate = urlsplit(urljoin(request.host_url, target))
    if candidate.scheme not in {"http", "https"} or candidate.netloc != base.netloc:
        return None
    return target


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if username and password and DashboardUser.verify_password(username, password):
            login_user(DashboardUser(username), remember=False)
            target = _safe_next_target(request.args.get("next"))
            return redirect(target or url_for("dashboard.index"))

        flash("Invalid username or password.", "danger")

    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been signed out.", "success")
    return redirect(url_for("dashboard_auth.login"))
