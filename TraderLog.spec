# PyInstaller build recipe for the Windows app.
# Build with:   pyinstaller TraderLog.spec --noconfirm
# Result:       dist/TraderLog/TraderLog.exe  (zip the whole folder to share it)
from PyInstaller.utils.hooks import collect_all, collect_data_files

datas = [
    ("templates", "templates"),
    ("static/css", "static/css"),
    ("static/js", "static/js"),
    ("static/favicon.ico", "static"),
    ("migrations", "migrations"),
]
binaries = []
hiddenimports = ["data_location", "backup", "data_lock", "working_copy", "waitress", "flask_migrate", "squarify", "pyotp", "qrcode", "qrcode.image.pil"]

# yfinance and its web client ship data files (certificates, etc.) that PyInstaller misses.
for pkg in ("yfinance", "curl_cffi", "certifi"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
datas += collect_data_files("matplotlib")

a = Analysis(
    ["launcher.py"],
    pathex=["tools"],  # tools/data_location.py is used by the welcome screen
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TraderLog",
    icon="static/favicon.ico",
    console=True,  # the small window shows the app is running; closing it quits the app
    upx=False,
)

coll = COLLECT(exe, a.binaries, a.datas, name="TraderLog", upx=False)
