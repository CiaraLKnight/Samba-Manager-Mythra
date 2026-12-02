"""Read-only routes exposed by Mythra Storage Manager."""

import datetime

from flask import Blueprint, render_template
from flask_login import login_required

from .dashboard_data import get_dashboard_data


bp = Blueprint("dashboard", __name__)


@bp.route("/", methods=["GET"])
@login_required
def index():
    """Render the system and storage overview."""
    dashboard = get_dashboard_data()
    return render_template(
        "index.html",
        dashboard=dashboard,
        now=datetime.datetime.now().astimezone(),
    )


@bp.route("/shares", methods=["GET"])
@login_required
def shares():
    """Show configured Samba shares without exposing management actions."""
    inventory = get_dashboard_data()["shares"]
    return render_template("dashboard_shares.html", inventory=inventory)
