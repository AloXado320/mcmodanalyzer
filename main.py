import os
import sys

from mod_parser import ModParser, HAS_TOML, HAS_YAML
import view_utils

# Try importing PySide6 first, fall back to PySide2
try:
    from PySide6 import QtWidgets, QtCore, QtGui
    QAction = QtGui.QAction
    print("Using PySide6")
except ImportError:
    from PySide2 import QtWidgets, QtCore, QtGui
    QAction = QtWidgets.QAction
    print("Using PySide2")


HTML_ROLE = QtCore.Qt.UserRole + 10
MAX_RECENT_FOLDERS = 10
SETTINGS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.ini")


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

        text_rect = style.subElementRect(QtWidgets.QStyle.SE_ItemViewItemText, opt, opt.widget)
        if not text_rect.isValid() or text_rect.width() <= 0:
            text_rect = QtCore.QRect(opt.rect)

        text_margin = style.pixelMetric(QtWidgets.QStyle.PM_FocusFrameHMargin, opt, opt.widget) + 1
        text_rect = text_rect.adjusted(text_margin, 0, -text_margin, 0)

        opt.text = ""
        style.drawControl(QtWidgets.QStyle.CE_ItemViewItem, opt, painter, opt.widget)

        doc = QtGui.QTextDocument()
        doc.setDocumentMargin(0)
        doc.setDefaultFont(opt.font)
        doc.setTextWidth(max(1, text_rect.width()))

        color_role = (
            QtGui.QPalette.HighlightedText
            if (opt.state & QtWidgets.QStyle.State_Selected)
            else QtGui.QPalette.Text
        )
        default_color = opt.palette.color(color_role).name()
        doc.setDefaultStyleSheet(f"body {{ color: {default_color}; margin: 0; padding: 0; }}")
        doc.setHtml(f"<body>{html_text}</body>")

        painter.save()
        painter.setClipRect(text_rect)
        y_offset = text_rect.top() + (text_rect.height() - doc.size().height()) / 2.0
        painter.translate(QtCore.QPointF(text_rect.left(), max(float(text_rect.top()), y_offset)))
        doc.drawContents(painter, QtCore.QRectF(0, 0, text_rect.width(), text_rect.height()))
        painter.restore()


class ScanWorker(QtCore.QThread):
    """Parses JAR files in a background thread (returns raw bytes, never QPixmap)."""

    progress = QtCore.Signal(int, int)
    finished_scan = QtCore.Signal(dict, dict, bool)  # results, mtimes, is_full_scan

    def __init__(self, jar_paths: list, jar_in_jar: bool, is_full_scan: bool, parent=None):
        super().__init__(parent)
        self.jar_paths = jar_paths
        self.jar_in_jar = jar_in_jar
        self.is_full_scan = is_full_scan

    def run(self):
        parser = ModParser(jar_in_jar=self.jar_in_jar)
        results = {}
        mtimes = {}
        total = len(self.jar_paths)

        for index, jar_path in enumerate(self.jar_paths, start=1):
            if self.isInterruptionRequested():
                return

            try:
                mtimes[jar_path] = os.path.getmtime(jar_path)
            except OSError:
                continue

            mod_info_list = parser.parse_file(jar_path)
            if mod_info_list:
                results[jar_path] = mod_info_list

            self.progress.emit(index, total)

        if not self.isInterruptionRequested():
            self.finished_scan.emit(results, mtimes, self.is_full_scan)


