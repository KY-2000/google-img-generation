#!/usr/bin/env python3
"""Build a macOS app launcher for the checkout and its existing virtual environment."""
from __future__ import annotations

import argparse
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=root / "output/stock_manager/Adobe Stock Batch Manager.app")
    args = parser.parse_args()
    output = args.output.resolve()
    node = shutil.which("node")
    if sys.platform != "darwin" or not node or not (root / ".venv/bin/python").is_file():
        parser.error("Build on macOS with .venv and Node.js installed.")
    if output.suffix != ".app" or output.exists():
        parser.error("Choose an unused output path ending in .app.")
    output.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(dir=output.parent) as temporary:
        bundle = Path(temporary) / output.name
        contents = bundle / "Contents"
        macos = contents / "MacOS"
        resources = contents / "Resources"
        macos.mkdir(parents=True)
        resources.mkdir()
        launcher = "StockBatchManager"
        subprocess.run([
            "xcrun", "clang", "-fobjc-arc", "-mmacosx-version-min=13.0", "-framework", "AppKit",
            str(root / "tools/stock_manager_launcher.m"), "-o", str(macos / launcher),
        ], check=True)
        with Image.open(root / "config/stock_manager.ico") as icon:
            icon.save(resources / "StockBatchManager.icns")
        with (contents / "Info.plist").open("wb") as stream:
            plistlib.dump({
                "CFBundleIdentifier": "com.ky2000.stock-batch-manager",
                "CFBundleExecutable": launcher,
                "CFBundleName": "Adobe Stock Batch Manager",
                "CFBundleDisplayName": "Adobe Stock Batch Manager",
                "CFBundlePackageType": "APPL",
                "CFBundleIconFile": "StockBatchManager.icns",
                "CFBundleShortVersionString": "1.0.0",
                "CFBundleVersion": "1",
                "LSMinimumSystemVersion": "13.0",
                "NSHighResolutionCapable": True,
                "StockManagerProjectRoot": str(root),
                "StockManagerNodeBin": str(Path(node).resolve().parent),
            }, stream)
        subprocess.run(["codesign", "--sign", "-", str(bundle)], check=True)
        subprocess.run(["codesign", "--verify", "--strict", str(bundle)], check=True)
        bundle.rename(output)
    print(output)


if __name__ == "__main__":
    main()
