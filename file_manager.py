"""Voice command service and Windows desktop interface for video search."""

import os
import re

from folder_settings import FolderSettings, FolderSettingsError
from video_search import (
    VideoSearch,
    VideoSearchError,
    format_duration,
    format_file_size,
    format_timestamp,
)


THIS_PC_LOCATION = "shell:MyComputerFolder"


class FileManagerError(Exception):
    """Raised when a file-manager action cannot be completed."""


def _normalized_phrase(text):
    return re.sub(r"[^\w\s]", " ", text.casefold(), flags=re.UNICODE).strip()


def _open_with_startfile(path):
    startfile = getattr(os, "startfile", None)
    if startfile is None:
        raise FileManagerError("Opening files and folders is supported on Windows only.")
    try:
        startfile(path)
    except OSError as exc:
        raise FileManagerError("Could not open {}: {}".format(path, exc)) from exc


def handle_desktop_command(text, open_path=None):
    """Run a recognized drive or This PC action; return None for other text."""
    normalized = _normalized_phrase(text)
    if not re.search(r"\b(?:kholo|khol|open)\b", normalized):
        return None

    if re.search(r"\b(?:this\s+pc|my\s+computer)\b", normalized):
        destination = THIS_PC_LOCATION
        confirmation = "This PC open kar raha hoon."
    else:
        drive_match = re.search(r"\b([a-z])\s+(?:drive|disk)\b", normalized)
        if not drive_match:
            return None
        drive_letter = drive_match.group(1).upper()
        destination = drive_letter + ":\\"
        if not os.path.isdir(destination):
            return "Drive {} available nahi hai.".format(drive_letter)
        confirmation = "{} drive open kar raha hoon.".format(drive_letter)

    try:
        (open_path or _open_with_startfile)(destination)
    except FileManagerError as exc:
        return str(exc)
    except OSError as exc:
        return "Could not open {}: {}".format(destination, exc)
    return confirmation


