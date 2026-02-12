#!/usr/bin/env python3
"""
smart_translate.py — Character-level segmentation + LLM translation pipeline

Workflow:
  1. Parse .smart.xml files exported by SmartExportTextFrames.jsx
  2. Scan all fonts and prompt user for interactive font mapping
  3. Segment characters into style runs (merge consecutive same-style chars)
  4. Apply the user's font mapping
  5. Optionally translate via an OpenAI-compatible API
  6. Write .translated.xml files for SmartImportTextFrames.jsx

Usage:
  python smart_translate.py <folder_path> [options]

Modes:
  manual  — Segment + font-map only; produce a template for manual translation (default)
  api     — Use OpenAI-compatible API (LM Studio, Ollama, vLLM, OpenAI, etc.)

Examples:
  python smart_translate.py ./designs                           # manual mode
  python smart_translate.py ./designs --mode api                # API translation
  python smart_translate.py ./designs --dry-run                 # preview segments
  python smart_translate.py ./designs --target-lang Japanese    # override language

Copyright (c) 2026 Kevin / Middlebury College — MIT License
"""

import os
import re
import sys
import json
import argparse
from pathlib import Path
from datetime import datetime

# ══════════════════════════════════════════════════════════════════════════════
#  Configuration
# ══════════════════════════════════════════════════════════════════════════════

DEFAULT_CONFIG = {
    "source_language": "English",
    "target_language": "Chinese (Simplified)",
    "llm": {
        "mode": "api",
        "api_base": "http://localhost:1234/v1",
        "api_key": "lm-studio",
        "api_model": "qwen3-14b",
        "max_tokens": 2048,
        "temperature": 0.3,
    },
}


def load_config(config_path):
    """Load configuration from JSON file, merging with defaults."""
    config = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    if config_path and os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            user_config = json.load(f)
        for key, value in user_config.items():
            if isinstance(value, dict) and key in config and isinstance(config[key], dict):
                config[key].update(value)
            else:
                config[key] = value
    return config


# ══════════════════════════════════════════════════════════════════════════════
#  XML Parsing — lightweight regex-based (no external dependencies)
# ══════════════════════════════════════════════════════════════════════════════

def extract_cdata(xml_str, tag_name):
    """Extract CDATA content from a named XML tag."""
    pattern = rf"<{re.escape(tag_name)}><!\[CDATA\[(.*?)\]\]></{re.escape(tag_name)}>"
    match = re.search(pattern, xml_str, re.DOTALL)
    return match.group(1) if match else None


def extract_tag(xml_str, tag_name):
    """Extract plain text content from a simple XML tag."""
    pattern = rf"<{re.escape(tag_name)}>([^<]*)</{re.escape(tag_name)}>"
    match = re.search(pattern, xml_str, re.DOTALL)
    return match.group(1).strip() if match else None


def parse_smart_xml(filepath):
    """Parse a .smart.xml file into metadata + list of items."""
    with open(filepath, "r", encoding="utf-8-sig") as f:
        content = f.read()

    metadata = {
        "document_name": extract_tag(content, "DOCUMENT_NAME") or "",
        "export_date": extract_tag(content, "EXPORT_DATE") or "",
    }

    items = []
    for match in re.finditer(r"<ITEM\s+id='(\d+)'>(.*?)</ITEM>", content, re.DOTALL):
        item_id = int(match.group(1))
        ic = match.group(2)
        items.append({
            "id": item_id,
            "text": extract_cdata(ic, "TEXT") or "",
            "char_data": extract_cdata(ic, "CHAR_DATA") or "",
            "para_styles": extract_cdata(ic, "PARA_STYLES") or "",
            "frame_styles": extract_tag(ic, "FRAME_STYLES") or "",
            "frame_info": {
                "name": extract_tag(ic, "NAME") or f"TextFrame_{item_id}",
                "layer": extract_tag(ic, "LAYER") or "",
                "width": extract_tag(ic, "FRAME_WIDTH") or "",
                "height": extract_tag(ic, "FRAME_HEIGHT") or "",
            },
        })

    return metadata, items


# ══════════════════════════════════════════════════════════════════════════════
#  Character Segmentation — the core merging algorithm
# ══════════════════════════════════════════════════════════════════════════════

def segment_characters(char_data_str):
    """
    Parse per-character style data and merge consecutive same-style chars
    into segments.

    Input format (one line per char inside CDATA):
        <char_repr>\\t<style_string>
        [NL]\\t                          ← paragraph break
        [TAB]\\t<style>                  ← tab character

    Returns: list of dicts:
        {"text": str, "style": str|None, "is_newline": bool}
    """
    lines = char_data_str.strip().split("\n")
    segments = []
    current_text = ""
    current_style = None

    for raw_line in lines:
        # IMPORTANT: only strip trailing whitespace — a leading space IS the
        # character data for " \t<style>" lines.  Using .strip() would destroy
        # the space and merge the style string into the text.
        line = raw_line.rstrip()
        if not line:
            continue

        parts = line.split("\t", 1)
        char_repr = parts[0]
        style = parts[1].strip() if len(parts) > 1 else ""

        # ── Paragraph break ──
        if char_repr == "[NL]":
            if current_text:
                segments.append({"text": current_text, "style": current_style, "is_newline": False})
                current_text = ""
                current_style = None
            segments.append({"text": "\n", "style": None, "is_newline": True})
            continue

        # ── Decode special markers ──
        actual_char = "\t" if char_repr == "[TAB]" else char_repr

        # ── Merge or start new segment ──
        if style == current_style:
            current_text += actual_char
        else:
            if current_text:
                segments.append({"text": current_text, "style": current_style, "is_newline": False})
            current_text = actual_char
            current_style = style

    # Flush remaining
    if current_text:
        segments.append({"text": current_text, "style": current_style, "is_newline": False})

    return segments


