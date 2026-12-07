# JARVIS AI — Local Chat, Voice, and Smart File Manager

JARVIS uses Ollama's local `qwen2.5:3b` model for text and voice conversations.
Text chat remains the default. Voice mode uses faster-whisper for microphone
recognition and pyttsx3 for spoken replies. The optional desktop video-search
GUI searches only inside folders you explicitly add and does not change files.
Separate registered tools provide validated filesystem operations; they never
silently overwrite files.

## Requirements and installation

- Windows 10/11, Python 3.12, and Ollama
- The `qwen2.5:3b` model installed in Ollama
- A working microphone and audio output for voice mode
- Tkinter (included with most Windows Python installations)

From the project folder, run:

1. `py -3.12 --version` — check that Python 3.12 is available.
2. `Test-Path .\.venv312\Scripts\python.exe` — check whether the project's
   Python 3.12 environment exists. Do not recreate it if it already exists.
3. If it is missing, `py -3.12 -m venv .venv312` — create it without changing
   the existing `venv`.
4. `& ".\.venv312\Scripts\python.exe" -c "import faster_whisper, pyttsx3, sounddevice, numpy, hachoir, pypdf; print('Project imports OK')"` —
   verify the installed voice and PDF dependencies. Only if this check fails,
   run
   `& ".\.venv312\Scripts\python.exe" -m pip install -r requirements.txt`.
5. `ollama list` — check that `qwen2.5:3b` is installed. If it is missing,
   `ollama pull qwen2.5:3b` downloads it.

Voice dependencies are installed in `.venv312` (Python 3.12). The existing
Python 3.15 `venv` remains untouched. `main.py --voice ...` automatically
restarts itself in `.venv312` when launched from a different Python
environment. Whisper downloads the configured model the first time voice mode
starts; allow that initial download to finish.

## Run JARVIS

- In PowerShell, `Set-Location "C:\Users\Talha\Desktop\ollama"` — change to
  the project directory so `python main.py` finds the project files.
- `python main.py` — text-only chat. Typed messages are text; this mode does
  not listen to the microphone.
- `python main.py --voice --voice-mode push-to-talk` — use the microphone.
  Press Enter to start recording and Enter again to stop (or wait for the
  configured maximum duration). Each recording is sent to Ollama and the
  response is spoken automatically.
- `python main.py --voice --voice-mode continuous` — listen for the configured
  wake word, then speak a message. Voice mode uses `.venv312` automatically
  even if `python` points to the existing Python 3.15 `venv`.
- `.\.venv312\Scripts\python.exe main.py --voice --voice-mode continuous` —
  direct launch using the voice environment if preferred.
- `.\start_voice.bat` — activate `.venv312` and start continuous listening.
- `.\start_text.bat` — activate the existing text environment and start text
  chat.

The recognizer detects English and multilingual speech automatically; replies
use the existing Roman Urdu default unless the request asks for English.

In either voice mode, say `stop listening` to end voice input and continue in
text chat, or say `exit`/`quit` to exit. Ctrl+C also exits.

If voice mode reports a missing package, run
`& ".\.venv312\Scripts\python.exe" -m pip install -r requirements.txt` from
the project folder. If it reports a Whisper model download/load error, check
internet access for the first download and the `WHISPER_MODEL_SIZE` setting.

## Safe desktop tools — Phases 1 and 2

Text and voice chats share the same Ollama tool-calling controller. Ollama can
choose only registered tools for opening fixed locations (C drive, This PC,
Downloads, Documents, Desktop) and an allowlist of applications (Chrome,
Visual Studio Code, Notepad, Calculator, File Explorer, Windows Settings).
Arguments are validated before execution; no model-generated shell commands
are run. Filesystem tools accept absolute paths and validate each operation.
The existing video-search GUI remains limited to folders explicitly saved in
`settings.json`.

Website destinations have separate `open_website(destination)` and
`search_website(site, query)` tools. They use fixed URL templates for
YouTube, Google, ChatGPT, Instagram, TikTok, Facebook, X, Reddit, GitHub,
LinkedIn, Wikipedia, Gmail, and WhatsApp Web. Search is enabled only on
supported sites; the model cannot supply arbitrary URLs. Try “YouTube kholo”,
“YouTube par Python tutorial search karo”, “Google kholo”, “Chrome kholo”,
“VS Code kholo”, “Calculator kholo”, or “Notepad kholo” in either text or
voice mode. JARVIS can open search-result pages but does not yet read or
summarize web pages, automate browser UI, or perform multi-source internet
research.

