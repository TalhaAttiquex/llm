"""Controlled Windows CMD and PowerShell execution."""

import os
import re
import signal
import subprocess
import sys
import threading
import uuid


TERMINAL_SHELLS = ("cmd", "powershell")
MAX_COMMAND_LENGTH = 2000
MAX_OUTPUT_LENGTH = 50000
MAX_COMMAND_RECORDS = 32
_SENSITIVE_VALUE = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|access[_-]?token|"
    r"refresh[_-]?token|client[_-]?secret|authorization)"
    r"(\s*[:=]\s*|\s+is\s+|\s+)"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----",
    re.IGNORECASE | re.DOTALL,
)
_BEARER = re.compile(r"(?i)\bBearer\s+\S+")
_TOKEN = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|"
    r"AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\."
    r"[A-Za-z0-9_-]{10,})\b"
)


class TerminalManagerError(Exception):
    """Raised when terminal access cannot be safely configured."""


def confirm_in_terminal(action, details):
    """Ask for an explicit typed confirmation in CLI/legacy voice mode."""
    print("\nJARVIS confirmation required: {}".format(action))
    print(details)
    try:
        answer = input("Type YES to continue: ")
    except EOFError:
        return False
    return answer.strip().casefold() == "yes"


class TerminalManager:
    """Run a constrained set of Windows commands and track their processes."""

    def __init__(
        self,
        confirm_callback=None,
        popen_factory=None,
        executable_resolver=None,
        initial_directory=None,
        output_limit=MAX_OUTPUT_LENGTH,
    ):
        self.confirm_callback = confirm_callback
        self._popen = popen_factory or subprocess.Popen
        self._executable_resolver = executable_resolver or self._resolve_executable
        self._cwd = os.path.abspath(
            initial_directory or os.path.expanduser("~")
        )
        self._output_limit = output_limit
        self._records = {}
        self._record_order = []
        self._lock = threading.RLock()

    @staticmethod
    def _resolve_executable(shell):
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        if shell == "cmd":
            return os.path.join(system_root, "System32", "cmd.exe")
        return os.path.join(
            system_root,
            "System32",
            "WindowsPowerShell",
            "v1.0",
            "powershell.exe",
        )

    @property
    def working_directory(self):
        return self._cwd

    def set_working_directory(self, path):
        if not isinstance(path, str) or not path.strip():
            return self._result(False, "rejected", "Folder ka path dena zaroori hai.")
        try:
            candidate = self._validated_directory(path)
        except ValueError as exc:
            return self._result(
                False,
                "rejected",
                str(exc),
            )
        self._cwd = candidate
        return self._result(
            True,
            "completed",
            "Terminal ka working folder set kar diya: {}".format(candidate),
        )

    @staticmethod
    def _validated_directory(path):
        if not isinstance(path, str) or not path.strip():
            raise ValueError("Folder ka path dena zaroori hai.")
        candidate = os.path.expandvars(os.path.expanduser(path.strip()))
        if not os.path.isabs(candidate):
            raise ValueError("Folder ka absolute path dena zaroori hai.")
        candidate = os.path.abspath(candidate)
        if not os.path.isdir(candidate):
            raise ValueError(
                "Yeh folder maujood nahi ya accessible nahi hai: {}".format(candidate)
            )
        return candidate

    def open_terminal(self, shell):
        if shell not in TERMINAL_SHELLS:
            return self._result(False, "rejected", "CMD ya PowerShell select karein.")
        if os.name != "nt":
            return self._result(
                False, "rejected", "CMD aur PowerShell sirf Windows par available hain."
            )
        try:
            executable = self._executable_resolver(shell)
            creation_flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            self._popen(
                [executable],
                cwd=self._cwd,
                creationflags=creation_flags,
                close_fds=True,
            )
        except OSError as exc:
            return self._result(
                False, "failed", "Terminal open nahi ho saka: {}".format(exc)
            )
        label = "CMD" if shell == "cmd" else "PowerShell"
        return self._result(True, "completed", "{} open kar diya.".format(label))

    @staticmethod
    def _path_argument(value, cwd):
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if not value or not re.fullmatch(r"[\w .:\\/-]+", value, re.UNICODE):
            raise ValueError("Path mein unsupported characters hain.")
        candidate = os.path.expanduser(value)
        if not os.path.isabs(candidate):
            candidate = os.path.join(cwd, candidate)
        return os.path.abspath(candidate)

    @staticmethod
    def _system_executable(name):
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        path = os.path.abspath(os.path.join(system_root, "System32", name + ".exe"))
        if not re.fullmatch(r"[\w .:\\/-]+", path, re.UNICODE):
            raise ValueError("Windows system executable path is not safe.")
        return '"{}"'.format(path)

    @staticmethod
    def _python_version_command(shell):
        path = os.path.abspath(sys.executable)
        if not re.fullmatch(r"[\w .:\\/-]+", path, re.UNICODE):
            raise ValueError("Python executable path contains unsupported characters.")
        if shell == "cmd":
            return '"{}" --version'.format(path)
        return "& '{}' --version".format(path)

    def _parse_single(self, shell, command, cwd):
        stripped = command.strip()
        folded = stripped.casefold()
        if not stripped:
            raise ValueError("Command khaali nahi ho sakti.")

        blocked_patterns = (
            r"\bformat(?:\.com)?\b",
            r"\bdiskpart\b",
            r"\breg(?:\.exe)?\s+(?:add|delete|import|restore)\b",
            r"\b(?:set-mppreference|add-mppreference)\b",
            r"\bset-executionpolicy\b",
            r"\b(?:set-netfirewallprofile|netsh\s+advfirewall)\b",
            r"\b(?:start-process\b.*-verb\s+runas|-verb\s+runas)\b",
            r"\b(?:bcdedit|manage-bde)\b",
        )
        if any(re.search(pattern, folded) for pattern in blocked_patterns):
            raise ValueError(
                "Yeh registry, security, disk-format ya administrator operation "
                "is interface se blocked hai."
            )

        if shell == "cmd":
            change = re.fullmatch(r"cd\s+(?:/d\s+)?(.+)", stripped, re.IGNORECASE)
            if change:
                return ("change_directory", self._path_argument(change.group(1), cwd))
            if re.fullmatch(r"cd(?:\s+/d)?", stripped, re.IGNORECASE):
                return ("change_directory", cwd)

            listing = re.fullmatch(
                r"dir(?:\s+(/b))?(?:\s+(.+))?", stripped, re.IGNORECASE
            )
            if listing:
                brief = bool(listing.group(1))
                canonical = "dir{}".format(" /b" if brief else "")
                if listing.group(2):
                    path = self._path_argument(listing.group(2), cwd)
                    canonical += ' "{}"'.format(path)
                return ("safe", canonical)

            if re.fullmatch(r"(?:ver|whoami|hostname|tasklist|systeminfo)", folded):
                if folded == "ver":
                    return ("safe", "ver")
                return ("safe", self._system_executable(folded))
            if re.fullmatch(r"(?:date|time)\s+/t", folded):
                return ("safe", folded)
            if re.fullmatch(r"(?:python|py)\s+(?:--version|-V)", stripped, re.I):
                return ("safe", self._python_version_command(shell))
            where = re.fullmatch(r"where\s+([\w.-]{1,128})", stripped, re.I)
            if where:
                return (
                    "safe",
                    "{} {}".format(
                        self._system_executable("where"), where.group(1)
                    ),
                )
            echo = re.fullmatch(r"echo\s+([\w .,:/-]{1,500})", stripped, re.I)
            if echo:
                return ("safe", "echo {}".format(echo.group(1)))

            delete = re.fullmatch(r"(?:del|erase)\s+(.+)", stripped, re.I)
            if delete:
                path = self._path_argument(delete.group(1), cwd)
                if not os.path.isfile(path) or os.path.islink(path):
                    raise ValueError(
                        "Sirf aik existing regular file delete ki ja sakti hai."
                    )
                return ("confirm", 'del /q "{}"'.format(path))

            stop = re.fullmatch(
                r"taskkill\s+/pid\s+(\d+)(\s+/f)?", stripped, re.I
            )
            if stop:
                return (
                    "confirm",
                    "{} /PID {}{}".format(
                        self._system_executable("taskkill"),
                        stop.group(1),
                        " /F" if stop.group(2) else "",
                    ),
                )

            shutdown = re.fullmatch(
                r"shutdown\s+/(s|r)\s+/t\s+0", stripped, re.I
            )
            if shutdown:
                return (
                    "confirm",
                    "{} /{} /t 0".format(
                        self._system_executable("shutdown"),
                        shutdown.group(1).lower(),
                    ),
                )

        else:
            location = re.fullmatch(
                r"(?:set-location|sl|cd)(?:\s+-literalpath)?\s+(.+)",
                stripped,
                re.I,
            )
            if location:
                return (
                    "change_directory",
                    self._path_argument(location.group(1), cwd),
                )
            if re.fullmatch(r"(?:get-location|pwd)", folded):
                return ("safe", "Get-Location")
            if re.fullmatch(r"(?:get-childitem|gci|ls|dir)", folded):
                return ("safe", "Get-ChildItem")
            listing = re.fullmatch(
                r"(?:get-childitem|gci|ls|dir)"
                r"(?:\s+-(?:path|literalpath)\s+)?(.+)",
                stripped,
                re.I,
            )
            if listing:
                path = self._path_argument(listing.group(1), cwd)
                return (
                    "safe",
                    "Get-ChildItem -LiteralPath '{}'".format(path),
                )
            if re.fullmatch(
                r"(?:get-date|get-psdrive|get-volume|get-computerinfo|"
                r"get-ciminstance\s+win32_operatingsystem)",
                folded,
            ):
                return ("safe", stripped)
            if re.fullmatch(r"(?:python|py)\s+(?:--version|-V)", stripped, re.I):
                return ("safe", self._python_version_command(shell))
            process = re.fullmatch(
                r"get-process(?:\s+-name\s+([\w.-]{1,128}))?", stripped, re.I
            )
            if process:
                return (
                    "safe",
                    "Get-Process" + (
                        " -Name {}".format(process.group(1))
                        if process.group(1)
                        else ""
                    ),
                )
            service = re.fullmatch(
                r"get-service(?:\s+-name\s+([\w.-]{1,128}))?", stripped, re.I
            )
            if service:
                return (
                    "safe",
                    "Get-Service" + (
                        " -Name {}".format(service.group(1))
                        if service.group(1)
                        else ""
                    ),
                )
            get_command = re.fullmatch(r"get-command\s+([\w.-]{1,128})", stripped, re.I)
            if get_command:
                return ("safe", "Get-Command {}".format(get_command.group(1)))
            output = re.fullmatch(
                r"(?:write-output|echo)\s+([\w .,:/-]{1,500})", stripped, re.I
            )
            if output:
                return ("safe", "Write-Output {}".format(output.group(1)))

            remove = re.fullmatch(
                r"remove-item(?:\s+-literalpath)?\s+(.+)", stripped, re.I
            )
            if remove:
                path = self._path_argument(remove.group(1), cwd)
                if not os.path.isfile(path) or os.path.islink(path):
                    raise ValueError(
                        "Sirf aik existing regular file delete ki ja sakti hai."
                    )
                return (
                    "confirm",
                    "Remove-Item -LiteralPath '{}'".format(path),
                )
            stop = re.fullmatch(r"stop-process\s+-id\s+(\d+)", stripped, re.I)
            if stop:
                return ("confirm", "Stop-Process -Id {}".format(stop.group(1)))
            shutdown = re.fullmatch(
                r"stop-computer(?:\s+-force)?", stripped, re.I
            )
            if shutdown:
                return (
                    "confirm",
                    "Stop-Computer -Force"
                    if stripped.casefold().endswith("-force")
                    else "Stop-Computer",
                )

        raise ValueError(
            "Yeh command supported safe-command list mein nahi hai. "
            "Arbitrary shell commands execute nahi kiye jate."
        )

    def _validate_sequence(self, shell, command, cwd):
        if not isinstance(command, str) or not command.strip():
            raise ValueError("Command text dena zaroori hai.")
        if len(command) > MAX_COMMAND_LENGTH:
            raise ValueError(
                "Command {} characters se chhoti honi chahiye.".format(
                    MAX_COMMAND_LENGTH + 1
                )
            )
        if any(character in command for character in ("\0", "\r", "\n")):
            raise ValueError("Command mein newline ya null character allowed nahi.")
        if shell == "cmd":
            if any(token in command for token in ("||", "|", ";", ">", "<")):
                raise ValueError("CMD mein sirf validated '&&' sequence supported hai.")
            if re.search(r"(?<!&)&(?!&)", command):
                raise ValueError("Unvalidated CMD operators allowed nahi.")
            pieces = command.split("&&")
            separator = " && "
        elif shell == "powershell":
            if any(token in command for token in ("&&", "|", ">", "<", "&")):
                raise ValueError(
                    "PowerShell mein sirf validated ';' sequence supported hai."
                )
            pieces = command.split(";")
            separator = "; "
        else:
            raise ValueError("Shell sirf 'cmd' ya 'powershell' ho sakta hai.")

        parsed = [self._parse_single(shell, piece, cwd) for piece in pieces]
        if any(operation == "change_directory" for operation, _ in parsed):
            if len(parsed) != 1 or parsed[0][0] != "change_directory":
                raise ValueError(
                    "Sequence ke andar cd nahi chala sakta; pehle folder set karein."
                )
        return parsed, separator

    def run_command(
        self,
        shell,
        command,
        working_directory=None,
        wait_seconds=10,
    ):
        if shell not in TERMINAL_SHELLS:
            return self._result(False, "rejected", "CMD ya PowerShell select karein.")
        if not isinstance(wait_seconds, int) or isinstance(wait_seconds, bool):
            return self._result(False, "rejected", "Wait time integer honi chahiye.")
        if not 1 <= wait_seconds <= 30:
            return self._result(False, "rejected", "Wait time 1 se 30 seconds tak ho.")
        try:
            cwd = (
                self._validated_directory(working_directory)
                if working_directory is not None
                else self._cwd
            )
            parsed, separator = self._validate_sequence(shell, command, cwd)
            if len(parsed) == 1 and parsed[0][0] == "change_directory":
                return self.set_working_directory(parsed[0][1])
            if any(operation == "confirm" for operation, _ in parsed):
                if len(parsed) != 1:
                    return self._result(
                        False,
                        "rejected",
                        "Confirmation-required command ko sequence mein nahi chala sakta.",
                    )
                if self.confirm_callback is None:
                    return self._result(
                        False,
                        "confirmation_required",
                        "Is command ke liye user confirmation zaroori hai; "
                        "is interface mein confirmation available nahi.",
                    )
                if not self.confirm_callback(
                    "Run a command that changes files or system state",
                    parsed[0][1],
                ):
                    return self._result(
                        False, "cancelled", "User ne command ki confirmation nahi di."
                    )
            safe_command = separator.join(item[1] for item in parsed)
            executable = self._executable_resolver(shell)
            if shell == "cmd":
                arguments = '"{}" /d /s /c "{}"'.format(
                    executable, safe_command
                )
            else:
                ps_command = (
                    "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new(); "
                    "$OutputEncoding = [Console]::OutputEncoding; "
                    "$ErrorActionPreference = 'Stop'; "
                    "try {{ $result = & {{ {} }}; $result | Out-String; "
                    "if ($LASTEXITCODE -ne $null) {{ exit $LASTEXITCODE }}; "
                    "exit 0 }} catch {{ "
                    "[Console]::Error.WriteLine($_.Exception.Message); exit 1 }}"
                ).format(safe_command)
                arguments = [
                    executable,
                    "-NoLogo",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    ps_command,
                ]
            return self._start_and_wait(
                shell,
                command,
                arguments,
                cwd,
                wait_seconds,
                executable=executable if shell == "cmd" else None,
            )
        except ValueError as exc:
            return self._result(False, "rejected", str(exc))
        except TerminalManagerError as exc:
            return self._result(False, "rejected", str(exc))
        except OSError as exc:
            return self._result(
                False, "failed", "Terminal command start nahi ho saka: {}".format(exc)
            )

    def run_powershell_script(
        self, path, working_directory=None, wait_seconds=10
    ):
        if (
            not isinstance(path, str)
            or not path.strip()
            or not os.path.isabs(path)
            or not path.casefold().endswith(".ps1")
            or path.startswith("\\\\")
        ):
            return self._result(
                False, "rejected", "PowerShell script ka absolute .ps1 path dein."
            )
        script_path = os.path.abspath(path)
        if not os.path.isfile(script_path) or os.path.islink(script_path):
            return self._result(
                False,
                "rejected",
                "PowerShell script file nahi mili ya supported nahi: {}".format(
                    script_path
                ),
            )
        if not isinstance(wait_seconds, int) or isinstance(wait_seconds, bool):
            return self._result(False, "rejected", "Wait time integer honi chahiye.")
        if not 1 <= wait_seconds <= 30:
            return self._result(False, "rejected", "Wait time 1 se 30 seconds tak ho.")
        try:
            cwd = (
                self._validated_directory(working_directory)
                if working_directory is not None
                else self._cwd
            )
        except ValueError as exc:
            return self._result(False, "rejected", str(exc))
        if self.confirm_callback is None:
            return self._result(
                False,
                "confirmation_required",
                "Script chalane se pehle explicit user confirmation zaroori hai.",
            )
        if not self.confirm_callback(
            "Run this PowerShell script (it can change files/system settings)",
            script_path,
        ):
            return self._result(False, "cancelled", "User ne script ki confirmation nahi di.")
        try:
            executable = self._executable_resolver("powershell")
            quoted_path = script_path.replace("'", "''")
            ps_command = (
                "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new(); "
                "$OutputEncoding = [Console]::OutputEncoding; "
                "$ErrorActionPreference = 'Stop'; "
                "try {{ $result = & '{}'; $result | Out-String; "
                "if ($LASTEXITCODE -ne $null) {{ exit $LASTEXITCODE }}; "
                "exit 0 }} catch {{ "
                "[Console]::Error.WriteLine($_.Exception.Message); exit 1 }}"
            ).format(quoted_path)
            arguments = [
                executable,
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                ps_command,
            ]
            return self._start_and_wait(
                "powershell",
                "run script: {}".format(script_path),
                arguments,
                cwd,
                wait_seconds,
            )
        except OSError as exc:
            return self._result(
                False, "failed", "PowerShell script start nahi ho saki: {}".format(exc)
            )
        except TerminalManagerError as exc:
            return self._result(False, "rejected", str(exc))

    def _start_and_wait(
        self, shell, command, arguments, cwd, wait_seconds, executable=None
    ):
        if os.name != "nt":
            return self._result(
                False,
                "rejected",
                "CMD aur PowerShell commands sirf Windows par supported hain.",
            )
        with self._lock:
            self._prune_records()
            if len(self._records) >= MAX_COMMAND_RECORDS:
                raise TerminalManagerError(
                    "Too many tracked commands are active; check or cancel existing ones."
                )
        popen_options = {
            "cwd": cwd,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "close_fds": True,
            "creationflags": (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            ),
        }
        if executable is not None:
            popen_options["executable"] = executable
        process = self._popen(arguments, **popen_options)
        command_id = uuid.uuid4().hex[:10]
        record = {
            "id": command_id,
            "shell": shell,
            "command": command,
            "process": process,
            "status": "running",
            "return_code": None,
            "stdout": "",
            "stderr": "",
            "lock": threading.Lock(),
            "io_lock": threading.Lock(),
            "cancel_requested": False,
        }
        with self._lock:
            self._records[command_id] = record
            self._record_order.append(command_id)
        self._refresh(record, wait_seconds)
        return self._record_result(record)

    def _refresh(self, record, timeout):
        if not record["io_lock"].acquire(False):
            return
        try:
            with record["lock"]:
                if record["status"] != "running":
                    return
            try:
                stdout, stderr = record["process"].communicate(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                with record["lock"]:
                    if exc.output is not None:
                        record["stdout"] = self._limit_output(exc.output)
                    if exc.stderr is not None:
                        record["stderr"] = self._limit_output(exc.stderr)
                return
            with record["lock"]:
                record["stdout"] = self._limit_output(stdout)
                record["stderr"] = self._limit_output(stderr)
                record["return_code"] = record["process"].returncode
                if record["cancel_requested"]:
                    record["status"] = "cancelled"
                else:
                    record["status"] = (
                        "completed" if record["return_code"] == 0 else "failed"
                    )
        finally:
            record["io_lock"].release()

    def get_status(self, command_id=None):
        record = self._get_record(command_id, active_only=command_id is None)
        if record is None:
            return self._result(
                False, "not_found", "Koi active ya matching command nahi mili."
            )
        self._refresh(record, 0)
        return self._record_result(record)

    def cancel_command(self, command_id=None):
        record = self._get_record(command_id, active_only=True)
        if record is None:
            return self._result(
                False, "not_found", "Koi running command cancel karne ke liye nahi mili."
            )
        with record["lock"]:
            if record["status"] != "running":
                running = False
                process = record["process"]
            else:
                running = True
                process = record["process"]
                return_code = process.poll()
                if return_code is None:
                    record["cancel_requested"] = True
        if not running:
            return self._record_result(record)
        if return_code is not None:
            self._refresh(record, 0)
            return self._record_result(record)
        try:
            process.send_signal(getattr(signal, "CTRL_BREAK_EVENT", signal.SIGTERM))
        except (AttributeError, OSError, ValueError):
            pass
        try:
            process.terminate()
        except OSError as exc:
            if process.poll() is None:
                return self._result(
                    False,
                    "failed",
                    "Command stop nahi ho saka: {}".format(exc),
                    command_id=record["id"],
                )
        self._refresh(record, 2)
        return self._record_result(record)

    def _get_record(self, command_id, active_only=False):
        with self._lock:
            if command_id is not None:
                record = self._records.get(command_id)
                if active_only and (record is None or record["status"] != "running"):
                    return None
                return record
            for record_id in reversed(self._record_order):
                record = self._records.get(record_id)
                if record and (not active_only or record["status"] == "running"):
                    return record
        return None

    def _prune_records(self):
        while len(self._records) >= MAX_COMMAND_RECORDS:
            removable = next(
                (
                    command_id
                    for command_id in self._record_order
                    if self._records[command_id]["status"] != "running"
                ),
                None,
            )
            if removable is None:
                return
            self._records.pop(removable)
            self._record_order.remove(removable)

    def _record_result(self, record):
        with record["lock"]:
            status = record["status"]
            return_code = record["return_code"]
            stdout = record["stdout"]
            stderr = record["stderr"]
            cancel_requested = record["cancel_requested"]
        if status == "running":
            if cancel_requested:
                status = "cancelling"
                ok = True
                message = "Command stop ki ja rahi hai. Status ke liye ID: {}".format(
                    record["id"]
                )
            else:
                ok = True
                message = "Command abhi chal rahi hai. Status/stop ke liye ID: {}".format(
                    record["id"]
                )
        elif status == "completed":
            ok = return_code == 0
            message = "Command complete hui (exit code {}).".format(
                return_code
            )
        elif status == "cancelled":
            ok = False
            message = "Command cancel kar di gayi."
        else:
            ok = False
            message = "Command fail hui (exit code {}).".format(return_code)
        return self._result(
            ok,
            status,
            message,
            command_id=record["id"],
            shell=record["shell"],
            exit_code=return_code,
            stdout=stdout,
            stderr=stderr,
        )

    def _limit_output(self, output):
        if output is None:
            return ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
        output = _PRIVATE_KEY.sub("[REDACTED PRIVATE KEY]", output)
        output = _BEARER.sub("Bearer [REDACTED]", output)
        output = _SENSITIVE_VALUE.sub(r"\1\2[REDACTED]", output)
        output = _TOKEN.sub("[REDACTED TOKEN]", output)
        if len(output) > self._output_limit:
            return output[:self._output_limit] + "\n...[output truncated]"
        return output

    @staticmethod
    def _result(ok, status, message, **details):
        return {
            "ok": bool(ok),
            "status": status,
            "message": message,
            **details
        }
