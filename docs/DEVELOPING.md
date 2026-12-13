# Making changes to Trader-Log

This is for changing the app itself: running it from the code, previewing
changes safely, and publishing a new release. You don't need any of it just to
use the app.

## One-time setup on a PC

1. Install **Python 3.12** from <https://www.python.org/downloads/windows/> and
   tick **Add python.exe to PATH** on the first screen. (Use 3.12, not the newest
   version: some chart libraries don't have ready-made installs for newer ones yet.)
2. Install **Git** (<https://git-scm.com/download/win>) and **VS Code**
   (<https://code.visualstudio.com/>).
3. In VS Code: **Source Control** (left bar) > **Clone Repository** > paste
   `https://github.com/trader-larry/trader-log` and pick a folder.

The first preview or run makes a private Python folder called `venv` inside the
code folder and installs what the app needs. That takes a few minutes, once.

Getting help: a good way is to make a project in Claude with this repository
attached, then ask it questions or ask it for changes.

## Preview your changes

The installed app is a packaged copy, so it only changes when a new release is
published. A preview runs the app **straight from your code folder**, so you
can see edits before releasing them. It never touches the installed app or
your real data.

**Terminal** menu > **Run Task...** > pick one:

- **Preview: demo trades**: made-up trades (log in as **Demo Trader**, password
  **demo**). Good for screenshots you want to share.
- **Preview: my data (safe copy)**: a fresh copy of your real data each time
  (your real database is only read).

The browser opens on `http://127.0.0.1:5056` (demo trades use 5055), with an
orange **PREVIEW** badge in the corner. To stop, click the trash-can icon on the
terminal panel.

- Template edits (`templates\*.html`): save, then refresh the browser (F5).
- Python edits (`app.py` and other `.py` files): stop the preview and start it again.
- Anything you do in a preview only changes the copy.

You can also double-click `tools\preview.bat` or `tools\demo.bat`.

The app's own **Try the demo** button (welcome screen and Settings) runs
`launcher.py --demo` (`TraderLog.exe --demo` in the packaged app): a second
copy on port 5055 with its data in `%APPDATA%\TradingJournal-demo`, built on
first start by `tools/make_demo_data.py`, and logged in automatically. The
sample CSVs in `samples/` come from the same script
(`python tools/make_demo_data.py --samples samples --today YYYY-MM-DD`).

## Other Run Tasks

- **Run app from code (real data)** and **Make desktop shortcut (run from code)**:
  run the real app from the code folder, for PCs where Smart App Control blocks
  the exe (see the [user guide](USER_GUIDE.md#when-smart-app-control-blocks-the-app)).
- **Data: use Google Drive**, **Data: move back to this PC (undo)**,
  **Data: where is my data?**: see the
  [user guide](USER_GUIDE.md#use-it-on-more-than-one-pc-google-drive).

## Publishing a new release

Merging a change into `main` doesn't change anyone's installed app. A new
version goes out when you push a **tag**. GitHub then builds the Windows zip,
tests that it starts, and attaches it to a new release on the
[Releases](https://github.com/trader-larry/trader-log/releases) page. The
in-app banner then tells everyone about it.

**Find the next number first.** Look at the newest tag on the Releases page and
add one: if it's `v2.0.3`, the next is `v2.0.4` (use `v2.1.0` for a bigger batch).
A number can only be used once. The examples use `v2.0.4`.

### Option A: VS Code menus

1. **Get the latest code.** Check the branch name at the bottom left says
   **main** (click it to switch if not), then **Source Control** > **...** > **Pull**.
2. **Create the tag.** **Ctrl+Shift+P**, type **Git: Create Tag**, Enter, type
   `v2.0.4`. If it asks for a message, a few words about what changed.
3. **Send it.** **Ctrl+Shift+P** > **Git: Push Tags**. (The normal Sync button
   does not send tags.)

### Option B: cmd terminal

**Terminal** > **New Terminal** (it opens in the code folder), then one line at a time:

```
git checkout main
git pull
git tag v2.0.4
git push origin v2.0.4
```

The build takes a few minutes; watch it on the repo's **Actions** tab.

## For developers

- Flask + SQLite, mostly in `app.py`; pages in `templates/`; see
  [TEMPLATE_MAP.md](TEMPLATE_MAP.md) for how templates and routes fit together.
- `launcher.py` is what `TraderLog.exe` runs (waitress on 127.0.0.1).
  `app_config.py` decides the data folder; `working_copy.py` and `data_lock.py`
  handle Google Drive; `backup.py` makes backups; `updater.py` checks for releases.
- `python app.py` runs it with data in `instance\` next to the code.
- Build the exe yourself: `pip install -r requirements-desktop.txt`, then
  `pyinstaller TraderLog.spec --noconfirm`. The result is `dist\TraderLog\`.
- Never commit personal data: `.env`, databases, CSVs and backups are blocked by
  `.gitignore`. Use demo trades for screenshots in pull requests.
