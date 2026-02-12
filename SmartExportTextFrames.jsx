/*
 * SmartExportTextFrames.jsx
 * Illustrator ExtendScript — Character-level text & style export
 *
 * Exports EVERY character's visual properties (font, size, weight, color,
 * tracking, baseline shift, etc.) for intelligent segmentation and
 * LLM-powered translation.
 *
 * Output:  <filename>.ai.smart.xml  (per-character style data)
 * Next:    Run smart_translate.py to segment, font-map, and translate.
 *
 * Part of the Smart Import/Export system.
 * Copyright (c) 2026 Kevin / Middlebury College
 * MIT License
 */

// ───────────────────────── Entry Point ─────────────────────────

(function main() {
	var baseFolder = chooseFolder("Smart Export \u2014 Select your Ai-Files folder");
	if (!baseFolder) return;

	// Create original/ and translated/ subfolders
	var originalFolder = new Folder(baseFolder.fsName + "/original");
	var translatedFolder = new Folder(baseFolder.fsName + "/translated");
	if (!originalFolder.exists) originalFolder.create();
	if (!translatedFolder.exists) translatedFolder.create();

	// Find .ai files in the base folder (not in subfolders)
	var aiFiles = baseFolder.getFiles("*.ai");
	if (aiFiles.length === 0) {
		alert("No .ai files found in:\n" + baseFolder.fsName);
		return;
	}

	var processed = 0;
	for (var f = 0; f < aiFiles.length; f++) {
		var aiFile = aiFiles[f];
		var baseName = aiFile.name.replace(/\.ai$/i, "");

		// Copy to original/<name>-original.ai
		var originalCopy = new File(originalFolder.fsName + "/" + baseName + "-original.ai");
		aiFile.copy(originalCopy);

		// Copy to translated/<name>-translated.ai
		var translatedCopy = new File(translatedFolder.fsName + "/" + baseName + "-translated.ai");
		aiFile.copy(translatedCopy);

		// Open the original copy and export .smart.xml
		var doc = app.open(originalCopy);
		if (writeSmartXML(doc, originalFolder)) processed++;
		doc.close(SaveOptions.DONOTSAVECHANGES);
	}

	var msg = "Smart Export complete!\n\n" +
		processed + " of " + aiFiles.length + " file(s) exported.\n\n" +
		"Created:\n" +
		"  \u2022 original/  \u2014 source copies + .smart.xml\n" +
		"  \u2022 translated/  \u2014 target copies (for import)\n\n" +
		"Next: run translate.ps1 (or translate.sh)";
	alert(msg);
})();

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

// ───────────────────────── XML Writer ─────────────────────────

function writeSmartXML(document, targetFolder) {
	var outDir = targetFolder ? targetFolder : new Folder(document.path);
	var xmlPath = new File(outDir.fsName + "/" + document.name + ".smart.xml");
	if (xmlPath.exists) {
		if (!confirm("Overwrite existing Smart XML for \"" + document.name + "\"?")) return false;
	}

	var frames = document.textFrames;
	if (frames.length === 0) return false;

	xmlPath.encoding = "UTF8";
	xmlPath.lineFeed = "windows";
	xmlPath.open("w");
	xmlPath.write("\uFEFF"); // UTF-8 BOM

	emit(xmlPath, "<?xml version='1.0' encoding='UTF-8'?>");
	emit(xmlPath, "<ROOT>");
	emitMetadata(xmlPath, document);

	for (var idx = 0; idx < frames.length; idx++) {
		emitSmartItem(xmlPath, frames[idx], idx);
	}

	emit(xmlPath, "</ROOT>");
	xmlPath.close();
	return true;
}

function emitMetadata(out, document) {
	emit(out, "  <METADATA>");
	emit(out, "    <ILLUSTRATOR_VERSION>" + app.version + "</ILLUSTRATOR_VERSION>");
	emit(out, "    <EXPORT_DATE>" + new Date().toString() + "</EXPORT_DATE>");
	emit(out, "    <DOCUMENT_NAME>" + document.name + "</DOCUMENT_NAME>");
	emit(out, "    <EXPORT_MODE>smart-charlevel</EXPORT_MODE>");
	emit(out, "    <GUIDE>Per-character style data. Process with smart_translate.py before importing.</GUIDE>");
	emit(out, "  </METADATA>");
}

