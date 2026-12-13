#!/bin/bash
# Makes "Trader-Log.app" in ~/Applications so you can start Trader-Log from
# Launchpad, Spotlight or the Dock, like any other Mac app.
#
# The app is only a shortcut: it opens TraderLog.command (in this code folder)
# in a Terminal window. Run this again if you move the code folder.
#
#   bash tools/make_mac_app.sh             -> ~/Applications/Trader-Log.app
#   bash tools/make_mac_app.sh ~/Desktop   -> ~/Desktop/Trader-Log.app

set -e
CODE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DEST_DIR="${1:-$HOME/Applications}"
APP="$DEST_DIR/Trader-Log.app"

mkdir -p "$DEST_DIR"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key><string>Trader-Log</string>
    <key>CFBundleDisplayName</key><string>Trader-Log</string>
    <key>CFBundleIdentifier</key><string>local.trader-log.launcher</string>
    <key>CFBundleExecutable</key><string>Trader-Log</string>
    <key>CFBundleIconFile</key><string>TraderLog</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleVersion</key><string>1</string>
    <key>LSUIElement</key><true/>
</dict>
</plist>
PLIST

# The shortcut itself: open TraderLog.command in Terminal.
printf '#!/bin/bash\nexec open -a Terminal %q\n' "$CODE_DIR/TraderLog.command" > "$APP/Contents/MacOS/Trader-Log"
chmod +x "$APP/Contents/MacOS/Trader-Log" "$CODE_DIR/TraderLog.command"

# Icon: turn the app's favicon into a Mac icon (skipped quietly if it can't).
make_icon() {
    local src="$CODE_DIR/static/favicon.ico" tmp s d
    [ -f "$src" ] || return 1
    tmp="$(mktemp -d)"
    sips -s format png "$src" --out "$tmp/icon.png" >/dev/null 2>&1 || { rm -rf "$tmp"; return 1; }
    mkdir "$tmp/TraderLog.iconset"
    for s in 16 32 128 256 512; do
        d=$((s * 2))
        sips -z $s $s "$tmp/icon.png" --out "$tmp/TraderLog.iconset/icon_${s}x${s}.png" >/dev/null 2>&1
        sips -z $d $d "$tmp/icon.png" --out "$tmp/TraderLog.iconset/icon_${s}x${s}@2x.png" >/dev/null 2>&1
    done
    iconutil -c icns "$tmp/TraderLog.iconset" -o "$APP/Contents/Resources/TraderLog.icns" 2>/dev/null
    local rc=$?
    rm -rf "$tmp"
    return $rc
}
make_icon || echo "(No icon this time; the app works the same.)"

touch "$APP"  # make Finder notice the new icon
echo "Made $APP"
echo "Open it from Launchpad or Spotlight (type Trader-Log), or drag it to the Dock."
