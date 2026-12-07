"""Validated Windows filesystem operations for JARVIS."""

import ctypes
import errno
import hashlib
import heapq
import os
import shutil
import string
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


FILE_CATEGORIES = {
    "images": {
        ".bmp", ".gif", ".heic", ".jpeg", ".jpg", ".png", ".svg", ".tif",
        ".tiff", ".webp",
    },
    "videos": {
        ".3gp", ".avi", ".flv", ".m2ts", ".m4v", ".mkv", ".mov", ".mp4",
        ".mpeg", ".mpg", ".mts", ".ogv", ".ts", ".vob", ".webm", ".wmv",
    },
    "audio": {
        ".aac", ".aiff", ".alac", ".flac", ".m4a", ".mp3", ".ogg", ".opus",
        ".wav", ".wma",
    },
    "documents": {
        ".csv", ".doc", ".docx", ".log", ".md", ".odt", ".pdf", ".ppt",
        ".pptx", ".rtf", ".txt", ".xls", ".xlsx",
    },
}

READABLE_EXTENSIONS = {
    ".cfg", ".csv", ".ini", ".json", ".log", ".md", ".py", ".rst", ".text",
    ".txt", ".xml", ".yaml", ".yml",
}
MAX_READ_BYTES = 1024 * 1024
MAX_SEARCH_RESULTS = 500
USER_LOCATION_IDS = {
    "downloads": ("{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"),
    "documents": ("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}", "Documents"),
    "desktop": ("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "Desktop"),
    "pictures": ("{33E28130-4E1E-4676-835A-98395C3BC3BB}", "Pictures"),
    "music": ("{4BD8D571-6D19-48D3-BE97-422220080E43}", "Music"),
    "videos": ("{18989B1D-99B5-455B-841C-AB7C74E4DDFC}", "Videos"),
}


class FileSystemManagerError(Exception):
    """Raised when a filesystem request is invalid or cannot be completed."""


class FileSystemManager:
    """Filesystem operations with absolute-path validation and no overwrites."""

    def __init__(self, opener=None):
        self.opener = opener or self._open_with_default_application

    @staticmethod
    def _normalize_path(path, must_exist=False):
        if not isinstance(path, str) or not path.strip() or "\0" in path:
            raise FileSystemManagerError("A valid, non-empty path is required.")
        expanded = os.path.expandvars(os.path.expanduser(path.strip()))
        if not os.path.isabs(expanded):
            raise FileSystemManagerError(
                "Use an absolute path so the requested location is unambiguous."
            )
        normalized = os.path.abspath(os.path.normpath(expanded))
        if must_exist and not os.path.exists(normalized):
            raise FileSystemManagerError("Path does not exist: {}".format(normalized))
        return normalized

    @staticmethod
    def user_location_path(location):
        if location not in USER_LOCATION_IDS:
            raise FileSystemManagerError(
                "User location must be downloads, documents, desktop, "
                "pictures, music, or videos."
            )
        if os.name == "nt":
            import winreg

            value_name = USER_LOCATION_IDS[location][0]
            key_path = (
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            )
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                    value, _value_type = winreg.QueryValueEx(key, value_name)
            except FileNotFoundError:
                value = None
            except OSError as exc:
                raise FileSystemManagerError(
                    "Could not resolve the Windows {} folder: {}".format(
                        location, exc
                    )
                ) from exc
            if isinstance(value, str) and value.strip():
                return os.path.abspath(os.path.expandvars(value))
        return os.path.abspath(
            os.path.join(str(Path.home()), USER_LOCATION_IDS[location][1])
        )

    def _resolve_path(self, path=None, location=None, must_exist=False):
        if path is not None and location is not None:
            raise FileSystemManagerError(
                "Provide either a folder path or a known user location, not both."
            )
        if path is None:
            if location is None:
                raise FileSystemManagerError(
                    "Provide an absolute path or a known user location."
                )
            path = self.user_location_path(location)
        return self._normalize_path(path, must_exist=must_exist)

    @staticmethod
    def _reject_link(path):
        if os.path.islink(path):
            raise FileSystemManagerError(
                "Symbolic links are not followed for filesystem operations: {}"
                .format(path)
            )
        is_junction = getattr(os.path, "isjunction", None)
        if is_junction and is_junction(path):
            raise FileSystemManagerError(
                "Directory junctions are not followed for filesystem operations: {}"
                .format(path)
            )

    @staticmethod
    def _walk_error(warnings):
        def record(error):
            warnings.append(
                "Could not read {}: {}".format(
                    error.filename or "directory", error
                )
            )
        return record

    @staticmethod
    def available_drives():
        """Return mounted drive roots, including removable and fixed drives."""
        mask = 0
        get_logical_drives = getattr(
            getattr(ctypes, "windll", None), "kernel32", None
        )
        get_logical_drives = (
            getattr(get_logical_drives, "GetLogicalDrives", None)
            if get_logical_drives is not None
            else None
        )
        if get_logical_drives is not None:
            try:
                mask = get_logical_drives()
            except OSError:
                mask = 0

        drives = []
        for index, letter in enumerate(string.ascii_uppercase):
            root = "{}:\\".format(letter)
            if mask & (1 << index) or os.path.isdir(root):
                if os.path.isdir(root):
                    drives.append(root)
        return drives

    @staticmethod
    def _extension(path):
        return Path(path).suffix.casefold()

    @staticmethod
    def _file_record(path, metadata=None):
        metadata = metadata or os.stat(path, follow_symlinks=False)
        return {
            "path": path,
            "name": os.path.basename(path),
            "is_directory": os.path.isdir(path),
            "size_bytes": metadata.st_size,
            "modified_at": metadata.st_mtime,
        }

    def open_path(self, path=None, location=None):
        path = self._resolve_path(path, location, must_exist=True)
        self._reject_link(path)
        self.opener(path)
        return {"opened": path}

    @staticmethod
    def _open_with_default_application(path):
        startfile = getattr(os, "startfile", None)
        if startfile is None:
            raise FileSystemManagerError(
                "Opening files and folders is supported on Windows only."
            )
        try:
            startfile(path)
        except OSError as exc:
            raise FileSystemManagerError(
                "Could not open {}: {}".format(path, exc)
            ) from exc

    def list_directory(self, path=None, sort_by="name", location=None):
        path = self._resolve_path(path, location, must_exist=True)
        self._reject_link(path)
        if not os.path.isdir(path):
            raise FileSystemManagerError("Not a folder: {}".format(path))
        if sort_by not in ("name", "modified", "size"):
            raise FileSystemManagerError(
                "Sort order must be name, modified, or size."
            )

        entries = []
        warnings = []
        try:
            with os.scandir(path) as iterator:
                for entry in iterator:
                    try:
                        if entry.is_symlink():
                            warnings.append(
                                "Skipped symbolic link: {}".format(entry.path)
                            )
                            continue
                        is_junction = getattr(os.path, "isjunction", None)
                        if is_junction and is_junction(entry.path):
                            warnings.append(
                                "Skipped directory junction: {}".format(entry.path)
                            )
                            continue
                        metadata = entry.stat(follow_symlinks=False)
                        entries.append(
                            {
                                "path": entry.path,
                                "name": entry.name,
                                "is_directory": entry.is_dir(
                                    follow_symlinks=False
                                ),
                                "size_bytes": metadata.st_size,
                                "modified_at": metadata.st_mtime,
                            }
                        )
                    except OSError as exc:
                        warnings.append(
                            "Could not inspect {}: {}".format(entry.path, exc)
                        )
        except OSError as exc:
            raise FileSystemManagerError(
                "Could not list {}: {}".format(path, exc)
            ) from exc

        key = {
            "name": lambda item: item["name"].casefold(),
            "modified": lambda item: -item["modified_at"],
            "size": lambda item: -item["size_bytes"],
        }[sort_by]
        entries.sort(key=key)
        return {"path": path, "entries": entries, "warnings": warnings}

    def search_files(
        self,
        query="",
        path=None,
        extension=None,
        category=None,
        recent_days=None,
        limit=100,
        location=None,
    ):
        if not isinstance(query, str):
            raise FileSystemManagerError("Search text must be a string.")
        query = query.strip().casefold()
        if extension is not None:
            if not isinstance(extension, str) or not extension.strip():
                raise FileSystemManagerError("File extension must be non-empty text.")
            extension = extension.strip().casefold()
            if not extension.startswith("."):
                extension = "." + extension
            if any(separator in extension for separator in ("/", "\\", "\0")):
                raise FileSystemManagerError("File extension is invalid.")
        if category is not None and category not in FILE_CATEGORIES:
            raise FileSystemManagerError(
                "Category must be images, videos, audio, or documents."
            )
        if recent_days is not None:
            if (
                isinstance(recent_days, bool)
                or not isinstance(recent_days, int)
                or recent_days < 1
                or recent_days > 36500
            ):
                raise FileSystemManagerError(
                    "Recent-days filter must be an integer from 1 to 36500."
                )
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise FileSystemManagerError("Result limit must be an integer.")
        if limit < 1 or limit > MAX_SEARCH_RESULTS:
            raise FileSystemManagerError(
                "Result limit must be between 1 and {}.".format(
                    MAX_SEARCH_RESULTS
                )
            )
        if not query and extension is None and category is None and recent_days is None:
            raise FileSystemManagerError(
                "Specify a filename, extension, category, recent-days filter, "
                "or a folder with at least one search filter."
            )

        if path is not None and location is not None:
            raise FileSystemManagerError(
                "Provide either a folder path or a known user location, not both."
            )
        if path is None and location is not None:
            path = self.user_location_path(location)

        if path is None:
            roots = self.available_drives()
            if not roots:
                raise FileSystemManagerError("No accessible drives were found.")
        else:
            root = self._normalize_path(path, must_exist=True)
            self._reject_link(root)
            if not os.path.isdir(root):
                raise FileSystemManagerError(
                    "Search location is not a folder: {}".format(root)
                )
            roots = [root]

        extensions = set(FILE_CATEGORIES[category]) if category else None
        if extension is not None:
            extensions = (
                {extension}
                if extensions is None
                else extensions.intersection({extension})
            )

        modified_after = (
            time.time() - recent_days * 24 * 60 * 60
            if recent_days is not None
            else None
        )
        best_matches = []
        warnings = []
        truncated = False

        for root in roots:
            for current, directories, filenames in os.walk(
                root,
                topdown=True,
                onerror=self._walk_error(warnings),
                followlinks=False,
            ):
                kept_directories = []
                for name in directories:
                    child = os.path.join(current, name)
                    if os.path.islink(child):
                        warnings.append("Skipped symbolic link: {}".format(child))
                        continue
                    is_junction = getattr(os.path, "isjunction", None)
                    if is_junction and is_junction(child):
                        warnings.append("Skipped directory junction: {}".format(child))
                        continue
                    kept_directories.append(name)
                directories[:] = kept_directories

                for name in filenames:
                    full_path = os.path.join(current, name)
                    if os.path.islink(full_path):
                        warnings.append(
                            "Skipped symbolic link: {}".format(full_path)
                        )
                        continue
                    if query and query not in name.casefold():
                        continue
                    if extensions is not None and self._extension(name) not in extensions:
                        continue
                    try:
                        metadata = os.stat(full_path, follow_symlinks=False)
                    except OSError as exc:
                        warnings.append(
                            "Could not inspect {}: {}".format(full_path, exc)
                        )
                        continue
                    if modified_after is not None and metadata.st_mtime < modified_after:
                        continue
                    record = self._file_record(full_path, metadata)
                    rank = (metadata.st_mtime, full_path.casefold(), record)
                    if len(best_matches) < limit:
                        heapq.heappush(best_matches, rank)
                    else:
                        truncated = True
                        if rank[:2] > best_matches[0][:2]:
                            heapq.heapreplace(best_matches, rank)

        matches = [rank[2] for rank in best_matches]
        matches.sort(
            key=lambda item: (-item["modified_at"], item["path"].casefold())
        )
        return {
            "matches": matches,
            "warnings": warnings,
            "truncated": truncated,
        }

    def read_file(self, path):
        path = self._normalize_path(path, must_exist=True)
        self._reject_link(path)
        if not os.path.isfile(path):
            raise FileSystemManagerError("Not a file: {}".format(path))
        extension = self._extension(path)
        try:
            size = os.path.getsize(path)
        except OSError as exc:
            raise FileSystemManagerError(
                "Could not inspect {}: {}".format(path, exc)
            ) from exc
        if size > MAX_READ_BYTES:
            raise FileSystemManagerError(
                "File is larger than the {}-byte reading limit.".format(
                    MAX_READ_BYTES
                )
            )

        try:
            if extension in READABLE_EXTENSIONS:
                with open(path, "r", encoding="utf-8-sig") as document:
                    contents = document.read(MAX_READ_BYTES + 1)
            elif extension == ".docx":
                contents = self._read_docx(path)
            elif extension == ".pdf":
                contents = self._read_pdf(path)
            else:
                raise FileSystemManagerError(
                    "Reading {} files is not supported.".format(
                        extension or "extensionless"
                    )
                )
        except UnicodeDecodeError as exc:
            raise FileSystemManagerError(
                "File is not valid UTF-8 text: {}".format(path)
            ) from exc
        except OSError as exc:
            raise FileSystemManagerError(
                "Could not read {}: {}".format(path, exc)
            ) from exc
        return {"path": path, "content": contents[:MAX_READ_BYTES]}

    @staticmethod
    def _read_docx(path):
        try:
            with zipfile.ZipFile(path) as archive:
                with archive.open("word/document.xml") as document_file:
                    document_xml = document_file.read(MAX_READ_BYTES + 1)
                if len(document_xml) > MAX_READ_BYTES:
                    raise FileSystemManagerError(
                        "DOCX document contents exceed the {}-byte reading limit."
                        .format(MAX_READ_BYTES)
                    )
                document = ET.fromstring(document_xml)
        except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
            raise FileSystemManagerError(
                "Could not read the DOCX document: {}".format(exc)
            ) from exc
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs = []
        for paragraph in document.iter(namespace + "p"):
            text = "".join(
                node.text or ""
                for node in paragraph.iter(namespace + "t")
            )
            if text:
                paragraphs.append(text)
        return "\n".join(paragraphs)

    @staticmethod
    def _read_pdf(path):
        try:
            from pypdf import PdfReader
            from pypdf.errors import PdfReadError
        except ImportError as exc:
            raise FileSystemManagerError(
                "PDF text reading requires pypdf. Install project dependencies "
                "from requirements.txt."
            ) from exc
        try:
            reader = PdfReader(path, strict=True)
            pages = []
            total = 0
            for page in reader.pages:
                text = page.extract_text() or ""
                total += len(text)
                if total > MAX_READ_BYTES:
                    text = text[: MAX_READ_BYTES - (total - len(text))]
                    pages.append(text)
                    break
                pages.append(text)
            return "\n".join(pages)
        except (OSError, ValueError, PdfReadError) as exc:
            raise FileSystemManagerError(
                "Could not extract text from the PDF: {}".format(exc)
            ) from exc

    @staticmethod
    def _validate_destination(path):
        destination = FileSystemManager._normalize_path(path)
        parent = os.path.dirname(destination)
        if not os.path.isdir(parent):
            raise FileSystemManagerError(
                "Destination folder does not exist: {}".format(parent)
            )
        if os.path.lexists(destination):
            raise FileSystemManagerError(
                "Destination already exists; refusing to overwrite: {}".format(
                    destination
                )
            )
        return destination

    def create_folder(self, path):
        destination = self._validate_destination(path)
        try:
            os.mkdir(destination)
        except OSError as exc:
            raise FileSystemManagerError(
                "Could not create folder {}: {}".format(destination, exc)
            ) from exc
        return {"created": destination}

    def rename_file(self, path, new_name):
        source = self._normalize_path(path, must_exist=True)
        self._reject_link(source)
        if not isinstance(new_name, str) or not new_name.strip():
            raise FileSystemManagerError("A new filename is required.")
        new_name = new_name.strip()
        if new_name in (".", "..") or os.path.basename(new_name) != new_name:
            raise FileSystemManagerError(
                "New name must be a filename, not a path."
            )
        destination = os.path.join(os.path.dirname(source), new_name)
        if os.path.lexists(destination):
            raise FileSystemManagerError(
                "Destination already exists; refusing to overwrite: {}".format(
                    destination
                )
            )
        try:
            os.rename(source, destination)
        except OSError as exc:
            raise FileSystemManagerError(
                "Could not rename {}: {}".format(source, exc)
            ) from exc
        return {"renamed_from": source, "renamed_to": destination}

    def copy_path(self, source, destination):
        source = self._normalize_path(source, must_exist=True)
        self._reject_link(source)
        destination = self._validate_destination(destination)
        if os.path.normcase(source) == os.path.normcase(destination):
            raise FileSystemManagerError("Source and destination are the same path.")
        if os.path.isdir(source):
            try:
                common = os.path.commonpath([source, destination])
            except ValueError:
                common = None
            if common and os.path.normcase(common) == os.path.normcase(source):
                raise FileSystemManagerError(
                    "A folder cannot be copied into itself or one of its subfolders."
                )
        skipped_links = []
        try:
            if os.path.isdir(source):
                def ignore_links(directory, names):
                    ignored = []
                    is_junction = getattr(os.path, "isjunction", None)
                    for name in names:
                        candidate = os.path.join(directory, name)
                        if os.path.islink(candidate) or (
                            is_junction and is_junction(candidate)
                        ):
                            skipped_links.append(candidate)
                            ignored.append(name)
                    return ignored

                shutil.copytree(
                    source,
                    destination,
                    symlinks=False,
                    ignore=ignore_links,
                )
            else:
                self._copy_file_exclusive(source, destination)
        except OSError as exc:
            raise FileSystemManagerError(
                "Could not copy {} to {}: {}".format(source, destination, exc)
            ) from exc
        return {
            "copied_from": source,
            "copied_to": destination,
            "skipped_links": skipped_links,
        }

    @staticmethod
    def _copy_file_exclusive(source, destination):
        created_destination = False
        try:
            with open(source, "rb") as source_file:
                with open(destination, "xb") as destination_file:
                    created_destination = True
                    shutil.copyfileobj(
                        source_file, destination_file, length=1024 * 1024
                    )
            shutil.copystat(source, destination, follow_symlinks=False)
        except OSError as copy_error:
            if created_destination:
                try:
                    os.unlink(destination)
                except FileNotFoundError:
                    pass
                except OSError as cleanup_error:
                    raise FileSystemManagerError(
                        "Copy failed and its partial destination could not be "
                        "removed: {} ({})".format(destination, cleanup_error)
                    ) from copy_error
            raise

    def move_path(self, source, destination):
        source = self._normalize_path(source, must_exist=True)
        self._reject_link(source)
        destination = self._validate_destination(destination)
        if os.path.normcase(source) == os.path.normcase(destination):
            raise FileSystemManagerError("Source and destination are the same path.")
        if os.path.isdir(source):
            try:
                common = os.path.commonpath([source, destination])
                if os.path.normcase(common) == os.path.normcase(source):
                    raise FileSystemManagerError(
                        "A folder cannot be moved into itself or one of its subfolders."
                    )
            except ValueError:
                pass
        try:
            os.rename(source, destination)
        except OSError as exc:
            if exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != 17:
                raise FileSystemManagerError(
                    "Could not move {} to {}: {}".format(source, destination, exc)
                ) from exc
            self.copy_path(source, destination)
            try:
                if os.path.isdir(source):
                    shutil.rmtree(source)
                else:
                    os.unlink(source)
            except OSError as remove_error:
                raise FileSystemManagerError(
                    "Copied to {}, but could not remove the source {}: {}".format(
                        destination, source, remove_error
                    )
                ) from remove_error
        return {"moved_from": source, "moved_to": destination}

    def organize_folder(self, path=None):
        if path is None:
            path = self.user_location_path("downloads")
        root = self._normalize_path(path, must_exist=True)
        self._reject_link(root)
        if not os.path.isdir(root):
            raise FileSystemManagerError(
                "Downloads location is not a folder: {}".format(root)
            )

        category_by_extension = {
            extension: category
            for category, extensions in FILE_CATEGORIES.items()
            for extension in extensions
        }
        moved = []
        warnings = []
        try:
            entries = list(os.scandir(root))
        except OSError as exc:
            raise FileSystemManagerError(
                "Could not list {}: {}".format(root, exc)
            ) from exc

        for entry in entries:
            try:
                if entry.is_symlink():
                    warnings.append("Skipped symbolic link: {}".format(entry.path))
                    continue
                is_junction = getattr(os.path, "isjunction", None)
                if is_junction and is_junction(entry.path):
                    warnings.append(
                        "Skipped directory junction: {}".format(entry.path)
                    )
                    continue
                if entry.is_dir(follow_symlinks=False):
                    continue
            except OSError as exc:
                warnings.append(
                    "Could not inspect {}: {}".format(entry.path, exc)
                )
                continue
            category = category_by_extension.get(
                self._extension(entry.name), "other"
            )
            target_folder = os.path.join(root, category)
            try:
                if os.path.lexists(target_folder):
                    self._reject_link(target_folder)
                    if not os.path.isdir(target_folder):
                        raise FileSystemManagerError(
                            "Category destination is not a folder: {}".format(
                                target_folder
                            )
                        )
                else:
                    os.mkdir(target_folder)
                target = os.path.join(target_folder, entry.name)
                if os.path.lexists(target):
                    warnings.append(
                        "Left in place because the destination exists: {}".format(
                            entry.path
                        )
                    )
                    continue
                os.rename(entry.path, target)
                moved.append({"from": entry.path, "to": target})
            except (OSError, FileSystemManagerError) as exc:
                warnings.append(
                    "Could not organize {}: {}".format(entry.path, exc)
                )
        return {"organized": moved, "warnings": warnings}

    def find_duplicates(self, path):
        root = self._normalize_path(path, must_exist=True)
        self._reject_link(root)
        if not os.path.isdir(root):
            raise FileSystemManagerError(
                "Duplicate search location is not a folder: {}".format(root)
            )

        size_groups = {}
        warnings = []
        for current, directories, filenames in os.walk(
            root,
            topdown=True,
            onerror=self._walk_error(warnings),
            followlinks=False,
        ):
            kept_directories = []
            for name in directories:
                directory_path = os.path.join(current, name)
                if os.path.islink(directory_path):
                    warnings.append(
                        "Skipped symbolic link: {}".format(directory_path)
                    )
                    continue
                is_junction = getattr(os.path, "isjunction", None)
                if is_junction and is_junction(directory_path):
                    warnings.append(
                        "Skipped directory junction: {}".format(directory_path)
                    )
                    continue
                kept_directories.append(name)
            directories[:] = kept_directories
            for name in filenames:
                file_path = os.path.join(current, name)
                if os.path.islink(file_path):
                    warnings.append(
                        "Skipped symbolic link: {}".format(file_path)
                    )
                    continue
                try:
                    size = os.stat(file_path, follow_symlinks=False).st_size
                except OSError as exc:
                    warnings.append(
                        "Could not inspect {}: {}".format(file_path, exc)
                    )
                    continue
                size_groups.setdefault(size, []).append(file_path)

        hash_groups = {}
        for size, paths in size_groups.items():
            if len(paths) < 2:
                continue
            for file_path in paths:
                digest = hashlib.sha256()
                try:
                    with open(file_path, "rb") as duplicate:
                        for chunk in iter(lambda: duplicate.read(1024 * 1024), b""):
                            digest.update(chunk)
                except OSError as exc:
                    warnings.append(
                        "Could not hash {}: {}".format(file_path, exc)
                    )
                    continue
                hash_groups.setdefault((size, digest.hexdigest()), []).append(
                    file_path
                )

        duplicates = [
            {"size_bytes": size, "paths": sorted(paths, key=str.casefold)}
            for (size, _digest), paths in hash_groups.items()
            if len(paths) > 1
        ]
        duplicates.sort(
            key=lambda group: group["paths"][0].casefold()
        )
        return {"duplicates": duplicates, "warnings": warnings}

    def folder_size(self, path):
        root = self._normalize_path(path, must_exist=True)
        self._reject_link(root)
        if not os.path.isdir(root):
            raise FileSystemManagerError("Not a folder: {}".format(root))
        total_bytes = 0
        file_count = 0
        warnings = []
        for current, directories, filenames in os.walk(
            root,
            topdown=True,
            onerror=self._walk_error(warnings),
            followlinks=False,
        ):
            kept_directories = []
            for name in directories:
                directory_path = os.path.join(current, name)
                if os.path.islink(directory_path):
                    warnings.append(
                        "Skipped symbolic link: {}".format(directory_path)
                    )
                    continue
                is_junction = getattr(os.path, "isjunction", None)
                if is_junction and is_junction(directory_path):
                    warnings.append(
                        "Skipped directory junction: {}".format(directory_path)
                    )
                    continue
                kept_directories.append(name)
            directories[:] = kept_directories
            for name in filenames:
                file_path = os.path.join(current, name)
                if os.path.islink(file_path):
                    warnings.append(
                        "Skipped symbolic link: {}".format(file_path)
                    )
                    continue
                try:
                    total_bytes += os.stat(
                        file_path, follow_symlinks=False
                    ).st_size
                    file_count += 1
                except OSError as exc:
                    warnings.append(
                        "Could not inspect {}: {}".format(file_path, exc)
                    )
        return {
            "path": root,
            "size_bytes": total_bytes,
            "file_count": file_count,
            "warnings": warnings,
        }

    def drive_storage(self):
        storage = []
        warnings = []
        for drive in self.available_drives():
            try:
                usage = shutil.disk_usage(drive)
            except OSError as exc:
                warnings.append(
                    "Could not read storage for {}: {}".format(drive, exc)
                )
                continue
            storage.append(
                {
                    "drive": drive,
                    "total_bytes": usage.total,
                    "used_bytes": usage.used,
                    "free_bytes": usage.free,
                }
            )
        return {"drives": storage, "warnings": warnings}
