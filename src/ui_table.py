from __future__ import annotations

import os

from src.ui_config import AppConfig
from src.ui_qt import QtCore, QtGui, QtWidgets, qt_enum
from src import ui_utils


USER_ROLE = qt_enum(QtCore.Qt, "ItemDataRole", "UserRole")
HTML_ROLE = int(USER_ROLE) + 10

ALIGN_LEFT = qt_enum(QtCore.Qt, "AlignmentFlag", "AlignLeft")
ALIGN_VCENTER = qt_enum(QtCore.Qt, "AlignmentFlag", "AlignVCenter")
ALIGN_LEFT_VCENTER = ALIGN_LEFT | ALIGN_VCENTER

SE_ITEM_VIEW_TEXT = qt_enum(QtWidgets.QStyle, "SubElement", "SE_ItemViewItemText")
PM_FOCUS_HMARGIN = qt_enum(QtWidgets.QStyle, "PixelMetric", "PM_FocusFrameHMargin")
CE_ITEM_VIEW_ITEM = qt_enum(QtWidgets.QStyle, "ControlElement", "CE_ItemViewItem")
STATE_SELECTED = qt_enum(QtWidgets.QStyle, "StateFlag", "State_Selected")

ROLE_HIGHLIGHTED_TEXT = qt_enum(QtGui.QPalette, "ColorRole", "HighlightedText")
ROLE_TEXT = qt_enum(QtGui.QPalette, "ColorRole", "Text")

RESIZE_INTERACTIVE = qt_enum(QtWidgets.QHeaderView, "ResizeMode", "Interactive")
RESIZE_FIXED = qt_enum(QtWidgets.QHeaderView, "ResizeMode", "Fixed")
SELECT_ROWS = qt_enum(QtWidgets.QAbstractItemView, "SelectionBehavior", "SelectRows")
NO_EDIT_TRIGGERS = qt_enum(QtWidgets.QAbstractItemView, "EditTrigger", "NoEditTriggers")

ASCENDING_ORDER = qt_enum(QtCore.Qt, "SortOrder", "AscendingOrder")
DESCENDING_ORDER = qt_enum(QtCore.Qt, "SortOrder", "DescendingOrder")

CUSTOM_CONTEXT_MENU = qt_enum(QtCore.Qt, "ContextMenuPolicy", "CustomContextMenu")

class RichTextDelegate(QtWidgets.QStyledItemDelegate):
    """Renders Minecraft-colored HTML directly inside QTableWidgetItem with native alignment."""

    def paint(self, painter, option, index):
        html_text = index.data(HTML_ROLE)
        if not html_text:
            super().paint(painter, option, index)
            return

        opt = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else QtWidgets.QApplication.style()

        text_rect = style.subElementRect(SE_ITEM_VIEW_TEXT, opt, opt.widget)
        if not text_rect.isValid() or text_rect.width() <= 0:
            text_rect = QtCore.QRect(opt.rect)

        text_margin = style.pixelMetric(PM_FOCUS_HMARGIN, opt, opt.widget) + 1
        text_rect = text_rect.adjusted(text_margin, 0, -text_margin, 0)

        opt.text = ""
        style.drawControl(CE_ITEM_VIEW_ITEM, opt, painter, opt.widget)

        doc = QtGui.QTextDocument()
        doc.setDocumentMargin(0)
        doc.setDefaultFont(opt.font)
        doc.setTextWidth(max(1, text_rect.width()))

        color_role = ROLE_HIGHLIGHTED_TEXT if (opt.state & STATE_SELECTED) else ROLE_TEXT
        default_color = opt.palette.color(color_role).name()
        doc.setDefaultStyleSheet(f"body {{ color: {default_color}; margin: 0; padding: 0; }}")
        doc.setHtml(f"<body>{html_text}</body>")

        painter.save()
        painter.setClipRect(text_rect)
        y_offset = text_rect.top() + (text_rect.height() - doc.size().height()) / 2.0
        painter.translate(QtCore.QPointF(text_rect.left(), max(float(text_rect.top()), y_offset)))
        doc.drawContents(painter, QtCore.QRectF(0, 0, text_rect.width(), text_rect.height()))
        painter.restore()


