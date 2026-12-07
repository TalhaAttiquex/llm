"""Shared natural-language routing to registered, safe desktop tools."""

import json
import os
import re

from app_manager import AppManager, AppManagerError
from browser_manager import (
    MAX_SEARCH_QUERY_LENGTH,
    SEARCHABLE_WEBSITE_IDS,
    WEBSITE_URLS,
    BrowserManager,
    BrowserManagerError,
)
from file_manager import THIS_PC_LOCATION, handle_desktop_command
from filesystem_manager import (
    USER_LOCATION_IDS,
    FileSystemManager,
    FileSystemManagerError,
)
from terminal_manager import (
    MAX_COMMAND_LENGTH,
    TERMINAL_SHELLS,
    TerminalManager,
    TerminalManagerError,
)
from tool_registry import ToolRegistry, ToolRegistryError


LOCATION_IDS = ("c_drive", "this_pc", "downloads", "documents", "desktop")
WEBSITE_IDS = tuple(WEBSITE_URLS)
APPLICATION_IDS = (
    "chrome",
    "vscode",
    "VSCode",
    "notepad",
    "calculator",
    "file_explorer",
    "settings",
)


class DesktopController:
    """Expose only fixed locations and allowlisted applications to Ollama."""

    def __init__(
        self,
        brain,
        app_manager=None,
        browser_manager=None,
        filesystem_manager=None,
        terminal_manager=None,
    ):
        self.brain = brain
        self.app_manager = app_manager or AppManager()
        self.browser_manager = browser_manager or BrowserManager()
        self.filesystem_manager = filesystem_manager or FileSystemManager()
        self.terminal_manager = terminal_manager or TerminalManager()
        self.registry = ToolRegistry()
        self.registry.register(
            "open_location",
            "Open one fixed Windows location. Do not provide arbitrary paths.",
            {
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "enum": list(LOCATION_IDS),
                    }
                },
                "required": ["location"],
                "additionalProperties": False,
            },
            self._open_location,
        )
        self.registry.register(
            "open_application",
            "Open one installed application from the supported allowlist.",
            {
                "type": "object",
                "properties": {
                    "application": {
                        "type": "string",
                        "enum": list(APPLICATION_IDS),
                    }
                },
                "required": ["application"],
                "additionalProperties": False,
            },
            self._open_application,
        )
        self.registry.register(
            "open_website",
            "Open a fixed website in the default browser (YouTube, Google, "
            "ChatGPT, Instagram, TikTok, Facebook, X, Reddit, GitHub, LinkedIn, "
            "Wikipedia, Gmail, WhatsApp). Do not use open_application for websites.",
            {
                "type": "object",
                "properties": {
                    "destination": {
                        "type": "string",
                        "enum": list(WEBSITE_IDS),
                    }
                },
                "required": ["destination"],
                "additionalProperties": False,
            },
            self._open_website,
        )
        self.registry.register(
            "search_website",
            "Search for text on a supported website (YouTube, Google, TikTok, "
            "Instagram, etc.) and open the results page in the default browser. "
            "Give the site id and the plain search text, never a URL.",
            {
                "type": "object",
                "properties": {
                    "site": {
                        "type": "string",
                        "enum": list(SEARCHABLE_WEBSITE_IDS),
                    },
                    "query": {
                        "type": "string",
                        "maxLength": MAX_SEARCH_QUERY_LENGTH,
                    },
                },
                "required": ["site", "query"],
                "additionalProperties": False,
            },
            self.browser_manager.search_website,
        )
        self._register_filesystem_tools()
        self._register_terminal_tools()

    def _register_terminal_tools(self):
        manager = self.terminal_manager
        self.registry.register(
            "open_terminal",
            "Open a new visible CMD or PowerShell window; do not run a command.",
            self._object_schema(
                {"shell": {"type": "string", "enum": list(TERMINAL_SHELLS)}},
                ["shell"],
            ),
            manager.open_terminal,
        )
        self.registry.register(
            "run_terminal_command",
            "Run only a validated, allowlisted command explicitly requested by "
            "the user. Unsupported commands are rejected. Commands that change "
            "files or system state require user confirmation.",
            self._object_schema(
                {
                    "shell": {"type": "string", "enum": list(TERMINAL_SHELLS)},
                    "command": {
                        "type": "string",
                        "maxLength": MAX_COMMAND_LENGTH,
                    },
                    "working_directory": {"type": "string"},
                    "wait_seconds": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 30,
                    },
                },
                ["shell", "command"],
            ),
            manager.run_command,
        )
        self.registry.register(
            "set_terminal_directory",
            "Set the terminal working directory to an existing absolute folder.",
            self._object_schema(
                {"path": {"type": "string", "maxLength": 32767}}, ["path"]
            ),
            lambda path: manager.set_working_directory(path),
        )
        self.registry.register(
            "get_terminal_status",
            "Get output and exit status for a running or recently completed command. "
            "Omit command_id to check the latest running command.",
            self._object_schema({"command_id": {"type": "string", "maxLength": 10}}),
            manager.get_status,
        )
        self.registry.register(
            "cancel_terminal_command",
            "Stop a running command. Omit command_id to stop the latest running command.",
            self._object_schema({"command_id": {"type": "string", "maxLength": 10}}),
            manager.cancel_command,
        )
        self.registry.register(
            "run_powershell_script",
            "Run a local .ps1 script only after explicit user confirmation. "
            "Never invent the script path or use execution-policy bypasses.",
            self._object_schema(
                {
                    "path": {"type": "string", "maxLength": 32767},
                    "working_directory": {"type": "string", "maxLength": 32767},
                    "wait_seconds": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 30,
                    },
                },
                ["path"],
            ),
            manager.run_powershell_script,
        )

    def _register_filesystem_tools(self):
        manager = self.filesystem_manager
        no_arguments = {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        }

        self.registry.register(
            "list_drives",
            "List the currently available Windows drive roots.",
            no_arguments,
            lambda: self._tool_result({"drives": manager.available_drives()}),
        )
        self.registry.register(
            "open_path",
            "Open an existing absolute path or known user location in its default app.",
            self._object_schema(
                {
                    "path": {"type": "string"},
                    "location": {
                        "type": "string",
                        "enum": list(USER_LOCATION_IDS),
                    },
                }
            ),
            lambda path=None, location=None: self._tool_result(
                manager.open_path(path=path, location=location)
            ),
        )
        self.registry.register(
            "list_directory",
            "List one directory or known user location. Sort by name, modified "
            "time, or size.",
            self._object_schema(
                {
                    "path": {"type": "string"},
                    "location": {
                        "type": "string",
                        "enum": list(USER_LOCATION_IDS),
                    },
                    "sort_by": {
                        "type": "string",
                        "enum": ["name", "modified", "size"],
                    },
                }
            ),
            lambda path=None, location=None, sort_by="name": self._tool_result(
                manager.list_directory(
                    path=path,
                    location=location,
                    sort_by=sort_by,
                )
            ),
        )
        self.registry.register(
            "search_files",
            "Search filenames on all available drives or within one folder. "
            "Use filename text, extension, category, and/or recent_days. "
            "Searching all drives may take time; results are capped at 500.",
            self._object_schema(
                {
                    "query": {"type": "string"},
                    "path": {"type": "string"},
                    "location": {
                        "type": "string",
                        "enum": list(USER_LOCATION_IDS),
                    },
                    "extension": {"type": "string"},
                    "category": {
                        "type": "string",
                        "enum": ["images", "videos", "audio", "documents"],
                    },
                    "recent_days": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 36500,
                    },
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 500,
                    },
                }
            ),
            lambda **arguments: self._tool_result(
                manager.search_files(**arguments)
            ),
        )
        self.registry.register(
            "read_file",
            "Read supported text, DOCX, and PDF files. Content is limited to 1 MiB.",
            self._object_schema({"path": {"type": "string"}}, ["path"]),
            lambda path: self._tool_result(manager.read_file(path)),
        )
        self.registry.register(
            "create_folder",
            "Create one folder at an absolute path. Existing paths are never overwritten.",
            self._object_schema({"path": {"type": "string"}}, ["path"]),
            lambda path: self._tool_result(manager.create_folder(path)),
        )
        self.registry.register(
            "rename_file",
            "Rename an existing file or folder without replacing an existing target.",
            self._object_schema(
                {"path": {"type": "string"}, "new_name": {"type": "string"}},
                ["path", "new_name"],
            ),
            lambda path, new_name: self._tool_result(
                manager.rename_file(path, new_name)
            ),
        )
        self.registry.register(
            "copy_path",
            "Copy a file or folder to an absolute path without overwriting.",
            self._object_schema(
                {
                    "source": {"type": "string"},
                    "destination": {"type": "string"},
                },
                ["source", "destination"],
            ),
            lambda source, destination: self._tool_result(
                manager.copy_path(source, destination)
            ),
        )
        self.registry.register(
            "move_path",
            "Move a file or folder to an absolute path without overwriting.",
            self._object_schema(
                {
                    "source": {"type": "string"},
                    "destination": {"type": "string"},
                },
                ["source", "destination"],
            ),
            lambda source, destination: self._tool_result(
                manager.move_path(source, destination)
            ),
        )
        self.registry.register(
            "organize_downloads",
            "Move top-level files in Downloads into category folders. Use path "
            "only when the user explicitly names another folder. Existing "
            "destination files are left untouched.",
            self._object_schema({"path": {"type": "string"}}),
            lambda path=None: self._tool_result(
                manager.organize_folder(path=path)
            ),
        )
        self.registry.register(
            "find_duplicates",
            "Find byte-identical duplicate files in one folder and its subfolders; "
            "this is read-only and does not remove anything.",
            self._object_schema({"path": {"type": "string"}}, ["path"]),
            lambda path: self._tool_result(manager.find_duplicates(path)),
        )
        self.registry.register(
            "folder_size",
            "Calculate total file size for a folder and its subfolders.",
            self._object_schema({"path": {"type": "string"}}, ["path"]),
            lambda path: self._tool_result(manager.folder_size(path)),
        )
        self.registry.register(
            "drive_storage",
            "Report total, used, and free space for available drives.",
            no_arguments,
            lambda: self._tool_result(manager.drive_storage()),
        )

    @staticmethod
    def _object_schema(properties, required=None):
        schema = {
            "type": "object",
            "properties": properties,
            "additionalProperties": False,
        }
        if required:
            schema["required"] = required
        return schema

    @staticmethod
    def _tool_result(result):
        if isinstance(result, str):
            return result
        return json.dumps(result, ensure_ascii=False)

    @staticmethod
    def _route_filesystem_search(text):
        explicit_path = re.search(
            r"(?i)(?:[a-z]:\\|\\\\)[^<>:\"/|?*\r\n]+",
            text,
        )
        search_text = text
        path = None
        if explicit_path:
            path = explicit_path.group(0).rstrip(" ,.!?")
            search_text = search_text.replace(explicit_path.group(0), " ")
        normalized = re.sub(
            r"[^\w\s]", " ", search_text.casefold(), flags=re.UNICODE
        )
        search_requested = re.search(
            r"\b(?:search|find|dhoond(?:o)?|dhundo|talash|latest|newest)\b",
            normalized,
        )
        recent_match = re.search(
            r"\b(?:last|past|within|pichle|pichlay)\s+(\d+)\s+"
            r"(?:days?|din)\b",
            normalized,
        )
        if not search_requested and not recent_match:
            return None

        extension = None
        extension_words = {
            "pdf": ".pdf",
            "docx": ".docx",
            "doc": ".doc",
            "txt": ".txt",
            "csv": ".csv",
            "jpg": ".jpg",
            "jpeg": ".jpeg",
            "png": ".png",
            "mp4": ".mp4",
            "mkv": ".mkv",
            "mp3": ".mp3",
            "wav": ".wav",
        }
        for word, value in extension_words.items():
            if re.search(r"\b{}\b".format(re.escape(word)), normalized):
                extension = value
                break

        categories = (
            (
                "videos",
                r"\b(?:videos?|clips?)\b",
            ),
            (
                "images",
                r"\b(?:images?|photos?|pictures?|tasveer(?:en)?)\b",
            ),
            (
                "audio",
                r"\b(?:audio|music|songs?|sound files?)\b",
            ),
            (
                "documents",
                r"\b(?:documents?|pdfs?|spreadsheets?|presentations?)\b",
            ),
        )
        category = next(
            (
                name
                for name, pattern in categories
                if re.search(pattern, normalized)
            ),
            None,
        )

        location = None
        drive_match = re.search(r"\b([a-z])\s+(?:drive|disk)\b", normalized)
        if path is None and drive_match:
            path = drive_match.group(1).upper() + ":\\"
        elif path is None:
            location_patterns = (
                (
                    "downloads",
                    r"\b(?:downloads?\s+(?:mein|par|in|folder)|"
                    r"(?:in|inside|within)\s+downloads?)\b",
                ),
                (
                    "documents",
                    r"\b(?:documents?\s+(?:mein|par|in|folder)|"
                    r"(?:in|inside|within)\s+documents?)\b",
                ),
                (
                    "desktop",
                    r"\b(?:desktop\s+(?:par|in|folder)|"
                    r"(?:on|in|inside)\s+desktop)\b",
                ),
                (
                    "pictures",
                    r"\b(?:pictures?\s+(?:mein|par|in|folder)|"
                    r"(?:in|inside|within)\s+pictures?)\b",
                ),
                (
                    "music",
                    r"\b(?:music\s+(?:mein|par|in|folder)|"
                    r"(?:in|inside|within)\s+music)\b",
                ),
                ("videos", r"\bvideos?\s+folder\b"),
            )
            for name, pattern in location_patterns:
                if re.search(pattern, normalized):
                    location = name
                    break

        query = normalized
        removable_phrases = (
            r"\b[a-z]\s+(?:drive|disk)\b",
            r"\b(?:downloads?|documents?|desktop|pictures?|music)\b",
            r"\bvideos?\s+folder\b",
            r"\b(?:search|find|dhoond(?:o)?|dhundo|talash|karo|please|"
            r"jarvis|meri|mera|mere|my|all|complete|tamam|latest|newest|"
            r"recent|recently|modified|most\s+recent|sab\s+se\s+nayi?|"
            r"taaza|files?|folders?|a|an|the|"
            r"in|inside|mein|par|on|within|from|for|at)\b",
        )
        for phrase in removable_phrases:
            query = re.sub(phrase, " ", query)
        for word in extension_words:
            query = re.sub(
                r"\b{}\b".format(re.escape(word)), " ", query
            )
        for _name, pattern in categories:
            query = re.sub(pattern, " ", query)
        if recent_match:
            query = re.sub(
                r"\b(?:last|past|within|pichle|pichlay)\s+\d+\s+"
                r"(?:days?|din)\b",
                " ",
                query,
            )
        query = re.sub(r"\s+", " ", query).strip()

        file_mentioned = bool(
            re.search(
                r"\b(?:files?|folders?|filename|file name)\b", normalized
            )
        )
        if not any((extension, category, path, location, recent_match)) and not (
            query and file_mentioned
        ):
            return None
        if not any((extension, category, recent_match, query)):
            return None
        arguments = {
            "query": query,
            "extension": extension,
            "category": category,
        }
        if path is not None:
            arguments["path"] = path
        elif location is not None:
            arguments["location"] = location
        if recent_match:
            arguments["recent_days"] = int(recent_match.group(1))
        return arguments

    def _try_filesystem_search(self, text):
        arguments = self._route_filesystem_search(text)
        if arguments is None:
            return None
        result = self.filesystem_manager.search_files(**arguments)
        matches = result["matches"]
        if not matches:
            lines = ["Koi matching file nahi mili."]
        else:
            lines = ["{} matching files milin:".format(len(matches))]
            lines.extend(
                "- {} ({} bytes)".format(item["path"], item["size_bytes"])
                for item in matches
            )
        if result["truncated"]:
            lines.append("Mazeed results hain; limit tak pehle results dikhaye gaye.")
        if result["warnings"]:
            lines.extend(result["warnings"])
        return "\n".join(lines)

    def _open_location(self, location):
        if location == "this_pc":
            self.app_manager.open_target(THIS_PC_LOCATION)
            return "This PC open kar diya hai."

        if location == "c_drive":
            target = "C:\\"
            if not os.path.isdir(target):
                return "C drive available nahi hai."
            self.app_manager.open_target(target)
            return "C drive open kar diya hai."

        known_folders = {
            "downloads": ("shell:Downloads", "Downloads folder"),
            "documents": ("shell:Personal", "Documents folder"),
            "desktop": ("shell:Desktop", "Desktop folder"),
        }
        target, label = known_folders[location]
        self.app_manager.open_target(target)
        return "{} open kar diya hai.".format(label)

    def _open_application(self, application):
        return self.app_manager.open_application(application)

    def _open_website(self, destination):
        return self.browser_manager.open_website(destination)

    def _execute_tool(self, name, arguments):
        try:
            return self._tool_result(self.registry.execute(name, arguments))
        except (
            ToolRegistryError,
            AppManagerError,
            BrowserManagerError,
            FileSystemManagerError,
            TerminalManagerError,
        ) as exc:
            return "Action execute nahi hui: {}".format(exc)

    def handle_message(self, text):
        """Return a response for both a tool action and an ordinary chat turn."""
        legacy_response = handle_desktop_command(text)
        if legacy_response is not None:
            return legacy_response
        try:
            filesystem_response = self._try_filesystem_search(text)
            if filesystem_response is not None:
                return filesystem_response
        except FileSystemManagerError as exc:
            return "Action execute nahi hui: {}".format(exc)
        return self.brain.send_message_with_tools(
            text,
            self.registry.schemas(),
            self._execute_tool,
        )