function emitSmartItem(out, frame, index) {
	var id = index + 1;
	emit(out, "  <ITEM id='" + id + "'>");

	// Frame info (dimensions, layer, etc.)
	emitFrameInfo(out, frame, id);

	// Readable plain text (for human reference)
	out.write("    <TEXT><![CDATA[");
	out.write(extractText(frame));
	emit(out, "]]></TEXT>");

	// Per-character style data (the core of smart export)
	emitCharData(out, frame);

	// Paragraph-level styles (alignment, tab stops)
	emitParaStyles(out, frame);

	emit(out, "  </ITEM>");
}

// ───────────────────────── Frame Info ─────────────────────────

function emitFrameInfo(out, frame, id) {
	emit(out, "    <FRAME_INFO>");
	emit(out, "      <NAME>" + xmlEscape(frame.name || "TextFrame_" + id) + "</NAME>");
	emit(out, "      <LAYER>" + xmlEscape(frame.layer.name) + "</LAYER>");
	try {
		var b = frame.geometricBounds; // [left, top, right, bottom]
		var w = roundTo(b[2] - b[0], 2);
		var h = roundTo(Math.abs(b[3] - b[1]), 2);
		emit(out, "      <FRAME_WIDTH>" + w + "</FRAME_WIDTH>");
		emit(out, "      <FRAME_HEIGHT>" + h + "</FRAME_HEIGHT>");
	} catch (_) {}
	emit(out, "    </FRAME_INFO>");
}

// ───────────────────────── Text Extraction (readable) ─────────────────────────

function extractText(frame) {
	var paras = frame.paragraphs;
	var output = "";
	for (var p = 0; p < paras.length; p++) {
		if (p > 0) output += "[NEWLINE]";
		var paragraph = paras[p];
		for (var c = 0; c < paragraph.characters.length; c++) {
			var glyph = paragraph.characters[c].contents;
			var code = glyph.charCodeAt(0);
			if (glyph === "\r" || glyph === "\n") continue;
			if (code <= 8 || code === 11 || code === 12 || (code >= 14 && code <= 31) || code === 127) continue;
			output += (glyph === "\t") ? "[TAB]" : glyph;
		}
	}
	return output;
}

// ───────────────────────── Character-Level Style Data ─────────────────────────
//
// Format:  one line per character
//   <char_repr>\t<style_properties>
//
// Special encodings:
//   [NL]   = paragraph break (newline)
//   [TAB]  = tab character
//
// Style properties are semicolon-joined, deterministic order:
//   font:Name;size:XX.XX;b;i;u;color:R,G,B;tracking:N;baseline:N

function emitCharData(out, frame) {
	emit(out, "    <CHAR_DATA><![CDATA[");

	for (var p = 0; p < frame.paragraphs.length; p++) {
		// Paragraph separator
		if (p > 0) {
			emit(out, "[NL]\t");
		}

		var para = frame.paragraphs[p];
		for (var c = 0; c < para.characters.length; c++) {
			var ch = para.characters[c];
			var glyph = ch.contents;
			var code = glyph.charCodeAt(0);

			// Skip paragraph-ending returns (already represented by [NL])
			if (glyph === "\r" || glyph === "\n") continue;
			// Skip non-printable control characters
			if (code <= 8 || code === 11 || code === 12 || (code >= 14 && code <= 31) || code === 127) continue;

			var charRepr = (glyph === "\t") ? "[TAB]" : glyph;
			var style = describeCharacterFull(ch).join(";");

			emit(out, charRepr + "\t" + style);
		}
	}

	emit(out, "]]></CHAR_DATA>");
}

