"""
Make a throwaway copy of your real Trader-Log data for tools\\preview.bat.

    python tools/preview_copy.py DEST_FOLDER

Finds your real data folder the same way the installed app does
(TRADING_JOURNAL_DATA if you set one with setx, otherwise
%APPDATA%\\TradingJournal), then:

* copies trading_journal.db into DEST_FOLDER, normally as a plain file copy.
  It doesn't open the real database with SQLite unless it has to: even a
  read-only SQLite open leaves trading_journal.db-wal / -shm files next to it,
  and those must not appear in a Google Drive data folder. Only when the app is
  running straight on a folder on this PC (a -wal file is there) does it use
  SQLite's backup feature, read-only, so changes still in the -wal are included;
* copies your .env settings, minus the backup and update-check lines, so the
  preview can never write backups into your Google Drive folder;
* copies dividend_history.json (past dividend totals), if you have one, so the
  Dividend report shows the same years as the real app.

Uploaded CSVs, backups and secret_key.txt are not copied.
Each run replaces the previous copy, so the preview always shows today's data.
"""
import os
import pathlib
import shutil
import sqlite3
import sys

DB_NAME = "trading_journal.db"
DIVIDEND_HISTORY = "dividend_history.json"
# .env lines that must not carry over into the preview copy
DROP_SETTINGS = ("BACKUP", "BACKUP_DIR", "BACKUP_KEEP", "UPDATE_CHECK",
                 "UPDATE_CHECK_TOKEN", "TRADING_JOURNAL_DATA", "TRADING_JOURNAL_PORT")


def real_data_dir():
    """The folder the installed app uses, as Windows would start it from the Start menu."""
    value = None
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value, _ = winreg.QueryValueEx(key, "TRADING_JOURNAL_DATA")
        except OSError:
            value = None
    if value:
        return os.path.abspath(os.path.expandvars(value))
    return default_data_dir()


def default_data_dir():
    """%APPDATA%\\TradingJournal: the folder used when none was chosen."""
    if os.name == "nt":
        base = os.getenv("APPDATA") or os.path.expanduser("~")
    else:
        base = os.getenv("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "TradingJournal")


def copy_database(src, src_db, dest_db):
    part = dest_db + ".part"
    for leftover in (part, part + "-wal", part + "-shm", part + "-journal"):
        if os.path.exists(leftover):
            os.remove(leftover)
    # In a chosen folder (e.g. Google Drive) the app works on a local copy and
    # replaces the database there in one piece, so any -wal there is an old
    # leftover and a plain copy is complete.
    chosen = not same_folder(src, default_data_dir())
    if not chosen and os.path.exists(src_db + "-wal"):
        # The app is open on this very file: let SQLite include the -wal changes.
        src_uri = pathlib.Path(src_db).resolve().as_uri() + "?mode=ro"
        source = sqlite3.connect(src_uri, uri=True)
        target = sqlite3.connect(part)
        try:
            with target:
                source.backup(target)
        finally:
            target.close()
            source.close()
    else:
        # Plain file copy: nothing is opened or created in the real folder.
        shutil.copyfile(src_db, part)
    check = sqlite3.connect(part)
    try:
        ok = check.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    finally:
        check.close()
    for side in ("-wal", "-shm", "-journal"):
        if os.path.exists(part + side):
            os.remove(part + side)
    if not ok:
        os.remove(part)
        raise RuntimeError("the copy failed its check; try again in a minute")
    os.replace(part, dest_db)


def same_folder(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def copy_settings(src_env, dst_env):
    if not os.path.exists(src_env):
        if os.path.exists(dst_env):
            os.remove(dst_env)
        return
    kept = []
    with open(src_env, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            name = line.split("=", 1)[0].strip()
            if name.startswith("export "):
                name = name[len("export "):].strip()
            if name.upper() in DROP_SETTINGS:
                continue
            kept.append(line.rstrip("\r\n"))
    kept.append("")
    kept.append("# Preview copy: never back up, never check for updates")
    kept.append("BACKUP=0")
    kept.append("UPDATE_CHECK=0")
    with open(dst_env, "w", encoding="utf-8") as f:
        f.write("\n".join(kept) + "\n")


def copy_dividend_history(src, dest):
    """Copy the file if there is one; otherwise clear the previous preview's copy."""
    source = os.path.join(src, DIVIDEND_HISTORY)
    target = os.path.join(dest, DIVIDEND_HISTORY)
    if os.path.exists(source):
        shutil.copyfile(source, target)
    elif os.path.exists(target):
        os.remove(target)


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    dest = os.path.abspath(sys.argv[1])
    src = real_data_dir()
    src_db = os.path.join(src, DB_NAME)

    if same_folder(src, dest):
        print(f"Stopping: the preview folder is the same as your real data folder ({src}).")
        return 1
    if not os.path.exists(src_db):
        print(f"Could not find your real database at {src_db}")
        return 1

    os.makedirs(dest, exist_ok=True)
    dest_db = os.path.join(dest, DB_NAME)
    for leftover in (dest_db, dest_db + "-wal", dest_db + "-shm", dest_db + "-journal"):
        if os.path.exists(leftover):
            os.remove(leftover)

    print(f"Copying your data from {src}")
    try:
        copy_database(src, src_db, dest_db)
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        print(f"Could not copy your database: {exc}")
        return 1

    copy_settings(os.path.join(src, ".env"), os.path.join(dest, ".env"))
    try:
        copy_dividend_history(src, dest)
    except OSError as exc:
        print(f"Note: could not copy {DIVIDEND_HISTORY} ({exc}). Past dividend totals won't show.")
    print(f"Copy ready in {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
