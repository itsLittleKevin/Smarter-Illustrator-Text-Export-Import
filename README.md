# Smarter Illustrator Text Export/Import

Translate styled text in Adobe Illustrator files while preserving per-character formatting (fonts, sizes, colors, bold/italic).

Uses an LLM (via [LM Studio](https://lmstudio.ai/) or any OpenAI-compatible API) to translate text and align styles automatically.

## How It Works

1. **Export** text from Illustrator → per-character style data (`.smart.xml`)
2. **Translate** with an LLM — translates naturally, then programmatically maps original styles onto the translated text
3. **Import** the styled translation back into Illustrator

The pipeline preserves:
- Per-word font changes (bold, italic, light)
- Per-word font sizes
- Per-character colors (e.g. rainbow text)
- Line breaks and tabs

---

## Prerequisites

| Requirement | Details |
|---|---|
| **Adobe Illustrator** | CC 2020 or later |
| **Python** | 3.8 or later ([python.org](https://www.python.org/downloads/)) |
| **LM Studio** | Download from [lmstudio.ai](https://lmstudio.ai/) |
| **A language model** | See [Model Recommendations](#model-recommendations) below |

### Python Packages

Only `requests` is required. The setup scripts install it automatically, or:

```bash
pip install requests
```

---

## Quick Start

### 1. Set Up the Model

1. Open **LM Studio**
2. Download a model (see [recommendations](#model-recommendations))
3. Go to the **Local Server** tab
4. Load the model and click **Start Server** (default: `http://localhost:1234`)

### 2. Configure

Edit `config.json`:

```json
{
    "source_language": "English",
    "target_language": "Chinese (Simplified)",
    "llm": {
        "mode": "api",
        "api_base": "http://localhost:1234/v1",
        "api_key": "lm-studio",
        "api_model": "your-model-name-here",
        "max_tokens": 4096,
        "temperature": 0.3
    }
}
```

| Field | Description |
|---|---|
| `source_language` | Language of the original text |
| `target_language` | Language to translate into |
| `api_base` | LM Studio server URL (default works for local) |
| `api_model` | Model identifier — check LM Studio's model list |
| `max_tokens` | Maximum response length. 4096 is usually plenty |
| `temperature` | 0.2–0.4 recommended. Lower = more literal, higher = more creative |

### 3. Prepare Files

Place your `.ai` file(s) in the `Ai-Files/` folder, then run:

```powershell
# Windows
python prepare_files.py

# macOS/Linux
python3 prepare_files.py
```

This creates:
```
Ai-Files/
  poster.ai                  ← your original file
  original/
    poster-original.ai        ← open this to export text
  translated/
    poster-translated.ai      ← open this to import translations
```

### 4. Export Text from Illustrator

1. Open `Ai-Files/original/poster-original.ai` in Illustrator
2. Run **File → Scripts → Other Script** and select `SmartExportTextFrames.jsx`
3. This creates `poster-original.ai.smart.xml` in the same folder

### 5. Translate

```powershell
# Windows (auto-setup)
.\translate.ps1

# Or directly:
python smart_translate.py Ai-Files/original --mode api
```

On first run, you'll be prompted to map fonts (e.g. `ArialMT` → `NotoSansSC-Regular`). Mappings are cached in `font_map.json`.

The translated `.translated.xml` is written to `Ai-Files/translated/`.

### 6. Import into Illustrator

1. Open `Ai-Files/translated/poster-translated.ai` in Illustrator
2. Run **File → Scripts → Other Script** and select `SmartImportTextFrames.jsx`
3. The script finds the matching `.translated.xml` and applies the styled translation

### 7. Review

Open both files side-by-side to compare the original and translated versions.

---

## Model Recommendations

| Model | Size | Quality | Speed | Notes |
|---|---|---|---|---|
| **Qwen3-4B-Instruct-2507** | ~3 GB | Good | Fast | ⭐ Recommended — best balance of quality and speed |
| Qwen2.5-7B-Instruct | ~5 GB | Good | Medium | Solid alternative |
| Qwen3-8B | ~6 GB | Better | Slower | Higher quality, needs more VRAM |

### Important: Avoid "Thinking" Models

Models with built-in chain-of-thought reasoning (e.g. **Qwen3-14B**, **DeepSeek-R1**) will produce `<think>...</think>` blocks that consume the entire token budget before generating useful output. This can cause:
- Empty or truncated translations
- Garbage output with reasoning text mixed into the translation

**Stick with `-Instruct` variants** that produce direct output without internal reasoning.

If you must use a thinking-capable model, the script sends `"enable_thinking": false` in the API payload, but not all models respect this flag reliably.

### Model Too Small?

Models under 3B parameters may:
- Produce inaccurate translations that miss nuance
- Fail the word-alignment step (returning SKIP for everything)
- Hallucinate characters not in the translation

If you see poor results, try a larger model before adjusting other settings.

---

## Configuration Reference

### Language Names

Use natural language names. Examples:
- `Chinese (Simplified)`, `Chinese (Traditional)`
- `Japanese`, `Korean`, `Spanish`, `French`, `German`, `Arabic`
- `Portuguese (Brazilian)`, `Russian`, `Thai`, `Vietnamese`

### Font Mapping

On first run, the script scans your `.ai` file for all fonts and prompts you to map each one to a target font. For example:

```
ArialMT → []: NotoSansSC-Regular
Arial-BoldMT → []: NotoSansSC-Bold
```

- Press **Enter** to keep a cached mapping
- Type a new PostScript font name to change it
- Type **`-`** to keep the original font unchanged

Font names must be **PostScript names** (e.g. `NotoSansSC-Bold`, not `Noto Sans SC Bold`). You can find PostScript names in Illustrator's font panel or by checking the exported `.smart.xml`.

Mappings are cached per-folder in `font_map.json`.

---

## File Structure

```
smart-import-export/
  config.json                 # LLM and language settings
  smart_translate.py          # Main translation pipeline
  prepare_files.py            # File preparation script
  SmartExportTextFrames.jsx   # Illustrator export script
  SmartImportTextFrames.jsx   # Illustrator import script
  translate.ps1               # Windows one-click wrapper
  translate.sh                # macOS/Linux one-click wrapper
  requirements.txt            # Python dependencies
  Ai-Files/                   # Your working directory
    original/                 # Export text from these files
    translated/               # Import translations into these files
```

---

## Troubleshooting

| Problem | Cause | Fix |
|---|---|---|
| All alignments show "SKIP" | Model too small or prompt not understood | Try a larger model (7B+) |
| `<think>` blocks in output | Using a "thinking" model | Switch to an `-Instruct` model |
| Empty translation | API timeout or model not loaded | Check LM Studio is running and model is loaded |
| Wrong font in Illustrator | PostScript name mismatch | Delete `font_map.json` and re-run to remap fonts |
| "0 of 1 frames" on import | `.translated.xml` not in same folder as `.ai` | Make sure you ran `prepare_files.py` first |
| Garbled characters | UTF-8 encoding issue | Ensure your terminal supports UTF-8 |

---

## Manual Translation Mode

If you prefer to translate manually (or don't have a model):

```powershell
python smart_translate.py Ai-Files/original --mode manual
```

This produces a `.translated.xml` template where you can edit the `STYLED_TEXT` field directly. Style markers `{s1}...{/s1}` must be preserved — only change the text between them.

---

## License

MIT