def assign_style_ids(segments):
    """
    Deduplicate styles across segments and assign short IDs (s1, s2, ...).

    Returns: (segments_with_ids, style_defs)
        style_defs = {"s1": "font:X;size:Y", "s2": "..."}
    """
    style_to_id = {}
    id_counter = 0

    for seg in segments:
        if seg["is_newline"] or not seg.get("style"):
            continue
        style = seg["style"]
        if style not in style_to_id:
            id_counter += 1
            style_to_id[style] = f"s{id_counter}"

    style_defs = {sid: style for style, sid in style_to_id.items()}

    for seg in segments:
        if seg["is_newline"] or not seg.get("style"):
            seg["style_id"] = None
        else:
            seg["style_id"] = style_to_id.get(seg["style"])

    return segments, style_defs


# ══════════════════════════════════════════════════════════════════════════════
#  Font Mapping — preserve weight/style suffixes
# ══════════════════════════════════════════════════════════════════════════════

def parse_style_props(style_str):
    """Parse "font:X;size:Y;b;color:R,G,B" into ordered list of (key, value) tuples."""
    if not style_str:
        return []
    props = []
    for part in style_str.split(";"):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            key, val = part.split(":", 1)
            props.append((key, val))
        else:
            props.append((part, None))
    return props


def serialize_style_props(props):
    """Serialize list of (key, value) tuples back to a style string."""
    parts = []
    for key, val in props:
        parts.append(f"{key}:{val}" if val is not None else key)
    return ";".join(parts)


def apply_font_mapping(style_defs, font_map):
    """
    Replace exact font PostScript names using a 1:1 mapping.
    font_map is {"ArialMT": "NotoSansSC-Regular", "Arial-BoldMT": "NotoSansSC-Bold", ...}
    """
    mapped = {}
    for sid, style_str in style_defs.items():
        props = parse_style_props(style_str)
        new_props = []
        for key, val in props:
            if key == "font" and val and val in font_map:
                val = font_map[val]
            new_props.append((key, val))
        mapped[sid] = serialize_style_props(new_props)
    return mapped


def scan_fonts_from_files(smart_files):
    """Scan all .smart.xml files and return a sorted list of unique font names."""
    fonts = set()
    for fpath in smart_files:
        _, items = parse_smart_xml(str(fpath))
        for item in items:
            if not item["char_data"]:
                continue
            segments = segment_characters(item["char_data"])
            for seg in segments:
                if seg["is_newline"] or not seg.get("style"):
                    continue
                props = parse_style_props(seg["style"])
                for key, val in props:
                    if key == "font" and val:
                        fonts.add(val)
    return sorted(fonts)


def load_font_map_cache(folder):
    """Load cached font map from font_map.json in the given folder."""
    cache_path = os.path.join(folder, "font_map.json")
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            pass
    return {}


def save_font_map_cache(folder, font_map):
    """Save font map to font_map.json in the given folder."""
    cache_path = os.path.join(folder, "font_map.json")
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(font_map, f, indent=2, ensure_ascii=False)
    print(f"  Saved font map → {os.path.basename(cache_path)}")


def interactive_font_mapping(fonts, folder):
    """
    Show all discovered fonts and let user map each one interactively.
    Loads previous mappings from font_map.json as defaults.
    Returns the final font_map dict {source_font: target_font}.
    """
    cached = load_font_map_cache(folder)

    print(f"\n┌──────────────────────────────────────────────────────────┐")
    print(f"│  Font Mapping                                            │")
    print(f"└──────────────────────────────────────────────────────────┘")
    print(f"  Found {len(fonts)} font(s) in the source files:")
    for i, font in enumerate(fonts, 1):
        cached_target = cached.get(font, "")
        suffix = f"  (cached → {cached_target})" if cached_target else ""
        print(f"    {i}. {font}{suffix}")

    print(f"\n  For each font, type the target font name.")
    print(f"  Press ENTER to keep the current/cached name.")
    print(f"  Type '-' to keep the original font unchanged.\n")

    font_map = {}
    for font in fonts:
        cached_target = cached.get(font, "")
        if cached_target:
            prompt = f"  {font} → [{cached_target}]: "
        else:
            prompt = f"  {font} → [{font}]: "

        user_input = input(prompt).strip()

        if user_input == "":
            # Enter = use cached value, or keep original if no cache
            target = cached_target if cached_target else font
        elif user_input == "-":
            # Dash = keep original font unchanged
            target = font
        else:
            target = user_input

        font_map[font] = target

    # Show summary
    changes = {k: v for k, v in font_map.items() if k != v}
    if changes:
        print(f"\n  Font mapping summary:")
        for src, dst in changes.items():
            print(f"    {src} → {dst}")
    else:
        print(f"\n  No font changes — all fonts kept as-is.")

    # Save cache
    save_font_map_cache(folder, font_map)

    return font_map


# ══════════════════════════════════════════════════════════════════════════════
#  Styled Text Builder — {sN}...{/sN} format
# ══════════════════════════════════════════════════════════════════════════════

def build_styled_text(segments):
    """
    Build styled text with {sN}...{/sN} markers and [NEWLINE]/[TAB] placeholders.
    Also handles word groups: segments with 'word_group_id' use {wN}...{/wN}.
    """
    parts = []
    for seg in segments:
        if seg["is_newline"]:
            parts.append("[NEWLINE]")
        elif seg.get("word_group_id"):
            wid = seg["word_group_id"]
            text = seg["text"].replace("\t", "[TAB]")
            parts.append("{" + wid + "}" + text + "{/" + wid + "}")
        elif seg.get("style_id"):
            sid = seg["style_id"]
            text = seg["text"].replace("\t", "[TAB]")
            parts.append("{" + sid + "}" + text + "{/" + sid + "}")
        else:
            text = seg["text"].replace("\t", "[TAB]")
            parts.append(text)
    return "".join(parts)