// Build a complete, deterministically-ordered style descriptor for one character.
// Properties are always emitted in the same order so that identical visual styles
// produce identical strings (enabling clean segmentation in Python).
function describeCharacterFull(ch) {
	var tags = [];
	try {
		// 1. Font name — always first
		if (ch.textFont && ch.textFont.name) {
			tags.push("font:" + ch.textFont.name);
		}

		// 2. Size
		if (ch.size) {
			tags.push("size:" + ch.size.toFixed(2));
		}

		// 3. Weight & style flags (from fontStyle string)
		if (ch.fontStyle) {
			if (ch.fontStyle.indexOf("Bold") !== -1 || ch.fontStyle.indexOf("Black") !== -1) tags.push("b");
			if (ch.fontStyle.indexOf("Italic") !== -1 || ch.fontStyle.indexOf("Oblique") !== -1) tags.push("i");
		}
		if (ch.underline) tags.push("u");

		// 4. Fill color — all Illustrator color models
		if (ch.fillColor) {
			var fc = ch.fillColor;
			var t = fc.typename;
			if (t === "RGBColor") {
				tags.push("color:" + Math.round(fc.red) + "," + Math.round(fc.green) + "," + Math.round(fc.blue));
			} else if (t === "CMYKColor") {
				tags.push("cmykcolor:" + fc.cyan.toFixed(2) + "," + fc.magenta.toFixed(2) + "," + fc.yellow.toFixed(2) + "," + fc.black.toFixed(2));
			} else if (t === "GrayColor") {
				tags.push("graycolor:" + fc.gray.toFixed(2));
			} else if (t === "SpotColor") {
				var tint = (fc.tint != undefined) ? fc.tint.toFixed(2) : "100.00";
				tags.push("spotcolor:" + fc.spot.name + "," + tint);
			}
		}

		// 5. Opacity (only if non-default)
		if (ch.opacity && ch.opacity !== 100) {
			tags.push("opacity:" + (ch.opacity / 100).toFixed(2));
		}

		// 6. Tracking (only if non-zero)
		try {
			if (ch.tracking && ch.tracking !== 0) tags.push("tracking:" + ch.tracking);
		} catch (_) {}

		// 7. Baseline shift (only if non-zero)
		try {
			if (ch.baselineShift && ch.baselineShift !== 0) tags.push("baseline:" + roundTo(ch.baselineShift, 2));
		} catch (_) {}

		// 8. Horizontal scale (only if not 100%)
		try {
			if (ch.horizontalScale && ch.horizontalScale !== 100) tags.push("hscale:" + roundTo(ch.horizontalScale, 2));
		} catch (_) {}

		// 9. Vertical scale (only if not 100%)
		try {
			if (ch.verticalScale && ch.verticalScale !== 100) tags.push("vscale:" + roundTo(ch.verticalScale, 2));
		} catch (_) {}

	} catch (_) {}
	return tags;
}

// ───────────────────────── Paragraph Styles ─────────────────────────

function emitParaStyles(out, frame) {
	var paraStyles = [];
	try {
		for (var p = 0; p < frame.paragraphs.length; p++) {
			var para = frame.paragraphs[p];
			var tags = [];

			// Justification / alignment
			try {
				if (para.justification) {
					var map = {};
					map[Justification.Left] = "left";
					map[Justification.Center] = "center";
					map[Justification.Right] = "right";
					map[Justification.FullJustify] = "justify";
					map[Justification.FullJustifyLastLineLeft] = "justify";
					map[Justification.FullJustifyLastLineRight] = "justify";
					map[Justification.FullJustifyLastLineCenter] = "justify";
					var label = map[para.justification];
					if (label) tags.push("halign:" + label);
				}
			} catch (_) {}

			// Tab stops
			try {
				if (para.tabStops && para.tabStops.length > 0) {
					var pos = [];
					for (var t = 0; t < para.tabStops.length; t++) {
						if (para.tabStops[t].position) pos.push(roundTo(para.tabStops[t].position, 2));
					}
					if (pos.length > 0) tags.push("tabstops:" + pos.join(","));
				}
			} catch (_) {}

			paraStyles.push(tags.join(";"));
		}
	} catch (_) {}

	emit(out, "    <PARA_STYLES><![CDATA[" + paraStyles.join("\n") + "]]></PARA_STYLES>");

	// Frame-level vertical alignment
	var frameTags = [];
	try {
		if (frame.verticalAlignment) {
			var vmap = {};
			vmap[VerticalAlignment.Top] = "top";
			vmap[VerticalAlignment.Center] = "center";
			vmap[VerticalAlignment.Bottom] = "bottom";
			vmap[VerticalAlignment.Justify] = "justify";
			var vlabel = vmap[frame.verticalAlignment];
			if (vlabel) frameTags.push("valign:" + vlabel);
		}
	} catch (_) {}

	if (frameTags.length > 0) {
		emit(out, "    <FRAME_STYLES>" + frameTags.join(";") + "</FRAME_STYLES>");
	}
}

// ───────────────────────── Utilities ─────────────────────────

function emit(file, line) { file.writeln(line); }
function roundTo(val, decimals) { var m = Math.pow(10, decimals); return Math.round(val * m) / m; }
function xmlEscape(s) {
	return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/'/g, "&apos;").replace(/"/g, "&quot;");
}
