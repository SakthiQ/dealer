"""Compatibility entry point for existing web and worker commands."""

if __name__ == "__main__":
    from backend.worker import main

    main()
else:
    from backend.api import app as app
