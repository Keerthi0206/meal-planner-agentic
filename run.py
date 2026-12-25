"""Start the app and open it in the browser: python run.py"""
import socket
import threading
import time
import webbrowser

import uvicorn

PORT = 8000
ADDRESS = f"http://localhost:{PORT}"


def is_running():
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def open_when_ready():
    for _ in range(120):
        if is_running():
            webbrowser.open(ADDRESS)
            return
        time.sleep(0.5)


if __name__ == "__main__":
    if is_running():
        raise SystemExit(f"Something is already running at {ADDRESS}, probably an older copy of this app.\n"
                         "Close its window, then start this one again.")
    print(f"Meal planner: {ADDRESS}  (press Ctrl+C to stop)")
    threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("app.main:app", host="127.0.0.1", port=PORT, log_level="warning")
