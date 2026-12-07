"""Search for video files within user-selected folders only."""

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from config import VIDEO_EXTENSIONS


class VideoSearchError(Exception):
    """Raised when a video search cannot be completed."""


@dataclass(frozen=True)
class VideoInfo:
    path: str
    size_bytes: int
    duration_seconds: Optional[float] = None
    created_at: Optional[float] = None
    modified_at: Optional[float] = None

    @property
    def name(self):
        return os.path.basename(self.path)


@dataclass
class VideoSearchReport:
    matches: List[VideoInfo]
    warnings: List[str]


def extract_video_duration(path):
    """Read container duration with Hachoir; return None if unavailable."""
    try:
        from hachoir.metadata import extractMetadata
        from hachoir.parser import createParser
    except ImportError as exc:
        raise VideoSearchError(
            "Video duration support is unavailable. Install project dependencies "
            "with 'python -m pip install -r requirements.txt'."
        ) from exc

    parser = createParser(path)
    if parser is None:
        return None

    try:
        metadata = extractMetadata(parser)
        duration = metadata.get("duration") if metadata else None
        if duration is None:
            return None
        return duration.total_seconds()
    except (OSError, TypeError, ValueError):
        return None
    finally:
        close = getattr(parser, "close", None)
        if close is not None:
            close()


class VideoSearch:
    """Search matching filenames without traversing outside selected roots."""

    def __init__(self, extensions=None):
        self.extensions = {
            extension.lower() if extension.startswith(".") else "." + extension.lower()
            for extension in (extensions or VIDEO_EXTENSIONS)
        }

    @staticmethod
    def _is_link_or_junction(path):
        if os.path.islink(path):
            return True
        is_junction = getattr(os.path, "isjunction", None)
        return bool(is_junction and is_junction(path))

    def search(self, query, folders, drive=None, latest=False):
        if query is None:
            needle = ""
        elif isinstance(query, str):
            needle = query.strip().casefold()
        else:
            raise ValueError("Video search text must be a string.")
        if not needle and not (drive or latest):
            raise ValueError("Enter part of a video filename to search.")
        if not folders:
            return VideoSearchReport(
                [],
                ["Add at least one folder before searching."],
            )

        if drive:
            requested_drive = drive.rstrip(":").casefold() + ":"
            folders = [
                folder
                for folder in folders
                if os.path.splitdrive(os.path.abspath(os.fspath(folder)))[0].casefold()
                == requested_drive
            ]
            if not folders:
                return VideoSearchReport(
                    [],
                    [
                        "No saved folders are selected on drive {}. Add a folder "
                        "from that drive; JARVIS did not scan it.".format(
                            requested_drive[0].upper()
                        )
                    ],
                )

        matches = []
        warnings = []
        seen = set()

        def on_walk_error(error):
            warnings.append(
                "Could not read {}: {}".format(error.filename or "selected folder", error)
            )

        for selected_folder in folders:
            root = os.path.realpath(os.path.abspath(os.fspath(selected_folder)))
            if not os.path.isdir(root):
                warnings.append("Selected folder is not available: {}".format(root))
                continue
            for current, directories, filenames in os.walk(
                root,
                topdown=True,
                onerror=on_walk_error,
                followlinks=False,
            ):
                directories[:] = [
                    name
                    for name in directories
                    if not self._is_link_or_junction(os.path.join(current, name))
                ]
                for filename in filenames:
                    if Path(filename).suffix.lower() not in self.extensions:
                        continue
                    if needle and needle not in filename.casefold():
                        continue

                    path = os.path.join(current, filename)
                    if self._is_link_or_junction(path):
                        continue
                    key = os.path.normcase(os.path.realpath(path))
                    if key in seen:
                        continue
                    seen.add(key)
                    try:
                        metadata = os.stat(path, follow_symlinks=False)
                        size = metadata.st_size
                        duration = extract_video_duration(path)
                    except OSError as exc:
                        warnings.append("Could not inspect {}: {}".format(path, exc))
                        continue
                    created_at = getattr(
                        metadata, "st_birthtime", metadata.st_ctime
                    )
                    matches.append(
                        VideoInfo(
                            path,
                            size,
                            duration,
                            created_at,
                            metadata.st_mtime,
                        )
                    )

        if latest:
            matches.sort(
                key=lambda result: (
                    -(result.modified_at or 0),
                    result.name.casefold(),
                    result.path.casefold(),
                )
            )
        else:
            matches.sort(
                key=lambda result: (result.name.casefold(), result.path.casefold())
            )
        return VideoSearchReport(matches, warnings)


def format_file_size(size_bytes):
    value = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return "{:.1f} {}".format(value, unit)
        value /= 1024
    return "{:.1f} TB".format(value)


def format_duration(seconds):
    if seconds is None:
        return "Unavailable"
    total_seconds = max(0, int(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return "{:d}:{:02d}:{:02d}".format(hours, minutes, seconds)
    return "{:d}:{:02d}".format(minutes, seconds)


def format_timestamp(timestamp):
    if timestamp is None:
        return "Unavailable"
    try:
        return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return "Unavailable"
