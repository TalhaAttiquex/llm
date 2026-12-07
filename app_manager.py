"""Safe launching of a small, fixed Windows application allowlist."""

import os
from pathlib import Path


class AppManagerError(Exception):
    """Raised when an allowlisted application cannot be opened."""


APPLICATION_ALIASES = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "visual studio code": "vscode",
    "vs code": "vscode",
    "vscode": "vscode",
    "code": "vscode",
    "notepad": "notepad",
    "calculator": "calculator",
    "calc": "calculator",
    "file explorer": "file_explorer",
    "explorer": "file_explorer",
    "windows settings": "settings",
    "settings": "settings",
}

APPLICATION_LABELS = {
    "chrome": "Chrome",
    "vscode": "Visual Studio Code",
    "notepad": "Notepad",
    "calculator": "Calculator",
    "file_explorer": "File Explorer",
    "settings": "Windows Settings",
}


class AppManager:
    """Launch known applications without invoking a shell or accepting paths."""

    def __init__(self, launcher=None):
        self.launcher = launcher or self._startfile

    @staticmethod
    def _startfile(target):
        startfile = getattr(os, "startfile", None)
        if startfile is None:
            raise AppManagerError("Application launching is supported on Windows only.")
        try:
            startfile(target)
        except OSError as exc:
            raise AppManagerError(
                "Could not open application target {}: {}".format(target, exc)
            ) from exc

    @staticmethod
    def _candidate_targets(application):
        windows = os.environ.get("SystemRoot", r"C:\Windows")
        program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        program_files_x86 = os.environ.get(
            "ProgramFiles(x86)", r"C:\Program Files (x86)"
        )
        local_app_data = os.environ.get(
            "LOCALAPPDATA",
            os.path.join(str(Path.home()), "AppData", "Local"),
        )
        candidates = {
            "chrome": (
                os.path.join(program_files, "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(
                    program_files_x86, "Google", "Chrome", "Application", "chrome.exe"
                ),
                os.path.join(
                    local_app_data, "Google", "Chrome", "Application", "chrome.exe"
                ),
            ),
            "vscode": (
                os.path.join(local_app_data, "Programs", "Microsoft VS Code", "Code.exe"),
                os.path.join(program_files, "Microsoft VS Code", "Code.exe"),
            ),
            "notepad": (os.path.join(windows, "System32", "notepad.exe"),),
            "calculator": (os.path.join(windows, "System32", "calc.exe"),),
            "file_explorer": (os.path.join(windows, "explorer.exe"),),
            "settings": ("ms-settings:",),
        }
        return candidates[application]

    def open_application(self, application):
        if not isinstance(application, str):
            raise AppManagerError("Application name must be text.")
        canonical = APPLICATION_ALIASES.get(application.strip().casefold())
        if canonical is None:
            supported = ", ".join(APPLICATION_LABELS.values())
            raise AppManagerError(
                "That application is not allowlisted. Supported applications: {}."
                .format(supported)
            )

        for target in self._candidate_targets(canonical):
            if target.startswith("ms-settings:") or os.path.isfile(target):
                self.launcher(target)
                return "{} open kar diya hai.".format(APPLICATION_LABELS[canonical])

        raise AppManagerError(
            "{} is not installed at a supported Windows location.".format(
                APPLICATION_LABELS[canonical]
            )
        )

    def open_target(self, target):
        """Open an internally selected fixed target, never a model-provided path."""
        self.launcher(target)