def build_readable_text(segments):
    """Build plain-text version from segments (for the ORIGINAL_TEXT field)."""
    parts = []
    for seg in segments:
        if seg["is_newline"]:
            parts.append("[NEWLINE]")
        else:
            parts.append(seg["text"].replace("\t", "[TAB]"))
    return "".join(parts)


# ══════════════════════════════════════════════════════════════════════════════
#  Word Grouping — merge per-character segments into translatable words
# ══════════════════════════════════════════════════════════════════════════════

def group_single_char_segments(segments):
    """
    Detect consecutive single-character styled segments (each with a different
    style) and merge them into word groups.  This happens when e.g. each letter
    of "life" has a unique color — after segmentation they are 4 single-char
    segments.  We group them into one word so the LLM can translate as a unit,
    and later redistribute the per-char styles across the translated word.

    Returns: (new_segments, word_groups)
        new_segments — same list but with runs replaced by a single group segment
        word_groups  — {"w1": {"text": "life", "char_style_ids": ["s5","s6","s7","s8"]}}
    """
    word_groups = {}
    new_segments = []
    wg_counter = 0
    i = 0

    while i < len(segments):
        seg = segments[i]

        # Check: is this a single non-space, non-newline character with a style?
        if (not seg["is_newline"]
                and seg.get("style_id")
                and len(seg["text"]) == 1
                and not seg["text"].isspace()):

            # Look ahead for a consecutive run of single-char styled segments
            run = [seg]
            j = i + 1
            while j < len(segments):
                nxt = segments[j]
                if (not nxt["is_newline"]
                        and nxt.get("style_id")
                        and len(nxt["text"]) == 1
                        and not nxt["text"].isspace()):
                    run.append(nxt)
                    j += 1
                else:
                    break

            if len(run) >= 2:
                # Found a multi-style word — create a word group
                wg_counter += 1
                wg_id = f"w{wg_counter}"
                word_text = "".join(s["text"] for s in run)
                char_style_ids = [s["style_id"] for s in run]
                word_groups[wg_id] = {
                    "text": word_text,
                    "char_style_ids": char_style_ids,
                }
                new_segments.append({
                    "text": word_text,
                    "style": None,
                    "style_id": None,
                    "is_newline": False,
                    "word_group_id": wg_id,
                })
                i = j
                continue

        new_segments.append(seg)
        i += 1

    return new_segments, word_groups


def redistribute_char_styles(translated_word, char_style_ids):
    """
    Distribute N per-character styles across M characters of a translated word.

    Algorithm — proportional mapping:
      For each target char at index t (0-based), pick the source style at:
          source_index = round(t * (N-1) / (M-1))   (when M > 1)

    Examples (4 source styles A B C D):
      M=2  → A D           (first and last)
      M=3  → A B D         (evenly spaced)
      M=5  → A A B C D     (stretched)
      M=9  → A A B B C C D D D  (AABBCCDDD pattern)
      M=1  → A             (just the first)

    Returns: list of style_ids, one per character of translated_word.
    """
    N = len(char_style_ids)
    M = len(translated_word)

    if M == 0:
        return []
    if M == 1:
        return [char_style_ids[0]]
    if N == 1:
        return [char_style_ids[0]] * M

    result = []
    for t in range(M):
        src_idx = round(t * (N - 1) / (M - 1))
        src_idx = max(0, min(src_idx, N - 1))
        result.append(char_style_ids[src_idx])
    return result


def expand_word_groups(translated_text, word_groups, style_defs):
    """
    Replace {wN}text{/wN} markers in translated text with expanded per-character
    {sN}char{/sN} markers, redistributing styles proportionally.

    Returns the fully expanded text (only {sN} markers remain).
    """
    result = translated_text

    for wg_id, wg_info in word_groups.items():
        open_tag = "{" + wg_id + "}"
        close_tag = "{/" + wg_id + "}"

        # Find the word group in the translation
        open_pos = result.find(open_tag)
        if open_pos == -1:
            # Word group not found — the word was absorbed into the natural
            # translation (e.g. "mere" omitted in Chinese).  Just skip it;
            # do NOT append the original source-language word.
            continue

        close_pos = result.find(close_tag, open_pos)
        if close_pos == -1:
            # Missing close tag — try to close at next tag or end
            close_pos = len(result)

        # Extract the translated word between {wN} and {/wN}
        inner_start = open_pos + len(open_tag)
        translated_word = result[inner_start:close_pos]

        # Redistribute styles across the translated characters
        char_styles = redistribute_char_styles(translated_word, wg_info["char_style_ids"])

        # Build expanded per-character styled text
        expanded = ""
        for ch, sid in zip(translated_word, char_styles):
            expanded += "{" + sid + "}" + ch + "{/" + sid + "}"

        # Replace the {wN}...{/wN} region with the expanded text
        end_pos = close_pos + len(close_tag)
        result = result[:open_pos] + expanded + result[end_pos:]

    return result


# ══════════════════════════════════════════════════════════════════════════════
#  LLM Translation
# ══════════════════════════════════════════════════════════════════════════════

def describe_style(style_str):
    """Generate a human-readable summary of a style for the LLM prompt."""
    props = parse_style_props(style_str)
    props_dict = {k: v for k, v in props}
    flag_keys = {k for k, v in props if v is None}
    desc = []

    font = props_dict.get("font", "")
    if font:
        if "Bold" in font or "Black" in font:
            desc.append("bold")
        elif "Light" in font or "Thin" in font:
            desc.append("light")
    if "b" in flag_keys and "bold" not in desc:
        desc.append("bold")
    if "i" in flag_keys:
        desc.append("italic")
    if "u" in flag_keys:
        desc.append("underlined")

    size = props_dict.get("size")
    if size:
        desc.append(f"{size}pt")

    color = props_dict.get("color") or props_dict.get("cmykcolor")
    if color and color != "0,0,0" and color != "0.00,0.00,0.00,100.00":
        desc.append(f"color({color})")

    return ", ".join(desc) if desc else "normal"


