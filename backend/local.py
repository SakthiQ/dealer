"""Loopback-only Windows workstation launcher. The console owns the worker."""

import getpass
import os
import socket
import subprocess
import sys
import threading
import webbrowser

import uvicorn

from backend.config import PROJECT_DIR, get_settings


def supervise(stop):
    while not stop.is_set():
        proc = subprocess.Popen([sys.executable, "-m", "backend.worker"], cwd=PROJECT_DIR)
        while proc.poll() is None and not stop.wait(1):
            pass
        if stop.is_set():
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=10)
            return
        print(f"Worker exited with code {proc.returncode}. Restarting in 5 seconds.", flush=True)
        stop.wait(5)


def main():
    os.chdir(PROJECT_DIR)
    if not (PROJECT_DIR / "frontend/dist/index.html").exists():
        raise SystemExit("Build the dashboard first. See docs/OPERATIONS.md.")
    port = int(os.environ.get("DEAL_PORT", "8010"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))
    folder = PROJECT_DIR / "runs"
    folder.mkdir(exist_ok=True)
    os.environ.setdefault("DEAL_LOCAL_DB", str(folder / "workstation.sqlite"))
    os.environ["DEAL_CHECKPOINT_DIR"] = str(folder)
    os.environ.setdefault("DEAL_PROVIDER", "ollama")
    config = get_settings()
    print("Dealer | Local workstation")
    print("Review provider:", config.provider, " | Keep this window open. Press Ctrl+C to stop.")
    if config.provider == "ollama":
        print("For PDF reviews, start Ollama at", config.ollama_base_url, "with", config.ollama_model)
    password = os.getenv("REVIEW_PASSWORD") or getpass.getpass(
        "Choose a dashboard password for this session: "
    )
    if not password.strip():
        raise SystemExit("A non-empty password is required.")
    os.environ["REVIEW_PASSWORD"] = password
    from backend.database import initialize_schema

    initialize_schema()
    stop = threading.Event()
    worker = threading.Thread(target=supervise, args=(stop,), daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{port}/"
    print("Open", url, " | Username: reviewer | Use the session password.", flush=True)
    server = uvicorn.Server(uvicorn.Config("backend.api:app", host="127.0.0.1", port=port, access_log=False))

    def launch():
        while not server.started and not stop.wait(0.2):
            pass
        if server.started and not os.getenv("DEAL_NO_BROWSER"):
            webbrowser.open(url)

    threading.Thread(target=launch, daemon=True).start()
    try:
        server.run()
    finally:
        stop.set()
        worker.join(timeout=12)


if __name__ == "__main__":
    main()
