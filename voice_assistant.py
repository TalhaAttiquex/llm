"""Optional microphone, speech recognition, and speech output for JARVIS."""

import importlib
import math
import re

from brain import OllamaError
from config import (
    MICROPHONE_DEVICE,
    TTS_RATE,
    TTS_VOICE_ID,
    TTS_VOLUME,
    VOICE_CONTINUOUS_CHUNK_SECONDS,
    VOICE_CONTINUOUS_SILENCE_SECONDS,
    VOICE_EXIT_COMMANDS,
    VOICE_MAX_UTTERANCE_SECONDS,
    VOICE_MODE,
    VOICE_PTT_CHUNK_SECONDS,
    VOICE_PTT_MAX_SECONDS,
    VOICE_SAMPLE_RATE,
    VOICE_SPEECH_RMS_THRESHOLD,
    VOICE_STOP_COMMANDS,
    VOICE_WAKE_WORD,
    WHISPER_COMPUTE_TYPE,
    WHISPER_DEVICE,
    WHISPER_INITIAL_PROMPT,
    WHISPER_LANGUAGE,
    WHISPER_MODEL_SIZE,
)
from desktop_controller import DesktopController
from file_manager import FileManager
from folder_settings import FolderSettingsError
from jarvis.pipeline import (
    CommandPipeline,
    TerminalAnnouncementListener,
    prefers_filesystem_tools,
    speech_summary,
)
from terminal_manager import TerminalManager, confirm_in_terminal


VOICE_INSTALL_COMMAND = (
    r'& ".\.venv312\Scripts\python.exe" -m pip install -r requirements.txt'
)


class VoiceError(Exception):
    """Base error for optional voice input and output."""


class VoiceDependencyError(VoiceError):
    """Raised when an optional voice dependency is not installed."""


class VoiceMicrophoneError(VoiceError):
    """Raised when microphone capture fails."""


class VoiceRecognitionError(VoiceError):
    """Raised when the speech recognition model cannot be used."""


class VoiceAudioError(VoiceError):
    """Raised when speech synthesis fails."""


class VoiceConfigurationError(VoiceError):
    """Raised when voice settings in config.py are invalid."""


def _normalize(text):
    return re.sub(r"[^\w\s]", " ", text.lower(), flags=re.UNICODE).strip()


def _phrase_match(text, phrase):
    normalized_phrase = _normalize(phrase)
    if not normalized_phrase:
        return None
    pattern = r"(?<!\w)" + re.escape(normalized_phrase) + r"(?!\w)"
    return re.search(pattern, _normalize(text), flags=re.UNICODE)