def build_translation_prompt(styled_text, style_defs, source_lang, target_lang,
                             plain_text="", word_groups=None, segments=None):
    """
    Build prompts for the translate-then-align pipeline.
    Step 1: Get a clean, natural translation (preserving [NEWLINE]/[TAB]).
    Step 2: Word alignment — for each styled source word, identify the
            corresponding target-language characters in the translation.

    Returns (step1_prompt, step2_template, alignment_entries).
    step2_template has a {plain_translation} placeholder.
    alignment_entries is a list of dicts for programmatic reconstruction.
    """
    word_groups = word_groups or {}

    # Build the readable source text with [NEWLINE] preserved
    source_text = plain_text.replace("\n", "[NEWLINE]").replace("\t", "[TAB]")

    # ── Build alignment entries FIRST (needed by both Step 1 and Step 2) ──
    alignment_entries = []

    if segments:
        text_segments = [(i, seg) for i, seg in enumerate(segments)
                         if not seg["is_newline"]]

        for idx, (seg_i, seg) in enumerate(text_segments):
            text = seg["text"].strip()
            if not text:
                continue

            entry_id = None
            if seg.get("word_group_id"):
                entry_id = seg["word_group_id"]
            elif seg.get("style_id") and seg["style_id"] != "s1":
                entry_id = seg["style_id"]

            if entry_id is None:
                continue

            # Build disambiguation context (preceding/following words)
            context_parts = []
            if idx > 0:
                prev_text = text_segments[idx - 1][1]["text"].strip()
                if prev_text:
                    context_parts.append(f'after "{prev_text}"')
            if idx < len(text_segments) - 1:
                next_text = text_segments[idx + 1][1]["text"].strip()
                if next_text:
                    context_parts.append(f'before "{next_text}"')

            context = f" ({', '.join(context_parts)})" if context_parts else ""

            # Describe the visual styling for Step 1 awareness
            if entry_id in word_groups:
                style_desc = "each character styled differently (e.g. different colors)"
            elif entry_id in style_defs:
                style_desc = describe_style(style_defs[entry_id])
            else:
                style_desc = "specially formatted"

            alignment_entries.append({
                "num": len(alignment_entries) + 1,
                "id": entry_id,
                "source_word": text,
                "context": context,
                "style_desc": style_desc,
            })

    # ── Step 1: Style-aware translation ──
    # Tell the LLM which words are specially formatted so it preserves them
    # as distinct, alignable substrings in the translation.
    styled_words_section = ""
    if alignment_entries:
        word_lines = []
        for entry in alignment_entries:
            word_lines.append(f'  - "{entry["source_word"]}" ({entry["style_desc"]})')
        styled_words_section = (
            "\n\nIMPORTANT: The following words have special visual formatting "
            "in the original design. Each must appear as a DISTINCT, identifiable "
            "word or phrase in your translation — do not merge them into other words "
            "or omit them:\n"
            + "\n".join(word_lines)
        )

    step1 = f"""Translate the following {source_lang} text into natural, fluent {target_lang}.
Preserve [NEWLINE] exactly where it appears — do not remove or move it.{styled_words_section}

Output ONLY the translation — no explanations, no quotes, no markdown.

{source_text}"""

    # ── Step 2: Word alignment prompt ──
    numbered_lines = []
    for entry in alignment_entries:
        numbered_lines.append(
            f'{entry["num"]}. "{entry["source_word"]}"{entry["context"]} →'
        )

    step2_template = f"""Given this {source_lang} text and its {target_lang} translation, identify which {target_lang} characters correspond to each {source_lang} word listed below.

{source_lang}: {source_text}
{target_lang}: {{plain_translation}}

EXAMPLE (for a different sentence):
English: The big red ball rolled quickly down the steep hill.
Chinese: 那个大红球迅速滚下了陡峭的山坡。
1. "big" → 大
2. "red" → 红
3. "quickly" → 迅速
4. "steep" → 陡峭的
5. "hill" → 山坡

RULES:
- Copy the EXACT characters from the translation (must be a verbatim substring).
- Most words WILL have a match — SKIP only if truly absent.
- Do NOT add parenthetical notes — write ONLY the target characters after the arrow.
- Output ONLY the numbered list.

{chr(10).join(numbered_lines)}"""

    return step1, step2_template, alignment_entries


def parse_alignment_response(response, alignment_entries):
    """
    Parse the LLM's word-alignment response.
    Expected format: numbered lines like  1. "word" → 对应字  or  1. → 对应字
    Returns list of (entry_id, target_chars_or_None) in source order.
    """
    lines = response.strip().split("\n")
    alignments = []

    for entry in alignment_entries:
        num = entry["num"]
        target = None

        # Build a regex that matches this specific number at line start
        # e.g. for num=1:  ^1\.  or  ^1 \.   but NOT 10\.
        num_pattern = re.compile(rf"^{num}\s*[.):]")

        for line in lines:
            line = line.strip()
            if not num_pattern.match(line):
                continue

            # Extract the part after →  (or ->)
            if "→" in line:
                right = line.split("→", 1)[1].strip()
            elif "->" in line:
                right = line.split("->", 1)[1].strip()
            elif ":" in line:
                # fallback: 1. "word": 对应字
                right = line.split(":", 1)[1].strip()
            else:
                right = re.sub(r"^\d+[.):]\s*", "", line).strip()

            # Strip quotes
            right = right.strip().strip('"').strip("'").strip('\u201c').strip('\u201d').strip()
            # Remove parenthetical annotations: 不 (in "并不") → 不
            right = re.sub(r"\s*[（(].*?[）)]\s*$", "", right).strip()
            # Remove trailing punctuation notes: 不。→ 不
            # but keep Chinese punctuation that's part of the actual substring

            if right.upper() in ("SKIP", "", "\u65e0", "N/A", "NONE", "\u2014", "-", "/"):
                target = None
            else:
                target = right
            break

        alignments.append((entry["id"], target))

    return alignments


