"""
Desktop launcher for Trader-Log.

Starts the app on this computer only (http://127.0.0.1), opens it in the
default web browser, and keeps running until this window is closed.
This is what TraderLog.exe runs.
"""
import os
import socket
import sys
import threading
import time
import webbrowser

os.environ.setdefault("TRADING_JOURNAL_DESKTOP", "1")

# "TraderLog.exe --demo" (started by the "Try the demo" button) runs a second copy
# of the app on made-up trades. It has its own data folder, port and login cookie,
# so it can never touch, or log you out of, your real data.
IS_DEMO = "--demo" in sys.argv[1:]
DEMO_PORT = 5055
DEMO_MARKER = b"Trader-Log DEMO"


def demo_data_dir():
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.getenv("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "TradingJournal-demo")


if not getattr(sys, "frozen", False):
    # tools/make_demo_data.py builds the demo (the frozen app has it bundled).
    sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))

if IS_DEMO:
    os.environ.update({
        "TRADING_JOURNAL_DATA": demo_data_dir(),
        "TRADING_JOURNAL_PORT": str(DEMO_PORT),
        "TRADING_JOURNAL_DEMO": "1",
        "BACKUP": "0",
        "UPDATE_CHECK": "0",
        "LOCAL_WORKING_COPY": "0",
    })
    os.environ.pop("TRADING_JOURNAL_PREVIEW", None)
    os.makedirs(demo_data_dir(), exist_ok=True)

import app_config  # noqa: E402  (must come after the env var above)
app_config.load_settings()
import updater  # noqa: E402
from _version import __version__  # noqa: E402

HOST = "127.0.0.1"
# On a Mac, port 5000 is taken by AirPlay Receiver (System Settings > General >
# AirDrop & Handoff), so the Mac app uses 5050 instead.
DEFAULT_PORT = "5050" if sys.platform == "darwin" else "5000"
PREFERRED_PORT = int(os.getenv("TRADING_JOURNAL_PORT", DEFAULT_PORT))
# Set by tools\preview.bat: running straight from the code folder to try out edits.
IS_PREVIEW = os.getenv("TRADING_JOURNAL_PREVIEW") == "1" and not getattr(sys, "frozen", False)

PREVIEW_BADGE = (
    b'<div style="position:fixed;left:8px;bottom:8px;z-index:99999;'
    b'background:#d97706;color:#fff;font:bold 12px sans-serif;padding:4px 10px;'
    b'border-radius:4px;opacity:.9;pointer-events:none">'
    b'PREVIEW from code folder - changes here are thrown away</div>'
)


def set_window_title(title):
    """Name the black window (cmd on Windows, Terminal on a Mac)."""
    if sys.platform == "win32":
        os.system(f"title {title}")
    elif sys.stdout.isatty():
        sys.stdout.write(f"\033]0;{title}\007")
        sys.stdout.flush()


