# Trader-Log user guide

- [Install](#install)
- [Updating to a new version](#updating-to-a-new-version)
- [Where your data lives](#where-your-data-lives)
- [Try it with demo data](#try-it-with-demo-data)
- [Importing trades](#importing-trades)
- [Backups](#backups)
- [Use it on more than one PC (Google Drive)](#use-it-on-more-than-one-pc-google-drive)
- [When Smart App Control blocks the app](#when-smart-app-control-blocks-the-app)
- [Password and two-factor login](#password-and-two-factor-login)
- [Past dividend totals](#past-dividend-totals)
- [Settings file (.env)](#settings-file-env)

## Install

See the [README](../README.md#download-and-run): download the zip from
Releases, **Unblock** it (Properties > Unblock), extract it into your user
folder, and double-click `TraderLog.exe`. Right-click the exe and choose
**Send to > Desktop (create shortcut)** for an easy launcher.

The small black window is the app itself. Keep it open (you can minimize it)
while you use the app in your browser. Logging out or closing the browser
leaves the app running.

**To quit**, click the **power button** at the bottom of the side menu, then
**Save and quit**. It saves your data and closes the black window for you, and
tells you when it's done. Closing the black window also works, but Windows only
gives the app a few seconds to finish, so the Quit button is the safer habit,
especially when your data is in Google Drive.

## Updating to a new version

When a newer version is out, a banner at the top of the app says so, with a
download link.

1. Close the app (close its black window).
2. Download the new zip, **Unblock** it, and extract it.
3. Delete the old `TraderLog` app folder and put the new one in its place.
   Your data is not in the app folder, so nothing is lost.
4. Start `TraderLog.exe` as before. The version is in the black window's title.

## Where your data lives

Your trades, settings and backups are kept apart from the app, in
`%APPDATA%\TradingJournal` (paste that into the File Explorer address bar to
open it). That's why updating never touches your data.

- `trading_journal.db` is the database: all your trades and accounts.
- `.env` holds optional settings (see the end of this guide).
- `secret_key.txt` keeps you logged in between starts.
- `backups` holds automatic backup copies.

## Try it with demo data

Want to look around before importing your own trades? There are two ways, and
neither touches your real data.

- **Open the demo.** Click **Try the demo** on the welcome screen, or
  **Open the demo** in **Settings**. A second copy of the app opens in its own
  black window (marked DEMO) and a new browser tab, already filled with about
  eight months of made-up option spreads, iron condors and dividends. You're
  logged in automatically. Close the DEMO window to quit it.
  The demo keeps its data in `%APPDATA%\TradingJournal-demo`. Delete that
  folder to start over with a fresh set of made-up trades next time.
- **Import a sample file.** The welcome screen and the **Upload** page link to
  two made-up Schwab CSV files (also in the
  [samples](../samples/README.md) folder). Add an account with broker
  **Schwab**, upload a sample file to it, and see how an import works. Delete
  that account before you import your real trades.

## Importing trades

Go to **Upload** in the app. Pick the account the file belongs to, then follow
the steps shown on that page for your broker (Schwab, tastytrade, Fidelity and
E*Trade CSV exports are supported).

- Keep one Trader-Log account per broker account.
- Import each date range once. The import doesn't remove duplicates, so
  don't upload overlapping dates.
- Uploaded files are deleted after import; the database keeps the trades.

## Backups

Every time the app starts, and once a day while it stays open, it saves a dated
zip of your database and keeps the newest 30.

- Default folder: `backups` inside your data folder.
- To keep copies off this PC, add a line to your `.env` pointing at a synced
  folder, for example `BACKUP_DIR=G:\My Drive\TradingJournal-backups`.
- `LOCAL_BACKUP_DIR=...` keeps a second set on this PC's own disk.
- `BACKUP_KEEP=60` keeps more; `BACKUP=0` turns backups off.

**Restoring a backup:** close the app, unzip a backup, and put the
`trading_journal.db` from it into your data folder, replacing the current one.

## Use it on more than one PC (Google Drive)

Normally each PC keeps its own data. To have the **same** trades on, say, a
desktop and a laptop, your data folder can live in Google Drive
(`G:\My Drive\TradingJournal`). You need **Google Drive for desktop**
installed and signed in to the same Google account on each PC.

**The one rule:** have the app open on one PC at a time. After closing it,
give Google Drive a minute to finish syncing before opening it on the other PC.

How the app keeps this fast and safe:

- It works on a **local copy** of the database for speed (copied from Drive at
  start), and saves it back to Drive every 2 minutes when something changed and
  again when you close it.
- While it's open it leaves a note (`in_use.txt`) in the Drive folder. If you
  start it on another PC at the same time, the black window warns you that it
  "looks OPEN ON ANOTHER COMPUTER".
- If a save didn't reach Drive (power cut, crash), the next start saves it. If
  the other PC changed the data meanwhile, nothing is thrown away: both copies
  are kept in the Drive folder.
- If Google Drive isn't running yet, the app says so and stops, instead of
  opening with an empty journal.

**On a new install**, the welcome screen asks where to keep your data. Pick
**In Google Drive** and the app sets it up (close and reopen the app when it
asks). On a second PC, the welcome screen sees your data already in Drive and
offers to use it.

**Moving data you already have** into Google Drive is done with the code
folder's **Run Task > Data: use Google Drive** (see [Making changes](DEVELOPING.md)).
It makes a safety copy first, copies everything into Drive, checks the copy,
and points the app at it. **Data: move back to this PC (undo)** reverses it,
and **Data: where is my data?** shows which folder a PC uses.

## When Smart App Control blocks the app

On a PC with **Smart App Control** turned on (common on new Windows 11 PCs),
opening `TraderLog.exe` can show "Smart App Control blocked an app that may be
unsafe". Unblock doesn't fix this one: Smart App Control only runs unsigned
programs that Microsoft already knows, and each new release is a new file.

We don't recommend turning Smart App Control off for this, because on recent
Windows versions it may not turn back on without resetting the PC.

The free way around it is to run the app **from the code** with Python, which
is signed, so Smart App Control allows it. It's the same app with the same data
and settings; only the way it starts is different.

1. Install **Python 3.12** from <https://www.python.org/downloads/windows/>
   and tick **Add python.exe to PATH** on the first screen.
2. Get the code: on the [repo page](https://github.com/trader-larry/trader-log)
   click **Code > Download ZIP**, then Unblock and extract it. (Or clone it in
   VS Code, which makes updating easier; see [Making changes](DEVELOPING.md).)
3. Open the extracted folder, then `tools`, and double-click
   `make_desktop_shortcut.bat`. A **Trader-Log** shortcut appears on your desktop.
4. Double-click the shortcut. The first start takes a few minutes while it
   installs what the app needs; after that it starts in seconds.

To update a PC set up this way, get the newer code (download the ZIP again, or
**Synchronize Changes** in VS Code) and restart the app.

## Password and two-factor login

Each copy of the app has one owner: the account you create on first start.
Change your password in **Settings** (the gear button at the bottom of the
side menu).

**Forgot your password?** Click **Forgot your password?** on the login page.
You'll be asked to put an empty file named `reset-password.txt` in your data
folder (this proves you own the PC), then you pick a new password. This also
turns two-factor login off.

**Two-factor login** is optional and off by default. Turn it on in Settings
to also be asked for a code from an authenticator app (such as Google
Authenticator) after your password. You'll get 8 one-time backup codes to use
if your phone isn't at hand; save them somewhere safe.

## Past dividend totals

If you received dividends before you started importing trades that would would like to track, you can show
those monthly totals on the Dividend page. Create a file named
`dividend_history.json` in your data folder, like this:

```json
{
  "2024": {"January": 120.50, "February": 98.10},
  "2025": {"January": 130.00}
}
```

Months listed there are shown as typed. Restart the app to see changes.

## Settings file (.env)

Optional. Copy [`.env.example`](../.env.example) into your data folder, name it
`.env`, and fill in what you want. It covers backup folders, how many backups to
keep, the update check and the port the app uses.