def _emit_styled_chunk(parts, text, style_id):
    """Emit *text* wrapped in {style_id}…{/style_id}, but keep [NEWLINE]/[TAB]
    outside any wrapper (the import script expects them bare)."""
    for piece in re.split(r'(\[NEWLINE\]|\[TAB\])', text):
        if piece in ("[NEWLINE]", "[TAB]"):
            parts.append(piece)
        elif piece:
            parts.append("{" + style_id + "}" + piece + "{/" + style_id + "}")


def build_styled_from_alignment(translation, alignments, word_groups):
    """
    Programmatically build styled text from a plain translation and
    word-alignment pairs.

    *alignments*: list of (style_id | wg_id, target_substring | None), in
                  the order the styled words appear in the source text.
    *word_groups*: dict wg_id → {"text":…, "char_style_ids":[…]}

    Algorithm
    ---------
    Walk the translation left → right.  For each alignment (in source order)
    find the target substring in the remaining unconsumed portion.

    * Everything before the match → s1 (default style).
    * The match itself → its style_id / wg_id.
    * After all alignments, remaining text → s1.
    """
    # ── Locate every aligned substring ──
    parts_map = []  # (start, end, id)
    position = 0

    for style_id, target_chars in alignments:
        if target_chars is None:
            continue
        idx = translation.find(target_chars, position)
        if idx == -1:
            # Fall back: search from the beginning (rare out-of-order case)
            idx = translation.find(target_chars)
            if idx == -1:
                continue
        parts_map.append((idx, idx + len(target_chars), style_id))
        position = idx + len(target_chars)

    # Sort by start position & remove overlaps
    parts_map.sort(key=lambda x: x[0])
    cleaned = []
    last_end = 0
    for start, end, sid in parts_map:
        if start < last_end:
            continue
        cleaned.append((start, end, sid))
        last_end = end

    # ── Assemble styled text ──
    result = []
    pos = 0

    for start, end, style_id in cleaned:
        # Default-styled gap before this match
        if pos < start:
            _emit_styled_chunk(result, translation[pos:start], "s1")

        chunk = translation[start:end]
        _emit_styled_chunk(result, chunk, style_id)
        pos = end

    # Remaining text after last alignment
    if pos < len(translation):
        _emit_styled_chunk(result, translation[pos:], "s1")

    return "".join(result)


def strip_thinking_tags(text):
    """Remove <think>...</think> reasoning blocks from model output (e.g. Qwen3)."""
    # Handle closed <think>...</think> blocks
    text = re.sub(r"<think>[\s\S]*?</think>\s*", "", text)
    # Handle unclosed <think> blocks (model hit max_tokens mid-reasoning)
    text = re.sub(r"<think>[\s\S]*$", "", text)
    return text.strip()


def call_llm_api(prompt, config):
    """Call an OpenAI-compatible chat completions API."""
    import requests

    llm = config["llm"]
    api_base = llm.get("api_base", "http://localhost:11434/v1").rstrip("/")
    api_key = llm.get("api_key", "ollama")
    model = llm.get("api_model", "qwen2.5:3b")
    max_tokens = llm.get("max_tokens", 2048)
    temperature = llm.get("temperature", 0.3)

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }

    url = f"{api_base}/chat/completions"
    resp = requests.post(url, headers=headers, json=payload, timeout=300)
    resp.raise_for_status()
    data = resp.json()
    raw = data["choices"][0]["message"]["content"].strip()
    return strip_thinking_tags(raw)


def translate_styled_text(styled_text, style_defs, config,
                         plain_text="", word_groups=None, segments=None):
    """
    Three-step translation:
      Step 1: LLM produces a clean, natural translation.
      Step 2: LLM provides word alignment (which target chars = which source word).
      Step 3: Python programmatically builds styled text from the alignment.
    Returns translated styled text or None.
    """
    source_lang = config.get("source_language", "English")
    target_lang = config.get("target_language", "Chinese (Simplified)")
    mode = config["llm"].get("mode", "manual")

    if mode == "manual":
        return None

    step1_prompt, step2_template, alignment_entries = build_translation_prompt(
        styled_text, style_defs, source_lang, target_lang,
        plain_text=plain_text, word_groups=word_groups, segments=segments,
    )

    if mode != "api":
        return None

    # ── Step 1: Clean translation ──
    print("    → Step 1: Translating...")
    plain_translation = call_llm_api(step1_prompt, config)
    if not plain_translation:
        return None
    # Clean up quotes the LLM might wrap around it
    plain_translation = plain_translation.strip().strip('"').strip("'").strip('\u201c').strip('\u201d')
    # Normalize: real newlines → [NEWLINE]
    plain_translation = plain_translation.replace("\r\n", "[NEWLINE]").replace("\n", "[NEWLINE]")
    print(f"    → Plain:  {plain_translation}")

    # If there are no specially-styled words, wrap everything in s1
    if not alignment_entries:
        parts = []
        _emit_styled_chunk(parts, plain_translation, "s1")
        return "".join(parts)

    # ── Step 2: Word alignment ──
    print("    → Step 2: Aligning styles...")
    step2_prompt = step2_template.replace("{plain_translation}", plain_translation)
    alignment_response = call_llm_api(step2_prompt, config)
    if not alignment_response:
        parts = []
        _emit_styled_chunk(parts, plain_translation, "s1")
        return "".join(parts)

    # Debug: show raw LLM response
    print(f"    → Raw alignment response:")
    for dbg_line in alignment_response.strip().split("\n"):
        print(f"              | {dbg_line}")

    # Parse alignment
    alignments = parse_alignment_response(alignment_response, alignment_entries)
    for entry_id, target in alignments:
        label = target if target else "SKIP"
        print(f"              {entry_id} → {label}")

    # ── Step 3: Build styled text programmatically ──
    result = build_styled_from_alignment(plain_translation, alignments, word_groups or {})
    return result


