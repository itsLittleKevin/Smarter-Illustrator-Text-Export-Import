#!/usr/bin/env bash
# translate.sh — One-step translate: sets up venv if needed, then runs translation.
#
# Prerequisites: Python 3.8+, and an OpenAI-compatible server running
#                (e.g. LM Studio at http://localhost:1234)
#
# Usage:
#   ./translate.sh                        # translate files in ./Ai-Files
#   ./translate.sh ./MyDesigns            # translate files in a custom folder
#   ./translate.sh --dry-run              # preview segments without translating
#   ./translate.sh --manual               # produce template for manual translation
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$SCRIPT_DIR/venv"
PY="$VENV_DIR/bin/python"

# — Setup venv + install requests if needed —
if [[ ! -x "$PY" ]]; then
    echo "Creating virtual environment..."
    python3 -m venv "$VENV_DIR"
    "$PY" -m pip install --upgrade pip --quiet
    "$PY" -m pip install requests --quiet
    echo "Setup complete."
else
    "$PY" -c "import requests" 2>/dev/null || {
        echo "Installing requests..."
        "$PY" -m pip install requests --quiet
    }
fi

# — Parse arguments —
FOLDER=""
MODE="api"
EXTRA_ARGS=()

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run) EXTRA_ARGS+=("--dry-run"); shift ;;
        --manual)  MODE="manual"; shift ;;
        -h|--help)
            echo "Usage: $0 [folder] [--dry-run] [--manual]"
            echo "  folder     Folder with .smart.xml files (default: ./Ai-Files)"
            echo "  --dry-run  Preview segments without writing output"
            echo "  --manual   Produce template for manual translation (no API call)"
            exit 0 ;;
        -*) echo "Unknown option: $1"; exit 1 ;;
        *)  FOLDER="$1"; shift ;;
    esac
done

if [[ -z "$FOLDER" ]]; then
    FOLDER="$SCRIPT_DIR/Ai-Files/original"
fi

"$PY" "$SCRIPT_DIR/smart_translate.py" "$FOLDER" --mode "$MODE" "${EXTRA_ARGS[@]}"