class FileManager:
    """Safe file operations limited to explicitly saved folders."""

    def __init__(self, settings=None, searcher=None, open_path=None):
        self.settings = settings or FolderSettings()
        self.searcher = searcher or VideoSearch()
        self.open_path = open_path or self._open_path
        self.selected_video = None
        self.pending_videos = []

    @staticmethod
    def _open_path(path):
        _open_with_startfile(path)

    @property
    def folders(self):
        return self.settings.folders

    def add_folder(self, path):
        return self.settings.add(path)

    def remove_folder(self, path):
        return self.settings.remove(path)

    def open_folder(self, path):
        if not os.path.isdir(path):
            raise FileManagerError("Folder is unavailable: {}".format(path))
        self.open_path(path)

    def search_videos(self, query=None, drive=None, latest=False):
        if isinstance(query, str) and self._is_latest_query(query):
            latest = True
            query = None
        self.selected_video = None
        self.pending_videos = []
        try:
            report = self.searcher.search(
                query,
                self.folders,
                drive=drive,
                latest=latest,
            )
        except (OSError, ValueError, VideoSearchError) as exc:
            raise FileManagerError(str(exc)) from exc
        self.pending_videos = list(report.matches)
        return report

    def select_video(self, index):
        if index < 1 or index > len(self.pending_videos):
            raise FileManagerError(
                "Choose a result number from 1 to {}.".format(
                    len(self.pending_videos)
                )
            )
        self.selected_video = self.pending_videos[index - 1]
        self.pending_videos = []
        return self.selected_video

    def open_selected_video(self):
        video = self.selected_video
        if video is None:
            raise FileManagerError("Select a video result before opening it.")
        path = os.path.realpath(video.path)
        if not os.path.isfile(path):
            raise FileManagerError("Selected video is no longer available: {}".format(path))
        if not any(self._is_within(path, folder) for folder in self.folders):
            raise FileManagerError(
                "Selected video is no longer inside a saved folder: {}".format(path)
            )
        self.open_path(path)

    @staticmethod
    def _is_within(path, folder):
        try:
            return os.path.commonpath(
                [os.path.realpath(path), os.path.realpath(folder)]
            ).casefold() == os.path.realpath(folder).casefold()
        except (OSError, ValueError):
            return False

    @staticmethod
    def describe_video(video):
        return (
            "{}\nSize: {}\nDuration: {}\nCreated: {}\nModified: {}\nLocation: {}".format(
                video.name,
                format_file_size(video.size_bytes),
                format_duration(video.duration_seconds),
                format_timestamp(video.created_at),
                format_timestamp(video.modified_at),
                video.path,
            )
        )

    @staticmethod
    def _is_latest_query(text):
        normalized = _normalized_phrase(text)
        return bool(
            re.search(
                r"\b(latest|newest|most\s+recent|sab\s+se\s+nayi?|taaza)\b",
                normalized,
            )
        )

    @staticmethod
    def _clean_search_candidate(candidate):
        query = re.sub(r"\bjarvis\b", " ", candidate)
        query = re.sub(
            r"\b[a-z]\s+(?:drive|disk)(?:\s+(?:mein|par|inside|in))?\b",
            " ",
            query,
        )
        query = re.sub(
            r"^(?:(?:meri|my)\s+)?(?:selected\s+)?folders?\s+(?:mein|in)\s+",
            "",
            query,
        )
        query = re.sub(r"^(?:for\s+)?(?:a\s+)?videos?\s+", "", query)
        query = re.sub(
            r"\s+(?:naam\s+ki|naam\s+ka|wali)\s+videos?$",
            "",
            query,
        )
        query = re.sub(
            r"\b(?:latest|newest|most\s+recent|sab\s+se\s+nayi?|taaza)\b",
            " ",
            query,
        )
        query = re.sub(r"\s+(?:wali\s+)?videos?$", "", query)
        query = re.sub(r"^(?:please|karo|for)\s+", "", query)
        query = re.sub(r"\s+(?:karo|please|search)$", "", query)
        query = re.sub(r"\s+", " ", query).strip()
        if query in ("karo", "please", "for", "search", "video", "videos"):
            return ""
        return query

    @classmethod
    def _parse_search_command(cls, text):
        normalized = _normalized_phrase(text)
        drive_match = re.search(r"\b([a-z])\s+(?:drive|disk)\b", normalized)
        drive = drive_match.group(1).upper() if drive_match else None
        latest = cls._is_latest_query(normalized)
        verb = re.search(
            r"\b(search(?:\s+for|\s+karo)?|find|dhoond(?:o)?|dhundo|"
            r"talash(?:\s+karo)?)\b",
            normalized,
        )
        if verb:
            before = cls._clean_search_candidate(normalized[:verb.start()].strip())
            after = cls._clean_search_candidate(normalized[verb.end():].strip())
            query = before or after
        else:
            query = None
        return query or None, drive, latest

    @classmethod
    def _extract_search_query(cls, text):
        return cls._parse_search_command(text)[0]

    def _voice_search(self, text):
        query, drive, latest = self._parse_search_command(text)
        if not query and not latest and not drive:
            return "Kis naam ki video dhoondni hai?"
        report = self.search_videos(query, drive=drive, latest=latest)
        if not report.matches:
            if drive and not query:
                message = "Drive {} ke selected folders mein koi video nahi mili.".format(
                    drive
                )
            elif latest and not query:
                message = "Selected folders mein koi video nahi mili."
            else:
                message = "Selected folders mein {!r} naam ki video nahi mili.".format(
                    query
                )
            if report.warnings:
                message += "\n" + "\n".join(report.warnings)
            return message

        lines = [
            "{}. {}".format(index, self.describe_video(video))
            for index, video in enumerate(report.matches, 1)
        ]
        if latest:
            lines.insert(0, "Videos modified most recently are listed first.")
        if report.warnings:
            lines.extend(report.warnings)
        if len(report.matches) == 1:
            lines.append("Video select karne ke liye 'select result 1' kahein.")
        else:
            lines.append(
                "Kul {} results hain. Full paths dekh kar 'select result "
                "number' kahein.".format(len(report.matches))
            )
        return "\n".join(lines)

    @staticmethod
    def _selected_number(text):
        normalized = _normalized_phrase(text)
        match = re.search(
            r"\b(?:select|choose|number|result|video)?\s*(\d+)\b", normalized
        )
        if match:
            return int(match.group(1))
        number_words = {
            "one": 1,
            "first": 1,
            "two": 2,
            "second": 2,
            "three": 3,
            "third": 3,
            "four": 4,
            "fourth": 4,
            "five": 5,
            "fifth": 5,
        }
        for word, number in number_words.items():
            if re.search(r"\b{}\b".format(word), normalized):
                return number
        return None

    def _select_voice_result(self, text):
        if not self.pending_videos:
            return "Pehle selected folders mein video search karein."
        number = self._selected_number(text)
        if number is None:
            return "Kis number ka result select karna hai?"
        try:
            video = self.select_video(number)
        except FileManagerError as exc:
            return str(exc)
        return "Video select ho gayi:\n{}".format(self.describe_video(video))

    def _open_voice_folder(self, text):
        normalized = _normalized_phrase(text)
        desktop_response = handle_desktop_command(text, self.open_path)
        if desktop_response is not None:
            return desktop_response

        query = re.sub(r"\bjarvis\b", "", normalized)
        query = re.sub(
            r"\b(?:folder|directory|kholo|khol(?:\s+do)?|open|please)\b",
            " ",
            query,
        ).strip()
        if not query:
            return "Kaunsa saved folder kholna hai?"

        folders = [
            folder
            for folder in self.folders
            if query in os.path.basename(os.path.normpath(folder)).casefold()
        ]
        if not folders:
            return (
                "Is naam ka saved folder nahi mila. Folder ko desktop app mein "
                "pehle add karein."
            )
        if len(folders) > 1:
            return "Milte-julte saved folders hain:\n{}".format(
                "\n".join(folders)
            )
        try:
            self.open_folder(folders[0])
        except FileManagerError as exc:
            return str(exc)
        return "Folder khol diya:\n{}".format(folders[0])

    def handle_voice_command(self, text):
        """Return a response for supported file commands, else None."""
        normalized = _normalized_phrase(text)

        if self.pending_videos and (
            self._selected_number(text) is not None
            or re.search(r"\b(select|choose|cancel)\b", normalized)
        ):
            if re.search(r"\bcancel\b", normalized):
                self.pending_videos = []
                return "Video selection cancel kar di."
            return self._select_voice_result(text)

        if re.search(r"\b(?:video|file)\b", normalized) and re.search(
            r"\b(?:details|detail|tafseel)\b", normalized
        ):
            if self.selected_video is None:
                return "Pehle video search karke result select karein."
            return self.describe_video(self.selected_video)

        if re.search(r"\bvideo\b", normalized) and re.search(
            r"\b(?:open|play|kholo|chalao)\b", normalized
        ):
            if self.selected_video is None:
                return "Pehle video search karke result select karein."
            try:
                self.open_selected_video()
            except FileManagerError as exc:
                return str(exc)
            return "Selected video open kar raha hoon:\n{}".format(
                self.describe_video(self.selected_video)
            )

        if re.search(r"\b(?:video|videos)\b", normalized) and re.search(
            r"\b(search|find|dhoond|dhundo|talash)\b", normalized
        ):
            return self._voice_search(text)

        if re.search(
            r"\b(?:folder|directory|drive|disk|this\s+pc|my\s+computer)\b",
            normalized,
        ) and re.search(r"\b(?:kholo|khol|open)\b", normalized):
            return self._open_voice_folder(text)

        return None