def validate_translation(translation, style_defs, word_groups=None, optional_styles=None):
    """
    Check that a translation preserves all style markers correctly.
    optional_styles: set of style IDs that are allowed to be absent (e.g.
    word-group member styles that get redistributed and may not all appear).
    """
    if not translation:
        return False, "Empty translation"

    optional = optional_styles or set()
    word_groups = word_groups or {}
    issues = []

    # Validate {sN} markers
    for sid in style_defs:
        if sid in optional:
            continue  # word-group member style — may be absent after redistribution
        open_tag = "{" + sid + "}"
        close_tag = "{/" + sid + "}"
        opens = translation.count(open_tag)
        closes = translation.count(close_tag)
        if opens == 0:
            issues.append(f"Missing {open_tag}")
        if closes == 0:
            issues.append(f"Missing {close_tag}")
        if opens != closes:
            issues.append(f"Mismatch {sid}: {opens} opens vs {closes} closes")

    # Validate {wN} markers
    for wid in word_groups:
        open_tag = "{" + wid + "}"
        close_tag = "{/" + wid + "}"
        opens = translation.count(open_tag)
        closes = translation.count(close_tag)
        if opens == 0:
            issues.append(f"Missing {open_tag}")
        if closes == 0:
            issues.append(f"Missing {close_tag}")
        if opens != closes:
            issues.append(f"Mismatch {wid}: {opens} opens vs {closes} closes")

    if issues:
        return False, "; ".join(issues)
    return True, "OK"


def repair_translation(translation, style_defs, word_groups=None, optional_styles=None):
    """
    Attempt to auto-repair common LLM marker mistakes.
    Returns (repaired_text, was_repaired).
    """
    if not translation:
        return translation, False

    optional = optional_styles or set()
    word_groups = word_groups or {}
    # Combine all marker IDs to repair
    all_markers = {}
    for sid in style_defs:
        if sid not in optional:
            all_markers[sid] = "style"
    for wid in word_groups:
        all_markers[wid] = "word_group"

    repaired = translation
    changed = False

    # Fix unclosed tags
    for mid in all_markers:
        open_tag = "{" + mid + "}"
        close_tag = "{/" + mid + "}"
        opens = repaired.count(open_tag)
        closes = repaired.count(close_tag)

        while opens > closes:
            idx = repaired.rfind(open_tag)
            next_open = len(repaired)
            for other_mid in all_markers:
                other_open = "{" + other_mid + "}"
                pos = repaired.find(other_open, idx + len(open_tag))
                if pos != -1 and pos < next_open:
                    next_open = pos
            repaired = repaired[:next_open] + close_tag + repaired[next_open:]
            changed = True
            closes += 1

        while closes > opens:
            idx = repaired.rfind(close_tag)
            if idx != -1:
                repaired = repaired[:idx] + repaired[idx + len(close_tag):]
                changed = True
                closes -= 1
            else:
                break

    # Insert missing markers as placeholders
    for mid in all_markers:
        open_tag = "{" + mid + "}"
        close_tag = "{/" + mid + "}"
        if open_tag not in repaired:
            repaired += open_tag + " " + close_tag
            changed = True

    return repaired, changed


# ══════════════════════════════════════════════════════════════════════════════
#  Output XML Writer — .translated.xml
# ══════════════════════════════════════════════════════════════════════════════

def xml_escape(s):
    """Escape text for use inside XML tags (not CDATA)."""
    return (s.replace("&", "&amp;")
             .replace("<", "&lt;")
             .replace(">", "&gt;")
             .replace("'", "&apos;")
             .replace('"', "&quot;"))


def write_translated_xml(output_path, metadata, items, config):
    """Write a .translated.xml file."""
    source_lang = config.get("source_language", "English")
    target_lang = config.get("target_language", "Chinese (Simplified)")

    L = []  # lines
    L.append("<?xml version='1.0' encoding='UTF-8'?>")
    L.append("<ROOT>")
    L.append("  <METADATA>")
    L.append(f"    <SOURCE_FILE>{xml_escape(metadata.get('document_name', ''))}</SOURCE_FILE>")
    L.append(f"    <SOURCE_LANG>{source_lang}</SOURCE_LANG>")
    L.append(f"    <TARGET_LANG>{target_lang}</TARGET_LANG>")
    L.append(f"    <TRANSLATED_DATE>{datetime.now().isoformat()}</TRANSLATED_DATE>")
    L.append("    <GUIDE>Edit STYLED_TEXT to adjust translation. "
             "Markers {sN}...{/sN} map to STYLE_DEFS. "
             "[NEWLINE] = line break, [TAB] = tab.</GUIDE>")
    L.append("  </METADATA>")

    for item in items:
        L.append(f"  <ITEM id='{item['id']}'>")

        # Frame info (pass-through)
        fi = item.get("frame_info", {})
        L.append("    <FRAME_INFO>")
        L.append(f"      <NAME>{xml_escape(fi.get('name', ''))}</NAME>")
        L.append(f"      <LAYER>{xml_escape(fi.get('layer', ''))}</LAYER>")
        if fi.get("width"):
            L.append(f"      <FRAME_WIDTH>{fi['width']}</FRAME_WIDTH>")
        if fi.get("height"):
            L.append(f"      <FRAME_HEIGHT>{fi['height']}</FRAME_HEIGHT>")
        L.append("    </FRAME_INFO>")

        # Original text (for translator reference)
        L.append(f"    <ORIGINAL_TEXT><![CDATA[{item.get('original_text', '')}]]></ORIGINAL_TEXT>")

        # Styled text with {sN} markers — THIS is what the translator edits
        L.append(f"    <STYLED_TEXT><![CDATA[{item.get('styled_text', '')}]]></STYLED_TEXT>")

        # Style definitions
        sd_lines = "\n".join(f"{sid}={style}" for sid, style in sorted(item.get("style_defs", {}).items()))
        L.append(f"    <STYLE_DEFS><![CDATA[\n{sd_lines}\n]]></STYLE_DEFS>")

        # Paragraph styles
        if item.get("para_styles"):
            L.append(f"    <PARA_STYLES><![CDATA[{item['para_styles']}]]></PARA_STYLES>")

        # Frame styles
        if item.get("frame_styles"):
            L.append(f"    <FRAME_STYLES>{xml_escape(item['frame_styles'])}</FRAME_STYLES>")

        L.append("  </ITEM>")

    L.append("</ROOT>")

    with open(output_path, "w", encoding="utf-8-sig") as f:
        f.write("\n".join(L) + "\n")


