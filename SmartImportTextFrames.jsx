/*
 * SmartImportTextFrames.jsx
 * Illustrator ExtendScript — Import translated text with character-level style restoration
 *
 * Reads .translated.xml files produced by smart_translate.py.
 * Applies text content and per-character styles via {sN}...{/sN} segment markers.
 *
 * Part of the Smart Import/Export system.
 * Copyright (c) 2026 Kevin / Middlebury College
 * MIT License
 */

// ───────────────────────── Entry Point ─────────────────────────

var translatedFolder = chooseFolder("Smart Import \u2014 Select the translated/ folder");
if (translatedFolder) {
	var xmlFiles = translatedFolder.getFiles("*.translated.xml");
	if (xmlFiles.length === 0) {
		alert("No .translated.xml files found in:\n" + translatedFolder.fsName);
	} else {
		var processed = 0;
		for (var i = 0; i < xmlFiles.length; i++) {
			// Derive .ai filename: poster-translated.ai.translated.xml \u2192 poster-translated.ai
			var aiName = xmlFiles[i].name.replace(/\.translated\.xml$/i, "");
			var aiFile = new File(translatedFolder.fsName + "/" + aiName);

			if (!aiFile.exists) {
				// Skip if no matching .ai file
				continue;
			}

			var doc = app.open(aiFile);
			if (importFromXmlFile(doc, xmlFiles[i])) processed++;
			doc.close(SaveOptions.SAVECHANGES);
		}
		alert("Smart Import complete \u2014 " + processed + " of " + xmlFiles.length + " file(s) updated.");
	}
}

// ───────────────────────── Folder Picker (ScriptUI) ─────────────────────────

function chooseFolder(title) {
	var dlg = new Window("dialog", title || "Choose Folder");
	dlg.orientation = "column";
	dlg.alignChildren = ["fill", "top"];

	dlg.add("statictext", undefined, "Paste a folder path or click Browse:");

	var row = dlg.add("group");
	row.alignChildren = ["fill", "center"];
	row.alignment = ["fill", "top"];
	var pathField = row.add("edittext", undefined, Folder.desktop.fsName);
	pathField.characters = 55;
	var browseBtn = row.add("button", undefined, "Browse\u2026");
	browseBtn.preferredSize = [80, 26];
	browseBtn.onClick = function () {
		var picked = Folder.selectDialog("Select folder");
		if (picked) pathField.text = picked.fsName;
	};

	var btnRow = dlg.add("group");
	btnRow.alignment = ["right", "top"];
	btnRow.add("button", undefined, "Cancel", { name: "cancel" });
	btnRow.add("button", undefined, "OK", { name: "ok" });

	if (dlg.show() !== 1) return null;

	var target = new Folder(pathField.text);
	if (!target.exists) {
		alert("Folder not found:\n" + pathField.text);
		return null;
	}
	return target;
}

// ───────────────────────── Main Import ─────────────────────────

function importFromXmlFile(doc, xmlFile) {
	var textRefs = doc.textFrames;
	if (textRefs.length === 0) return false;
	if (!xmlFile.exists) return false;

	// Read file
	xmlFile.open("r");
	xmlFile.encoding = "UTF8";
	var content = xmlFile.read();
	xmlFile.close();

	// Split by items
	var items = content.split(/<\/ITEM>/);
	var successCount = 0;
	var itemIndex = 0;

	for (var i = 0; i < items.length; i++) {
		var itemContent = items[i];
		if (itemContent.indexOf("<ITEM") === -1) continue;
		if (itemIndex >= textRefs.length) break;

		try {
			// Extract STYLED_TEXT and STYLE_DEFS (the smart format)
			var styledTextMatch = itemContent.match(/<STYLED_TEXT><!\[CDATA\[([\s\S]*?)\]\]><\/STYLED_TEXT>/);
			var styleDefsMatch = itemContent.match(/<STYLE_DEFS><!\[CDATA\[([\s\S]*?)\]\]><\/STYLE_DEFS>/);
			var paraStylesMatch = itemContent.match(/<PARA_STYLES><!\[CDATA\[([\s\S]*?)\]\]><\/PARA_STYLES>/);
			var frameStylesMatch = itemContent.match(/<FRAME_STYLES>([^<]*)<\/FRAME_STYLES>/);

			if (styledTextMatch && styleDefsMatch) {
				applyStyledSegments(
					textRefs[itemIndex],
					styledTextMatch[1],
					styleDefsMatch[1],
					paraStylesMatch ? paraStylesMatch[1] : null,
					frameStylesMatch ? frameStylesMatch[1] : null
				);
				successCount++;
			}
		} catch (e) {
			alert("Error importing frame " + (itemIndex + 1) + ": " + e.message);
		}
		itemIndex++;
	}

	return successCount > 0;
}