class MenuBar(QtWidgets.QMenuBar):
    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent
        self.initUI()

    def initUI(self):
        # File Menu
        fileMenu = self.addMenu("File")
        scanFolderAction = QAction("Scan Folder", self)
        scanFolderAction.triggered.connect(self.parent.choose_folder)
        fileMenu.addAction(scanFolderAction)

        self.recentFoldersMenu = fileMenu.addMenu("Recent Folders")
        self.update_recent_folders(self.parent.recent_folders)

        fileMenu.addSeparator()

        self.openFolderAction = QAction("Open Folder", self)
        self.openFolderAction.triggered.connect(self.parent.open_folder)
        self.openFolderAction.setEnabled(False)
        fileMenu.addAction(self.openFolderAction)

        self.rescanAction = QAction("Rescan", self)
        self.rescanAction.triggered.connect(self.parent.analyze_jars)
        self.rescanAction.setEnabled(False)
        fileMenu.addAction(self.rescanAction)

        # Config Menu (all options default to False on first launch)
        configMenu = self.addMenu("Config")
        enableFilenameNamesAction = QAction("Enable filename names", self, checkable=True)
        enableFilenameNamesAction.setChecked(self.parent.enable_filename_names)
        enableFilenameNamesAction.triggered.connect(self.parent.toggle_enable_filename_names)
        configMenu.addAction(enableFilenameNamesAction)

        disableDefiniteOrderAction = QAction("Disable definite name order", self, checkable=True)
        disableDefiniteOrderAction.setChecked(self.parent.disable_definite_name_order)
        disableDefiniteOrderAction.triggered.connect(self.parent.toggle_disable_definite_name_order)
        configMenu.addAction(disableDefiniteOrderAction)

        disableImgWLimitAction = QAction("Disable image weight limit", self, checkable=True)
        disableImgWLimitAction.setChecked(self.parent.disable_img_w_limit)
        disableImgWLimitAction.triggered.connect(self.parent.toggle_disable_img_w_limit)
        configMenu.addAction(disableImgWLimitAction)

        enableColoredTextAction = QAction("Enable colored text", self, checkable=True)
        enableColoredTextAction.setChecked(self.parent.enable_colored_text)
        enableColoredTextAction.triggered.connect(self.parent.toggle_enable_colored_text)
        configMenu.addAction(enableColoredTextAction)

        enableCreditsAction = QAction("Enable Credits/Contributors", self, checkable=True)
        enableCreditsAction.setChecked(self.parent.enable_credits_contributors)
        enableCreditsAction.triggered.connect(self.parent.toggle_enable_credits_contributors)
        configMenu.addAction(enableCreditsAction)

        jarInJarAction = QAction("Detect JAR-in-JAR entries", self, checkable=True)
        jarInJarAction.setChecked(self.parent.jar_in_jar)
        jarInJarAction.triggered.connect(self.parent.toggle_jar_in_jar)
        configMenu.addAction(jarInJarAction)

    def update_recent_folders(self, folders: list):
        self.recentFoldersMenu.clear()
        if not folders:
            empty_action = QAction("(Empty)", self)
            empty_action.setEnabled(False)
            self.recentFoldersMenu.addAction(empty_action)
            return

        for idx, folder in enumerate(folders[:MAX_RECENT_FOLDERS], start=1):
            action = QAction(f"{idx}. {folder}", self)
            action.triggered.connect(
                lambda _checked=False, path=folder: self.parent.open_recent_folder(path)
            )
            self.recentFoldersMenu.addAction(action)

        self.recentFoldersMenu.addSeparator()
        clear_action = QAction("Clear Recent Folders", self)
        clear_action.triggered.connect(self.parent.clear_recent_folders)
        self.recentFoldersMenu.addAction(clear_action)


