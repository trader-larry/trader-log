"""
"Open on another computer" check, for a data folder kept in Google Drive.

When the database lives in Google Drive and two PCs use it, only one PC may
have the app open at a time. Otherwise each PC changes its own copy, Drive
ends up with two versions, and one PC's changes can be lost.

While the app is open it keeps a small note, in_use.txt, in the data folder:
which computer has it open and when it last checked in. Drive syncs that note
to the other PC, so when the app starts there it can say "it's still open on
DESKTOP-ABC" before anything is changed. The note is removed when the app
closes normally.

It also looks for copies Google Drive makes when it finds two different
versions of the database (for example "trading_journal (1).db").
"""
import datetime
import glob
import json
import os
import socket
import sys
import threading

LOCK_NAME = "in_use.txt"
HEARTBEAT_MINUTES = 2

_lock_path = None
_stop = threading.Event()
_console_handler = None  # kept alive for Windows (see _remove_on_window_close)
on_close = []  # run before the note is removed (e.g. save the local copy to Drive)


def this_computer():
    return os.getenv("COMPUTERNAME") or socket.gethostname()


def _now():
    return datetime.datetime.now().replace(microsecond=0)


def read_lock(data_dir):
    """The note left by whoever has the app open, or None."""
    path = os.path.join(data_dir, LOCK_NAME)
    try:
        with open(path, "r", encoding="utf-8") as f:
            info = json.load(f)
        return info if isinstance(info, dict) else None
    except (OSError, ValueError):
        return None


def describe(info):
    """'DESKTOP-ABC (opened Dec 10 3:05 PM, last checked in 4 minutes ago)'."""
    computer = info.get("computer", "another computer")
    parts = []
    try:
        opened = datetime.datetime.fromisoformat(info["opened"])
        parts.append("opened " + opened.strftime("%b %d %I:%M %p").replace(" 0", " "))
    except (KeyError, ValueError, TypeError):
        pass
    try:
        seen = datetime.datetime.fromisoformat(info["last_seen"])
        minutes = int((_now() - seen).total_seconds() // 60)
        if minutes < 1:
            parts.append("last checked in under a minute ago")
        elif minutes < 120:
            parts.append(f"last checked in {minutes} minutes ago")
        else:
            parts.append(f"last checked in {minutes // 60} hours ago")
    except (KeyError, ValueError, TypeError):
        pass
    return f"{computer} ({', '.join(parts)})" if parts else computer


def minutes_since_seen(info):
    try:
        seen = datetime.datetime.fromisoformat(info["last_seen"])
        return (_now() - seen).total_seconds() / 60
    except (KeyError, ValueError, TypeError):
        return None


def open_elsewhere(data_dir):
    """The other computer's note if the app looks open there, else None."""
    info = read_lock(data_dir)
    if info and info.get("computer", "").lower() != this_computer().lower():
        return info
    return None


def conflict_copies(data_dir):
    """Extra database copies that Google Drive made after a sync clash."""
    found = []
    for path in glob.glob(os.path.join(data_dir, "trading_journal*.db")):
        if os.path.basename(path).lower() != "trading_journal.db":
            found.append(path)
    return sorted(found)


def _write(path, opened):
    info = {"computer": this_computer(), "opened": opened.isoformat(),
            "last_seen": _now().isoformat(), "pid": os.getpid()}
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(info, f)
    os.replace(tmp, path)


def release():
    """Remove our note (only if it is still ours)."""
    global _lock_path
    _stop.set()
    if not _lock_path:
        return
    for func in list(on_close):  # finish saving first, so the note stays until then
        try:
            func()
        except Exception as exc:
            print(f"While closing: {exc}")
    path, _lock_path = _lock_path, None
    if not path:
        return
    info = read_lock(os.path.dirname(path))
    if info and info.get("computer", "").lower() == this_computer().lower():
        try:
            os.remove(path)
        except OSError:
            pass


def _remove_on_window_close():
    """Closing the black window ends the app without running Python's normal exit
    steps, so ask Windows to tell us first and remove the note then."""
    global _console_handler
    if sys.platform != "win32":
        # Mac/Linux: closing the Terminal window sends SIGHUP (and logging out
        # sends SIGTERM). Python would stop without its normal exit steps, so
        # save and remove the note first.
        import signal

        def on_signal(_signum, _frame):
            try:
                release()
            finally:
                os._exit(0)

        for name in ("SIGHUP", "SIGTERM"):
            try:
                signal.signal(getattr(signal, name), on_signal)
            except (AttributeError, ValueError, OSError):
                pass
        return
    try:
        import ctypes
        from ctypes import wintypes

        HANDLER = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

        def handler(_event):
            # Windows allows only a few seconds here. Save, remove the note, then
            # end the process ourselves so nothing is left running in the background.
            try:
                release()
            finally:
                os._exit(0)

        _console_handler = HANDLER(handler)
        ctypes.windll.kernel32.SetConsoleCtrlHandler(_console_handler, True)
    except Exception:
        pass


def quit_app(delay=1.0):
    """Save, remove the note and end the app (the in-app Quit button).
    Unlike closing the black window, this has no time limit."""
    release()

    def _exit_soon():
        import time
        time.sleep(delay)  # let the "closed" page reach the browser first
        os._exit(0)

    threading.Thread(target=_exit_soon, daemon=True).start()


def claim(data_dir):
    """Leave our note and keep it fresh while the app runs."""
    global _lock_path
    import atexit

    _lock_path = os.path.join(data_dir, LOCK_NAME)
    opened = _now()
    try:
        _write(_lock_path, opened)
    except OSError as exc:
        print(f"Note: could not write {LOCK_NAME} ({exc}).")
        _lock_path = None
        return

    def keep_fresh():
        while not _stop.wait(HEARTBEAT_MINUTES * 60):
            if _lock_path:
                try:
                    _write(_lock_path, opened)
                except OSError:
                    pass

    threading.Thread(target=keep_fresh, daemon=True).start()
    atexit.register(release)
    _remove_on_window_close()


def check_before_start(data_dir, ask=input):
    """Warn about another open copy and about Drive conflict copies.
    Returns False if the person chose not to open the app."""
    for path in conflict_copies(data_dir):
        print()
        print("!" * 70)
        print("Google Drive made an extra copy of your database:")
        print(f"   {path}")
        print("That happens when the app was used on two computers before Drive")
        print("finished syncing. The app keeps using trading_journal.db. If recent")
        print("trades look missing, close the app and ask Claude to help compare them.")
        print("!" * 70)

    info = open_elsewhere(data_dir)
    if not info:
        return True

    print()
    print("!" * 70)
    print("Trader-Log looks OPEN ON ANOTHER COMPUTER:")
    print(f"   {describe(info)}")
    print()
    print("Using it on two computers at once can lose changes. Best:")
    print("  1. Close the app on that computer (close its black window).")
    print("  2. Wait a minute or two for Google Drive to finish syncing.")
    print("  3. Open the app here again.")
    age = minutes_since_seen(info)
    if age is not None and age > 2 * HEARTBEAT_MINUTES + 1:
        print()
        print("It hasn't checked in for a while, so that computer may be asleep or")
        print("the app may have closed without tidying up. If you're sure it's")
        print("closed there, it's fine to open it here.")
    print("!" * 70)
    try:
        answer = ask("Type Y and press Enter to open it here anyway, or just press Enter to quit: ")
    except EOFError:
        answer = ""
    return answer.strip().lower() in ("y", "yes")
