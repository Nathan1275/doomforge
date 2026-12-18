#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m pip install --quiet pyinstaller
python3 -m PyInstaller --clean --noconfirm doomforge.spec
chmod +x dist/DoomForge
echo "Built standalone executable: $(pwd)/dist/DoomForge"
