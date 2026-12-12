"""
Move your Trader-Log data into Google Drive (so more than one PC can use
it), connect another PC to it, or move it back. Used by:

    tools\\use_google_drive.bat     (VS Code: Run Task > "Data: use Google Drive")
    tools\\use_this_pc.bat          (VS Code: Run Task > "Data: move back to this PC (undo)")
    tools\\where_is_my_data.bat     (VS Code: Run Task > "Data: where is my data?")

    python tools/data_location.py status
    python tools/data_location.py to-drive [FOLDER]
    python tools/data_location.py to-local

to-drive, on the PC that has your data:
  1. makes a safety copy of the whole data folder in your user folder,
  2. copies the database, .env, secret_key.txt and uploads into the Drive folder
     and checks the copy is identical,
  3. adds LOCAL_BACKUP_DIR to .env, so every PC also keeps backups on its own disk,
  4. renames the old database here to trading_journal.db.moved-to-drive so it
     can't be used by mistake,
  5. saves TRADING_JOURNAL_DATA for your Windows user, so the app opens the
     Drive folder from then on.
to-drive, on a PC where the Drive folder already has the database (the laptop):
  only step 5. Anything already in this PC's own data folder is left alone.
  Same after switching Google Drive from "Stream files" (G:) to "Mirror files"
  (C:\\Users\\<you>\\My Drive): run it again and it points the app at the new place.

With no folder given, it uses C:\\Users\\<you>\\My Drive\\TradingJournal if Drive is
in "Mirror files" mode, otherwise G:\\My Drive\\TradingJournal.

to-local copies the current database (and settings) from the Drive folder back
into %APPDATA%\\TradingJournal and clears TRADING_JOURNAL_DATA. The Drive copy
is left where it is.

Only Python's standard library is used, so any Python 3 works. The app must be
closed first.
"""
import datetime
import hashlib
import os
import shutil
import socket
import sqlite3
import subprocess
import sys

APP_NAME = "TradingJournal"
DB_NAME = "trading_journal.db"
SETTINGS_FILES = (".env", "secret_key.txt")
STREAM_DRIVE_FOLDER = r"G:\My Drive\TradingJournal"   # Drive "Stream files" mode
MIRROR_DRIVE_FOLDER = os.path.join("%USERPROFILE%", "My Drive", "TradingJournal")  # "Mirror files" mode
LOCAL_BACKUPS_LINE = r"LOCAL_BACKUP_DIR=%USERPROFILE%\TradingJournal-backups"
ENV_NAME = "TRADING_JOURNAL_DATA"


# ---------------------------------------------------------------- helpers ----

def default_drive_folder():
    """Where Google Drive keeps My Drive on this PC.

    "Mirror files" mode keeps real files in C:\\Users\\<you>\\My Drive (fast for
    the database); "Stream files" mode shows them on the G: drive. Prefer a
    folder that already has the database, and the mirror folder over G:."""
    mirror = os.path.expandvars(MIRROR_DRIVE_FOLDER) if os.name == "nt" else None
    candidates = [f for f in (mirror, STREAM_DRIVE_FOLDER) if f]
    for folder in candidates:
        if os.path.exists(os.path.join(folder, DB_NAME)):
            return folder
    for folder in candidates:
        if os.path.isdir(os.path.dirname(folder)):
            return folder
    return STREAM_DRIVE_FOLDER


def default_data_dir():
    base = os.getenv("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_NAME)


def saved_setting():
    """TRADING_JOURNAL_DATA as saved for this Windows user (what the app will use)."""
    if os.name != "nt":
        return os.getenv(ENV_NAME) or None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, _ = winreg.QueryValueEx(key, ENV_NAME)
    except OSError:
        return None
    return os.path.expandvars(value) if value else None


def _tell_windows_settings_changed():
    """So shortcuts and new windows started after this pick up the change
    without signing out."""
    try:
        import ctypes
        HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG = 0xFFFF, 0x001A, 0x0002
        result = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment",
            SMTO_ABORTIFHUNG, 5000, ctypes.byref(result))
    except Exception:
        pass


def save_setting(value):
    """Save (value) or remove (None) TRADING_JOURNAL_DATA for this Windows user."""
    if os.name != "nt":
        print(f"(Not Windows: would set {ENV_NAME}={value})")
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
        if value:
            winreg.SetValueEx(key, ENV_NAME, 0, winreg.REG_SZ, value)
        else:
            try:
                winreg.DeleteValue(key, ENV_NAME)
            except FileNotFoundError:
                pass
    _tell_windows_settings_changed()


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def stamp():
    return datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def db_summary(path):
    """'1,234 trades, 2 users' style summary, read-only."""
    try:
        con = _open_readonly(path)
        try:
            tables = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            counts = {}
            for t in tables:
                counts[t] = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error as exc:
        return f"could not read it ({exc})"
    users = counts.get("user")
    biggest = max(counts.items(), key=lambda kv: kv[1]) if counts else None
    bits = []
    if users is not None:
        bits.append(f"{users} user{'s' if users != 1 else ''}")
    if biggest:
        bits.append(f"{biggest[1]:,} rows in {biggest[0]}")
    return ", ".join(bits) or "empty"


