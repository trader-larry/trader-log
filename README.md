# Trader-Log

A free Windows app for options and stock traders. Import your broker's trade
history and see your results by day, week, month, year, symbol and strategy,
with recaps, an equity curve, open positions and a dividend tracker.

Everything runs on your own PC. Your trades stay in a file on your computer
(or your own Google Drive, if you choose), and nothing is sent anywhere.

## Download and run

1. Go to the [Releases](https://github.com/trader-larry/trader-log/releases/latest)
   page and download `TraderLog-vX.Y.Z-windows.zip` from the **Assets** list.
   (Not the green **Code** button or the "Source code" files: those are the
   code, with no app inside.)
2. **Unblock it first:** right-click the zip, choose **Properties**, tick
   **Unblock** at the bottom, and click **OK**.
3. Right-click the zip and choose **Extract All**. Put the `TraderLog` folder
   somewhere in your own user folder, such as `Documents` (not `Program Files`).
4. Open the TraderLog folder, right click on 'TraderLog.exe' and then **Properties** then **Show More Options->Send To->Dekstop:Create Shortcut** to add a desktop shortcut icon.
5. Click the desktop 'Trader Log' shortcut icon to start the app or open the folder and double-click `TraderLog.exe`. A small black window opens
   (keep it open while you use the app; close it to quit) and your browser
   opens on the app.
6. The welcome screen asks where to keep your data (this PC, or Google Drive
   to use it on more than one PC), then you create your account.
   Just looking? Click **Try the demo** there to open a separate copy full of
   made-up trades, or import one of the [sample files](samples/README.md).

Nothing else needs installing: Python and everything the app uses are inside
the zip. The app needs internet for live prices and page styling.

### If Windows warns you

The app is free and not code-signed (signing costs money every year), so
Windows may be cautious the first time:

- **"Windows protected your PC"**: click **More info**, then **Run anyway**.
- **"Smart App Control blocked an app"**: Unblock doesn't help with this one.
  See [When Smart App Control blocks the app](docs/USER_GUIDE.md#when-smart-app-control-blocks-the-app)
  for a free way to run it.

Each release also lists a `.sha256` file, the zip's fingerprint, if you want
to check your download wasn't altered.

## Learn more

- [User guide](docs/USER_GUIDE.md): updating, where your data lives, using it
  on more than one PC with Google Drive, backups, and importing from your broker.
- [Making changes](docs/DEVELOPING.md): running the app from the code,
  previewing changes, and publishing a release.

## License

Free for personal, noncommercial use under the
[PolyForm Noncommercial License 1.0.0](LICENSE.md). Commercial use, including
charging others to use it or offering it as a paid service, needs permission
from the author.

Required Notice: Copyright 2026 trader-larry (https://github.com/trader-larry/trader-log)
