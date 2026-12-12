"""
Automatic database backups for the desktop app.

Each time the app starts, and once a day while it keeps running, a zipped,
dated copy of trading_journal.db is saved. The newest BACKUP_KEEP copies are
kept (default 30); older ones are deleted.

Settings (in the .env file in your data folder):
    BACKUP_DIR=C:\\Users\\you\\OneDrive\\TradingJournal-backups
        where to save them (default: the "backups" folder inside the data folder).
        Pointing this at OneDrive / Google Drive keeps a copy off the PC.
    LOCAL_BACKUP_DIR=%USERPROFILE%\\TradingJournal-backups
        optional second folder that gets the same copies. Handy when the data
        itself lives in Google Drive: each PC then also keeps copies on its own
        disk. %USERPROFILE% means "this PC's user folder".
    BACKUP_KEEP=30     how many to keep
    BACKUP=0           turn backups off

The copy is made with SQLite's own backup feature, so it is safe even while
the app is using the database.
"""
import datetime
import glob
import os
import sqlite3
import tempfile
import threading
import time
import zipfile

import app_config

PREFIX = "trading_journal_"


def backup_dir():
    chosen = os.path.expandvars(os.getenv("BACKUP_DIR") or "").strip()
    return os.path.abspath(chosen or os.path.join(app_config.DATA_DIR, "backups"))


def backup_dirs():
    """Every folder that gets a copy: BACKUP_DIR, then LOCAL_BACKUP_DIR if set."""
    dirs = [backup_dir()]
    local = os.path.expandvars(os.getenv("LOCAL_BACKUP_DIR") or "").strip()
    if local:
        local = os.path.abspath(local)
        if os.path.normcase(local) != os.path.normcase(dirs[0]):
            dirs.append(local)
    return dirs


def make_backup(db_path=None, dest_dir=None, keep=None):
    db_path = db_path or app_config.DB_PATH
    if not os.path.exists(db_path):
        return None
    dest_dir = dest_dir or backup_dir()
    keep = keep if keep is not None else int(os.getenv("BACKUP_KEEP", "30"))
    os.makedirs(dest_dir, exist_ok=True)

    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    zip_path = os.path.join(dest_dir, f"{PREFIX}{stamp}.zip")

    fd, tmp_db = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        src = sqlite3.connect(db_path)
        dst = sqlite3.connect(tmp_db)
        with dst:
            src.backup(dst)
        dst.close()
        src.close()
        with zipfile.ZipFile(zip_path + ".part", "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(tmp_db, "trading_journal.db")
        os.replace(zip_path + ".part", zip_path)
    finally:
        os.remove(tmp_db)

    old = sorted(glob.glob(os.path.join(dest_dir, f"{PREFIX}*.zip")))
    for path in old[:-keep] if keep > 0 else []:
        try:
            os.remove(path)
        except OSError:
            pass
    return zip_path


def _safe_backup():
    for folder in backup_dirs():  # each folder on its own, so one failing doesn't stop the other
        try:
            path = make_backup(dest_dir=folder)
            if path:
                print(f"Backup saved: {path}")
        except Exception as exc:
            print(f"Backup failed ({folder}): {exc}")


def start(interval_hours=24):
    """Back up now, then every interval_hours while the app runs."""
    if os.getenv("BACKUP", "1") == "0":
        print("Backups are turned off (BACKUP=0).")
        return
    _safe_backup()

    def loop():
        while True:
            time.sleep(interval_hours * 3600)
            _safe_backup()

    threading.Thread(target=loop, daemon=True).start()