def _open_readonly(path):
    """Read a database file without SQLite creating -wal/-shm files next to it."""
    uri = "file:" + os.path.abspath(path).replace("\\", "/") + "?mode=ro&immutable=1"
    return sqlite3.connect(uri, uri=True)


def check_ok(path):
    con = _open_readonly(path)
    try:
        return con.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    finally:
        con.close()


def describe_file(path):
    if not os.path.exists(path):
        return "not there"
    size_mb = os.path.getsize(path) / (1024 * 1024)
    modified = datetime.datetime.fromtimestamp(os.path.getmtime(path))
    return f"{size_mb:.1f} MB, last changed {modified:%b %d %Y %I:%M %p}"


def app_is_open():
    """True if Trader-Log looks open on THIS computer."""
    if os.name == "nt":
        try:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq TraderLog.exe", "/NH"],
                                 capture_output=True, text=True, timeout=15).stdout
            if "TraderLog.exe" in out:
                return True
        except Exception:
            pass
    port = int(os.getenv("TRADING_JOURNAL_PORT", "5000"))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        if s.connect_ex(("127.0.0.1", port)) != 0:
            return False
    try:
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/login", timeout=2) as resp:
            return b"Trader-Log" in resp.read()
    except Exception:
        return False


def stop(message):
    print()
    print(message)
    return 1


def copy_settings_and_uploads(src, dest):
    for name in SETTINGS_FILES:
        if os.path.exists(os.path.join(src, name)):
            shutil.copy2(os.path.join(src, name), os.path.join(dest, name))
            print(f"  copied {name}")
    if os.path.isdir(os.path.join(src, "uploads")):
        shutil.copytree(os.path.join(src, "uploads"), os.path.join(dest, "uploads"), dirs_exist_ok=True)
        print("  copied uploads folder")


def copy_db_checked(src_db, dest_db):
    """Copy the database and make sure the copy is byte-for-byte the same."""
    tmp = dest_db + ".copying"
    shutil.copy2(src_db, tmp)
    if sha256(tmp) != sha256(src_db) or not check_ok(tmp):
        os.remove(tmp)
        raise RuntimeError("The copy didn't match the original. Nothing was switched over.")
    os.replace(tmp, dest_db)


