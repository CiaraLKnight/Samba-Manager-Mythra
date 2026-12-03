"""Production WSGI entry point for Mythra Storage Manager."""

from app import create_app

app = create_app()
