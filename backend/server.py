"""Compatibility wrapper re-exporting FOGBLOCK Flask app from backend.app."""

from backend.app import create_app, main, socketio

__all__ = ["create_app", "main", "socketio"]

if __name__ == "__main__":
    main()
