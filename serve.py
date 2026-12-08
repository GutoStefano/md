"""Entry point. Ensures the project root is importable (the embeddable Python
runtime ignores PYTHONPATH/cwd), then launches the web app."""
import os
import sys
import webbrowser
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HOST = os.environ.get("BATIS_HOST", "127.0.0.1")
PORT = int(os.environ.get("BATIS_PORT", os.environ.get("PORT", "8765")))


def _open_browser():
    time.sleep(2.0)
    try:
        webbrowser.open(f"http://{HOST}:{PORT}")
    except Exception:
        pass


if __name__ == "__main__":
    import uvicorn
    if "--no-browser" not in sys.argv:
        threading.Thread(target=_open_browser, daemon=True).start()
    uvicorn.run("app.main:app", host=HOST, port=PORT, log_level="info")