// ───────────────────────── Styled Segment Application ─────────────────────────

function applyStyledSegments(textRef, styledText, styleDefsStr, paraStylesStr, frameStylesStr) {
	// 1. Parse style definitions:  "s1=font:X;size:Y\ns2=..."
	var styleDefs = parseStyleDefs(styleDefsStr);

	// 2. Parse styled text:  "{s1}hello{/s1}{s2}world{/s2}" → plain text + segment map
	var parsed = parseStyledText(styledText);
	var plainText = parsed.plainText;
	var segments = parsed.segments;

	// 3. Set text content (replaces everything — all styling is lost, then reapplied)
	textRef.contents = plainText;

	// 4. Apply per-segment character styles
	var story = textRef.textRange;
	for (var s = 0; s < segments.length; s++) {
		var seg = segments[s];
		if (!seg.styleId) continue;
		var styleString = styleDefs[seg.styleId];
		if (!styleString) continue;

		for (var c = seg.start; c < seg.end && c < story.characters.length; c++) {
			try {
				applyCharStyle(story.characters[c], styleString);
			} catch (e) { /* skip individual char errors */ }
		}
	}

	// 5. Apply paragraph-level styles
	if (paraStylesStr) {
		applyParaStyles(textRef, paraStylesStr);
	}

	// 6. Apply frame-level styles
	if (frameStylesStr) {
		applyFrameStyles(textRef, frameStylesStr);
	}
}

// ───────────────────────── Styled Text Parser ─────────────────────────
//
// Parses:  {s1}hello world{/s1}{s2}TOO MUCH{/s2}[NEWLINE]{s1}more{/s1}
// Into:    { plainText: "hello worldTOO MUCH\nmore",
//            segments: [{start:0, end:11, styleId:"s1"}, {start:11, end:19, styleId:"s2"}, ...] }

function parseStyledText(styledText) {
	var segments = [];
	var plainText = "";
	var i = 0;
	var text = styledText;
	var currentStyleId = null;
	var segStart = 0;

	while (i < text.length) {
		// Check for style tags: {sN} or {/sN}
		if (text.charAt(i) === '{') {
			var closeIdx = text.indexOf('}', i);
			if (closeIdx > i && closeIdx - i < 12) {
				var tag = text.substring(i + 1, closeIdx);

				if (isOpenStyleTag(tag)) {
					// Flush any previous segment
					if (currentStyleId !== null && plainText.length > segStart) {
						segments.push({ start: segStart, end: plainText.length, styleId: currentStyleId });
					}
					currentStyleId = tag;
					segStart = plainText.length;
					i = closeIdx + 1;
					continue;
				} else if (isCloseStyleTag(tag)) {
					var closingId = tag.substring(1); // strip leading /
					if (currentStyleId === closingId && plainText.length > segStart) {
						segments.push({ start: segStart, end: plainText.length, styleId: currentStyleId });
					}
					currentStyleId = null;
					segStart = plainText.length;
					i = closeIdx + 1;
					continue;
				}
			}
		}

		// Check for [NEWLINE] marker
		if (i + 9 <= text.length && text.substring(i, i + 9) === "[NEWLINE]") {
			plainText += "\n";
			i += 9;
			continue;
		}

		// Check for [TAB] marker
		if (i + 5 <= text.length && text.substring(i, i + 5) === "[TAB]") {
			plainText += "\t";
			i += 5;
			continue;
		}

		// Regular character
		plainText += text.charAt(i);
		i++;
	}

	// Flush final segment
	if (currentStyleId !== null && plainText.length > segStart) {
		segments.push({ start: segStart, end: plainText.length, styleId: currentStyleId });
	}

	return { plainText: plainText, segments: segments };
}