def add_local_backups(env_path):
    """Add LOCAL_BACKUP_DIR to .env unless it's already there."""
    lines = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    if any(l.strip().upper().startswith("LOCAL_BACKUP_DIR") for l in lines):
        return False
    lines += ["", "# Each PC also keeps backups on its own disk (added by tools\\data_location.py)",
              LOCAL_BACKUPS_LINE]
    with open(env_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return True


# --------------------------------------------------------------- commands ----

def status():
    chosen = saved_setting()
    folder = os.path.abspath(chosen) if chosen else default_data_dir()
    print()
    if chosen:
        print(f"This PC uses the data folder you chose: {folder}")
    else:
        print(f"This PC uses the normal data folder: {folder}")
    db = os.path.join(folder, DB_NAME)
    print(f"Database: {describe_file(db)}")
    if os.path.exists(db):
        print(f"          {db_summary(db)}")
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        import data_lock
        info = data_lock.read_lock(folder)
        if info:
            print(f"App open on: {data_lock.describe(info)}")
        for extra in data_lock.conflict_copies(folder):
            print(f"Extra copy from Google Drive (sync clash): {extra}")
    except Exception:
        pass
    old = os.path.join(default_data_dir(), DB_NAME + ".moved-to-drive")
    if chosen and os.path.exists(old):
        print(f"Old copy kept here (not used): {old}")
    return 0


def to_drive(drive_folder):
    drive_folder = os.path.abspath(os.path.expandvars(drive_folder))
    drive_root = os.path.dirname(drive_folder)
    if app_is_open():
        return stop("Trader-Log is open on this PC. Close its black window, then run this again.")
    if not os.path.isdir(drive_root):
        return stop(f"Can't find {drive_root}.\n"
                    "Make sure Google Drive for desktop is running and signed in (its icon is\n"
                    "in the taskbar, bottom right), then run this again.")

    current = saved_setting()
    current = os.path.abspath(current) if current else default_data_dir()
    drive_db = os.path.join(drive_folder, DB_NAME)

    if same(current, drive_folder):
        print(f"\nThis PC already uses {drive_folder}. Nothing to do.")
        return status()

    if os.path.exists(drive_db):
        # Second PC: the data is already in Drive. Just point this PC at it.
        print(f"\nFound your database in Google Drive: {describe_file(drive_db)}")
        print(f"  {db_summary(drive_db)}")
        save_setting(drive_folder)
        print(f"\nDone. This PC now uses {drive_folder}.")
        local_db = os.path.join(current, DB_NAME)
        if os.path.exists(local_db):
            print(f"This PC's own old data in {current} was left as it was (not used now).")
        print("Open the app the usual way. Close it before you open it on another PC.")
        return 0

    src_db = os.path.join(current, DB_NAME)
    if not os.path.exists(src_db):
        return stop(f"There's no database on this PC ({src_db}) and none in Google Drive yet.\n"
                    "Run this first on the PC that has your data.")

    print(f"\nYour data now: {current}")
    print(f"  database: {describe_file(src_db)}")
    print(f"  {db_summary(src_db)}")
    print(f"Moving to:     {drive_folder}")

    # 1. Safety copy of everything, on this PC.
    safety = os.path.join(os.path.expanduser("~"), f"TradingJournal-before-drive-{stamp()}")
    print(f"\n1. Safety copy -> {safety}")
    shutil.copytree(current, safety, ignore=shutil.ignore_patterns("backups"))

    # 2. Copy into Drive and check it.
    print("2. Copying into Google Drive")
    os.makedirs(drive_folder, exist_ok=True)
    copy_db_checked(src_db, drive_db)
    print(f"  copied {DB_NAME} (checked: identical)")
    copy_settings_and_uploads(current, drive_folder)

    # 3. Backups on each PC's own disk too.
    if add_local_backups(os.path.join(drive_folder, ".env")):
        print("3. Added LOCAL_BACKUP_DIR to .env: each PC also keeps backups in its own")
        print("   user folder (TradingJournal-backups). Your Google Drive backups carry on.")
    else:
        print("3. LOCAL_BACKUP_DIR was already in .env")

    # 4. Retire the old database here so it can't be used by mistake.
    retired = src_db + ".moved-to-drive"
    if os.path.exists(retired):
        os.replace(retired, retired + "-" + stamp())
    os.replace(src_db, retired)
    print(f"4. Old database renamed to {os.path.basename(retired)} (kept, not used)")

    # 5. Point the app at Drive.
    save_setting(drive_folder)
    print(f"5. This PC now uses {drive_folder}")

    print("\nDone. Open Trader-Log the usual way and check your trades are there.")
    print("Rule from now on: only have the app open on one PC at a time, and after")
    print("closing it, give Google Drive a minute to sync before opening it on the other PC.")
    return 0


def to_local():
    if app_is_open():
        return stop("Trader-Log is open on this PC. Close its black window, then run this again.")
    chosen = saved_setting()
    if not chosen:
        print(f"\nThis PC already uses its own folder ({default_data_dir()}). Nothing to do.")
        return 0
    src = os.path.abspath(chosen)
    src_db = os.path.join(src, DB_NAME)
    if not os.path.exists(src_db):
        return stop(f"Can't find the database in {src}.\n"
                    "If it's in Google Drive, make sure Drive is running and signed in, then try again.")
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        import data_lock
        info = data_lock.open_elsewhere(src)
        if info:
            return stop(f"The app looks open on {data_lock.describe(info)}.\n"
                        "Close it there, wait a minute for Drive to sync, then run this again.")
    except ImportError:
        pass

    dest = default_data_dir()
    dest_db = os.path.join(dest, DB_NAME)
    os.makedirs(dest, exist_ok=True)
    print(f"\nCopying your data from {src}")
    print(f"  database: {describe_file(src_db)}")
    print(f"  {db_summary(src_db)}")
    print(f"to {dest}")
    if os.path.exists(dest_db):
        kept = dest_db + f".replaced-{stamp()}"
        os.replace(dest_db, kept)
        print(f"  this PC's previous database kept as {os.path.basename(kept)}")
    copy_db_checked(src_db, dest_db)
    print(f"  copied {DB_NAME} (checked: identical)")
    copy_settings_and_uploads(src, dest)
    save_setting(None)
    print(f"\nDone. This PC uses {dest} again.")
    print(f"The copy in {src} was left there. Once you're happy, you can delete it,")
    print("unless another PC still uses it.")
    return 0


def main(argv):
    if not argv or argv[0] not in ("status", "to-drive", "to-local"):
        print(__doc__)
        return 2
    try:
        if argv[0] == "status":
            return status()
        if argv[0] == "to-drive":
            return to_drive(argv[1] if len(argv) > 1 else default_drive_folder())
        return to_local()
    except Exception as exc:
        return stop(f"Stopped: {exc}\nNothing after this point was changed. "
                    "Take a screenshot of this window and send it to Claude.")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
