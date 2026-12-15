from __future__ import annotations

import json
import os
import zipfile

from src import parse_file, parse_manifest
from src.ui_qt import QtGui, QtWidgets, qt_enum


FIXED_FONT = qt_enum(QtGui.QFontDatabase, "SystemFont", "FixedFont")
NO_WRAP = qt_enum(QtWidgets.QPlainTextEdit, "LineWrapMode", "NoWrap")

KNOWN_METADATA_FILES = (
    "fabric.mod.json",
    "quilt.mod.json",
    "META-INF/neoforge.mods.toml",
    "META-INF/mods.toml",
    "mcmod.info",
    "litemod.json",
    "riftmod.json",
    "horizon-mod.toml",
    "META-INF/sponge_plugins.json",
    "velocity-plugin.json",
    "paper-plugin.yml",
    "plugin.yml",
    "bungee.yml",
    "META-INF/fml_cache_annotation.json",
    "META-INF/jarjar/metadata.json",
    "META-INF/MANIFEST.MF",
)


def _collect_raw_metadata(jar_path: str) -> list:
    """Return a list of (tab_title, raw_text) tuples for all metadata files inside the archive."""
    tabs = []
    seen = set()

    try:
        with zipfile.ZipFile(jar_path, "r") as jar_file:
            candidates = list(KNOWN_METADATA_FILES)

            # Include any root *.info files (legacy Forge)
            for name in jar_file.namelist():
                if name.endswith(".info") and "/" not in name and name.lower() != "mcmod.info":
                    candidates.insert(5, name)

            # Include TweakMetaFile referenced in MANIFEST.MF if present
            manifest = parse_manifest.read_manifest_from_jar(jar_file)
            lower_manifest = {k.lower(): v for k, v in manifest.items()}
            tweak_meta = lower_manifest.get("tweakmetafile", "").strip().lstrip("/")
            if tweak_meta:
                if tweak_meta.lower().startswith("meta-inf/"):
                    candidates.append(tweak_meta)
                else:
                    candidates.append(f"META-INF/{tweak_meta}")
                    candidates.append(tweak_meta)

            for target in candidates:
                matched = parse_file.find_entry_case_insensitive(jar_file, target)
                if not matched or matched in seen:
                    continue
                seen.add(matched)

                text = parse_file.read_text_with_fallback(jar_file, matched)
                if text is not None:
                    tabs.append((matched, text))
    except (zipfile.BadZipFile, OSError) as e:
        tabs.append(("Error", f'Could not open archive "{os.path.basename(jar_path)}":\n{e}'))

    return tabs


def _format_parsed_summary(parsed_entries: list) -> str:
    """Serialize parsed mod dictionaries to formatted JSON, omitting raw image bytes."""
    cleaned = []
    for entry in parsed_entries:
        item = {k: v for k, v in entry.items() if k not in ("icon_data", "banner_data")}
        if item.get("nested_mods"):
            item["nested_mods"] = [
                {k: v for k, v in nested.items() if k not in ("icon_data", "banner_data")}
                for nested in item["nested_mods"]
            ]
        cleaned.append(item)
    return json.dumps(cleaned, indent=2, ensure_ascii=False)


class RawMetadataDialog(QtWidgets.QDialog):
    """Dialog showing raw metadata files extracted from a mod archive alongside the parsed summary."""

    def __init__(self, jar_path: str, parsed_entries: list = None, parent=None):
        super().__init__(parent)
        self.jar_path = jar_path
        self.editors = []

        self.setWindowTitle(f"Raw Metadata — {os.path.basename(jar_path)}")
        self.resize(740, 520)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.tab_widget = QtWidgets.QTabWidget()
        layout.addWidget(self.tab_widget, stretch=1)

        mono_font = QtGui.QFontDatabase.systemFont(FIXED_FONT)

        raw_tabs = _collect_raw_metadata(jar_path)
        for title, content in raw_tabs:
            self._add_text_tab(title, content, mono_font)

        if parsed_entries:
            self._add_text_tab("Parsed Summary", _format_parsed_summary(parsed_entries), mono_font)

        if not self.editors:
            self._add_text_tab("Info", "No raw metadata files found inside this archive.", mono_font)

        # Bottom buttons
        btn_layout = QtWidgets.QHBoxLayout()
        self.copy_btn = QtWidgets.QPushButton("Copy Current Tab")
        self.copy_btn.clicked.connect(self._copy_current_tab)
        btn_layout.addWidget(self.copy_btn)

        btn_layout.addStretch()

        close_btn = QtWidgets.QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)

        layout.addLayout(btn_layout)

    def _add_text_tab(self, title: str, content: str, font: QtGui.QFont):
        editor = QtWidgets.QPlainTextEdit()
        editor.setReadOnly(True)
        editor.setFont(font)
        editor.setLineWrapMode(NO_WRAP)
        editor.setPlainText(content)
        self.editors.append(editor)
        self.tab_widget.addTab(editor, title)

    def _copy_current_tab(self):
        idx = self.tab_widget.currentIndex()
        if 0 <= idx < len(self.editors):
            QtWidgets.QApplication.clipboard().setText(self.editors[idx].toPlainText())