class ModTableWidget(QtWidgets.QTableWidget):
    """Displays the mod list with icons, colored text, loaders, checkboxes, and filtering."""

    mod_selected = QtCore.Signal(str)          # jar_path (or "" when cleared)
    mod_toggle_requested = QtCore.Signal(str)  # jar_path
    sort_changed = QtCore.Signal()
    context_menu_requested = QtCore.Signal(str, QtCore.QPoint)  # jar_path, global_pos

    def __init__(self, config: AppConfig, get_image_fn, parent=None):
        super().__init__(parent)
        self.config = config
        self.get_image = get_image_fn
        self.check_buttons = {}
        self.file_labels = {}
        self.base_folder = ""
        self.sort_column = 2  # Default: Name
        self.sort_order = ASCENDING_ORDER

        self.setColumnCount(6)
        self.setHorizontalHeaderLabels(["", "Image", "Name", "Version", "Loaders", "File"])
        header = self.horizontalHeader()
        header.setSectionResizeMode(RESIZE_INTERACTIVE)
        header.setStretchLastSection(True)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.setSortIndicator(self.sort_column, self.sort_order)
        header.sectionClicked.connect(self._on_header_clicked)

        self.verticalHeader().setVisible(False)
        self.setSelectionBehavior(SELECT_ROWS)
        self.setEditTriggers(NO_EDIT_TRIGGERS)
        header.setSectionResizeMode(0, RESIZE_FIXED)
        self.setColumnWidth(0, 22)
        self.setColumnWidth(1, 104)
        self.setColumnWidth(2, 210)
        self.setColumnWidth(3, 105)
        self.setColumnWidth(4, 115)

        # Render Minecraft colors directly in Name and Version cells with native alignment
        self.rich_delegate = RichTextDelegate(self)
        self.setItemDelegateForColumn(2, self.rich_delegate)
        self.setItemDelegateForColumn(3, self.rich_delegate)

        self.itemClicked.connect(self._handle_row_click)
        self.currentCellChanged.connect(self._handle_keyboard_selection)

        self.setContextMenuPolicy(CUSTOM_CONTEXT_MENU)
        self.customContextMenuRequested.connect(self._on_context_menu)

    def _on_context_menu(self, pos: QtCore.QPoint):
        item = self.itemAt(pos)
        if not item:
            return
        row = item.row()
        jar_path = self.get_jar_path_from_row(row)
        if not jar_path:
            return
        self.selectRow(row)
        self.context_menu_requested.emit(jar_path, self.viewport().mapToGlobal(pos))

    def clear_table(self):
        self.setRowCount(0)
        self.check_buttons.clear()
        self.file_labels.clear()

    def _make_text_item(self, raw_text: str) -> QtWidgets.QTableWidgetItem:
        clean_text = ui_utils.strip_mc_colors(raw_text)
        item = QtWidgets.QTableWidgetItem(clean_text)
        item.setTextAlignment(ALIGN_LEFT_VCENTER)
        if self.config.enable_colored_text and ui_utils.has_mc_colors(raw_text):
            item.setData(HTML_ROLE, ui_utils.mc_colors_to_html(raw_text))
        return item

    def _format_file_label(self, jar_path: str, fallback_name: str = "") -> str:
        if self.base_folder:
            try:
                rel = os.path.relpath(jar_path, self.base_folder)
                if not rel.startswith(".."):
                    return rel.replace("\\", "/")
            except ValueError:
                pass
        return fallback_name or os.path.basename(jar_path)

    def _on_header_clicked(self, logical_index: int):
        # Ignore clicks on the Image column (index 1)
        if logical_index == 1:
            self.horizontalHeader().setSortIndicator(self.sort_column, self.sort_order)
            return

        if self.sort_column == logical_index:
            self.sort_order = (
                DESCENDING_ORDER if self.sort_order == ASCENDING_ORDER else ASCENDING_ORDER
            )
        else:
            self.sort_column = logical_index
            self.sort_order = ASCENDING_ORDER

        self.horizontalHeader().setSortIndicator(self.sort_column, self.sort_order)
        self.sort_changed.emit()

    def _format_loaders_text(self, all_entries: list) -> str:
        friendly = not self.config.enable_filename_names
        grouped = ui_utils.group_entries_by_source(all_entries)
        loader_labels = []
        for src, group_entries in grouped:
            custom_loader = group_entries[0].get("loader_name", "")
            label = ui_utils.get_loader_display_name(
                src, friendly=friendly, custom_friendly=custom_loader
            )
            if len(group_entries) > 1:
                label = f"{label} ({len(group_entries)})"
            loader_labels.append(label)

        nested_count = len(all_entries[0].get("nested_mods", []))
        loaders_text = ", ".join(loader_labels)
        if nested_count:
            loaders_text += f" (+{nested_count} JiJ)"
        return loaders_text

    def _sort_key(self, item, jarfiles: dict):
        jar_path, primary_info = item
        name_key = ui_utils.get_sort_name(
            primary_info.get("name", ""), self.config.disable_definite_name_order
        )

        if self.sort_column == 0:
            # Enabled first in ascending order, then alphabetical by name
            return (1 if jar_path.endswith(".disabled") else 0, name_key)
        if self.sort_column == 3:
            ver_key = ui_utils.strip_mc_colors(primary_info.get("version", "")).strip().lower()
            return (ver_key, name_key)
        if self.sort_column == 4:
            loaders_key = self._format_loaders_text(jarfiles[jar_path]).lower()
            return (loaders_key, name_key)
        if self.sort_column == 5:
            file_key = self._format_file_label(jar_path, primary_info.get("file", "")).lower()
            return (file_key, name_key)
        return (name_key,)

    def populate(self, jarfiles: dict, previous_selected: str = None, base_folder: str = "") -> int:
        """Rebuild all rows sorted by the active column and return the row index of previous_selected."""
        self.base_folder = base_folder
        self.setUpdatesEnabled(False)
        self.blockSignals(True)
        self.clear_table()

        mod_entries = [(jar_path, entries[0]) for jar_path, entries in jarfiles.items() if entries]
        mod_entries.sort(
            key=lambda item: self._sort_key(item, jarfiles),
            reverse=(self.sort_order == DESCENDING_ORDER),
        )

        selected_row = -1
        for row_idx, (jar_path, primary_info) in enumerate(mod_entries):
            self._append_row(jar_path, primary_info, jarfiles[jar_path])
            if jar_path == previous_selected:
                selected_row = row_idx

        self.blockSignals(False)
        self.setUpdatesEnabled(True)
        return selected_row

    def _append_row(self, jar_path: str, mod_info: dict, all_entries: list):
        img = self.get_image(
            jar_path,
            mod_info.get("icon"),
            mod_info.get("parsed"),
            height=32,
            blur=mod_info.get("icon_blur"),
        )

        row = self.rowCount()
        self.insertRow(row)
        self.setRowHeight(row, 34)

        # Column 0: Enable/Disable checkbox
        check_button = QtWidgets.QCheckBox()
        check_button.setChecked(not jar_path.endswith(".disabled"))
        check_button.setProperty("jar_path", jar_path)
        check_button.clicked.connect(self._on_checkbox_clicked)
        check_button.setFixedSize(16, 32)
        self.setCellWidget(row, 0, check_button)
        self.check_buttons[jar_path] = check_button

        # Column 1: Icon
        if img:
            image_label = QtWidgets.QLabel()
            image_label.setPixmap(img)
            image_label.setAlignment(ALIGN_LEFT_VCENTER)
            self.setCellWidget(row, 1, image_label)

        # Column 2 & 3: Name & Version
        self.setItem(row, 2, self._make_text_item(mod_info.get("name", "")))
        self.setItem(row, 3, self._make_text_item(mod_info.get("version", "")))

        # Column 4: Deduplicated loaders
        loaders_text = self._format_loaders_text(all_entries)
        parsed_item = QtWidgets.QTableWidgetItem(loaders_text)
        parsed_item.setTextAlignment(ALIGN_LEFT_VCENTER)
        self.setItem(row, 4, parsed_item)

        # Column 5: File name (or relative path when scanning subfolders)
        file_item = QtWidgets.QTableWidgetItem(self._format_file_label(jar_path, mod_info["file"]))
        file_item.setData(USER_ROLE, jar_path)
        file_item.setTextAlignment(ALIGN_LEFT_VCENTER)
        self.setItem(row, 5, file_item)
        self.file_labels[jar_path] = file_item

    def apply_filter(self, query: str, jarfiles: dict, last_selected: str = None):
        """Hide rows not matching query; return (visible_count, selected_was_hidden)."""
        clean_query = query.strip().lower()
        visible_count = 0
        selected_hidden = False

        for row in range(self.rowCount()):
            jar_path = self.get_jar_path_from_row(row)
            if not jar_path or jar_path not in jarfiles:
                self.setRowHidden(row, True)
                continue

            if not clean_query:
                matches = True
            else:
                entries = jarfiles[jar_path]
                tokens = [entries[0].get("file", "")]
                for entry in entries:
                    raw_src = entry.get("parsed", "")
                    tokens.extend(
                        [
                            ui_utils.strip_mc_colors(entry.get("name", "")),
                            ui_utils.strip_mc_colors(entry.get("version", "")),
                            ui_utils.strip_mc_colors(entry.get("author", "")),
                            raw_src,
                            ui_utils.get_loader_display_name(
                                raw_src,
                                friendly=True,
                                custom_friendly=entry.get("loader_name", ""),
                            ),
                        ]
                    )
                matches = clean_query in " ".join(tokens).lower()

            self.setRowHidden(row, not matches)
            if matches:
                visible_count += 1
            elif jar_path == last_selected:
                selected_hidden = True

        return visible_count, selected_hidden

    def get_jar_path_from_row(self, row: int):
        file_item = self.item(row, 5)
        return file_item.data(USER_ROLE) if file_item else None

    def update_mod_path(self, old_path: str, new_path: str):
        """Update checkbox property and filename cell after a .disabled rename."""
        cb = self.check_buttons.pop(old_path, None)
        if cb:
            cb.setProperty("jar_path", new_path)
            cb.setChecked(not new_path.endswith(".disabled"))
            self.check_buttons[new_path] = cb

        file_item = self.file_labels.pop(old_path, None)
        if file_item:
            file_item.setText(self._format_file_label(new_path))
            file_item.setData(USER_ROLE, new_path)
            self.file_labels[new_path] = file_item

    def set_checkbox_checked(self, jar_path: str, checked: bool):
        cb = self.check_buttons.get(jar_path)
        if cb:
            cb.setChecked(checked)

    def _on_checkbox_clicked(self, _checked=False):
        check_button = self.sender()
        if not isinstance(check_button, QtWidgets.QCheckBox):
            return
        jar_path = check_button.property("jar_path")
        if jar_path:
            self.mod_toggle_requested.emit(jar_path)

    def _handle_row_click(self, item):
        jar_path = self.get_jar_path_from_row(item.row())
        self.mod_selected.emit(jar_path or "")

    def _handle_keyboard_selection(self, current_row, _current_col, _prev_row, _prev_col):
        if current_row >= 0 and not self.isRowHidden(current_row):
            jar_path = self.get_jar_path_from_row(current_row)
            if jar_path:
                self.mod_selected.emit(jar_path)
                return
        self.mod_selected.emit("")