def pick_port(preferred):
    """Use the preferred port if it is free, otherwise let Windows pick one."""
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((HOST, port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("Could not find a free port")


def already_running(port):
    """True if something is already answering on this port (an earlier copy of the app)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((HOST, port)) == 0


def looks_like_this_app(port, marker=b"Trader-Log"):
    try:
        import urllib.request
        with urllib.request.urlopen(f"http://{HOST}:{port}/login", timeout=2) as resp:
            return marker in resp.read()
    except Exception:
        return False


def open_browser_when_ready(url, port):
    for _ in range(60):
        if already_running(port):
            webbrowser.open(url)
            return
        time.sleep(0.5)


def setup_preview(app):
    """Preview tweaks: template edits show on browser refresh, a badge on every page,
    and its own login cookie so it never logs you out of the real app."""
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.jinja_env.auto_reload = True
    app.config["SESSION_COOKIE_NAME"] = "tj_preview_session"
    app.config["REMEMBER_COOKIE_NAME"] = "tj_preview_remember"

    @app.after_request
    def add_preview_badge(response):
        if response.mimetype == "text/html" and not response.direct_passthrough:
            body = response.get_data()
            if b"</body>" in body:
                response.set_data(body.replace(b"</body>", PREVIEW_BADGE + b"</body>", 1))
        return response


DEMO_BADGE = (
    b'<div style="position:fixed;right:8px;top:8px;z-index:99999;'
    b'background:#7c3aed;color:#fff;font:bold 12px sans-serif;padding:4px 10px;'
    b'border-radius:4px;opacity:.9;pointer-events:none">'
    b'Trader-Log DEMO - made-up trades. Close the DEMO window to quit.</div>'
)


def setup_demo(app):
    """Demo tweaks: its own login cookie, a badge on every page, and no login screen."""
    app.config["SESSION_COOKIE_NAME"] = "tj_demo_session"
    app.config["REMEMBER_COOKIE_NAME"] = "tj_demo_remember"

    from flask import request
    from flask_login import current_user, login_user
    import app as tj
    from make_demo_data import DEMO_USER

    @app.before_request
    def log_in_demo_trader():
        if request.endpoint in (None, "static") or current_user.is_authenticated:
            return None
        user = tj.User.query.filter_by(username=DEMO_USER).first()
        if user:
            login_user(user)
        return None

    @app.after_request
    def add_demo_badge(response):
        if response.mimetype == "text/html" and not response.direct_passthrough:
            body = response.get_data()
            if b"</body>" in body:
                response.set_data(body.replace(b"</body>", DEMO_BADGE + b"</body>", 1))
        return response


def make_demo_if_needed():
    """First demo start: fill the demo folder with made-up trades (about 10 seconds)."""
    if os.path.exists(os.path.join(app_config.DATA_DIR, "trading_journal.db")):
        return
    print("Making demo trades. This takes about 10 seconds the first time...")
    from make_demo_data import build_demo
    closed, still_open = build_demo(app_config.DATA_DIR, quiet=True)
    print(f"Demo ready: {closed} closed trades, {still_open} open legs.")


def main():
    if IS_DEMO:
        set_window_title("Trader-Log DEMO (made-up trades) - close this window to quit")
        print("DEMO: made-up trades in their own folder. Your real data is not touched.")
    elif IS_PREVIEW:
        real = {os.path.normcase(os.path.abspath(p))
                for p in (app_config._default_data_dir(), app_config.saved_data_dir_setting()) if p}
        if os.path.normcase(app_config.DATA_DIR) in real:
            raise RuntimeError("Preview must not use your real data folder. Start it with tools\\preview.bat.")
        set_window_title("Trader-Log PREVIEW (code folder) - close this window to quit")
        print("PREVIEW: running the code in this folder, not the installed app.")
    else:
        set_window_title(f"Trader-Log {__version__} - close this window to quit")

    print(f"Trader-Log {__version__}")
    print(f"Your data folder: {app_config.DATA_DIR}")

    if app_config.DATA_DIR_MISSING:
        raise RuntimeError(
            "Your data folder isn't there right now:\n"
            f"    {app_config.DATA_DIR}\n"
            "If it's in Google Drive, make sure Google Drive is running and signed in\n"
            "(its icon is in the taskbar, bottom right), wait a minute, and open the app again.\n"
            "If you switched Google Drive to \"Mirror files\", run the VS Code task\n"
            "\"Data: use Google Drive\" once so the app finds the new folder.")

    # If the app is already open in another window, just show it again.
    if already_running(PREFERRED_PORT) and looks_like_this_app(
            PREFERRED_PORT, DEMO_MARKER if IS_DEMO else b"Trader-Log"):
        print("The app is already running. Opening it in your browser.")
        webbrowser.open(f"http://{HOST}:{PREFERRED_PORT}/")
        time.sleep(2)
        return

    if IS_DEMO:
        make_demo_if_needed()
    elif not IS_PREVIEW:
        import data_lock
        if not data_lock.check_before_start(app_config.DATA_DIR):
            print("Not opened. Nothing was changed.")
            time.sleep(3)
            return
        data_lock.claim(app_config.DATA_DIR)

        # Data folder in Google Drive: run on a local copy for speed (working_copy.py).
        if app_config.uses_chosen_data_dir() and os.getenv("LOCAL_WORKING_COPY", "1") != "0":
            import working_copy
            local_db = working_copy.start(app_config.DATA_DIR)
            if local_db:
                app_config.DB_PATH = local_db
                data_lock.on_close.append(working_copy.finish)
                print(f"Working on a local copy: {local_db}")
                print(f"It is saved back to {app_config.DATA_DIR} every few minutes and when you close the app.")

    import backup
    backup.start()

    print("Starting... (the first start can take a little while)")
    from app import app  # imported here so the messages above show right away

    if IS_PREVIEW:
        setup_preview(app)
    if IS_DEMO:
        setup_demo(app)
    updater.start_background_check(app, __version__)

    port = pick_port(PREFERRED_PORT)
    url = f"http://{HOST}:{port}/"
    threading.Thread(target=open_browser_when_ready, args=(url, port), daemon=True).start()

    print(f"Running at {url}")
    print("Leave this window open while you use the app. Close it to quit.")

    from waitress import serve
    serve(app, host=HOST, port=port, threads=8)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # keep the window open so the error can be read
        if not app_config.DATA_DIR_MISSING:
            import traceback
            traceback.print_exc()
        print(f"\nThe app could not start: {exc}")
        if getattr(sys, "frozen", False) or app_config.DATA_DIR_MISSING:
            try:
                input("Press Enter to close this window...")
            except EOFError:
                pass
        sys.exit(1)