## Filesystem tools — Phase 2

The shared text/voice tool registry can list available drives, open an
absolute file or folder path or a known Windows user folder, list a directory
sorted by name/modified time/size, and search recursively by filename,
extension, category, or modification age. Omitting the search path searches
available drives; a specific absolute folder or known user location limits
the search to that folder. All-drive searches can take time and return up to
500 matches, with a truncation indicator and warnings for locations Windows
could not read.

Supported operations include reading UTF-8 text, DOCX and PDF files (up to
1 MiB), creating folders, renaming, copying and moving files/folders,
organizing the top level of Downloads into category folders, finding
byte-identical duplicates, reporting folder sizes, and reporting drive
storage. DOCX extraction uses the Python standard library; PDF extraction
uses `pypdf` from `requirements.txt`. Symlinks and directory junctions are
not traversed. Existing destinations are never silently overwritten, and
there is no delete-file tool.

Examples include “Meri tamam PDF files search karo”, “D drive par latest
video dhoondo”, “Desktop par AI Projects folder banao”, “Is folder ki files
modified date ke hisaab se list karo”, and “Downloads organize karo”. Search
is read-only. Move/rename/copy/organize actions change files only when
requested; an existing destination causes a clear refusal rather than an
overwrite. The legacy `--gui` video search continues to search only its
saved folders.

## Controlled CMD and PowerShell

Text chat, microphone voice, and the floating voice bar share registered
terminal tools. “CMD kholo” and “PowerShell kholo” open a visible new Windows
console. “C drive mein jao” or “D drive mein jao” changes JARVIS's terminal
working folder only if that drive exists. Commands run in a separate,
non-elevated process; JARVIS captures stdout, stderr, and the actual exit code.

The command tool is deliberately **not** an unrestricted shell. Without
confirmation it accepts only a validated set of read-only commands:

- CMD: `dir`, `cd`, `ver`, `whoami`, `hostname`, `tasklist`, `systeminfo`,
  `date /t`, `time /t`, `python --version`, `py --version`, `where <program>`,
  and plain `echo <text>`.
- PowerShell: `Get-ChildItem`, `Get-Location`, `Get-Date`, `Get-Process`,
  `Get-Service`, `Get-PSDrive`, `Get-Volume`, `Get-ComputerInfo`,
  `Get-CimInstance Win32_OperatingSystem`, `Get-Command <name>`, and Python
  version checks.
- Multiple validated commands may be chained with `&&` in CMD or `;` in
  PowerShell. All commands are validated before the sequence starts. Use
  “Python version check karo”, “is folder mein files list karo”, or
  “Yeh command run karo: python --version”.
- Commands wait up to 10 seconds by default (1–30 seconds can be selected).
  Longer commands remain tracked and return a command ID. Say “command status
  batao” to read its current output, or “command band karo” to stop the latest
  running command. The floating bar's Stop button also cancels a tracked
  command.

PowerShell `.ps1` scripts can be run by path, but require a separate explicit
confirmation dialog/prompt before execution. File deletion of one existing
file, stopping a process by PID, and immediate shutdown/restart also require
confirmation. In CLI and legacy voice mode, type `YES` at the confirmation
prompt; the floating bar shows a Yes/No dialog. A declined or unavailable
confirmation never runs the operation. Scripts run as the current user, with
no execution-policy bypass or UAC automation.

Unsupported operations include arbitrary/unvalidated commands, pipelines and
redirection, recursive or directory deletion, drive formatting, registry
modification, security/Defender changes, automatic elevation, and commands
that bypass UAC. These are rejected rather than guessed or silently executed.
Credential-like values in captured output are redacted. A command that exits
nonzero is reported as failed with its exit code and stderr; JARVIS does not
report a success-shaped fallback.

## Smart file manager

Run `.\.venv312\Scripts\python.exe main.py --gui` to open the desktop interface.
Use **Add Folder...** to choose a folder from any connected drive. Only folders
shown in the saved folder list are searched; adding a folder does not scan its
drive or other locations. Saved absolute paths are stored in the project's
`settings.json`. Removing a saved folder only removes its path from settings;
it never deletes the folder or its contents.

