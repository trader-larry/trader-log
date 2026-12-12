"""
Where the app keeps its data, and how it loads settings.

Two modes:

* Hosted (PythonAnywhere or `python app.py`): nothing changes. The database
  stays in the Flask ``instance/`` folder next to the code and settings come
  from a ``.env`` file next to app.py.

* Desktop (the Windows app built with PyInstaller, or when the environment
  variable TRADING_JOURNAL_DESKTOP=1 is set): everything that belongs to the
  person using the app lives in a per-user folder that updates never touch:

      %APPDATA%\\TradingJournal\\
          trading_journal.db   <- the database
          uploads\\            <- uploaded broker CSVs
          .env                 <- optional settings (email, invite codes, ...)
          secret_key.txt       <- generated once, keeps logins working

  Set TRADING_JOURNAL_DATA to use a different folder (for example one in
  Google Drive, see tools/data_location.py). On Windows it is also read
  straight from the user's saved settings, so a VS Code or cmd window that was
  opened before it was set still finds the right folder.
"""
import os
import secrets
import sys

from dotenv import load_dotenv

APP_NAME = "TradingJournal"

CODE_DIR = os.path.abspath(os.path.dirname(__file__))

IS_FROZEN = getattr(sys, "frozen", False)
IS_DESKTOP = IS_FROZEN or os.getenv("TRADING_JOURNAL_DESKTOP") == "1"


def _default_data_dir():
    if os.name == "nt":
        base = os.getenv("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.getenv("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, APP_NAME)


def saved_data_dir_setting():
    """TRADING_JOURNAL_DATA as saved for this Windows user (setx / tools\\data_location.py)."""
    if os.name != "nt":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, _ = winreg.QueryValueEx(key, "TRADING_JOURNAL_DATA")
    except OSError:
        return None
    return os.path.expandvars(value) if value else None


def configured_data_dir():
    """The folder chosen with TRADING_JOURNAL_DATA, or None for the default."""
    return os.getenv("TRADING_JOURNAL_DATA") or saved_data_dir_setting()


# True when TRADING_JOURNAL_DATA points at a folder that isn't there (for example
# Google Drive hasn't started yet). The launcher stops with a clear message
# instead of quietly starting a new, empty database.
DATA_DIR_MISSING = False

_chosen = None


def uses_chosen_data_dir():
    """True when the data folder was chosen with TRADING_JOURNAL_DATA (e.g. Google Drive)."""
    return IS_DESKTOP and bool(_chosen)


if IS_DESKTOP:
    _chosen = configured_data_dir()
    DATA_DIR = os.path.abspath(_chosen or _default_data_dir())
    INSTANCE_DIR = DATA_DIR
    DATA_DIR_MISSING = bool(_chosen) and not os.path.isdir(DATA_DIR)
else:
    DATA_DIR = CODE_DIR
    INSTANCE_DIR = os.path.join(CODE_DIR, "instance")

if not DATA_DIR_MISSING:
    os.makedirs(INSTANCE_DIR, exist_ok=True)

UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
DB_PATH = os.path.join(INSTANCE_DIR, "trading_journal.db")


def load_settings():
    """Load .env files. The one in the data folder wins over the one next to the code."""
    if IS_DESKTOP:
        load_dotenv(os.path.join(DATA_DIR, ".env"))
    load_dotenv(os.path.join(CODE_DIR, ".env"))


def get_secret_key():
    """Use FLASK_SECRET_KEY if set; otherwise create one and remember it in the data folder."""
    key = os.getenv("FLASK_SECRET_KEY")
    if key:
        return key
    key_file = os.path.join(INSTANCE_DIR, "secret_key.txt")
    try:
        with open(key_file, "r", encoding="utf-8") as f:
            key = f.read().strip()
    except FileNotFoundError:
        key = ""
    if not key:
        key = secrets.token_hex(32)
        with open(key_file, "w", encoding="utf-8") as f:
            f.write(key)
    return key
