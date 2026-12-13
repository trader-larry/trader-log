"""
Work on a local copy of a database that lives in Google Drive.

Reading the database straight from Google Drive's G: drive ("Stream files"
mode) makes report pages several times slower. So when your data folder is
one you chose (TRADING_JOURNAL_DATA, e.g. G:\\My Drive\\TradingJournal), the app:

* copies trading_journal.db from that folder to this PC when it starts
  (%LOCALAPPDATA%\\TradingJournal\\working-copy\\<id>), and runs on that copy at
  normal disk speed;
* saves the copy back into the Drive folder every couple of minutes when
  something changed, and when the app closes. Drive then uploads it as usual.

How it notices changes: it keeps its own connection to the local copy and asks
SQLite (PRAGMA data_version), which works whatever journal mode the database
uses. (File size/time and the header's change counter don't: Windows doesn't
refresh them while the file is open, and in WAL mode changes sit in a
separate -wal file.)

If the app closes without finishing its last save (power cut, crash, or the
window closed too fast), the next start on this PC saves the local copy then.
If the Drive copy was also changed on another PC in the meantime, neither is
thrown away: this PC's copy is put next to it in the Drive folder as
"trading_journal (unsaved from <PC> <date>).db" and the app starts with the
Drive copy.

Turn it off with LOCAL_WORKING_COPY=0 in .env.
Only the database is copied: .env, secret_key.txt and uploads stay in Drive.
"""
import datetime
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import threading

DB_NAME = "trading_journal.db"
SAVE_EVERY_MINUTES = 2

_lock = threading.Lock()
_stop = threading.Event()
_state = {}   # saved in state.json: what Drive's copy looked like after our last copy
_paths = {}
_watch = {}   # our own connection to the local copy, and the last data_version saved


def local_dir(data_dir):
    """One local folder per data folder, so the demo or a second folder never mixes in."""
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA") or os.path.expanduser("~")
    key = hashlib.sha256(os.path.normcase(os.path.abspath(data_dir)).encode("utf-8")).hexdigest()[:10]
    return os.path.join(base, "TradingJournal", "working-copy", key)


def _file_signature(path):
    """For the Drive copy, which nothing holds open: size and modified time."""
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns]


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _state_file():
    return os.path.join(_paths["local_dir"], "state.json")


def _load_state():
    try:
        with open(_state_file(), "r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("drive_db", "").lower() == _paths["drive_db"].lower():
            return data
    except (OSError, ValueError):
        pass
    return {}


def _save_state():
    _state["drive_db"] = _paths["drive_db"]
    tmp = _state_file() + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_state, f)
    os.replace(tmp, _state_file())


def _remember_drive(sha=None):
    """Note what Drive's copy looks like now. Pass sha when we know it already
    (we just wrote that file), so we don't read the whole file back from G:,
    which can take many seconds."""
    _state["drive_sig"] = _file_signature(_paths["drive_db"])
    _state["drive_sha"] = sha or _sha256(_paths["drive_db"])
    _save_state()


def _drive_changed(saved):
    """Has the Drive copy changed since we last copied it?"""
    if not saved.get("drive_sha"):
        return True
    if saved.get("drive_sig") == _file_signature(_paths["drive_db"]):
        return False
    # Drive sometimes touches a file without changing it; check the contents.
    return _sha256(_paths["drive_db"]) != saved["drive_sha"]


def _snapshot(dest):
    """A complete, consistent copy of the local database (includes any -wal changes)."""
    if os.path.exists(dest):
        os.remove(dest)
    src = sqlite3.connect(_paths["local_db"])
    dst = sqlite3.connect(dest)
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()


def _copy_down():
    tmp = _paths["local_db"] + ".part"
    shutil.copy2(_paths["drive_db"], tmp)
    for extra in ("-journal", "-wal", "-shm"):
        if os.path.exists(_paths["local_db"] + extra):
            os.remove(_paths["local_db"] + extra)
    os.replace(tmp, _paths["local_db"])


def _copy_up():
    """Copy the local database into Drive. Returns the SHA-256 of what was written."""
    snap = os.path.join(_paths["local_dir"], "upload.db")
    _snapshot(snap)
    sha = _sha256(snap)  # hash the local file: much faster than reading it back from G:
    part = _paths["drive_db"] + ".saving"
    shutil.copyfile(snap, part)
    os.replace(part, _paths["drive_db"])
    os.remove(snap)
    return sha


def _set_aside_unsaved():
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H%M")
    computer = os.getenv("COMPUTERNAME") or "this PC"
    name = f"trading_journal (unsaved from {computer} {stamp}).db"
    dest = os.path.join(os.path.dirname(_paths["drive_db"]), name)
    snap = os.path.join(_paths["local_dir"], "set-aside.db")
    _snapshot(snap)
    shutil.copyfile(snap, dest)
    os.remove(snap)
    return dest