# ══════════════════════════════════════════════════════════════════════════════
#  Main Pipeline
# ══════════════════════════════════════════════════════════════════════════════

def process_file(smart_xml_path, config, font_map=None):
    """Process a single .smart.xml → .translated.xml."""
    print(f"\n{'─' * 60}")
    print(f"  File: {os.path.basename(smart_xml_path)}")
    print(f"{'─' * 60}")

    # 1. Parse
    metadata, items = parse_smart_xml(smart_xml_path)
    print(f"  Text frames: {len(items)}")

    mode = config["llm"].get("mode", "manual")
    if font_map is None:
        font_map = {}
    processed_items = []

    for item in items:
        text_preview = item["text"][:60] + ("..." if len(item["text"]) > 60 else "")
        print(f"\n  Frame {item['id']}: \"{text_preview}\"")

        # 2. Segment characters into style runs
        if not item["char_data"]:
            print("    [SKIP] No character data")
            continue

        segments = segment_characters(item["char_data"])
        text_segs = [s for s in segments if not s["is_newline"]]
        print(f"    Segments: {len(text_segs)} style runs")

        # 3. Assign style IDs
        segments, style_defs = assign_style_ids(segments)
        print(f"    Styles:   {len(style_defs)} unique")

        for sid in sorted(style_defs):
            desc = describe_style(style_defs[sid])
            print(f"              {sid} = {desc}")

        # 4. Font mapping
        changes = {k: v for k, v in font_map.items() if k != v}
        if changes:
            style_defs = apply_font_mapping(style_defs, font_map)
            print(f"    Fonts:    {len(changes)} mapped")

        # 5. Group per-character segments into word groups
        grouped_segments, word_groups = group_single_char_segments(segments)
        if word_groups:
            print(f"    Words:    {len(word_groups)} multi-style word(s) grouped")
            for wid, wg in word_groups.items():
                print(f"              {wid} = \"{wg['text']}\" ({len(wg['char_style_ids'])} char styles)")

        # Compute which style IDs are "optional" (may be absent in translation
        # due to word-group redistribution or function-word omission)
        optional_styles = set()
        for wg in word_groups.values():
            optional_styles.update(wg["char_style_ids"])
        # Function words (the, of, a, in, etc.) may be dropped in translation,
        # so allow any style to be absent — validation still catches WRONG IDs
        for seg in grouped_segments:
            if not seg["is_newline"] and seg.get("style_id"):
                optional_styles.add(seg["style_id"])

        # 6. Build styled text (with {wN} markers for word groups)
        styled_text = build_styled_text(grouped_segments)
        original_text = build_readable_text(segments)
        plain_text = build_readable_text(segments).replace("[NEWLINE]", "\n").replace("[TAB]", "\t")

        # 7. Translate (with retry + auto-repair + word group expansion)
        translated_text = styled_text
        if mode != "manual":
            max_retries = 3
            for attempt in range(1, max_retries + 1):
                translation = translate_styled_text(
                    styled_text, style_defs, config,
                    plain_text=plain_text,
                    word_groups=word_groups,
                    segments=grouped_segments,
                )
                if not translation:
                    print(f"    Translation returned empty (attempt {attempt}/{max_retries})")
                    continue

                # Expand word groups → per-character {sN} markers
                if word_groups:
                    translation = expand_word_groups(translation, word_groups, style_defs)

                valid, msg = validate_translation(
                    translation, style_defs,
                    optional_styles=optional_styles,
                )
                if valid:
                    translated_text = translation
                    print(f"    Translated: OK ✓")
                    break

                # Try auto-repair
                repaired, was_repaired = repair_translation(
                    translation, style_defs,
                    optional_styles=optional_styles,
                )
                if was_repaired:
                    valid2, msg2 = validate_translation(
                        repaired, style_defs,
                        optional_styles=optional_styles,
                    )
                    if valid2:
                        translated_text = repaired
                        print(f"    Translated: OK ✓ (auto-repaired)")
                        break

                if attempt < max_retries:
                    print(f"    Attempt {attempt}/{max_retries} FAILED — {msg}. Retrying...")
                else:
                    print(f"    Translated: VALIDATION FAILED after {max_retries} attempts — {msg}")
                    if was_repaired:
                        translated_text = repaired
                        print(f"    (Using auto-repaired translation — may need manual review)")
                    else:
                        print(f"    (Using original styled text as template)")
        else:
            print(f"    Mode:     manual (edit .translated.xml to add translations)")

        processed_items.append({
            "id": item["id"],
            "frame_info": item["frame_info"],
            "original_text": original_text,
            "styled_text": translated_text,
            "style_defs": style_defs,
            "para_styles": item.get("para_styles", ""),
            "frame_styles": item.get("frame_styles", ""),
        })

    # 7. Write output — to translated/ sibling folder when possible
    input_dir = os.path.dirname(smart_xml_path)
    parent_dir = os.path.dirname(input_dir)
    translated_dir = os.path.join(parent_dir, "translated")

    input_filename = os.path.basename(smart_xml_path)
    output_filename = input_filename.replace(".smart.xml", ".translated.xml")
    # Remap: *-original.ai.translated.xml → *-translated.ai.translated.xml
    output_filename = output_filename.replace("-original.ai.", "-translated.ai.")

    if os.path.isdir(translated_dir):
        output_path = os.path.join(translated_dir, output_filename)
    else:
        # Fallback: write in same directory as input
        output_path = os.path.join(input_dir, output_filename)

    write_translated_xml(output_path, metadata, processed_items, config)
    print(f"\n  → Output: {os.path.relpath(output_path, os.path.dirname(input_dir))}")

    return len(processed_items)