// Tag validators (no regex, pure string ops for ExtendScript safety)
function isOpenStyleTag(tag) {
	// "s1", "s2", "s123" etc.
	if (tag.length < 2 || tag.charAt(0) !== 's') return false;
	for (var j = 1; j < tag.length; j++) {
		var code = tag.charCodeAt(j);
		if (code < 48 || code > 57) return false;
	}
	return true;
}

function isCloseStyleTag(tag) {
	// "/s1", "/s2", "/s123" etc.
	if (tag.length < 3 || tag.charAt(0) !== '/' || tag.charAt(1) !== 's') return false;
	for (var j = 2; j < tag.length; j++) {
		var code = tag.charCodeAt(j);
		if (code < 48 || code > 57) return false;
	}
	return true;
}

// ───────────────────────── Style Definitions Parser ─────────────────────────
//
// Parses:  "s1=font:NotoSansSC-Bold;size:18.00;color:0,0,0\ns2=font:NotoSansSC-Bold;size:45.00;b;color:0,0,0"
// Into:    { "s1": "font:NotoSansSC-Bold;size:18.00;color:0,0,0", "s2": "..." }

function parseStyleDefs(styleDefsStr) {
	var defs = {};
	var lines = styleDefsStr.split("\n");
	for (var i = 0; i < lines.length; i++) {
		var line = trim(lines[i]);
		if (!line) continue;
		var eq = line.indexOf("=");
		if (eq === -1) continue;
		var id = trim(line.substring(0, eq));
		var style = trim(line.substring(eq + 1));
		defs[id] = style;
	}
	return defs;
}

// ───────────────────────── Character Style Application ─────────────────────────
//
// Applies a semicolon-joined style string to a single character.
// Handles: font, size, bold, italic, underline, color (RGB/CMYK/Gray/Spot),
//          opacity, tracking, baseline shift, horizontal/vertical scale.

function applyCharStyle(ch, styleString) {
	if (!styleString || typeof styleString !== "string") return;

	var styles = styleString.split(";");

	for (var i = 0; i < styles.length; i++) {
		var style = trim(styles[i]);
		if (!style) continue;

		try {
			// ── Bold flag ──
			if (style === "b") {
				// Bold is encoded in the font name (e.g., NotoSansSC-Bold)
				// The font: property handles this. "b" flag is informational.
				continue;
			}

			// ── Italic flag ──
			else if (style === "i") {
				// Same as bold — encoded in font name
				continue;
			}

			// ── Underline ──
			else if (style === "u") {
				ch.underline = true;
			}

			// ── Font ──
			else if (style.indexOf("font:") === 0) {
				var fontName = style.substring(5);
				try {
					ch.textFont = textFonts.getByName(fontName);
				} catch (fontErr) {
					// Font not found — try common substitutions
					// Strip weight suffix and try base font
					var dashIdx = fontName.lastIndexOf("-");
					if (dashIdx > 0) {
						try {
							ch.textFont = textFonts.getByName(fontName.substring(0, dashIdx) + "-Regular");
						} catch (e2) { /* give up on this font */ }
					}
				}
			}

			// ── Size ──
			else if (style.indexOf("size:") === 0) {
				ch.size = parseFloat(style.substring(5));
			}

			// ── RGB Color ──
			else if (style.indexOf("color:") === 0) {
				var parts = style.substring(6).split(",");
				if (parts.length >= 3) {
					var c = new RGBColor();
					c.red = parseFloat(parts[0]);
					c.green = parseFloat(parts[1]);
					c.blue = parseFloat(parts[2]);
					ch.fillColor = c;
				}
			}

			// ── CMYK Color ──
			else if (style.indexOf("cmykcolor:") === 0) {
				var parts = style.substring(10).split(",");
				if (parts.length >= 4) {
					var c = new CMYKColor();
					c.cyan = parseFloat(parts[0]);
					c.magenta = parseFloat(parts[1]);
					c.yellow = parseFloat(parts[2]);
					c.black = parseFloat(parts[3]);
					ch.fillColor = c;
				}
			}

			// ── Gray Color ──
			else if (style.indexOf("graycolor:") === 0) {
				var c = new GrayColor();
				c.gray = parseFloat(style.substring(10));
				ch.fillColor = c;
			}

			// ── Spot Color ──
			else if (style.indexOf("spotcolor:") === 0) {
				var spotStr = style.substring(10);
				var commaIdx = spotStr.lastIndexOf(",");
				if (commaIdx > 0) {
					var spotName = spotStr.substring(0, commaIdx);
					var tint = parseFloat(spotStr.substring(commaIdx + 1));
					try {
						var spot = app.activeDocument.spots.getByName(spotName);
						var c = new SpotColor();
						c.spot = spot;
						c.tint = tint;
						ch.fillColor = c;
					} catch (e) { /* spot not found */ }
				}
			}

			// ── Opacity ──
			else if (style.indexOf("opacity:") === 0) {
				ch.opacity = parseFloat(style.substring(8)) * 100;
			}

			// ── Tracking ──
			else if (style.indexOf("tracking:") === 0) {
				ch.tracking = parseInt(style.substring(9), 10);
			}

			// ── Baseline shift ──
			else if (style.indexOf("baseline:") === 0) {
				ch.baselineShift = parseFloat(style.substring(9));
			}

			// ── Horizontal scale ──
			else if (style.indexOf("hscale:") === 0) {
				ch.horizontalScale = parseFloat(style.substring(7));
			}

			// ── Vertical scale ──
			else if (style.indexOf("vscale:") === 0) {
				ch.verticalScale = parseFloat(style.substring(7));
			}

		} catch (e) {
			// Skip individual style errors silently
		}
	}
}