class FileManagerWindow:
    """Tk desktop UI for folder settings and video search."""

    def __init__(self, manager=None):
        try:
            import tkinter as tk
            from tkinter import filedialog, messagebox, ttk
        except ImportError as exc:
            raise FileManagerError(
                "Tkinter is unavailable. Install Python with its Tcl/Tk support."
            ) from exc

        self.tk = tk
        self.filedialog = filedialog
        self.messagebox = messagebox
        self.ttk = ttk
        self.manager = manager or FileManager()
        self.results = []

        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            raise FileManagerError(
                "Could not open the desktop window: {}".format(exc)
            ) from exc
        self.root.title("JARVIS AI - Smart File Manager")
        self.root.geometry("1020x680")
        self._build_ui()
        self._refresh_folders()

    def _build_ui(self):
        tk = self.tk
        ttk = self.ttk
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(2, weight=1)

        folders_frame = ttk.LabelFrame(
            self.root, text="Selected folders (search is limited to these paths)"
        )
        folders_frame.grid(row=0, column=0, padx=12, pady=10, sticky="nsew")
        folders_frame.columnconfigure(0, weight=1)
        folders_frame.rowconfigure(0, weight=1)
        self.folder_list = tk.Listbox(folders_frame, height=5, exportselection=False)
        folder_vertical = ttk.Scrollbar(
            folders_frame, orient="vertical", command=self.folder_list.yview
        )
        folder_horizontal = ttk.Scrollbar(
            folders_frame, orient="horizontal", command=self.folder_list.xview
        )
        self.folder_list.configure(
            yscrollcommand=folder_vertical.set,
            xscrollcommand=folder_horizontal.set,
        )
        self.folder_list.grid(
            row=0, column=0, rowspan=3, padx=(8, 0), pady=8, sticky="nsew"
        )
        folder_vertical.grid(row=0, column=1, rowspan=3, pady=8, sticky="ns")
        folder_horizontal.grid(row=3, column=0, padx=8, sticky="ew")

        ttk.Button(
            folders_frame, text="Add Folder...", command=self._add_folder
        ).grid(row=0, column=2, padx=8, pady=4, sticky="ew")
        ttk.Button(
            folders_frame, text="Remove Selected", command=self._remove_folder
        ).grid(row=1, column=2, padx=8, pady=4, sticky="ew")
        ttk.Button(
            folders_frame, text="Open Selected Folder", command=self._open_folder
        ).grid(row=2, column=2, padx=8, pady=4, sticky="ew")

        search_frame = ttk.Frame(self.root)
        search_frame.grid(row=1, column=0, padx=12, pady=4, sticky="ew")
        search_frame.columnconfigure(0, weight=1)
        self.search_entry = ttk.Entry(search_frame)
        self.search_entry.grid(row=0, column=0, sticky="ew")
        self.search_entry.bind("<Return>", lambda _event: self._search())
        ttk.Button(search_frame, text="Search Videos", command=self._search).grid(
            row=0, column=1, padx=(8, 0)
        )
        ttk.Button(
            search_frame, text="Latest Videos", command=self._search_latest
        ).grid(row=0, column=2, padx=(8, 0))

        results_frame = ttk.LabelFrame(self.root, text="Video search results")
        results_frame.grid(row=2, column=0, padx=12, pady=8, sticky="nsew")
        results_frame.rowconfigure(0, weight=1)
        results_frame.columnconfigure(0, weight=1)
        columns = ("name", "size", "duration", "created", "modified", "path")
        self.results_tree = ttk.Treeview(
            results_frame, columns=columns, show="headings", selectmode="browse"
        )
        for column, title, width in (
            ("name", "Filename", 230),
            ("size", "Size", 100),
            ("duration", "Duration", 100),
            ("created", "Created", 150),
            ("modified", "Modified", 150),
            ("path", "Full location (shown before selection)", 500),
        ):
            self.results_tree.heading(column, text=title)
            self.results_tree.column(column, width=width, minwidth=80)
        vertical = ttk.Scrollbar(
            results_frame, orient="vertical", command=self.results_tree.yview
        )
        horizontal = ttk.Scrollbar(
            results_frame, orient="horizontal", command=self.results_tree.xview
        )
        self.results_tree.configure(
            yscrollcommand=vertical.set,
            xscrollcommand=horizontal.set,
        )
        self.results_tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.results_tree.bind("<<TreeviewSelect>>", self._show_details)

        details_frame = ttk.LabelFrame(self.root, text="Selected video details")
        details_frame.grid(row=3, column=0, padx=12, pady=8, sticky="ew")
        details_frame.columnconfigure(0, weight=1)
        self.details = tk.StringVar(value="Select a result to view its details.")
        ttk.Label(
            details_frame,
            textvariable=self.details,
            justify="left",
            wraplength=950,
        ).grid(row=0, column=0, padx=8, pady=8, sticky="w")
        video_actions = ttk.Frame(details_frame)
        video_actions.grid(row=1, column=0, padx=8, pady=(0, 8), sticky="w")
        ttk.Button(
            video_actions, text="Open Video", command=self._open_video
        ).grid(row=0, column=0, padx=(0, 8))
        ttk.Button(
            video_actions,
            text="Open Video Folder",
            command=self._open_video_folder,
        ).grid(row=0, column=1)

    def _refresh_folders(self):
        self.folder_list.delete(0, self.tk.END)
        for folder in self.manager.folders:
            self.folder_list.insert(self.tk.END, folder)

    def _add_folder(self):
        folder = self.filedialog.askdirectory(
            parent=self.root,
            title="Select a folder to include in JARVIS searches",
            mustexist=True,
        )
        if not folder:
            return
        try:
            added = self.manager.add_folder(folder)
        except FolderSettingsError as exc:
            self.messagebox.showerror("Folder not added", str(exc), parent=self.root)
            return
        self._refresh_folders()
        if not added:
            self.messagebox.showinfo(
                "Already selected", "That folder is already in the saved list.",
                parent=self.root,
            )

    def _remove_folder(self):
        selected = self.folder_list.curselection()
        if not selected:
            self.messagebox.showinfo(
                "Select a folder", "Choose a saved folder to remove.",
                parent=self.root,
            )
            return
        folder = self.folder_list.get(selected[0])
        if not self.messagebox.askyesno(
            "Remove saved folder?",
            "Remove this path from JARVIS settings? Files will not be changed.\n\n"
            + folder,
            parent=self.root,
        ):
            return
        try:
            self.manager.remove_folder(folder)
        except FolderSettingsError as exc:
            self.messagebox.showerror("Folder not removed", str(exc), parent=self.root)
            return
        self._refresh_folders()

    def _open_folder(self):
        selected = self.folder_list.curselection()
        if not selected:
            self.messagebox.showinfo(
                "Select a folder", "Choose a saved folder to open.",
                parent=self.root,
            )
            return
        self._open_path(self.folder_list.get(selected[0]))

    def _open_path(self, path):
        try:
            self.manager.open_folder(path)
        except FileManagerError as exc:
            self.messagebox.showerror("Could not open folder", str(exc), parent=self.root)

    def _search(self):
        query = self.search_entry.get().strip()
        try:
            report = self.manager.search_videos(query)
        except (FileManagerError, ValueError) as exc:
            self.messagebox.showerror("Search failed", str(exc), parent=self.root)
            return

        self._display_search_report(report)

    def _search_latest(self):
        try:
            report = self.manager.search_videos(None, latest=True)
        except (FileManagerError, ValueError) as exc:
            self.messagebox.showerror("Search failed", str(exc), parent=self.root)
            return
        self._display_search_report(report)

    def _display_search_report(self, report):
        self.results = report.matches
        path_width = max(
            [500] + [len(video.path) * 12 for video in self.results]
        )
        self.results_tree.column("path", width=path_width)
        for item in self.results_tree.get_children():
            self.results_tree.delete(item)
        self.details.set("Select a result to view its details.")
        for index, video in enumerate(self.results):
            self.results_tree.insert(
                "",
                self.tk.END,
                iid=str(index),
                values=(
                    video.name,
                    format_file_size(video.size_bytes),
                    format_duration(video.duration_seconds),
                    format_timestamp(video.created_at),
                    format_timestamp(video.modified_at),
                    video.path,
                ),
            )
        if report.warnings:
            self.messagebox.showwarning(
                "Search completed with warnings",
                "\n".join(report.warnings),
                parent=self.root,
            )
        elif not report.matches:
            self.messagebox.showinfo(
                "No videos found",
                "No matching videos were found in the selected folders.",
                parent=self.root,
            )

    def _show_details(self, _event=None):
        selected = self.results_tree.selection()
        if not selected:
            return
        video = self.results[int(selected[0])]
        self.manager.selected_video = video
        self.details.set(FileManager.describe_video(video))

    def _open_video_folder(self):
        selected = self.results_tree.selection()
        if not selected:
            self.messagebox.showinfo(
                "Select a video", "Choose a search result first.", parent=self.root
            )
            return
        video = self.results[int(selected[0])]
        self._open_path(os.path.dirname(video.path))

    def _open_video(self):
        selected = self.results_tree.selection()
        if not selected:
            self.messagebox.showinfo(
                "Select a video", "Choose a search result first.", parent=self.root
            )
            return
        video = self.results[int(selected[0])]
        self.manager.selected_video = video
        if not self.messagebox.askyesno(
            "Open selected video?",
            "Open this video in the Windows default player?\n\n" + video.path,
            parent=self.root,
        ):
            return
        try:
            self.manager.open_selected_video()
        except FileManagerError as exc:
            self.messagebox.showerror("Could not open video", str(exc), parent=self.root)

    def run(self):
        self.root.mainloop()
