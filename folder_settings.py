"""Persistence for folders explicitly selected by the user."""

import json
import os
from pathlib import Path


class FolderSettingsError(Exception):
    """Raised when saved folder settings cannot be read or written."""


class FolderSettings:
    """Load and persist the user's selected folder paths."""

    def __init__(self, settings_file=None):
        self.settings_file = Path(settings_file or Path(__file__).with_name("settings.json"))
        self._folders = self._load()

    @staticmethod
    def _normalize(path):
        return os.path.abspath(os.path.expanduser(os.fspath(path)))

    @staticmethod
    def _key(path):
        return os.path.normcase(os.path.abspath(path))

    def _load(self):
        try:
            with self.settings_file.open("r", encoding="utf-8") as settings:
                data = json.load(settings)
        except FileNotFoundError:
            return []
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FolderSettingsError(
                "Could not read settings file {}: {}".format(self.settings_file, exc)
            ) from exc

        if not isinstance(data, dict) or not isinstance(data.get("folders"), list):
            raise FolderSettingsError(
                "Settings file must contain a 'folders' list: {}".format(
                    self.settings_file
                )
            )

        folders = []
        seen = set()
        for folder in data["folders"]:
            if not isinstance(folder, str) or not folder.strip():
                raise FolderSettingsError(
                    "Settings file contains an invalid folder path: {}".format(
                        self.settings_file
                    )
                )
            normalized = self._normalize(folder)
            key = self._key(normalized)
            if key not in seen:
                folders.append(normalized)
                seen.add(key)
        return folders

    @property
    def folders(self):
        return list(self._folders)

    def _save(self):
        try:
            with self.settings_file.open("w", encoding="utf-8") as settings:
                json.dump({"folders": self._folders}, settings, indent=2)
                settings.write("\n")
        except OSError as exc:
            raise FolderSettingsError(
                "Could not save folder settings to {}: {}".format(
                    self.settings_file, exc
                )
            ) from exc

    def add(self, path):
        normalized = self._normalize(path)
        if not os.path.isdir(normalized):
            raise FolderSettingsError(
                "Select an existing folder: {}".format(normalized)
            )
        if self._key(normalized) in {self._key(folder) for folder in self._folders}:
            return False
        self._folders.append(normalized)
        try:
            self._save()
        except FolderSettingsError:
            self._folders.pop()
            raise
        return True

    def remove(self, path):
        key = self._key(self._normalize(path))
        remaining = [
            folder for folder in self._folders if self._key(folder) != key
        ]
        if len(remaining) == len(self._folders):
            return False
        previous = self._folders
        self._folders = remaining
        try:
            self._save()
        except FolderSettingsError:
            self._folders = previous
            raise
        return True