def main():
    parser = argparse.ArgumentParser(
        description="Smart character-level segmentation + LLM translation pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s ./designs                              # manual mode (default)
  %(prog)s ./designs --mode api                   # translate via API
  %(prog)s ./designs --dry-run                    # preview segments, no output
  %(prog)s ./designs --target-lang Japanese        # override target language
  %(prog)s ./designs --config my_config.json       # custom config file
""",
    )
    parser.add_argument("folder", help="Folder containing .smart.xml files")
    parser.add_argument("--config", default=None, help="Path to config.json (default: ./config.json)")
    parser.add_argument("--mode", choices=["manual", "api"], default=None,
                        help="Translation mode (overrides config)")
    parser.add_argument("--target-lang", default=None, help="Target language (overrides config)")
    parser.add_argument("--source-lang", default=None, help="Source language (overrides config)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show segmentation results without writing output")

    args = parser.parse_args()

    # ── Load config ──
    config_path = args.config
    if not config_path:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        config_path = os.path.join(script_dir, "config.json")

    config = load_config(config_path)

    # ── CLI overrides ──
    if args.mode:
        config["llm"]["mode"] = args.mode
    if args.target_lang:
        config["target_language"] = args.target_lang
    if args.source_lang:
        config["source_language"] = args.source_lang

    # ── Find files ──
    folder = os.path.abspath(args.folder)
    if not os.path.isdir(folder):
        print(f"ERROR: Not a directory: {folder}")
        sys.exit(1)

    smart_files = sorted(Path(folder).glob("*.smart.xml"))
    if not smart_files:
        print(f"No .smart.xml files found in: {folder}")
        sys.exit(1)

    # ── Summary ──
    mode = config["llm"].get("mode", "manual")
    print(f"\n╔══════════════════════════════════════════════════════════╗")
    print(f"║  Smart Translate Pipeline                                ║")
    print(f"╚══════════════════════════════════════════════════════════╝")
    print(f"  Files:    {len(smart_files)}")
    print(f"  Mode:     {mode}")
    print(f"  Source:   {config.get('source_language', 'N/A')}")
    print(f"  Target:   {config.get('target_language', 'N/A')}")

    if mode == "api":
        api = config["llm"]
        print(f"  API:      {api.get('api_base', 'N/A')}  model={api.get('api_model', 'N/A')}")

    # ── Interactive font mapping ──
    print(f"\n  Scanning fonts...")
    all_fonts = scan_fonts_from_files(smart_files)
    if all_fonts:
        font_map = interactive_font_mapping(all_fonts, folder)
    else:
        print(f"  No fonts found in source files.")
        font_map = {}

    # ── Process ──
    total_frames = 0

    if args.dry_run:
        print("\n  [DRY RUN — no output files will be written]\n")

    for smart_file in smart_files:
        if args.dry_run:
            metadata, items = parse_smart_xml(str(smart_file))
            print(f"\n{'═' * 60}")
            print(f"  {smart_file.name}  ({len(items)} frames)")
            print(f"{'═' * 60}")

            for item in items:
                if not item["char_data"]:
                    continue
                segments = segment_characters(item["char_data"])
                segments, style_defs = assign_style_ids(segments)
                changes = {k: v for k, v in font_map.items() if k != v}
                if changes:
                    style_defs = apply_font_mapping(style_defs, font_map)
                grouped_segments, word_groups = group_single_char_segments(segments)

                print(f"\n  ── Frame {item['id']} ──")
                print(f"  Original: {item['text']}")
                print(f"  Segments ({len([s for s in grouped_segments if not s['is_newline']])}):")
                for seg in grouped_segments:
                    if seg["is_newline"]:
                        print(f"    [NEWLINE]")
                    elif seg.get("word_group_id"):
                        wid = seg["word_group_id"]
                        n = len(word_groups[wid]["char_style_ids"])
                        print(f"    [{wid}] \"{seg['text']}\" ({n} char styles)")
                    else:
                        print(f"    [{seg.get('style_id', '?')}] \"{seg['text']}\"")
                print(f"  Styles ({len(style_defs)}):")
                for sid in sorted(style_defs):
                    print(f"    {sid} = {style_defs[sid]}")
                if word_groups:
                    print(f"  Word groups ({len(word_groups)}):")
                    for wid, wg in word_groups.items():
                        print(f"    {wid} = \"{wg['text']}\" → styles {wg['char_style_ids']}")
                print(f"  Styled:  {build_styled_text(grouped_segments)}")
        else:
            total_frames += process_file(str(smart_file), config, font_map=font_map)

    if not args.dry_run:
        print(f"\n{'═' * 60}")
        print(f"  Done! {total_frames} frames across {len(smart_files)} file(s)")
        print(f"{'═' * 60}")

        if mode == "manual":
            print(f"\n  Next steps:")
            print(f"    1. Open the .translated.xml files")
            print(f"    2. Edit STYLED_TEXT — translate the text between {{sN}}...{{/sN}} markers")
            print(f"    3. Run SmartImportTextFrames.jsx in Illustrator")
        else:
            print(f"\n  Review the .translated.xml files, then run SmartImportTextFrames.jsx")


if __name__ == "__main__":
    main()
