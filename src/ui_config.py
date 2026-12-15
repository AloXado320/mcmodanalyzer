from __future__ import annotations

import os

from src.ui_qt import QtCore, qt_enum


MAX_RECENT_FOLDERS = 10
INI_FORMAT = qt_enum(QtCore.QSettings, "Format", "IniFormat")


class AppConfig:
    """Manages persistent INI settings (Config toggles and Recent Folders list)."""

    def __init__(self, base_dir: str, filename: str = "settings.ini"):
        self.settings_path = os.path.join(base_dir, filename)
        self.settings = QtCore.QSettings(self.settings_path, INI_FORMAT)

        # All Config options default to False on first launch
        self.enable_filename_names = self._read_bool("config/enable_filename_names", False)
        self.disable_definite_name_order = self._read_bool("config/disable_definite_name_order", False)
        self.disable_img_w_limit = self._read_bool("config/disable_img_w_limit", False)
        self.enable_colored_text = self._read_bool("config/enable_colored_text", False)
        self.enable_credits_contributors = self._read_bool("config/enable_credits_contributors", False)
        self.jar_in_jar = self._read_bool("config/jar_in_jar", False)
        self.enable_class_parsing = self._read_bool("config/enable_class_parsing", False)
        self.scan_subfolders = self._read_bool("config/scan_subfolders", False)

        self.recent_folders = self._load_recent_folders()

    def _read_bool(self, key: str, default: bool) -> bool:
        val = self.settings.value(key, default)
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.strip().lower() in ("true", "1", "yes", "on")
        return bool(val)

    def save_config(self):
        self.settings.setValue("config/enable_filename_names", self.enable_filename_names)
        self.settings.setValue("config/disable_definite_name_order", self.disable_definite_name_order)
        self.settings.setValue("config/disable_img_w_limit", self.disable_img_w_limit)
        self.settings.setValue("config/enable_colored_text", self.enable_colored_text)
        self.settings.setValue("config/enable_credits_contributors", self.enable_credits_contributors)
        self.settings.setValue("config/jar_in_jar", self.jar_in_jar)
        self.settings.setValue("config/enable_class_parsing", self.enable_class_parsing)
        self.settings.setValue("config/scan_subfolders", self.scan_subfolders)
        self.settings.sync()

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

    def add_recent_folder(self, folder: str):
        normalized = os.path.normpath(folder)
        norm_key = os.path.normcase(normalized)
        self.recent_folders = [
            p for p in self.recent_folders if os.path.normcase(os.path.normpath(p)) != norm_key
        ]
        self.recent_folders.insert(0, normalized)
        self.recent_folders = self.recent_folders[:MAX_RECENT_FOLDERS]
        self._save_recent_folders()

    def remove_recent_folder(self, folder: str):
        norm_key = os.path.normcase(os.path.normpath(folder))
        self.recent_folders = [
            p for p in self.recent_folders if os.path.normcase(os.path.normpath(p)) != norm_key
        ]
        self._save_recent_folders()

    def clear_recent_folders(self):
        self.recent_folders.clear()
        self._save_recent_folders()
