from __future__ import annotations

import os
import subprocess
import sys

from src import parse_file, ui_utils
from src.parse_mod import ModParser
from src.ui_config import AppConfig, MAX_RECENT_FOLDERS
from src.ui_metadata import RawMetadataDialog
from src.ui_panel import ModDetailPanel
from src.ui_qt import QAction, QtCore, QtGui, QtWidgets, exec_obj, qt_enum
from src.ui_table import ModTableWidget


ALIGN_LEFT = qt_enum(QtCore.Qt, "AlignmentFlag", "AlignLeft")
KEEP_ASPECT_RATIO = qt_enum(QtCore.Qt, "AspectRatioMode", "KeepAspectRatio")
FAST_TRANSFORM = qt_enum(QtCore.Qt, "TransformationMode", "FastTransformation")
SMOOTH_TRANSFORM = qt_enum(QtCore.Qt, "TransformationMode", "SmoothTransformation")


class ScanWorker(QtCore.QThread):
    """Parses JAR files in a background thread (returns raw bytes, never QPixmap)."""

    progress = QtCore.Signal(int, int)
    finished_scan = QtCore.Signal(dict, dict, bool)  # results, mtimes, is_full_scan

    def __init__(
        self,
        jar_paths: list,
        jar_in_jar: bool,
        enable_class_parsing: bool,
        is_full_scan: bool,
        parent=None,
    ):
        super().__init__(parent)
        self.jar_paths = jar_paths
        self.jar_in_jar = jar_in_jar
        self.enable_class_parsing = enable_class_parsing
        self.is_full_scan = is_full_scan

    def run(self):
        parser = ModParser(
            jar_in_jar=self.jar_in_jar,
            enable_class_parsing=self.enable_class_parsing,
        )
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
        cfg = self.parent.config

        # File Menu
        fileMenu = self.addMenu("File")
        scanFolderAction = QAction("Scan Folder", self)
        scanFolderAction.triggered.connect(self.parent.choose_folder)
        fileMenu.addAction(scanFolderAction)

        self.recentFoldersMenu = fileMenu.addMenu("Recent Folders")
        self.update_recent_folders(cfg.recent_folders)

        fileMenu.addSeparator()

        self.openFolderAction = QAction("Open Folder", self)
        self.openFolderAction.triggered.connect(self.parent.open_folder)
        self.openFolderAction.setEnabled(False)
        fileMenu.addAction(self.openFolderAction)

        self.rescanAction = QAction("Rescan", self)
        self.rescanAction.triggered.connect(self.parent.analyze_jars)
        self.rescanAction.setEnabled(False)
        fileMenu.addAction(self.rescanAction)

        # Config Menu
        configMenu = self.addMenu("Config")
        enableFilenameNamesAction = QAction("Enable filename names", self, checkable=True)
        enableFilenameNamesAction.setChecked(cfg.enable_filename_names)
        enableFilenameNamesAction.triggered.connect(self.parent.toggle_enable_filename_names)
        configMenu.addAction(enableFilenameNamesAction)

        disableDefiniteOrderAction = QAction("Disable definite name order", self, checkable=True)
        disableDefiniteOrderAction.setChecked(cfg.disable_definite_name_order)
        disableDefiniteOrderAction.triggered.connect(self.parent.toggle_disable_definite_name_order)
        configMenu.addAction(disableDefiniteOrderAction)

        disableImgWLimitAction = QAction("Disable image weight limit", self, checkable=True)
        disableImgWLimitAction.setChecked(cfg.disable_img_w_limit)
        disableImgWLimitAction.triggered.connect(self.parent.toggle_disable_img_w_limit)
        configMenu.addAction(disableImgWLimitAction)

        enableColoredTextAction = QAction("Enable colored text", self, checkable=True)
        enableColoredTextAction.setChecked(cfg.enable_colored_text)
        enableColoredTextAction.triggered.connect(self.parent.toggle_enable_colored_text)
        configMenu.addAction(enableColoredTextAction)

        enableCreditsAction = QAction("Enable Credits/Contributors", self, checkable=True)
        enableCreditsAction.setChecked(cfg.enable_credits_contributors)
        enableCreditsAction.triggered.connect(self.parent.toggle_enable_credits_contributors)
        configMenu.addAction(enableCreditsAction)

        jarInJarAction = QAction("Detect JAR-in-JAR entries", self, checkable=True)
        jarInJarAction.setChecked(cfg.jar_in_jar)
        jarInJarAction.triggered.connect(self.parent.toggle_jar_in_jar)
        configMenu.addAction(jarInJarAction)

        enableClassParsingAction = QAction("Enable class parsing", self, checkable=True)
        enableClassParsingAction.setChecked(cfg.enable_class_parsing)
        enableClassParsingAction.triggered.connect(self.parent.toggle_enable_class_parsing)
        configMenu.addAction(enableClassParsingAction)

        scanSubfoldersAction = QAction("Scan subfolders", self, checkable=True)
        scanSubfoldersAction.setChecked(cfg.scan_subfolders)
        scanSubfoldersAction.triggered.connect(self.parent.toggle_scan_subfolders)
        configMenu.addAction(scanSubfoldersAction)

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
    def __init__(self, config: AppConfig):
        super().__init__()
        self.config = config
        self.folder_path = ""

        self.jarfiles = {}
        self.file_mtimes = {}
        self.last_selected_mod = None
        self.image_cache = {}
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
    # UI setup
    # ------------------------------------------------------------------
    def initUI(self):
        self.setWindowTitle("MC Mod Analyzer")
        self.resize(780, 560)
        self.setMinimumSize(640, 480)
        self.setAcceptDrops(True)

        self.main_layout = QtWidgets.QVBoxLayout()
        self.main_layout.setContentsMargins(8, 8, 8, 8)
        self.main_layout.setSpacing(6)
        self.central_widget = QtWidgets.QWidget()
        self.central_widget.setLayout(self.main_layout)
        self.setCentralWidget(self.central_widget)

        # Top file count & status label
        self.file_count_label = QtWidgets.QLabel()
        self.file_count_label.setAlignment(ALIGN_LEFT)
        font = self.file_count_label.font()
        font.setPointSize(11)
        font.setBold(True)
        self.file_count_label.setFont(font)
        self.file_count_label.hide()
        self.main_layout.addWidget(self.file_count_label)

        # Mod table (src/ui_table.py)
        self.table_widget = ModTableWidget(self.config, self.get_cached_image, self)
        self.table_widget.mod_selected.connect(self.on_mod_selected)
        self.table_widget.mod_toggle_requested.connect(self.toggle_file_extension)
        self.table_widget.sort_changed.connect(self.rebuild_table)
        self.table_widget.context_menu_requested.connect(self.show_table_context_menu)
        self.main_layout.addWidget(self.table_widget, stretch=1)

        # Persistent bottom detail panel (src/ui_panel.py)
        self.detail_panel = ModDetailPanel(self.config, self.get_cached_image, self)
        self.main_layout.addWidget(self.detail_panel)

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
    # Folder selection, recent folders & live filesystem watching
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
            self.config.remove_recent_folder(folder)
            self.menu_bar.update_recent_folders(self.config.recent_folders)

    def clear_recent_folders(self):
        self.config.clear_recent_folders()
        self.menu_bar.update_recent_folders(self.config.recent_folders)

    def open_target_folder(self, folder: str):
        self.set_watched_folder(folder)
        self.menu_bar.openFolderAction.setEnabled(True)
        self.menu_bar.rescanAction.setEnabled(True)
        self.open_folder_btn.setEnabled(True)
        self.rescan_btn.setEnabled(True)
        self.config.add_recent_folder(folder)
        self.menu_bar.update_recent_folders(self.config.recent_folders)
        self.analyze_jars()

    def _collect_watched_dirs(self, root_folder: str) -> list:
        if not root_folder or not os.path.isdir(root_folder):
            return []
        if not self.config.scan_subfolders:
            return [root_folder]

        dirs = []
        for current_root, _subdirs, _files in os.walk(root_folder):
            dirs.append(current_root)
        return dirs
 
    def set_watched_folder(self, folder: str):
        watched = self.fs_watcher.directories()
        if watched:
            self.fs_watcher.removePaths(watched)
        self.folder_path = folder
        dirs_to_watch = self._collect_watched_dirs(folder)
        if dirs_to_watch:
            self.fs_watcher.addPaths(dirs_to_watch)

    def open_folder(self):
        if not self.folder_path or not os.path.isdir(self.folder_path):
            return
        norm_path = os.path.normpath(os.path.abspath(self.folder_path))
        try:
            if sys.platform.startswith("win"):
                os.startfile(norm_path)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", norm_path])
            else:
                subprocess.Popen(["xdg-open", norm_path])
        except OSError:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(norm_path))

    def on_directory_changed(self, _path: str):
        self.watch_debounce.start()

    def _list_disk_files(self) -> dict:
        disk_files = {}
        if not self.folder_path or not os.path.isdir(self.folder_path):
            return disk_files

        try:
            if self.config.scan_subfolders:
                for current_root, _subdirs, files in os.walk(self.folder_path):
                    for filename in files:
                        if not parse_file.is_supported_file(filename):
                            continue
                        full_path = os.path.join(current_root, filename)
                        try:
                            disk_files[full_path] = os.path.getmtime(full_path)
                        except OSError:
                            pass
            else:
                for filename in os.listdir(self.folder_path):
                    if not parse_file.is_supported_file(filename):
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

        # Keep watched subdirectories updated if folders were created or removed
        if self.config.scan_subfolders:
            self.set_watched_folder(self.folder_path)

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
    # Config toggles (persisted immediately via AppConfig)
    # ------------------------------------------------------------------
    def toggle_enable_filename_names(self):
        self.config.enable_filename_names = not self.config.enable_filename_names
        self.config.save_config()
        if self.jarfiles:
            self.rebuild_table()

    def toggle_disable_definite_name_order(self):
        self.config.disable_definite_name_order = not self.config.disable_definite_name_order
        self.config.save_config()
        if self.jarfiles:
            self.rebuild_table()

    def toggle_disable_img_w_limit(self):
        self.config.disable_img_w_limit = not self.config.disable_img_w_limit
        self.config.save_config()
        if self.jarfiles:
            self.rebuild_table()

    def toggle_enable_colored_text(self):
        self.config.enable_colored_text = not self.config.enable_colored_text
        self.config.save_config()
        if self.jarfiles:
            self.rebuild_table()

    def toggle_enable_credits_contributors(self):
        self.config.enable_credits_contributors = not self.config.enable_credits_contributors
        self.config.save_config()
        if self.last_selected_mod and self.detail_panel.isVisible():
            self.detail_panel.show_mod(self.last_selected_mod, self.jarfiles.get(self.last_selected_mod, []))

    def toggle_jar_in_jar(self):
        self.config.jar_in_jar = not self.config.jar_in_jar
        self.config.save_config()
        if self.folder_path:
            self.analyze_jars()

    def toggle_enable_class_parsing(self):
        self.config.enable_class_parsing = not self.config.enable_class_parsing
        self.config.save_config()
        if self.folder_path:
            self.analyze_jars()

    def toggle_scan_subfolders(self):
        self.config.scan_subfolders = not self.config.scan_subfolders
        self.config.save_config()
        if self.folder_path:
            self.set_watched_folder(self.folder_path)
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
        self.table_widget.clear_table()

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
            jar_in_jar=self.config.jar_in_jar,
            enable_class_parsing=self.config.enable_class_parsing,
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
                parsed_src = mod_info.get("parsed", "")
                for key_name, data_key in (("icon", "icon_data"), ("banner", "banner_data")):
                    img_name = mod_info.get(key_name)
                    img_data = mod_info.get(data_key)
                    if img_data and img_name:
                        cache_key = self._make_cache_key(jar_path, img_name, parsed_src)
                        if cache_key not in self.image_cache:
                            pixmap = self.bytes_to_pixmap(img_data)
                            if pixmap:
                                self.image_cache[cache_key] = pixmap

        self.scan_worker = None
        self.rebuild_table()

        if self._pending_sync:
            self._pending_sync = False
            self.sync_folder_changes()

    # ------------------------------------------------------------------
    # Table / Panel coordination
    # ------------------------------------------------------------------
    def rebuild_table(self):
        previous_selected = self.last_selected_mod
        selected_row = self.table_widget.populate(
            self.jarfiles, previous_selected, base_folder=self.folder_path
        )
        self.apply_search_filter()

        if selected_row >= 0 and not self.table_widget.isRowHidden(selected_row):
            self.table_widget.blockSignals(True)
            self.table_widget.selectRow(selected_row)
            self.table_widget.blockSignals(False)
            self.detail_panel.show_mod(previous_selected, self.jarfiles[previous_selected])
        elif previous_selected not in self.jarfiles:
            self.reset_selected_mod()

    def apply_search_filter(self, _text=None):
        query = self.search_input.text().strip()
        visible_count, selected_hidden = self.table_widget.apply_filter(
            query, self.jarfiles, self.last_selected_mod
        )
        if selected_hidden:
            self.reset_selected_mod()

        self.update_display(visible_count=visible_count if query else None)

    def on_mod_selected(self, jar_path: str):
        if not jar_path or jar_path not in self.jarfiles:
            self.reset_selected_mod()
            return
        if self.last_selected_mod == jar_path and self.detail_panel.isVisible():
            return
        self.last_selected_mod = jar_path
        self.detail_panel.show_mod(jar_path, self.jarfiles[jar_path])

    def reset_selected_mod(self):
        self.last_selected_mod = None
        self.detail_panel.clear_panel()

    def update_display(self, visible_count=None):
        total_count = len(self.jarfiles)
        enabled_count = sum(1 for p in self.jarfiles if not p.endswith(".disabled"))
        disabled_count = total_count - enabled_count

        missing_libs = []
        if not parse_file.HAS_TOML:
            missing_libs.append("TOML disabled")
        if not parse_file.HAS_YAML:
            missing_libs.append("YAML disabled")
        suffix = f"  [{', '.join(missing_libs)}]" if missing_libs else ""

        prefix = f"Showing: {visible_count} / " if visible_count is not None else ""
        self.file_count_label.setText(
            f"{prefix}Total: {total_count} | Enabled: {enabled_count} | Disabled: {disabled_count}{suffix}"
        )

    # ------------------------------------------------------------------
    # Image cache & scaling
    # ------------------------------------------------------------------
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

    def get_cached_image(self, jar_path, icon_file, parsed_file, height, blur=None):
        if not icon_file:
            return None
        cache_key = self._make_cache_key(jar_path, icon_file, parsed_file)
        original_pixmap = self.image_cache.get(cache_key)
        if not original_pixmap or original_pixmap.height() == 0:
            return None

        aspect_ratio = original_pixmap.width() / original_pixmap.height()
        new_width = int(height * aspect_ratio)
        if not self.config.disable_img_w_limit:
            new_width = min(new_width, height * 4)

        if blur is True:
            mode = SMOOTH_TRANSFORM
        elif blur is False:
            mode = FAST_TRANSFORM
        else:
            mode = FAST_TRANSFORM if original_pixmap.height() < height else SMOOTH_TRANSFORM
        return original_pixmap.scaled(new_width, height, KEEP_ASPECT_RATIO, mode)

    # ------------------------------------------------------------------
    # Enable / Disable mod via file extension
    # ------------------------------------------------------------------
    def toggle_file_extension(self, jar_path: str):
        ext_mapping = {
            ".jar": ".jar.disabled",
            ".jar.disabled": ".jar",
            ".zip": ".zip.disabled",
            ".zip.disabled": ".zip",
            ".litemod": ".litemod.disabled",
            ".litemod.disabled": ".litemod",
            ".hmod": ".hmod.disabled",
            ".hmod.disabled": ".hmod",
        }

        new_jar_path = jar_path
        for ext, replacement in ext_mapping.items():
            if jar_path.endswith(ext):
                new_jar_path = jar_path[: -len(ext)] + replacement
                break

        try:
            os.rename(jar_path, new_jar_path)
        except OSError as e:
            print(f'Error renaming file "{jar_path}": {e}')
            self.table_widget.set_checkbox_checked(jar_path, not jar_path.endswith(".disabled"))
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

        self.table_widget.update_mod_path(jar_path, new_jar_path)

        if self.last_selected_mod == jar_path:
            self.last_selected_mod = new_jar_path
            self.detail_panel.update_jar_path(jar_path, new_jar_path)

        query = self.search_input.text().strip()
        if query:
            self.apply_search_filter()
        else:
            self.update_display()

    # ------------------------------------------------------------------
    # Window events
    # ------------------------------------------------------------------
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "detail_panel") and self.detail_panel.isVisible():
            self.detail_panel.adjust_height()

    def closeEvent(self, event):
        self.stop_active_worker()
        super().closeEvent(event)

    def _extract_drop_folder(self, mime_data) -> str:
        """Return a dropped folder path, or the parent folder of a dropped supported mod file."""
        if not mime_data or not mime_data.hasUrls():
            return ""

        fallback_file_dir = ""
        for url in mime_data.urls():
            if not url.isLocalFile():
                continue
            local_path = url.toLocalFile()
            if os.path.isdir(local_path):
                return local_path
            if (
                not fallback_file_dir
                and os.path.isfile(local_path)
                and parse_file.is_supported_file(os.path.basename(local_path))
            ):
                fallback_file_dir = os.path.dirname(local_path)

        return fallback_file_dir

    def dragEnterEvent(self, event):
        if self._extract_drop_folder(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        folder = self._extract_drop_folder(event.mimeData())
        if folder:
            event.acceptProposedAction()
            self.open_target_folder(folder)
        else:
            event.ignore()

# ------------------------------------------------------------------
    # Context menu & Raw Metadata Viewer
    # ------------------------------------------------------------------
    def show_table_context_menu(self, jar_path: str, global_pos: QtCore.QPoint):
        entries = self.jarfiles.get(jar_path)
        if not entries:
            return

        primary = entries[0]
        menu = QtWidgets.QMenu(self)

        view_meta_action = QAction("View Raw Metadata...", menu)
        view_meta_action.triggered.connect(lambda: self.open_raw_metadata(jar_path))
        menu.addAction(view_meta_action)

        toggle_label = "Enable Mod" if jar_path.endswith(".disabled") else "Disable Mod"
        toggle_action = QAction(toggle_label, menu)
        toggle_action.triggered.connect(lambda: self.toggle_file_extension(jar_path))
        menu.addAction(toggle_action)

        menu.addSeparator()

        reveal_action = QAction("Show in Explorer", menu)
        reveal_action.triggered.connect(lambda: self.reveal_in_explorer(jar_path))
        menu.addAction(reveal_action)

        copy_menu = menu.addMenu("Copy")
        clipboard = QtWidgets.QApplication.clipboard()

        clean_name = ui_utils.strip_mc_colors(primary.get("name", ""))
        clean_version = ui_utils.strip_mc_colors(primary.get("version", ""))
        modid = primary.get("modid", "")
        filename = os.path.basename(jar_path)

        copy_items = [
            ("Name", clean_name),
            ("Version", clean_version),
            ("Mod ID", modid),
            ("File Name", filename),
            ("Full Path", jar_path),
        ]
        for label, value in copy_items:
            if not value:
                continue
            action = QAction(label, copy_menu)
            action.triggered.connect(lambda _checked=False, text=value: clipboard.setText(text))
            copy_menu.addAction(action)

        exec_obj(menu, global_pos)

    def open_raw_metadata(self, jar_path: str):
        entries = self.jarfiles.get(jar_path, [])
        dialog = RawMetadataDialog(jar_path, entries, parent=self)
        exec_obj(dialog)

    def reveal_in_explorer(self, jar_path: str):
        abs_path = os.path.normpath(os.path.abspath(jar_path))
        if not os.path.exists(abs_path):
            return

        try:
            if sys.platform.startswith("win"):
                # Windows explorer.exe requires /select,"<path>" without space after comma
                subprocess.Popen(f'explorer /select,"{abs_path}"')
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", abs_path])
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(abs_path)])
        except OSError:
            QtGui.QDesktopServices.openUrl(
                QtCore.QUrl.fromLocalFile(os.path.dirname(abs_path))
            )
