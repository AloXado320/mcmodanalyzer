from __future__ import annotations

from src.ui_config import AppConfig
from src.ui_qt import QtCore, QtWidgets, qt_enum
from src import ui_utils


FRAME_STYLED_PANEL = qt_enum(QtWidgets.QFrame, "Shape", "StyledPanel")
TAB_SOUTH = qt_enum(QtWidgets.QTabWidget, "TabPosition", "South")

ALIGN_LEFT = qt_enum(QtCore.Qt, "AlignmentFlag", "AlignLeft")
ALIGN_TOP = qt_enum(QtCore.Qt, "AlignmentFlag", "AlignTop")
ALIGN_LEFT_TOP = ALIGN_LEFT | ALIGN_TOP

POLICY_EXPANDING = qt_enum(QtWidgets.QSizePolicy, "Policy", "Expanding")
POLICY_FIXED = qt_enum(QtWidgets.QSizePolicy, "Policy", "Fixed")


class ModDetailPanel(QtWidgets.QFrame):
    """Persistent bottom detail panel with reusable loader tabs, sub-mod selector, and JiJ view."""

    def __init__(self, config: AppConfig, get_image_fn, parent=None):
        super().__init__(parent)
        self.config = config
        self.get_image = get_image_fn
        self.detail_tabs = []

        self.setFrameShape(FRAME_STYLED_PANEL)
        self.panel_layout = QtWidgets.QVBoxLayout(self)
        self.panel_layout.setContentsMargins(6, 6, 6, 6)

        self.tab_widget = QtWidgets.QTabWidget()
        self.tab_widget.setTabPosition(TAB_SOUTH)
        self.tab_widget.currentChanged.connect(self._on_tab_changed)
        self.panel_layout.addWidget(self.tab_widget)

        self.setMinimumHeight(90)
        self.hide()

    def clear_panel(self):
        self.hide()

    def update_jar_path(self, old_path: str, new_path: str):
        """Keep internal tab jar_path references synchronized after a .disabled rename."""
        for tab_info in self.detail_tabs:
            if tab_info["jar_path"] == old_path:
                tab_info["jar_path"] = new_path

    def _create_reusable_tab(self) -> dict:
        tab = QtWidgets.QWidget()
        outer_layout = QtWidgets.QVBoxLayout(tab)
        outer_layout.setContentsMargins(6, 6, 6, 6)
        outer_layout.setSpacing(6)

        submod_bar = QtWidgets.QWidget()
        submod_layout = QtWidgets.QHBoxLayout(submod_bar)
        submod_layout.setContentsMargins(0, 0, 0, 0)
        submod_layout.setSpacing(6)

        submod_label = QtWidgets.QLabel()
        submod_combo = QtWidgets.QComboBox()
        submod_combo.setSizePolicy(POLICY_EXPANDING, POLICY_FIXED)
        submod_layout.addWidget(submod_label)
        submod_layout.addWidget(submod_combo)
        submod_bar.hide()
        outer_layout.addWidget(submod_bar)

        content_layout = QtWidgets.QHBoxLayout()
        content_layout.setAlignment(ALIGN_LEFT_TOP)
        content_layout.setSpacing(10)

        icon_label = QtWidgets.QLabel()
        icon_label.setAlignment(ALIGN_LEFT_TOP)
        content_layout.addWidget(icon_label)

        details_browser = QtWidgets.QTextBrowser()
        details_browser.setOpenExternalLinks(True)
        details_browser.setReadOnly(True)
        details_browser.setSizePolicy(POLICY_EXPANDING, POLICY_EXPANDING)
        content_layout.addWidget(details_browser)

        outer_layout.addLayout(content_layout)

        tab_info = {
            "widget": tab,
            "submod_bar": submod_bar,
            "submod_label": submod_label,
            "submod_combo": submod_combo,
            "icon_label": icon_label,
            "browser": details_browser,
            "entries": [],
            "jar_path": "",
        }
        submod_combo.currentIndexChanged.connect(
            lambda idx, info=tab_info: self._on_submod_changed(info, idx)
        )
        return tab_info

    def _build_mod_html(self, mod_info: dict, include_version: bool = False) -> str:
        enable_colors = self.config.enable_colored_text
        html_parts = []

        raw_name = mod_info.get("name", "")
        url = mod_info.get("url", "")
        name_html = ui_utils.format_display_html(
            raw_name, enable_colors=enable_colors, linkify=(not bool(url))
        )
        author_raw = mod_info.get("author", "")

        if url:
            link_style = "text-decoration: underline;"
            if not (enable_colors and ui_utils.has_mc_colors(raw_name)):
                link_style += " color: #4ea1ff;"
            name_text = f'<a href="{url}" style="{link_style}">{name_html}</a>'
        else:
            name_text = name_html

        version_text = ""
        if include_version and mod_info.get("version"):
            ver_html = ui_utils.format_display_html(mod_info["version"], enable_colors=enable_colors)
            version_text = f" <span style='color: gray;'>({ver_html})</span>"

        author_text = ""
        if author_raw:
            author_html = ui_utils.format_display_html(
                author_raw, enable_colors=enable_colors, linkify=True
            )
            author_text = f" by {author_html}"

        html_parts.append(
            f"<div style='font-size: 14px; margin-bottom: 8px;'>{name_text}{version_text}{author_text}</div>"
        )

        if mod_info.get("description"):
            desc_clean = mod_info["description"].strip()
            if desc_clean:
                desc_html = ui_utils.format_display_html(
                    desc_clean,
                    enable_colors=enable_colors,
                    preserve_newlines=True,
                    linkify=True,
                )
                html_parts.append(f"<div style='margin-bottom: 8px;'>{desc_html}</div>")

        if self.config.enable_credits_contributors:
            if mod_info.get("credits"):
                credits_clean = mod_info["credits"].strip()
                if credits_clean:
                    credits_html = ui_utils.format_display_html(
                        credits_clean,
                        enable_colors=enable_colors,
                        preserve_newlines=True,
                        linkify=True,
                    )
                    html_parts.append(f"<div style='margin-bottom: 8px;'><b>Credits:</b> {credits_html}</div>")

            if mod_info.get("contributors"):
                contrib_clean = mod_info["contributors"].strip()
                if contrib_clean:
                    contrib_html = ui_utils.format_display_html(
                        contrib_clean,
                        enable_colors=enable_colors,
                        preserve_newlines=True,
                        linkify=True,
                    )
                    html_parts.append(
                        f"<div style='margin-bottom: 8px;'><b>Contributors:</b> {contrib_html}</div>"
                    )

        if mod_info.get("license"):
            lic_html = ui_utils.format_display_html(
                mod_info["license"], enable_colors=enable_colors, linkify=True
            )
            html_parts.append(f"<div style='margin-bottom: 8px;'><b>License:</b> {lic_html}</div>")

        if mod_info.get("issues"):
            issues = mod_info["issues"]
            html_parts.append(
                f"<div style='margin-bottom: 8px;'><b>Report issues to:</b> "
                f'<a href="{issues}" style="text-decoration: underline; color: #4ea1ff;">{issues}</a></div>'
            )

        return "".join(html_parts)

    def _build_jij_html(self, nested_mods: list) -> str:
        enable_colors = self.config.enable_colored_text
        friendly = not self.config.enable_filename_names
        rows = []
        for mod in nested_mods:
            name = ui_utils.format_display_html(mod.get("name", "Unknown"), enable_colors=enable_colors)
            version = ui_utils.format_display_html(mod.get("version", ""), enable_colors=enable_colors)
            loader = ui_utils.get_loader_display_name(
                mod.get("parsed", ""), friendly=friendly, custom_friendly=mod.get("loader_name", "")
            )
            path = mod.get("jar_path_in_parent", mod.get("file", ""))
            rows.append(
                f"<li><b>{name}</b> <code>{version}</code> "
                f"<span style='color: gray;'>({loader} &mdash; {path})</span></li>"
            )
        return f"<div><b>Embedded JAR-in-JAR libraries ({len(nested_mods)}):</b><ul>{''.join(rows)}</ul></div>"

    def _render_tab_entry(self, tab_info: dict, selected_index: int):
        entries = tab_info["entries"]
        jar_path = tab_info["jar_path"]
        icon_label = tab_info["icon_label"]
        browser = tab_info["browser"]

        if not entries:
            return

        if len(entries) > 1 and selected_index == len(entries):
            icon_label.clear()
            icon_label.hide()
            combined = "<hr>".join(self._build_mod_html(m, include_version=True) for m in entries)
            browser.setHtml(combined)
            return

        mod_info = entries[min(selected_index, len(entries) - 1)]
        parsed_src = mod_info.get("parsed")

        # Prefer bannerFile for the detail panel; fall back to list icon + iconBlur/logoBlur
        img = None
        if mod_info.get("banner"):
            img = self.get_image(
                jar_path,
                mod_info.get("banner"),
                parsed_src,
                height=64,
            )
        if not img:
            img = self.get_image(
                jar_path,
                mod_info.get("icon"),
                parsed_src,
                height=64,
                blur=mod_info.get("icon_blur"),
            )

        if img:
            icon_label.setPixmap(img)
            icon_label.setFixedSize(img.width(), max(img.height(), 64))
            icon_label.show()
        else:
            icon_label.clear()
            icon_label.hide()

        browser.setHtml(self._build_mod_html(mod_info, include_version=(len(entries) > 1)))

    def _on_submod_changed(self, tab_info: dict, idx: int):
        if idx < 0:
            return
        self._render_tab_entry(tab_info, idx)
        self.adjust_height()

    def _on_tab_changed(self, index: int):
        if index >= 0:
            self.adjust_height()

    def show_mod(self, jar_path: str, entries: list):
        """Update tabs in place without destroying the panel or causing layout flicker."""
        if not jar_path or not entries:
            self.hide()
            return

        grouped = ui_utils.group_entries_by_source(entries)
        nested_mods = entries[0].get("nested_mods", [])
        friendly = not self.config.enable_filename_names

        tabs_payload = []
        for src, group_entries in grouped:
            custom_loader = group_entries[0].get("loader_name", "")
            title = ui_utils.get_loader_display_name(
                src, friendly=friendly, custom_friendly=custom_loader
            )
            if len(group_entries) > 1:
                title = f"{title} ({len(group_entries)})"
            tabs_payload.append((title, group_entries, None))

        if nested_mods:
            tabs_payload.append((f"Embedded JARs ({len(nested_mods)})", None, self._build_jij_html(nested_mods)))

        self.setUpdatesEnabled(False)
        self.tab_widget.blockSignals(True)

        while len(self.detail_tabs) < len(tabs_payload):
            tab_info = self._create_reusable_tab()
            self.detail_tabs.append(tab_info)
            self.tab_widget.addTab(tab_info["widget"], "")

        while len(self.detail_tabs) > len(tabs_payload):
            idx = len(self.detail_tabs) - 1
            tab_info = self.detail_tabs.pop()
            self.tab_widget.removeTab(idx)
            tab_info["widget"].deleteLater()

        for idx, (title, group_entries, jij_html) in enumerate(tabs_payload):
            tab_info = self.detail_tabs[idx]
            self.tab_widget.setTabText(idx, title)
            tab_info["jar_path"] = jar_path

            combo = tab_info["submod_combo"]
            combo.blockSignals(True)
            combo.clear()

            if jij_html is not None:
                tab_info["entries"] = []
                tab_info["submod_bar"].hide()
                tab_info["icon_label"].clear()
                tab_info["icon_label"].hide()
                tab_info["browser"].setHtml(jij_html)
            else:
                tab_info["entries"] = group_entries
                if len(group_entries) > 1:
                    tab_info["submod_label"].setText(f"Included mods ({len(group_entries)}):")
                    for mod_entry in group_entries:
                        clean_name = ui_utils.strip_mc_colors(mod_entry.get("name", "Unknown"))
                        clean_ver = ui_utils.strip_mc_colors(mod_entry.get("version", ""))
                        label = f"{clean_name} ({clean_ver})" if clean_ver else clean_name
                        combo.addItem(label)
                    combo.addItem(f"Show all ({len(group_entries)})")
                    combo.setCurrentIndex(0)
                    tab_info["submod_bar"].show()
                else:
                    tab_info["submod_bar"].hide()

                self._render_tab_entry(tab_info, 0)

            combo.blockSignals(False)

        self.tab_widget.setCurrentIndex(0)
        self.tab_widget.blockSignals(False)

        if not self.isVisible():
            self.show()

        self.adjust_height()
        self.setUpdatesEnabled(True)
        QtCore.QTimer.singleShot(0, self.adjust_height)

    def adjust_height(self):
        idx = self.tab_widget.currentIndex()
        if idx < 0 or idx >= len(self.detail_tabs):
            return

        tab_info = self.detail_tabs[idx]
        details_browser = tab_info["browser"]
        icon_label = tab_info["icon_label"]
        submod_bar = tab_info["submod_bar"]

        viewport_width = details_browser.viewport().width()
        if viewport_width > 50:
            details_browser.document().setTextWidth(viewport_width)

        doc_height = int(details_browser.document().size().height())
        extra_height = 34 if submod_bar.isVisible() else 0
        min_height = (115 if icon_label.isVisible() else 85) + extra_height

        # Cap panel height proportionally so the table stays usable on 800x600 screens
        win_height = self.window().height() if self.window() else 600
        max_height = min(300, max(min_height, int(win_height * 0.36)))

        target_height = max(min_height, min(doc_height + 55 + extra_height, max_height))
        self.setFixedHeight(target_height)