// ───────────────────────── Paragraph Style Restoration ─────────────────────────

function applyParaStyles(textRef, paraStylesStr) {
	try {
		var styleLines = paraStylesStr.split("\n");
		var paraCount = textRef.paragraphs.length;

		for (var p = 0; p < paraCount; p++) {
			// Use matching style line, or the last available one
			var styleIdx = (p < styleLines.length) ? p : styleLines.length - 1;
			var styleLine = trim(styleLines[styleIdx]);
			if (!styleLine) continue;

			var styles = styleLine.split(";");
			for (var i = 0; i < styles.length; i++) {
				var style = trim(styles[i]);
				if (!style) continue;

				try {
					if (style.indexOf("halign:") === 0) {
						var align = style.substring(7);
						var paraAttr = textRef.paragraphs[p].paragraphAttributes;
						switch (align) {
							case "left": paraAttr.justification = Justification.Left; break;
							case "center": paraAttr.justification = Justification.Center; break;
							case "right": paraAttr.justification = Justification.Right; break;
							case "justify": paraAttr.justification = Justification.FullJustify; break;
						}
					} else if (style.indexOf("tabstops:") === 0) {
						var tabPositions = style.substring(9).split(",");
						var tabStopArray = [];
						for (var k = 0; k < tabPositions.length; k++) {
							tabStopArray.push({
								position: parseFloat(tabPositions[k]),
								alignment: TabStopAlignment.LeftTab
							});
						}
						textRef.paragraphs[p].paragraphAttributes.tabStops = tabStopArray;
					}
				} catch (e) {}
			}
		}
	} catch (e) {}
}

// ───────────────────────── Frame Style Restoration ─────────────────────────

function applyFrameStyles(textRef, frameStylesStr) {
	try {
		var styles = frameStylesStr.split(";");
		for (var i = 0; i < styles.length; i++) {
			var style = trim(styles[i]);
			if (!style) continue;

			if (style.indexOf("valign:") === 0) {
				var alignment = style.substring(7);
				switch (alignment) {
					case "top": textRef.verticalAlignment = VerticalAlignment.Top; break;
					case "center": textRef.verticalAlignment = VerticalAlignment.Center; break;
					case "bottom": textRef.verticalAlignment = VerticalAlignment.Bottom; break;
					case "justify": textRef.verticalAlignment = VerticalAlignment.Justify; break;
				}
			}
		}
	} catch (e) {}
}

// ───────────────────────── Utilities ─────────────────────────

function trim(s) {
	return (s + "").replace(/^\s+|\s+$/g, "");
}