class VoiceAssistant:
    """Voice front end using an existing OllamaBrain instance."""

    def __init__(self, brain):
        if (
            VOICE_SAMPLE_RATE <= 0
            or VOICE_PTT_MAX_SECONDS <= 0
            or VOICE_PTT_CHUNK_SECONDS <= 0
        ):
            raise VoiceConfigurationError(
                "Voice sample rate and recording duration must be positive."
            )
        if VOICE_CONTINUOUS_CHUNK_SECONDS <= 0:
            raise VoiceConfigurationError(
                "Continuous recording chunk duration must be positive."
            )
        if VOICE_CONTINUOUS_SILENCE_SECONDS <= 0 or VOICE_MAX_UTTERANCE_SECONDS <= 0:
            raise VoiceConfigurationError(
                "Continuous silence and utterance limits must be positive."
            )
        if not VOICE_WAKE_WORD.strip():
            raise VoiceConfigurationError("VOICE_WAKE_WORD must not be empty.")
        if not 0 <= TTS_VOLUME <= 1:
            raise VoiceConfigurationError("TTS_VOLUME must be between 0 and 1.")

        self.brain = brain
        self.desktop_controller = DesktopController(
            brain,
            terminal_manager=TerminalManager(confirm_callback=confirm_in_terminal),
        )
        try:
            self.file_manager = FileManager()
        except FolderSettingsError as exc:
            raise VoiceError(
                "Could not load saved folders from settings.json: {}".format(exc)
            ) from exc
        self._audio = None
        self._numpy = None
        self._whisper_model = None
        self._tts_engine = None

    def _load_audio_libraries(self):
        if self._audio is not None:
            return
        try:
            self._audio = importlib.import_module("sounddevice")
            self._numpy = importlib.import_module("numpy")
        except (ImportError, OSError) as exc:
            raise VoiceDependencyError(
                "Voice audio dependencies could not be loaded. From the project "
                "folder run: {}".format(VOICE_INSTALL_COMMAND)
            ) from exc

    def _load_whisper(self):
        if self._whisper_model is not None:
            return
        try:
            whisper = importlib.import_module("faster_whisper")
        except (ImportError, OSError) as exc:
            raise VoiceDependencyError(
                "faster-whisper or one of its native dependencies could not be "
                "loaded. From the project folder run: {}".format(
                    VOICE_INSTALL_COMMAND
                )
            ) from exc
        try:
            self._whisper_model = whisper.WhisperModel(
                WHISPER_MODEL_SIZE,
                device=WHISPER_DEVICE,
                compute_type=WHISPER_COMPUTE_TYPE,
            )
        except Exception as exc:
            raise VoiceRecognitionError(
                "Could not load Whisper model {!r}. Check the model setting, "
                "available memory, and internet access for its first download."
                .format(WHISPER_MODEL_SIZE)
            ) from exc

    def _load_tts(self):
        if self._tts_engine is not None:
            return
        try:
            pyttsx3 = importlib.import_module("pyttsx3")
        except (ImportError, OSError) as exc:
            raise VoiceDependencyError(
                "pyttsx3 could not be loaded. From the project folder run: "
                "{}".format(VOICE_INSTALL_COMMAND)
            ) from exc
        try:
            engine = pyttsx3.init()
            engine.setProperty("rate", TTS_RATE)
            engine.setProperty("volume", TTS_VOLUME)
            if TTS_VOICE_ID:
                engine.setProperty("voice", TTS_VOICE_ID)
            self._tts_engine = engine
        except Exception as exc:
            raise VoiceAudioError(
                "Could not initialize Windows text-to-speech. Check that a "
                "Windows speech voice is installed."
            ) from exc

    def _initialize(self):
        self._load_audio_libraries()
        self._load_whisper()
        self._load_tts()

    def _record_audio(self, seconds):
        self._load_audio_libraries()
        frames = int(seconds * VOICE_SAMPLE_RATE)
        try:
            return self._audio.rec(
                frames,
                samplerate=VOICE_SAMPLE_RATE,
                channels=1,
                dtype="float32",
                device=MICROPHONE_DEVICE,
                blocking=True,
            )
        except Exception as exc:
            raise VoiceMicrophoneError(
                "Could not record from the microphone. Check Windows microphone "
                "privacy settings, the default input device, and "
                "MICROPHONE_DEVICE in config.py."
            ) from exc

    def _record_push_to_talk(self):
        """Record until Enter is pressed again or the configured limit is reached."""
        self._load_audio_libraries()
        try:
            import msvcrt
        except ImportError as exc:
            raise VoiceMicrophoneError(
                "Push-to-talk key capture requires a Windows terminal."
            ) from exc

        block_frames = max(1, int(VOICE_PTT_CHUNK_SECONDS * VOICE_SAMPLE_RATE))
        maximum_frames = int(VOICE_PTT_MAX_SECONDS * VOICE_SAMPLE_RATE)
        chunks = []
        recorded_frames = 0
        try:
            with self._audio.InputStream(
                samplerate=VOICE_SAMPLE_RATE,
                channels=1,
                dtype="float32",
                device=MICROPHONE_DEVICE,
                blocksize=block_frames,
            ) as stream:
                print("Recording... press Enter again to stop.")
                while recorded_frames < maximum_frames:
                    frames = min(block_frames, maximum_frames - recorded_frames)
                    audio, overflowed = stream.read(frames)
                    chunks.append(audio.copy())
                    recorded_frames += frames
                    if overflowed:
                        print("Microphone warning: some audio frames were lost.")
                    if msvcrt.kbhit() and msvcrt.getch() in (b"\r", b"\n"):
                        break
            print()
            return self._numpy.concatenate(chunks, axis=0)
        except Exception as exc:
            raise VoiceMicrophoneError(
                "Could not record from the microphone. Check Windows microphone "
                "privacy settings, the default input device, and "
                "MICROPHONE_DEVICE in config.py."
            ) from exc

    def _transcribe(self, audio):
        self._load_whisper()
        try:
            audio = self._numpy.asarray(audio, dtype=self._numpy.float32).reshape(-1)
            segments, _ = self._whisper_model.transcribe(
                audio,
                language=WHISPER_LANGUAGE,
                initial_prompt=WHISPER_INITIAL_PROMPT or None,
                vad_filter=True,
            )
            return " ".join(
                segment.text.strip() for segment in segments if segment.text.strip()
            ).strip()
        except Exception as exc:
            raise VoiceRecognitionError(
                "Speech recognition failed. Check the Whisper settings and "
                "try speaking clearly."
            ) from exc

    def _speak(self, text):
        self._load_tts()
        try:
            self._tts_engine.say(text)
            self._tts_engine.runAndWait()
        except Exception as exc:
            raise VoiceAudioError(
                "Windows text-to-speech could not play the response. "
                "Check the selected output device and speech voice."
            ) from exc

    def _listen_for_utterance(self):
        """Wait for speech and return its transcript ("" if none was heard).

        Uses one continuous input stream, so no audio is lost between chunks
        (the previous implementation reopened the microphone every chunk).
        """
        import threading

        from jarvis.voice_io import MicrophoneError, MicrophoneStream

        self._load_audio_libraries()
        stream = MicrophoneStream(
            sounddevice=self._audio,
            numpy=self._numpy,
            block_seconds=min(0.1, VOICE_CONTINUOUS_CHUNK_SECONDS),
        )
        try:
            audio = stream.listen_for_utterance(
                threading.Event(),
                threshold=VOICE_SPEECH_RMS_THRESHOLD,
                silence_seconds=VOICE_CONTINUOUS_SILENCE_SECONDS,
                max_seconds=VOICE_MAX_UTTERANCE_SECONDS,
            )
        except MicrophoneError as exc:
            raise VoiceMicrophoneError(str(exc)) from exc
        if audio is None:
            return ""
        return self._transcribe(audio)

    @staticmethod
    def _matches_any(text, phrases):
        return any(_phrase_match(text, phrase) for phrase in phrases)

    @staticmethod
    def _remove_phrase(text, phrase):
        match = re.search(
            r"(?<!\w)" + re.escape(phrase) + r"(?!\w)",
            text,
            flags=re.IGNORECASE | re.UNICODE,
        )
        if match is None:
            return text.strip()
        return (text[:match.start()] + " " + text[match.end():]).strip(" ,.!?")

    def _reply(self, text):
        """Run a voice command through the same pipeline as text chat."""
        if not text.strip():
            return
        pipeline = CommandPipeline(self.desktop_controller, self.file_manager)
        try:
            result = pipeline.run(
                text,
                listener=TerminalAnnouncementListener(
                    lambda description: print(
                        "JARVIS plan: {}".format(description), flush=True
                    )
                ),
            )
        except OllamaError as exc:
            print("JARVIS error: {}".format(exc))
            return
        print("JARVIS: {}".format(result.response))
        self._speak(speech_summary(result.response) or result.response)

    @staticmethod
    def _uses_registered_filesystem_tool(text):
        """Kept for compatibility; the rule now lives in the shared pipeline."""
        return prefers_filesystem_tools(text)

    def run_push_to_talk(self):
        print(
            "Push-to-talk mode. Press Enter to start recording, then press "
            "Enter again to stop (maximum {} seconds). Say 'stop listening' "
            "to return to text chat.".format(VOICE_PTT_MAX_SECONDS)
        )
        while True:
            try:
                input("Press Enter to talk (Ctrl+C to exit)... ")
            except (EOFError, KeyboardInterrupt):
                return True

            try:
                transcript = self._transcribe(self._record_push_to_talk())
            except KeyboardInterrupt:
                return True
            if not transcript:
                print("No speech detected. Try again.")
                continue
            print("You (voice): {}".format(transcript))
            if self._matches_any(transcript, VOICE_STOP_COMMANDS):
                return False
            if self._matches_any(transcript, VOICE_EXIT_COMMANDS):
                return True
            self._reply(transcript)

    def run_continuous(self):
        print(
            "Continuous mode is listening. Say {!r}, then your message. "
            "Say 'stop listening' at any time to return to text chat."
            .format(VOICE_WAKE_WORD)
        )
        waiting_for_command = False
        while True:
            transcript = self._listen_for_utterance()
            if not transcript:
                continue
            print("You (voice): {}".format(transcript))
            if self._matches_any(transcript, VOICE_STOP_COMMANDS):
                return False
            if self._matches_any(transcript, VOICE_EXIT_COMMANDS):
                return True

            wake_match = _phrase_match(transcript, VOICE_WAKE_WORD)
            if waiting_for_command:
                command = transcript
                if wake_match:
                    command = self._remove_phrase(transcript, VOICE_WAKE_WORD)
            elif wake_match:
                command = self._remove_phrase(transcript, VOICE_WAKE_WORD)
            else:
                print("Wake word not heard; say {!r} to begin.".format(VOICE_WAKE_WORD))
                continue

            if not command:
                waiting_for_command = True
                print("I'm listening for your message.")
                continue

            waiting_for_command = False
            self._reply(command)

    def run(self, mode=VOICE_MODE):
        if mode not in ("push-to-talk", "continuous"):
            raise VoiceConfigurationError(
                "Unsupported voice mode: {}".format(mode)
            )
        self._initialize()
        if mode == "continuous":
            return self.run_continuous()
        return self.run_push_to_talk()
