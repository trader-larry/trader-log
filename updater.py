"""
Checks GitHub once at startup for a newer release and, if there is one,
shows a "new version available" banner at the top of every page.

Settings (in the .env file in your data folder):
    UPDATE_REPO=trader-larry/trader-log   which repo's Releases to check
    UPDATE_CHECK_TOKEN=github_pat_...          only needed while that repo is private
    UPDATE_CHECK=0                             turn the check off

Any failure (no internet, no token, private repo) is silent: the app just
runs without the banner.
"""
import json
import os
import re
import threading
import urllib.request

DEFAULT_REPO = "trader-larry/trader-log"

_update_info = None


def _parse(version):
    nums = re.findall(r"\d+", version or "")
    return tuple(int(n) for n in nums[:3]) if nums else None


def is_newer(latest, current):
    a, b = _parse(latest), _parse(current)
    return bool(a and b and a > b)


def fetch_latest_release(repo, token=None, timeout=5):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "TraderLog-update-check"},
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def check_for_update(current_version):
    global _update_info
    # Test builds ("dev-...") have no release to compare against.
    if os.getenv("UPDATE_CHECK", "1") == "0" or not str(current_version).startswith("v"):
        return None
    repo = os.getenv("UPDATE_REPO", DEFAULT_REPO)
    try:
        release = fetch_latest_release(repo, os.getenv("UPDATE_CHECK_TOKEN"))
    except Exception as exc:
        print(f"Update check skipped: {exc}")
        return None
    latest = release.get("tag_name", "")
    if is_newer(latest, current_version):
        _update_info = {
            "version": latest,
            "current": current_version,
            "url": release.get("html_url") or f"https://github.com/{repo}/releases/latest",
        }
        print(f"A new version is available: {latest} ({_update_info['url']})")
    return _update_info


def start_background_check(app, current_version):
    @app.context_processor
    def inject_update_info():
        return {"update_info": _update_info}

    threading.Thread(target=check_for_update, args=(current_version,), daemon=True).start()