class ModAnalyzer(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QtCore.QSettings(SETTINGS_PATH, QtCore.QSettings.IniFormat)

        # Load persisted config options (all default to False on first launch)
        self.folder_path = ""
        self.enable_filename_names = self._read_bool_setting("config/enable_filename_names", False)
        self.disable_definite_name_order = self._read_bool_setting("config/disable_definite_name_order", False)
        self.disable_img_w_limit = self._read_bool_setting("config/disable_img_w_limit", False)
        self.enable_colored_text = self._read_bool_setting("config/enable_colored_text", False)
        self.enable_credits_contributors = self._read_bool_setting("config/enable_credits_contributors", False)
        self.jar_in_jar = self._read_bool_setting("config/jar_in_jar", False)
        self.recent_folders = self._load_recent_folders()

        self.check_buttons = {}
        self.file_labels = {}
        self.jarfiles = {}
        self.file_mtimes = {}
        self.last_selected_mod = None
        self.image_cache = {}
        self.detail_tabs = []
        self.scan_worker = None
        self._pending_sync = False

        # Native OS directory watcher (zero polling) + debounce timer
        self.fs_watcher = QtCore.QFileSystemWatcher(self)
        self.fs_watcher.directoryChanged.connect(self.on_directory_changed)

        self.watch_debounce = QtCore.QTimer(self)
        self.watch_debounce.setSingleShot(True)
        self.watch_debounce.setInterval(300)
        self.watch_debounce.timeout.connect(self.sync_folder_changes)

        self.menu_bar = MenuBar(self)
        self.setMenuBar(self.menu_bar)
        self.initUI()

    # ------------------------------------------------------------------
    # QSettings (INI) helpers: config toggles + recent folders list
    # ------------------------------------------------------------------
    def _read_bool_setting(self, key: str, default: bool) -> bool:
        val = self.settings.value(key, default)
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.strip().lower() in ("true", "1", "yes", "on")
        return bool(val)

    def _load_recent_folders(self) -> list:
        folders = []
        count = self.settings.beginReadArray("recent_folders")
        for i in range(min(count, MAX_RECENT_FOLDERS)):
            self.settings.setArrayIndex(i)
            path = str(self.settings.value("path", "") or "").strip()
            if path:
                folders.append(path)
        self.settings.endArray()
        return folders

    def _save_recent_folders(self):
        self.settings.remove("recent_folders")
        self.settings.beginWriteArray("recent_folders", len(self.recent_folders))
        for i, path in enumerate(self.recent_folders[:MAX_RECENT_FOLDERS]):
            self.settings.setArrayIndex(i)
            self.settings.setValue("path", path)
        self.settings.endArray()
        self.settings.sync()

    def _add_recent_folder(self, folder: str):
        normalized = os.path.normpath(folder)
        norm_key = os.path.normcase(normalized)
        self.recent_folders = [
            p for p in self.recent_folders if os.path.normcase(os.path.normpath(p)) != norm_key
        ]
        self.recent_folders.insert(0, normalized)
        self.recent_folders = self.recent_folders[:MAX_RECENT_FOLDERS]
        self._save_recent_folders()
        self.menu_bar.update_recent_folders(self.recent_folders)

    def clear_recent_folders(self):
        self.recent_folders.clear()
        self._save_recent_folders()
        self.menu_bar.update_recent_folders(self.recent_folders)

    def save_config_settings(self):
        self.settings.setValue("config/enable_filename_names", self.enable_filename_names)
        self.settings.setValue("config/disable_definite_name_order", self.disable_definite_name_order)
        self.settings.setValue("config/disable_img_w_limit", self.disable_img_w_limit)
        self.settings.setValue("config/enable_colored_text", self.enable_colored_text)
        self.settings.setValue("config/enable_credits_contributors", self.enable_credits_contributors)
        self.settings.setValue("config/jar_in_jar", self.jar_in_jar)
        self.settings.sync()

    # ------------------------------------------------------------------
    # UI setup
    # ------------------------------------------------------------------
    def initUI(self):
        self.setWindowTitle("MC Mod Analyzer")
        self.setGeometry(100, 100, 880, 660)

        self.main_layout = QtWidgets.QVBoxLayout()
        self.main_layout.setContentsMargins(8, 8, 8, 8)
        self.main_layout.setSpacing(6)
        self.central_widget = QtWidgets.QWidget()
        self.central_widget.setLayout(self.main_layout)
        self.setCentralWidget(self.central_widget)

        # Top file count & status label
        self.file_count_label = QtWidgets.QLabel()
        self.file_count_label.setAlignment(QtCore.Qt.AlignLeft)
        font = self.file_count_label.font()
        font.setPointSize(11)
        font.setBold(True)
        self.file_count_label.setFont(font)
        self.file_count_label.hide()
        self.main_layout.addWidget(self.file_count_label)

        # Mod list table
        self.table_widget = QtWidgets.QTableWidget()
        self.table_widget.setColumnCount(6)
        self.table_widget.setHorizontalHeaderLabels(["", "Image", "Name", "Version", "Loaders", "File"])
        self.table_widget.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Interactive)
        self.table_widget.horizontalHeader().setStretchLastSection(True)
        self.table_widget.verticalHeader().setVisible(False)
        self.table_widget.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table_widget.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table_widget.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Fixed)
        self.table_widget.setColumnWidth(0, 22)
        self.table_widget.setColumnWidth(1, 128)

        # Use RichTextDelegate for Name and Version columns so colored text matches native alignment
        self.rich_delegate = RichTextDelegate(self.table_widget)
        self.table_widget.setItemDelegateForColumn(2, self.rich_delegate)
        self.table_widget.setItemDelegateForColumn(3, self.rich_delegate)

        self.table_widget.itemClicked.connect(self.handle_row_click)
        self.table_widget.currentCellChanged.connect(self.handle_keyboard_selection)
        self.main_layout.addWidget(self.table_widget, stretch=1)

        # Persistent bottom detail panel
        self.detail_frame = QtWidgets.QFrame()
        self.detail_frame.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.detail_layout = QtWidgets.QVBoxLayout(self.detail_frame)
        self.detail_layout.setContentsMargins(6, 6, 6, 6)

        self.tab_widget = QtWidgets.QTabWidget()
        self.tab_widget.setTabPosition(QtWidgets.QTabWidget.South)
        self.tab_widget.currentChanged.connect(self.on_tab_changed)
        self.detail_layout.addWidget(self.tab_widget)

        self.detail_frame.setMinimumHeight(90)
        self.detail_frame.hide()
        self.main_layout.addWidget(self.detail_frame)

        # Prism-style bottom filter bar ("Filter:" label + empty input)
        search_layout = QtWidgets.QHBoxLayout()
        search_layout.setContentsMargins(0, 0, 0, 0)
        search_layout.setSpacing(6)

        filter_label = QtWidgets.QLabel("Filter:")
        search_layout.addWidget(filter_label)

        self.search_input = QtWidgets.QLineEdit()
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self.apply_search_filter)
        search_layout.addWidget(self.search_input)

        self.main_layout.addLayout(search_layout)

        # Bottom action buttons (left: Scan Folder, Open Folder | right: Rescan, Close)
        buttons_layout = QtWidgets.QHBoxLayout()
        buttons_layout.setContentsMargins(0, 0, 0, 0)
        buttons_layout.setSpacing(6)

        self.scan_folder_btn = QtWidgets.QPushButton("Scan Folder")
        self.scan_folder_btn.clicked.connect(self.choose_folder)
        buttons_layout.addWidget(self.scan_folder_btn)

        self.open_folder_btn = QtWidgets.QPushButton("Open Folder")
        self.open_folder_btn.setEnabled(False)
        self.open_folder_btn.clicked.connect(self.open_folder)
        buttons_layout.addWidget(self.open_folder_btn)

        buttons_layout.addStretch()

        self.rescan_btn = QtWidgets.QPushButton("Rescan")
        self.rescan_btn.setEnabled(False)
        self.rescan_btn.clicked.connect(self.analyze_jars)
        buttons_layout.addWidget(self.rescan_btn)

        self.close_btn = QtWidgets.QPushButton("Close")
        self.close_btn.clicked.connect(self.close)
        buttons_layout.addWidget(self.close_btn)

        self.main_layout.addLayout(buttons_layout)

    # ------------------------------------------------------------------
    # Folder selection & live filesystem watching
    # ------------------------------------------------------------------
    def choose_folder(self):
        start_dir = self.folder_path if os.path.isdir(self.folder_path) else ""
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Select Folder", start_dir)
        if folder:
            self.open_target_folder(folder)

    def open_recent_folder(self, folder: str):
        if os.path.isdir(folder):
            self.open_target_folder(folder)
        else:
            QtWidgets.QMessageBox.warning(
                self,
                "Folder Not Found",
                f"The folder no longer exists:\n{folder}",
            )
            norm_key = os.path.normcase(os.path.normpath(folder))
            self.recent_folders = [
                p for p in self.recent_folders if os.path.normcase(os.path.normpath(p)) != norm_key
            ]
            self._save_recent_folders()
            self.menu_bar.update_recent_folders(self.recent_folders)

    def open_target_folder(self, folder: str):
        self.set_watched_folder(folder)
        self.menu_bar.openFolderAction.setEnabled(True)
        self.menu_bar.rescanAction.setEnabled(True)
        self.open_folder_btn.setEnabled(True)
        self.rescan_btn.setEnabled(True)
        self._add_recent_folder(folder)
        self.analyze_jars()

    def set_watched_folder(self, folder: str):
        watched = self.fs_watcher.directories()
        if watched:
            self.fs_watcher.removePaths(watched)
        self.folder_path = folder
        if folder and os.path.isdir(folder):
            self.fs_watcher.addPath(folder)

    def open_folder(self):
        if self.folder_path:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(self.folder_path))

    def on_directory_changed(self, _path: str):
        self.watch_debounce.start()

    def _list_disk_files(self) -> dict:
        disk_files = {}
        if not self.folder_path or not os.path.isdir(self.folder_path):
            return disk_files
        try:
            for filename in os.listdir(self.folder_path):
                if not ModParser.is_supported_file(filename):
                    continue
                full_path = os.path.join(self.folder_path, filename)
                if os.path.isfile(full_path):
                    try:
                        disk_files[full_path] = os.path.getmtime(full_path)
                    except OSError:
                        pass
        except OSError:
            pass
        return disk_files

    def sync_folder_changes(self):
        if not self.folder_path:
            return
        if self.scan_worker and self.scan_worker.isRunning():
            self._pending_sync = True
            return

        disk_files = self._list_disk_files()
        current_paths = set(self.jarfiles.keys())
        disk_paths = set(disk_files.keys())

        removed = current_paths - disk_paths
        added_or_modified = [
            path for path in disk_paths
            if path not in current_paths or self.file_mtimes.get(path) != disk_files[path]
        ]

        if not removed and not added_or_modified:
            return

        for path in removed:
            self.jarfiles.pop(path, None)
            self.file_mtimes.pop(path, None)
            if self.last_selected_mod == path:
                self.reset_selected_mod()

        if added_or_modified:
            self._start_scan_worker(added_or_modified, is_full_scan=False)
        else:
            self.rebuild_table()

    # ------------------------------------------------------------------
    # Config toggles (persisted immediately to settings.ini)
    # ------------------------------------------------------------------
    def toggle_enable_filename_names(self):
        self.enable_filename_names = not self.enable_filename_names
        self.save_config_settings()
        if self.jarfiles:
            self.rebuild_table()

    def toggle_disable_definite_name_order(self):
        self.disable_definite_name_order = not self.disable_definite_name_order
        self.save_config_settings()
        if self.jarfiles:
            self.rebuild_table()

    def toggle_disable_img_w_limit(self):
        self.disable_img_w_limit = not self.disable_img_w_limit
        self.save_config_settings()
        if self.jarfiles:
            self.rebuild_table()

    def toggle_enable_colored_text(self):
        self.enable_colored_text = not self.enable_colored_text
        self.save_config_settings()
        if self.jarfiles:
            self.rebuild_table()

    def toggle_enable_credits_contributors(self):
        self.enable_credits_contributors = not self.enable_credits_contributors
        self.save_config_settings()
        if self.last_selected_mod and self.detail_frame.isVisible():
            self.update_detail_view()

    def toggle_jar_in_jar(self):
        self.jar_in_jar = not self.jar_in_jar
        self.save_config_settings()
        if self.folder_path:
            self.analyze_jars()

    # ------------------------------------------------------------------
    # Background scanning (QThread)
    # ------------------------------------------------------------------
    def stop_active_worker(self):
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_worker.requestInterruption()
            self.scan_worker.wait()
        self.scan_worker = None

    def analyze_jars(self):
        if not self.folder_path:
            return
        self.stop_active_worker()
        self.reset_selected_mod()
        self.jarfiles.clear()
        self.file_mtimes.clear()
        self.image_cache.clear()
        self.table_widget.setRowCount(0)

        disk_files = self._list_disk_files()
        jar_paths = list(disk_files.keys())

        if not jar_paths:
            self.file_count_label.show()
            self.update_display()
            return

        self.file_count_label.show()
        self.file_count_label.setText(f"Scanning 0 / {len(jar_paths)}...")
        self._start_scan_worker(jar_paths, is_full_scan=True)

    def _start_scan_worker(self, jar_paths: list, is_full_scan: bool):
        self.scan_worker = ScanWorker(
            jar_paths=jar_paths,
            jar_in_jar=self.jar_in_jar,
            is_full_scan=is_full_scan,
            parent=self,
        )
        self.scan_worker.progress.connect(self.on_scan_progress)
        self.scan_worker.finished_scan.connect(self.on_scan_finished)
        self.scan_worker.start()

    def on_scan_progress(self, current: int, total: int):
        self.file_count_label.setText(f"Scanning {current} / {total}...")

    def on_scan_finished(self, results: dict, mtimes: dict, _is_full_scan: bool):
        for jar_path, mod_info_list in results.items():
            self.jarfiles[jar_path] = mod_info_list
            self.file_mtimes[jar_path] = mtimes.get(jar_path, 0)

            for mod_info in mod_info_list:
                icon_data = mod_info.get("icon_data")
                icon_name = mod_info.get("icon")
                if icon_data and icon_name:
                    cache_key = self._make_cache_key(jar_path, icon_name, mod_info.get("parsed", ""))
                    if cache_key not in self.image_cache:
                        pixmap = self.bytes_to_pixmap(icon_data)
                        if pixmap:
                            self.image_cache[cache_key] = pixmap

        self.scan_worker = None
        self.rebuild_table()

        if self._pending_sync:
            self._pending_sync = False
            self.sync_folder_changes()

    # ------------------------------------------------------------------
    # Grouping helper & table rendering
    # ------------------------------------------------------------------
    @staticmethod
    def _group_entries_by_source(entries: list) -> list:
        grouped = []
        index_map = {}
        for mod_info in entries:
            src = mod_info.get("parsed", "")
            if src not in index_map:
                index_map[src] = len(grouped)
                grouped.append((src, [mod_info]))
            else:
                grouped[index_map[src]][1].append(mod_info)
        return grouped

    def rebuild_table(self):
        previous_selected = self.last_selected_mod

        self.table_widget.setUpdatesEnabled(False)
        self.table_widget.blockSignals(True)
        self.table_widget.setRowCount(0)
        self.check_buttons.clear()
        self.file_labels.clear()

        mod_entries = [(jar_path, entries[0]) for jar_path, entries in self.jarfiles.items() if entries]
        mod_entries.sort(
            key=lambda item: view_utils.get_sort_name(
                item[1].get("name", ""), self.disable_definite_name_order
            )
        )

        selected_row = -1
        for row_idx, (jar_path, primary_info) in enumerate(mod_entries):
            self.display_info(jar_path, primary_info)
            if jar_path == previous_selected:
                selected_row = row_idx

        self.table_widget.blockSignals(False)
        self.table_widget.setUpdatesEnabled(True)

        self.apply_search_filter()

        if selected_row >= 0 and not self.table_widget.isRowHidden(selected_row):
            self.table_widget.selectRow(selected_row)
            self.update_detail_view()
        elif previous_selected not in self.jarfiles:
            self.reset_selected_mod()

    def apply_search_filter(self, _text=None):
        query = self.search_input.text().strip().lower()
        visible_count = 0
        selected_hidden = False

        for row in range(self.table_widget.rowCount()):
            jar_path = self.get_jar_path_from_row(row)
            if not jar_path or jar_path not in self.jarfiles:
                self.table_widget.setRowHidden(row, True)
                continue

            if not query:
                matches = True
            else:
                entries = self.jarfiles[jar_path]
                tokens = [entries[0].get("file", "")]
                for entry in entries:
                    raw_src = entry.get("parsed", "")
                    tokens.extend(
                        [
                            view_utils.strip_mc_colors(entry.get("name", "")),
                            view_utils.strip_mc_colors(entry.get("version", "")),
                            view_utils.strip_mc_colors(entry.get("author", "")),
                            raw_src,
                            view_utils.get_loader_display_name(raw_src, friendly=True),
                        ]
                    )
                matches = query in " ".join(tokens).lower()

            self.table_widget.setRowHidden(row, not matches)
            if matches:
                visible_count += 1
            elif jar_path == self.last_selected_mod:
                selected_hidden = True

        if selected_hidden:
            self.reset_selected_mod()

        self.update_display(visible_count=visible_count if query else None)

    @staticmethod
    def _make_cache_key(jar_path: str, icon_file: str, parsed_file: str):
        base_path = jar_path[:-9] if jar_path.endswith(".disabled") else jar_path
        return (base_path, icon_file, parsed_file)

    @staticmethod
    def bytes_to_pixmap(img_data: bytes):
        qimage = QtGui.QImage()
        if not qimage.loadFromData(img_data):
            return None
        return QtGui.QPixmap.fromImage(qimage)

    def reset_selected_mod(self):
        self.last_selected_mod = None
        self.detail_frame.hide()

    def update_display(self, visible_count=None):
        total_count = len(self.jarfiles)
        enabled_count = sum(1 for p in self.jarfiles if not p.endswith(".disabled"))
        disabled_count = total_count - enabled_count

        missing_libs = []
        if not HAS_TOML:
            missing_libs.append("TOML disabled")
        if not HAS_YAML:
            missing_libs.append("YAML disabled")
        suffix = f"  [{', '.join(missing_libs)}]" if missing_libs else ""

        prefix = f"Showing: {visible_count} / " if visible_count is not None else ""
        self.file_count_label.setText(
            f"{prefix}Total: {total_count} | Enabled: {enabled_count} | Disabled: {disabled_count}{suffix}"
        )

    def _make_text_item(self, raw_text: str) -> QtWidgets.QTableWidgetItem:
        clean_text = view_utils.strip_mc_colors(raw_text)
        item = QtWidgets.QTableWidgetItem(clean_text)
        item.setTextAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        if self.enable_colored_text and view_utils.has_mc_colors(raw_text):
            item.setData(HTML_ROLE, view_utils.mc_colors_to_html(raw_text))
        return item

    def display_info(self, jar_path: str, mod_info: dict):
        img = self.get_cached_image(jar_path, mod_info.get("icon"), mod_info.get("parsed"), height=32)

        row = self.table_widget.rowCount()
        self.table_widget.insertRow(row)
        self.table_widget.setRowHeight(row, 34)

        # Column 0: Enable/Disable checkbox
        check_button = QtWidgets.QCheckBox()
        check_button.setChecked(not jar_path.endswith(".disabled"))
        check_button.setProperty("jar_path", jar_path)
        check_button.clicked.connect(self.on_checkbox_clicked)
        check_button.setFixedSize(16, 32)
        self.table_widget.setCellWidget(row, 0, check_button)
        self.check_buttons[jar_path] = check_button

        # Column 1: Icon
        if img:
            image_label = QtWidgets.QLabel()
            image_label.setPixmap(img)
            image_label.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
            self.table_widget.setCellWidget(row, 1, image_label)

        # Column 2 & 3: Name & Version
        self.table_widget.setItem(row, 2, self._make_text_item(mod_info.get("name", "")))
        self.table_widget.setItem(row, 3, self._make_text_item(mod_info.get("version", "")))

        # Column 4: Deduplicated loaders (friendly by default unless Enable filename names is checked)
        friendly = not self.enable_filename_names
        grouped = self._group_entries_by_source(self.jarfiles[jar_path])
        loader_labels = []
        for src, group_entries in grouped:
            label = view_utils.get_loader_display_name(src, friendly=friendly)
            if len(group_entries) > 1:
                label = f"{label} ({len(group_entries)})"
            loader_labels.append(label)

        nested_count = len(self.jarfiles[jar_path][0].get("nested_mods", []))
        loaders_text = ", ".join(loader_labels)
        if nested_count:
            loaders_text += f" (+{nested_count} JiJ)"
        parsed_item = QtWidgets.QTableWidgetItem(loaders_text)
        parsed_item.setTextAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        self.table_widget.setItem(row, 4, parsed_item)

        # Column 5: File name (stores exact jar_path in UserRole)
        file_item = QtWidgets.QTableWidgetItem(mod_info["file"])
        file_item.setData(QtCore.Qt.UserRole, jar_path)
        file_item.setTextAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        self.table_widget.setItem(row, 5, file_item)
        self.file_labels[jar_path] = file_item

    def get_jar_path_from_row(self, row: int):
        file_item = self.table_widget.item(row, 5)
        return file_item.data(QtCore.Qt.UserRole) if file_item else None

    def handle_row_click(self, item):
        jar_path = self.get_jar_path_from_row(item.row())
        if jar_path:
            self.select_mod(jar_path)
        else:
            self.reset_selected_mod()

    def handle_keyboard_selection(self, current_row, _current_col, _prev_row, _prev_col):
        if current_row >= 0 and not self.table_widget.isRowHidden(current_row):
            jar_path = self.get_jar_path_from_row(current_row)
            if jar_path:
                self.select_mod(jar_path)
                return
        self.reset_selected_mod()

    def select_mod(self, jar_path: str):
        if self.last_selected_mod == jar_path and self.detail_frame.isVisible():
            return
        self.last_selected_mod = jar_path
        self.update_detail_view()

    # ------------------------------------------------------------------
    # Persistent detail panel
    # ------------------------------------------------------------------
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
        submod_combo.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        submod_layout.addWidget(submod_label)
        submod_layout.addWidget(submod_combo)
        submod_bar.hide()
        outer_layout.addWidget(submod_bar)

        content_layout = QtWidgets.QHBoxLayout()
        content_layout.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop)
        content_layout.setSpacing(10)

        icon_label = QtWidgets.QLabel()
        icon_label.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop)
        content_layout.addWidget(icon_label)

        details_browser = QtWidgets.QTextBrowser()
        details_browser.setOpenExternalLinks(True)
        details_browser.setReadOnly(True)
        details_browser.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding
        )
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
        enable_colors = self.enable_colored_text
        html_parts = []

        raw_name = mod_info.get("name", "")
        url = mod_info.get("url", "")
        name_html = view_utils.format_display_html(
            raw_name, enable_colors=enable_colors, linkify=(not bool(url))
        )
        author_raw = mod_info.get("author", "")

        if url:
            link_style = "text-decoration: underline;"
            if not (enable_colors and view_utils.has_mc_colors(raw_name)):
                link_style += " color: #4ea1ff;"
            name_text = f'<a href="{url}" style="{link_style}">{name_html}</a>'
        else:
            name_text = name_html

        version_text = ""
        if include_version and mod_info.get("version"):
            ver_html = view_utils.format_display_html(mod_info["version"], enable_colors=enable_colors)
            version_text = f" <span style='color: gray;'>({ver_html})</span>"

        author_text = ""
        if author_raw:
            author_html = view_utils.format_display_html(
                author_raw, enable_colors=enable_colors, linkify=True
            )
            author_text = f" by {author_html}"

        html_parts.append(
            f"<div style='font-size: 14px; margin-bottom: 8px;'>{name_text}{version_text}{author_text}</div>"
        )

        if mod_info.get("description"):
            desc_clean = mod_info["description"].strip()
            if desc_clean:
                desc_html = view_utils.format_display_html(
                    desc_clean,
                    enable_colors=enable_colors,
                    preserve_newlines=True,
                    linkify=True,
                )
                html_parts.append(f"<div style='margin-bottom: 8px;'>{desc_html}</div>")

        if self.enable_credits_contributors:
            if mod_info.get("credits"):
                credits_clean = mod_info["credits"].strip()
                if credits_clean:
                    credits_html = view_utils.format_display_html(
                        credits_clean,
                        enable_colors=enable_colors,
                        preserve_newlines=True,
                        linkify=True,
                    )
                    html_parts.append(f"<div style='margin-bottom: 8px;'><b>Credits:</b> {credits_html}</div>")

            if mod_info.get("contributors"):
                contrib_clean = mod_info["contributors"].strip()
                if contrib_clean:
                    contrib_html = view_utils.format_display_html(
                        contrib_clean,
                        enable_colors=enable_colors,
                        preserve_newlines=True,
                        linkify=True,
                    )
                    html_parts.append(
                        f"<div style='margin-bottom: 8px;'><b>Contributors:</b> {contrib_html}</div>"
                    )

        if mod_info.get("license"):
            lic_html = view_utils.format_display_html(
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
        enable_colors = self.enable_colored_text
        friendly = not self.enable_filename_names
        rows = []
        for mod in nested_mods:
            name = view_utils.format_display_html(mod.get("name", "Unknown"), enable_colors=enable_colors)
            version = view_utils.format_display_html(mod.get("version", ""), enable_colors=enable_colors)
            loader = view_utils.get_loader_display_name(mod.get("parsed", ""), friendly=friendly)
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
        img = self.get_cached_image(jar_path, mod_info.get("icon"), mod_info.get("parsed"), height=64)
        if img:
            icon_label.setPixmap(img)
            icon_label.setFixedSize(img.width(), 64)
            icon_label.show()
        else:
            icon_label.clear()
            icon_label.hide()

        browser.setHtml(self._build_mod_html(mod_info, include_version=(len(entries) > 1)))

    def _on_submod_changed(self, tab_info: dict, idx: int):
        if idx < 0:
            return
        self._render_tab_entry(tab_info, idx)
        self.adjust_detail_frame_height()

    def update_detail_view(self):
        if not self.last_selected_mod or self.last_selected_mod not in self.jarfiles:
            self.detail_frame.hide()
            return

        entries = self.jarfiles[self.last_selected_mod]
        grouped = self._group_entries_by_source(entries)
        nested_mods = entries[0].get("nested_mods", [])
        friendly = not self.enable_filename_names

        tabs_payload = []
        for src, group_entries in grouped:
            title = view_utils.get_loader_display_name(src, friendly=friendly)
            if len(group_entries) > 1:
                title = f"{title} ({len(group_entries)})"
            tabs_payload.append((title, group_entries, None))

        if nested_mods:
            tabs_payload.append((f"Embedded JARs ({len(nested_mods)})", None, self._build_jij_html(nested_mods)))

        self.detail_frame.setUpdatesEnabled(False)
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
            tab_info["jar_path"] = self.last_selected_mod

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
                        clean_name = view_utils.strip_mc_colors(mod_entry.get("name", "Unknown"))
                        clean_ver = view_utils.strip_mc_colors(mod_entry.get("version", ""))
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

        if not self.detail_frame.isVisible():
            self.detail_frame.show()

        self.adjust_detail_frame_height()
        self.detail_frame.setUpdatesEnabled(True)
        QtCore.QTimer.singleShot(0, self.adjust_detail_frame_height)

    def on_tab_changed(self, index):
        if index >= 0:
            self.adjust_detail_frame_height()

    def adjust_detail_frame_height(self):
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
        min_height = (125 if icon_label.isVisible() else 90) + extra_height
        target_height = max(min_height, min(doc_height + 65 + extra_height, 340))
        self.detail_frame.setFixedHeight(target_height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "detail_frame") and self.detail_frame.isVisible():
            self.adjust_detail_frame_height()

    def closeEvent(self, event):
        self.stop_active_worker()
        super().closeEvent(event)

    def get_cached_image(self, jar_path, icon_file, parsed_file, height):
        if not icon_file:
            return None
        cache_key = self._make_cache_key(jar_path, icon_file, parsed_file)
        original_pixmap = self.image_cache.get(cache_key)
        if not original_pixmap or original_pixmap.height() == 0:
            return None

        aspect_ratio = original_pixmap.width() / original_pixmap.height()
        new_width = int(height * aspect_ratio)
        if not self.disable_img_w_limit:
            new_width = min(new_width, height * 4)

        mode = (
            QtCore.Qt.FastTransformation
            if original_pixmap.height() < height
            else QtCore.Qt.SmoothTransformation
        )
        return original_pixmap.scaled(new_width, height, QtCore.Qt.KeepAspectRatio, mode)

    # ------------------------------------------------------------------
    # Enable / Disable mod via file extension
    # ------------------------------------------------------------------
    def on_checkbox_clicked(self, _checked=False):
        check_button = self.sender()
        if not isinstance(check_button, QtWidgets.QCheckBox):
            return
        jar_path = check_button.property("jar_path")
        if jar_path:
            self.toggle_file_extension(jar_path, check_button)

    def toggle_file_extension(self, jar_path: str, check_button=None):
        ext_mapping = {
            ".jar": ".jar.disabled",
            ".jar.disabled": ".jar",
            ".zip": ".zip.disabled",
            ".zip.disabled": ".zip",
            ".litemod": ".litemod.disabled",
            ".litemod.disabled": ".litemod",
        }

        new_jar_path = jar_path
        for ext, replacement in ext_mapping.items():
            if jar_path.endswith(ext):
                new_jar_path = jar_path[: -len(ext)] + replacement
                break

        if check_button is None:
            check_button = self.check_buttons.get(jar_path)

        try:
            os.rename(jar_path, new_jar_path)
        except OSError as e:
            print(f"Error renaming file \"{jar_path}\": {e}")
            if check_button:
                check_button.setChecked(not jar_path.endswith(".disabled"))
            return

        # Keep mtime map in sync so QFileSystemWatcher ignores our own rename
        self.file_mtimes.pop(jar_path, None)
        try:
            self.file_mtimes[new_jar_path] = os.path.getmtime(new_jar_path)
        except OSError:
            pass

        if jar_path in self.jarfiles:
            entries = self.jarfiles.pop(jar_path)
            for mod_info in entries:
                mod_info["file"] = os.path.basename(new_jar_path)
            self.jarfiles[new_jar_path] = entries

        stored_cb = self.check_buttons.pop(jar_path, check_button)
        if stored_cb:
            stored_cb.setProperty("jar_path", new_jar_path)
            stored_cb.setChecked(not new_jar_path.endswith(".disabled"))
            self.check_buttons[new_jar_path] = stored_cb

        file_item = self.file_labels.pop(jar_path, None)
        if file_item:
            file_item.setText(os.path.basename(new_jar_path))
            file_item.setData(QtCore.Qt.UserRole, new_jar_path)
            self.file_labels[new_jar_path] = file_item

        if self.last_selected_mod == jar_path:
            self.last_selected_mod = new_jar_path

        query = self.search_input.text().strip()
        if query:
            self.apply_search_filter()
        else:
            self.update_display()


def main():
    app = QtWidgets.QApplication(sys.argv)
    window = ModAnalyzer()
    window.show()
    exec_fn = getattr(app, "exec", None) or app.exec_
    sys.exit(exec_fn())


if __name__ == "__main__":
    main()
