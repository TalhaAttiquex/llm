"""Terminal entry point for JARVIS AI."""

import argparse
import os
import subprocess
import sys

from brain import OllamaBrain, OllamaError


EXIT_COMMANDS = {"exit", "quit", "q", "/exit"}


def run_text_chat(brain):
    from desktop_controller import DesktopController
    from jarvis.pipeline import CommandPipeline, TerminalAnnouncementListener
    from terminal_manager import TerminalManager, confirm_in_terminal

    pipeline = CommandPipeline(
        DesktopController(
            brain,
            terminal_manager=TerminalManager(confirm_callback=confirm_in_terminal),
        )
    )
    print(
        "Ready in text mode. Type 'exit' to quit. "
        "Microphone input requires --voice; typed messages are text chat."
    )
    while True:
        try:
            user_message = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nJARVIS: Allah Hafiz!")
            return

        if user_message.lower() in EXIT_COMMANDS:
            print("JARVIS: Allah Hafiz!")
            return
        if not user_message:
            continue

        try:
            result = pipeline.run(
                user_message,
                listener=TerminalAnnouncementListener(
                    lambda description: print(
                        "JARVIS plan: {}".format(description), flush=True
                    )
                ),
            )
        except OllamaError as exc:
            print("JARVIS error: {}".format(exc))
            continue
        print("JARVIS: {}".format(result.response))


def parse_args(argv=None):
    from config import VOICE_MODE

    parser = argparse.ArgumentParser(
        description="Local Ollama chat, voice, and file manager"
    )
    parser.add_argument(
        "--voice",
        action="store_true",
        help="enable microphone input and spoken responses",
    )
    parser.add_argument(
        "--voice-mode",
        choices=("push-to-talk", "continuous"),
        default=VOICE_MODE,
        help="voice input mode (default: %(default)s)",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="open the folder and video search desktop interface",
    )
    parser.add_argument(
        "--bar",
        action="store_true",
        help="open the floating JARVIS voice bar (PySide6)",
    )
    return parser.parse_args(argv)


def _run_voice_from_project_environment(args):
    return _run_in_project_environment(
        ["--voice", "--voice-mode", args.voice_mode]
    )


def _run_in_project_environment(child_arguments):
    """Return None when already in .venv312, else run main.py there.

    Voice and the voice bar need packages installed only in the project's
    Python 3.12 environment, so other interpreters re-launch main.py in it.
    """
    project_dir = os.path.dirname(os.path.abspath(__file__))
    environment_dir = os.path.join(project_dir, ".venv312")
    interpreter = os.path.join(environment_dir, "Scripts", "python.exe")

    if not os.path.isfile(interpreter):
        print(
            "Voice mode needs the project Python 3.12 environment, but it was "
            "not found at {}. Create it with 'py -3.12 -m venv .venv312' and "
            "install requirements with '.venv312\\Scripts\\python.exe -m pip "
            "install -r requirements.txt'.".format(environment_dir)
        )
        return 1

    current_prefix = os.path.normcase(os.path.realpath(sys.prefix))
    expected_prefix = os.path.normcase(os.path.realpath(environment_dir))
    if current_prefix == expected_prefix:
        if sys.version_info[:2] != (3, 12):
            print(
                "The project voice environment must use Python 3.12; it is "
                "currently running Python {}.{}.".format(
                    sys.version_info.major, sys.version_info.minor
                )
            )
            return 1
        return None

    try:
        version = subprocess.check_output(
            [
                interpreter,
                "-c",
                "import sys; print('{}.{}'.format(*sys.version_info[:2]))",
            ],
            cwd=project_dir,
            universal_newlines=True,
            stderr=subprocess.STDOUT,
        ).strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        print(
            "Could not start the project voice interpreter {}: {}".format(
                interpreter, exc
            )
        )
        return 1

    if version != "3.12":
        print(
            "Voice mode requires Python 3.12, but {} reports Python {}."
            .format(interpreter, version)
        )
        return 1

    print(
        "Using the project voice environment (Python 3.12): {}".format(
            interpreter
        ),
        flush=True,
    )
    try:
        return subprocess.call(
            [interpreter, os.path.abspath(__file__)] + list(child_arguments),
            cwd=project_dir,
        )
    except OSError as exc:
        print("Could not start voice mode: {}".format(exc))
        return 1


def main(argv=None):
    args = parse_args(argv)
    if args.gui:
        from file_manager import FileManagerError, FileManagerWindow
        from folder_settings import FolderSettingsError

        try:
            FileManagerWindow().run()
        except (FileManagerError, FolderSettingsError) as exc:
            print("File manager error: {}".format(exc))
            return 1
        return 0

    if args.bar:
        environment_exit_code = _run_in_project_environment(["--bar"])
        if environment_exit_code is not None:
            return environment_exit_code
        try:
            from jarvis.gui.voice_bar import run_voice_bar
        except ImportError as exc:
            print(
                "The voice bar needs PySide6. Install it with: "
                '& ".\\.venv312\\Scripts\\python.exe" -m pip install -r '
                "requirements.txt ({})".format(exc)
            )
            return 1
        return run_voice_bar()

    if args.voice:
        environment_exit_code = _run_voice_from_project_environment(args)
        if environment_exit_code is not None:
            return environment_exit_code

    brain = OllamaBrain()
    print("JARVIS AI - Local assistant")
    print("Checking Ollama and model {}...".format(brain.model))

    try:
        brain.ensure_model_available()
    except OllamaError as exc:
        print("Setup error: {}".format(exc))
        return 1

    if args.voice:
        from voice_assistant import VoiceAssistant, VoiceError

        try:
            should_exit = VoiceAssistant(brain).run(args.voice_mode)
        except VoiceError as exc:
            print("Voice error: {}".format(exc))
            return 1
        if should_exit:
            print("JARVIS: Allah Hafiz!")
            return 0
        print("Voice listening stopped. Switching to text chat.")

    run_text_chat(brain)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
