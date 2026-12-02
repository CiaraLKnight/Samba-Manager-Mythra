#!/usr/bin/env python3
"""Development runner for Mythra Storage Manager.

Production deployments should use a WSGI server and the isolated app factory.
"""

import argparse
import os

from app import create_app


def main():
    parser = argparse.ArgumentParser(
        description="Mythra Storage Manager read-only dashboard"
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("MYTHRA_STORAGE_MANAGER_HOST", "127.0.0.1"),
        help="Development bind address (defaults to loopback only)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MYTHRA_STORAGE_MANAGER_PORT", 5000)),
        help="Development port",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable Flask debug mode (development only)",
    )
    args = parser.parse_args()

    # This runner is for local development only. Production is expected to
    # terminate TLS in front of a WSGI server with secure cookies enabled.
    os.environ.setdefault("MYTHRA_STORAGE_MANAGER_COOKIE_SECURE", "0")

    app = create_app()
    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