LEFTOVER_SUFFIXES = ("-wal", "-shm", "-journal", ".copying", ".copying-wal", ".copying-shm",
                     ".copying-journal", ".saving")


def _tidy_drive_folder():
    """Move SQLite side files out of the way of the Drive copy.

    When the app ran straight on the Drive folder (v1.0.26) and was closed
    abruptly, SQLite left trading_journal.db-wal / -shm there. The Drive copy has
    since been replaced by saved local copies, so those old side files must never
    be applied to it. They're kept (not deleted) in a "leftovers" folder."""
    drive_db = _paths["drive_db"]
    found = [drive_db + s for s in LEFTOVER_SUFFIXES if os.path.exists(drive_db + s)]
    if not found:
        return
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    dest = os.path.join(os.path.dirname(drive_db), "leftovers", stamp)
    os.makedirs(dest, exist_ok=True)
    for path in found:
        shutil.move(path, os.path.join(dest, os.path.basename(path)))
    print(f"Moved {len(found)} leftover database side file(s) to {dest}")


def _data_version():
    return _watch["con"].execute("PRAGMA data_version").fetchone()[0]


def start(data_dir):
    """Get the local copy ready. Returns its path, for the app to use
    (None when there's no database in the data folder yet)."""
    _paths["local_dir"] = local_dir(data_dir)
    _paths["drive_db"] = os.path.abspath(os.path.join(data_dir, DB_NAME))
    _paths["local_db"] = os.path.join(_paths["local_dir"], DB_NAME)
    os.makedirs(_paths["local_dir"], exist_ok=True)

    if not os.path.exists(_paths["drive_db"]):
        # Brand-new journal: the app creates it in the data folder itself this
        # time, and the local copy takes over from the next start.
        _paths.clear()
        return None

    try:
        _tidy_drive_folder()
    except OSError as exc:
        print(f"Note: could not tidy the Drive folder ({exc}).")

    saved = _load_state()
    _state.clear()
    _state.update(saved)
    have_local = os.path.exists(_paths["local_db"])
    # Did the last session here end without its final save? (Older versions
    # didn't record this, so treat "unknown" as "maybe".)
    unfinished = have_local and bool(saved) and saved.get("session_open", True)

    if unfinished:
        if not _drive_changed(saved):
            print("Saving changes from last time that hadn't reached Google Drive yet...")
            _remember_drive(_copy_up())
            print("Saved.")
        else:
            kept = _set_aside_unsaved()
            print()
            print("!" * 70)
            print("This PC's last session may have had changes that never reached")
            print("Google Drive, and the Drive copy was changed on another PC since.")
            print("Nothing was thrown away:")
            print(f"   this PC's copy was saved as {kept}")
            print("The app is opening with the Google Drive copy. Ask Claude to help")
            print("compare the two if trades look missing.")
            print("!" * 70)
            _copy_down()
            _remember_drive()
    elif not have_local or _drive_changed(saved):
        print("Copying your database from Google Drive to this PC...")
        _copy_down()
        _remember_drive()
    else:
        print("This PC's copy is already up to date.")

    _state["session_open"] = True
    _save_state()
    _watch["con"] = sqlite3.connect(_paths["local_db"], check_same_thread=False)
    _watch["saved_version"] = _data_version()

    threading.Thread(target=_save_loop, daemon=True).start()
    return _paths["local_db"]


def save(reason=""):
    """Copy the local database back to Drive if it changed.
    Returns True when Drive has everything (saved now, or nothing to save)."""
    if not _paths or _paths.get("paused"):
        return False
    with _lock:
        try:
            version = _data_version()
            if version == _watch["saved_version"]:
                return True
            if _drive_changed(_state):
                # Someone opened it on another PC anyway. Don't overwrite their copy.
                kept = _set_aside_unsaved()
                _paths["paused"] = True
                print("!" * 70)
                print("Google Drive's copy was changed on another PC while the app was open")
                print(f"here. This PC's copy was saved as {kept}")
                print("and saving to Drive is paused. Close the app here; ask Claude to help")
                print("compare the two copies.")
                print("!" * 70)
                return False
            sha = _copy_up()
            _watch["saved_version"] = version
            _remember_drive(sha)
            print(f"Saved to Google Drive{(' (' + reason + ')') if reason else ''} "
                  f"at {datetime.datetime.now():%I:%M %p}.")
            return True
        except Exception as exc:
            print(f"Could not save to Google Drive yet ({exc}). It will try again.")
            return False


def _save_loop():
    while not _stop.wait(SAVE_EVERY_MINUTES * 60):
        save()


def finish():
    _stop.set()
    if save("closing") and _paths:
        with _lock:
            _state["session_open"] = False
            try:
                _save_state()
            except OSError:
                pass
