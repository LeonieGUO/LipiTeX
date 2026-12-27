#!/usr/bin/env python3
"""Generate the native macOS `LipiTeX.app` launcher bundle (with custom .icns) and optionally add it to the Dock."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ICON = PROJECT_ROOT / "assets" / "lipitex-icon.png"
APP_BUNDLE = PROJECT_ROOT / "LipiTeX.app"

INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key>
  <string>launch</string>
  <key>CFBundleIdentifier</key>
  <string>org.local.lipitex</string>
  <key>CFBundleName</key>
  <string>LipiTeX</string>
  <key>CFBundleDisplayName</key>
  <string>LipiTeX</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleVersion</key>
  <string>0.1.0</string>
  <key>CFBundleShortVersionString</key>
  <string>0.1</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>LSUIElement</key>
  <true/>
</dict>
</plist>
"""

LAUNCH_SCRIPT = """#!/bin/zsh
export PATH="/Library/TeX/texbin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/../../.." && pwd)"
cd "$PROJECT_DIR" || exit 1
PYTHON_BIN="/opt/homebrew/bin/python3"
if [ ! -x "$PYTHON_BIN" ]; then
  PYTHON_BIN="/usr/bin/python3"
fi
"$PYTHON_BIN" "$PROJECT_DIR/start_lipitex.py"
"""


def build_icns(source_png: Path, out_icns: Path) -> None:
    """Convert a square PNG into a multi-resolution macOS .icns using sips + iconutil."""
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "AppIcon.iconset"
        iconset.mkdir(parents=True, exist_ok=True)
        sizes = (16, 32, 128, 256, 512)
        for sz in sizes:
            subprocess.run(
                ["sips", "-z", str(sz), str(sz), str(source_png), "--out", str(iconset / f"icon_{sz}x{sz}.png")],
                check=True,
                capture_output=True,
            )
            sz2 = sz * 2
            subprocess.run(
                ["sips", "-z", str(sz2), str(sz2), str(source_png), "--out", str(iconset / f"icon_{sz}x{sz}@2x.png")],
                check=True,
                capture_output=True,
            )
        subprocess.run(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(out_icns)],
            check=True,
            capture_output=True,
        )


def build_app_bundle(icon_png: Path) -> Path:
    if not icon_png.is_file():
        raise FileNotFoundError(f"Icon PNG not found: {icon_png}")

    macos_dir = APP_BUNDLE / "Contents" / "MacOS"
    res_dir = APP_BUNDLE / "Contents" / "Resources"
    macos_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)

    (APP_BUNDLE / "Contents" / "Info.plist").write_text(INFO_PLIST, encoding="utf-8")
    launcher = macos_dir / "launch"
    launcher.write_text(LAUNCH_SCRIPT, encoding="utf-8")
    os.chmod(launcher, 0o755)

    build_icns(icon_png, res_dir / "AppIcon.icns")
    # Touch bundle so Finder & Dock refresh the icon cache
    os.utime(APP_BUNDLE, None)
    return APP_BUNDLE


def add_to_dock(app_bundle: Path) -> None:
    """Add LipiTeX.app to the macOS Dock if not already present, then restart Dock."""
    app_str = str(app_bundle.resolve())
    check = subprocess.run(
        ["defaults", "read", "com.apple.dock", "persistent-apps"],
        capture_output=True,
        text=True,
        check=False,
    )
    if "org.local.lipitex" in check.stdout or "LipiTeX.app" in check.stdout:
        print("LipiTeX.app is already present in the Dock; refreshing Dock icon cache…")
    else:
        entry = (
            f"<dict><key>tile-data</key><dict><key>file-data</key><dict>"
            f"<key>_CFURLString</key><string>{app_str}</string>"
            f"<key>_CFURLStringType</key><integer>0</integer>"
            f"</dict></dict></dict>"
        )
        subprocess.run(
            ["defaults", "write", "com.apple.dock", "persistent-apps", "-array-add", entry],
            check=True,
        )
        print(f"Added {app_str} to the macOS Dock.")

    subprocess.run(["killall", "Dock"], check=False)


def main() -> int:
    if sys.platform != "darwin":
        print("This installer is for macOS (darwin) only.", file=sys.stderr)
        return 1

    parser = argparse.ArgumentParser(description="Build LipiTeX.app and optionally pin it to the macOS Dock.")
    parser.add_argument("--icon", type=Path, default=DEFAULT_ICON, help="Path to square PNG icon.")
    parser.add_argument("--add-dock", action="store_true", help="Pin LipiTeX.app to the macOS Dock.")
    args = parser.parse_args()

    bundle = build_app_bundle(args.icon)
    print(f"Built macOS app bundle: {bundle}")
    if args.add_dock:
        add_to_dock(bundle)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
