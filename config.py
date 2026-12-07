"""Configuration for the local JARVIS AI Ollama connection."""

OLLAMA_BASE_URL = "http://localhost:11434"
OLLAMA_MODEL = "qwen2.5:3b"
OLLAMA_TIMEOUT = 120  # A cold model load on a laptop CPU can exceed 60 s.
OLLAMA_KEEP_ALIVE = "30m"  # Keep the model in memory between commands.
# Conversation messages kept after the system prompt. Small models get slower
# and less accurate as the context grows.
OLLAMA_HISTORY_MESSAGES = 20

# Voice input and output settings.
VOICE_MODE = "push-to-talk"
VOICE_WAKE_WORD = "jarvis"
VOICE_STOP_COMMANDS = ("stop listening", "listening band karo")
VOICE_EXIT_COMMANDS = ("exit", "quit")
MICROPHONE_DEVICE = None  # None selects the Windows default input device.
VOICE_SAMPLE_RATE = 16000
VOICE_PTT_MAX_SECONDS = 10
VOICE_PTT_CHUNK_SECONDS = 0.1
VOICE_CONTINUOUS_CHUNK_SECONDS = 0.5
VOICE_CONTINUOUS_SILENCE_SECONDS = 0.8
VOICE_MAX_UTTERANCE_SECONDS = 20
VOICE_SPEECH_RMS_THRESHOLD = 0.008
WHISPER_MODEL_SIZE = "small"
WHISPER_LANGUAGE = None  # None enables automatic language detection.
WHISPER_DEVICE = "cpu"
WHISPER_COMPUTE_TYPE = "int8"
# Example phrases nudge Whisper towards Roman Urdu spelling of commands.
WHISPER_INITIAL_PROMPT = (
    "Jarvis, Chrome kholo. YouTube par AI news search karo. "
    "D drive mein latest video dhoondo. Notepad open karo."
)
TTS_RATE = 165
TTS_VOLUME = 1.0
TTS_VOICE_ID = None  # None selects the Windows default speech voice.

# Video file extensions searched within folders saved in settings.json.
VIDEO_EXTENSIONS = (
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
    ".wmv",
    ".flv",
    ".webm",
    ".m4v",
    ".mpeg",
    ".mpg",
    ".3gp",
    ".ts",
    ".mts",
    ".m2ts",
    ".ogv",
    ".vob",
)