Enter part of a video filename and press Enter or **Search Videos**. Results
show the filename, file size, duration when available, creation/modification
dates, and full path. The path is present in the results table before you
select a result. **Latest Videos** lists videos newest-modified first, without
automatically selecting or opening one. Select a row to view details;
**Open Video** shows the full path and asks for confirmation before opening it
in the Windows default player. **Open Video Folder** opens its containing
folder in File Explorer. Hachoir reads container metadata for duration;
unsupported or damaged files display `Unavailable`.

The voice assistant also recognizes file commands in either voice mode:

- “D drive kholo” opens that connected drive in File Explorer; this does not
  search the drive.
- In text or voice mode, “C drive kholo”, “C drive open karo”, and “open C
  drive” open `C:\` in File Explorer; “This PC kholo” opens This PC. JARVIS
  prints or speaks a confirmation, depending on the mode. These commands do
  not scan or change files.
- “Upload file folder kholo” opens a matching saved folder. Add it in the GUI
  first; ambiguous folder names are not opened automatically.
- “CDA Operation naam ki video search karo” searches saved folders and reads
  out the results and full paths. Say “select result 2” to select an exact
  result; no video is selected automatically.
- “Latest video find karo” searches all saved folders and lists the most
  recently modified videos first.
- “D drive mein videos search karo” now searches the D: drive using the
  filesystem tool. The legacy `FileManager` API and desktop video-search GUI
  remain limited to saved folders.
- “Downloads mein latest video dhoondo” searches the Windows Downloads
  location, including when it has been redirected in Windows settings.
- “Jarvis, video kholo” opens only a result you explicitly selected; the
  selected result's full path is spoken before opening.
- “Is video ki details batao” gives details for the video you explicitly
  selected.

If a search finds multiple videos, review their full paths and select a result
number. JARVIS never chooses one at random.

## Configuration

Edit `config.py` to change the voice mode, wake word, stop/exit phrases,
microphone device, sample rate, push-to-talk recording limit, continuous
listening chunk/silence/utterance limits, speech threshold, Whisper model,
language/device/compute type, and TTS voice/rate/volume. Set
`WHISPER_LANGUAGE = None` for automatic language detection; otherwise use a
Whisper language code such as `"en"` or `"ur"`. `MICROPHONE_DEVICE = None`
uses the Windows default input device. `TTS_VOICE_ID = None` uses the Windows
default speech voice; Roman Urdu pronunciation depends on the installed voice.

## Test plan

1. `.\.venv312\Scripts\python.exe -m unittest discover -s tests -v` — run the
   Ollama, voice, folder-settings, filesystem, browser, terminal execution and
   cancellation, command-routing, and video-search tests. Automated tests use
   temporary folders and mocked hardware.
2. Run `.\.venv312\Scripts\python.exe main.py --gui`. Add a test folder and
   confirm its full path appears in the saved list.
3. Close and reopen the GUI; confirm the selected folder is remembered. Remove
   it and confirm only the saved path is removed, not the folder/files.
4. Search for part of a filename within the selected test folder. Confirm
   matching video formats appear with size, duration (or `Unavailable`),
   creation/modification dates, and full location, while a similarly named
   video outside the selected folder does not appear.
5. Click **Latest Videos** and confirm the newest-modified video is listed
   first. Try the voice command “D drive mein videos search karo” with a saved
   D: folder, and confirm no other drive is searched.
6. Select a result and check that its path and metadata appear in the details
   area. Click **Open Video Folder** to open its containing directory, or
   **Open Video** to review the full path and confirm before launching it.
7. Run `.\.venv312\Scripts\python.exe main.py --voice --voice-mode push-to-talk`.
   Press Enter to start recording, say a short English phrase, and press Enter
   again. Confirm the transcript appears and JARVIS speaks its response.
8. With saved folders, voice-search for a video that has multiple matches.
   Confirm paths are listed and JARVIS asks for a result number; select one
   explicitly, then ask for its details.
9. Run `.\.venv312\Scripts\python.exe main.py --voice --voice-mode continuous`.
   Say “Jarvis” followed by a question and confirm JARVIS responds. Say
   “stop listening” without the wake word and confirm text chat starts.
10. Run `.\.venv312\Scripts\python.exe main.py` and send a message to confirm
   the original text chat still works.
11. For microphone errors, check Windows Settings > Privacy & security >
   Microphone and select the correct `MICROPHONE_DEVICE` in `config.py`.
   Check Windows output volume and `TTS_VOICE_ID` if the response is not heard.
