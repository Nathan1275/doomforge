#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m pip install --quiet pyinstaller
python3 -m PyInstaller --clean --noconfirm doomforge.spec
echo "Built standalone app/executable under: $(pwd)/dist/"
