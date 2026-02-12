# Smarter Illustrator Text Export/Import

Translate styled text in Adobe Illustrator files while preserving per-character formatting (fonts, sizes, colors, bold/italic).

Uses an LLM (via [LM Studio](https://lmstudio.ai/) or any OpenAI-compatible API) to translate text and align styles automatically.

## How It Works

A simple 3-step workflow:

1. **Export** in Illustrator — select your `Ai-Files/` folder; the script creates `original/` and `translated/` subfolders, copies your `.ai` file into both, and exports `.smart.xml` style data
2. **Translate** in terminal — the LLM translates naturally, then styles are programmatically mapped onto the translated text
3. **Import** in Illustrator — select the `translated/` folder; the script applies the styled translation into the `-translated.ai` file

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

### 3. Export Text from Illustrator

1. Place your `.ai` file(s) in the `Ai-Files/` folder
2. Open Illustrator (no need to open a specific file)
3. Run **File → Scripts → Other Script** and select `SmartExportTextFrames.jsx`
4. When prompted, **select the `Ai-Files/` folder**

The script automatically:
- Creates `original/` and `translated/` subfolders
- Copies each `.ai` file as `<name>-original.ai` and `<name>-translated.ai`
- Exports `.smart.xml` style data into `original/`

```
Ai-Files/
  poster.ai                          ← your original file
  original/
    poster-original.ai                ← source copy
    poster-original.ai.smart.xml      ← exported style data
  translated/
    poster-translated.ai              ← target copy (for import later)
```

### 4. Translate

```powershell
# Windows (auto-setup)
.\translate.ps1

# macOS/Linux
./translate.sh

# Or directly:
python smart_translate.py Ai-Files/original --mode api
```

On first run, you'll be prompted to map fonts (e.g. `ArialMT` → `NotoSansSC-Regular`). Mappings are cached in `font_map.json`.

The translated `.translated.xml` is written to `Ai-Files/translated/`.

### 5. Import into Illustrator

1. In Illustrator, run **File → Scripts → Other Script** and select `SmartImportTextFrames.jsx`
2. When prompted, **select the `Ai-Files/translated/` folder**
3. The script finds each `.translated.xml`, opens the matching `-translated.ai` file, applies the styled translation, and saves

### 6. Review

Open both the `-original.ai` and `-translated.ai` files side-by-side to compare.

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
  SmartExportTextFrames.jsx   # Illustrator export script
  SmartImportTextFrames.jsx   # Illustrator import script
  translate.ps1               # Windows one-click wrapper
  translate.sh                # macOS/Linux one-click wrapper
  requirements.txt            # Python dependencies
  Ai-Files/                   # Your working directory (put .ai files here)
    original/                 # Auto-created by export script
    translated/               # Auto-created by export script
```

---

## Troubleshooting

| Problem | Cause | Fix |
|---|---|---|
| All alignments show "SKIP" | Model too small or prompt not understood | Try a larger model (7B+) |
| `<think>` blocks in output | Using a "thinking" model | Switch to an `-Instruct` model |
| Empty translation | API timeout or model not loaded | Check LM Studio is running and model is loaded |
| Wrong font in Illustrator | PostScript name mismatch | Delete `font_map.json` and re-run to remap fonts |
| "0 of N files updated" on import | `.translated.xml` not found or `.ai` name mismatch | Check that export was run first and names match |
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
