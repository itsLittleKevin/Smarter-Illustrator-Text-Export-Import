#!/usr/bin/env python3
"""
prepare_files.py — Set up the folder structure for translation.

Takes .ai files from Ai-Files/ and copies them into:
  Ai-Files/original/<name>-original.ai   (for exporting text)
  Ai-Files/translated/<name>-translated.ai  (for importing translated text)

Usage:
  python prepare_files.py                  # process Ai-Files/ in script dir
  python prepare_files.py ./MyFolder       # process a custom folder
"""

import os
import sys
import shutil
from pathlib import Path


def prepare(ai_folder):
    ai_folder = os.path.abspath(ai_folder)
    if not os.path.isdir(ai_folder):
        print(f"ERROR: Not a directory: {ai_folder}")
        sys.exit(1)

    ai_files = sorted(Path(ai_folder).glob("*.ai"))
    if not ai_files:
        print(f"No .ai files found in: {ai_folder}")
        sys.exit(1)

    original_dir = os.path.join(ai_folder, "original")
    translated_dir = os.path.join(ai_folder, "translated")
    os.makedirs(original_dir, exist_ok=True)
    os.makedirs(translated_dir, exist_ok=True)

    print(f"\n  Preparing {len(ai_files)} file(s)...\n")

    for ai_file in ai_files:
        base = ai_file.stem  # e.g. "poster" from "poster.ai"

        orig_name = f"{base}-original.ai"
        trans_name = f"{base}-translated.ai"

        orig_path = os.path.join(original_dir, orig_name)
        trans_path = os.path.join(translated_dir, trans_name)

        shutil.copy2(str(ai_file), orig_path)
        shutil.copy2(str(ai_file), trans_path)

        print(f"  {ai_file.name}")
        print(f"    → original/{orig_name}")
        print(f"    → translated/{trans_name}")

    print(f"\n  Done! Next steps:")
    print(f"    1. Open each *-original.ai in Illustrator")
    print(f"    2. Run SmartExportTextFrames.jsx to export text")
    print(f"    3. Run:  python smart_translate.py Ai-Files/original --mode api")
    print(f"    4. Open each *-translated.ai in Illustrator")
    print(f"    5. Run SmartImportTextFrames.jsx to import translations")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        folder = sys.argv[1]
    else:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        folder = os.path.join(script_dir, "Ai-Files")

    prepare(folder)
