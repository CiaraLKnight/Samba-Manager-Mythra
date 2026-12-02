#!/usr/bin/env python3
"""Create or reset a Mythra Storage Manager dashboard login.

Run this utility as root. The web application itself has read-only access to
the resulting user store and exposes no registration or account-management
endpoints.
"""

import argparse
import getpass
import json
import os
import re
import grp
import tempfile
from pathlib import Path

from werkzeug.security import generate_password_hash


DEFAULT_USER_STORE = Path("/var/lib/mythra-storage-manager/users.json")
SERVICE_GROUP = "mythra-dashboard"
USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{1,64}$")


def main():
    parser = argparse.ArgumentParser(description="Provision a dashboard login")
    parser.add_argument("username", help="Dashboard username")
    parser.add_argument(
        "--user-store",
        type=Path,
        default=DEFAULT_USER_STORE,
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args()

    if os.geteuid() != 0:
        parser.error("Run this utility with sudo or as root.")
    if not USERNAME_PATTERN.fullmatch(args.username):
        parser.error("Username must be 1-64 characters: letters, numbers, dot, underscore or hyphen.")

    try:
        service_gid = grp.getgrnam(SERVICE_GROUP).gr_gid
    except KeyError:
        parser.error(f"Required group {SERVICE_GROUP!r} does not exist.")

    password = getpass.getpass("New dashboard password: ")
    confirmation = getpass.getpass("Confirm dashboard password: ")
    if len(password) < 12:
        parser.error("Password must contain at least 12 characters.")
    if password != confirmation:
        parser.error("Passwords do not match.")

    store_path = args.user_store
    store_path.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
    os.chown(store_path.parent, 0, service_gid)
    os.chmod(store_path.parent, 0o750)

    users = {}
    try:
        with store_path.open("r", encoding="utf-8") as user_file:
            loaded = json.load(user_file)
        if isinstance(loaded, dict):
            users = loaded
    except FileNotFoundError:
        pass

    users[args.username] = {"password_hash": generate_password_hash(password)}

    fd, temporary_name = tempfile.mkstemp(
        prefix=".users-", suffix=".tmp", dir=str(store_path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as user_file:
            json.dump(users, user_file, indent=2, sort_keys=True)
            user_file.write("\n")
            user_file.flush()
            os.fsync(user_file.fileno())
        os.chown(temporary_name, 0, service_gid)
        os.chmod(temporary_name, 0o640)
        os.replace(temporary_name, store_path)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)

    print(f"Dashboard login provisioned for {args.username!r}.")
    print(f"User store: {store_path}")


if __name__ == "__main__":
    main()
