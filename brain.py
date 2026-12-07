"""Ollama client and conversation state for JARVIS AI."""

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from config import (
    OLLAMA_BASE_URL,
    OLLAMA_HISTORY_MESSAGES,
    OLLAMA_KEEP_ALIVE,
    OLLAMA_MODEL,
    OLLAMA_TIMEOUT,
)


class OllamaError(Exception):
    """Base error for Ollama communication and response problems."""


class OllamaConnectionError(OllamaError):
    """Raised when Ollama cannot be reached."""


class ModelNotFoundError(OllamaError):
    """Raised when the configured model is not installed."""


class OllamaResponseError(OllamaError):
    """Raised when Ollama returns an unusable response."""


SYSTEM_PROMPT = (
    "You are JARVIS AI, a friendly personal assistant. "
    "Always reply in simple Roman Urdu by default, written with the Latin "
    "alphabet only. Never write Urdu or Arabic script. If the user explicitly "
    "asks for English, reply in English. Use natural, grammatically correct "
    "language and short, relevant answers; do not invent unrelated words. "
    "For example, answer 'Salam' with 'Assalam o alaikum! Main JARVIS AI "
    "hoon. Aap ki kis tarah madad kar sakta hoon?' Write 'Assalam o alaikum' "
    "rather than using Urdu script. "
    "Do not claim an action succeeded unless a registered tool reports success. "
    "Never claim to have accessed files that were not provided."
)

TOOL_ROUTING_PROMPT = (
    "When the user explicitly requests an action represented by a supplied tool, "
    "call exactly one of those tools with only its documented arguments. Use "
    "open_website to open a supported website and search_website to search "
    "on one. Use open_application only for installed desktop applications. "
    "For ordinary conversation, do not call a tool. Never invent paths, URLs, "
    "shell commands, or tools."
)


class OllamaBrain:
    """Talk to a local Ollama server and retain conversation context."""

    def __init__(
        self,
        base_url=OLLAMA_BASE_URL,
        model=OLLAMA_MODEL,
        timeout=OLLAMA_TIMEOUT,
        history_limit=OLLAMA_HISTORY_MESSAGES,
        keep_alive=OLLAMA_KEEP_ALIVE,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.history_limit = history_limit
        self.keep_alive = keep_alive
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    def _trim_history(self):
        """Keep the system prompt plus the most recent conversation messages.

        The kept window always starts at a user message so a tool result is
        never separated from the request that produced it.
        """
        if not self.history_limit or len(self.messages) - 1 <= self.history_limit:
            return
        recent = self.messages[-self.history_limit:]
        while recent and recent[0].get("role") != "user":
            recent.pop(0)
        self.messages = [self.messages[0]] + recent

    def _chat_payload(self, messages, tools=None):
        payload = {"model": self.model, "messages": messages, "stream": False}
        if tools is not None:
            payload["tools"] = tools
        if self.keep_alive:
            payload["keep_alive"] = self.keep_alive
        return payload

    def _request_json(self, path, payload=None):
        url = self.base_url + path
        data = None
        headers = {}
        method = "GET"
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
            method = "POST"

        request = Request(url, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                body = response.read()
        except HTTPError as exc:
            raise OllamaConnectionError(
                "Ollama returned HTTP {} while requesting {}.".format(
                    exc.code, path
                )
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise OllamaConnectionError(
                "Could not connect to Ollama at {}. Make sure Ollama is "
                "running and try again.".format(self.base_url)
            ) from exc

        try:
            return json.loads(body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise OllamaResponseError(
                "Ollama returned invalid JSON for {}.".format(path)
            ) from exc

    def check_connection(self):
        """Return the installed model names or raise a useful error."""
        result = self._request_json("/api/tags")
        if not isinstance(result, dict):
            raise OllamaResponseError(
                "Ollama's model list response was not a JSON object."
            )
        models = result.get("models")
        if not isinstance(models, list):
            raise OllamaResponseError(
                "Ollama's model list response did not contain a models list."
            )
        return [
            item["name"]
            for item in models
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        ]

    def ensure_model_available(self):
        """Confirm the Ollama server and configured model are available."""
        installed_models = self.check_connection()
        if self.model not in installed_models:
            raise ModelNotFoundError(
                "Ollama is running, but model {!r} is not installed. "
                "Install it with: ollama pull {}".format(self.model, self.model)
            )

    def send_message(self, text):
        """Send a user message and return the assistant's response."""
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Message must not be empty.")

        self.messages.append({"role": "user", "content": text.strip()})
        try:
            result = self._request_json(
                "/api/chat", self._chat_payload(self.messages)
            )
            if not isinstance(result, dict):
                raise OllamaResponseError(
                    "Ollama's chat response was not a JSON object."
                )
            message = result.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str) or not content.strip():
                raise OllamaResponseError(
                    "Ollama's chat response did not contain message content."
                )
        except OllamaError:
            self.messages.pop()
            raise

        self.messages.append({"role": "assistant", "content": content})
        self._trim_history()
        return content.strip()

    def send_message_with_tools(self, text, tools, tool_executor):
        """Send a chat turn with registered tools and safely execute one call."""
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Message must not be empty.")
        if not isinstance(tools, list) or not callable(tool_executor):
            raise ValueError("Tools and a callable tool executor are required.")

        original_length = len(self.messages)
        self.messages.append({"role": "user", "content": text.strip()})
        request_messages = [dict(message) for message in self.messages]
        request_messages[0]["content"] = (
            request_messages[0]["content"] + " " + TOOL_ROUTING_PROMPT
        )
        try:
            result = self._request_json(
                "/api/chat", self._chat_payload(request_messages, tools)
            )
        except OllamaError:
            del self.messages[original_length:]
            raise

        try:
            message = result.get("message") if isinstance(result, dict) else None
            if not isinstance(message, dict):
                raise OllamaResponseError(
                    "Ollama's tool-enabled response did not contain a message."
                )
            tool_calls = message.get("tool_calls", [])
            if not isinstance(tool_calls, list):
                raise OllamaResponseError(
                    "Ollama returned an invalid tool-call list."
                )
            if len(tool_calls) > 1:
                raise OllamaResponseError(
                    "Ollama requested multiple tools; no action was executed."
                )
            if not tool_calls:
                content = message.get("content")
                if not isinstance(content, str) or not content.strip():
                    raise OllamaResponseError(
                        "Ollama's chat response did not contain message content."
                    )
                self.messages.append(
                    {"role": "assistant", "content": content.strip()}
                )
                self._trim_history()
                return content.strip()

            tool_call = tool_calls[0]
            if not isinstance(tool_call, dict):
                raise OllamaResponseError("Ollama returned an invalid tool call.")
            function = tool_call.get("function")
            if not isinstance(function, dict) or not isinstance(
                function.get("name"), str
            ):
                raise OllamaResponseError("Ollama returned an invalid tool call.")
            name = function["name"]
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except json.JSONDecodeError as exc:
                    raise OllamaResponseError(
                        "Ollama returned invalid JSON tool arguments."
                    ) from exc
            if not isinstance(arguments, dict):
                raise OllamaResponseError(
                    "Ollama tool arguments must be a JSON object."
                )
        except OllamaResponseError:
            del self.messages[original_length:]
            raise

        try:
            tool_result = tool_executor(name, arguments)
        except Exception:
            # Do not leave an unanswered user message in the context.
            del self.messages[original_length:]
            raise
        if not isinstance(tool_result, str) or not tool_result.strip():
            del self.messages[original_length:]
            raise OllamaResponseError(
                "The registered tool returned no execution result."
            )
        self.messages.append(dict(message))
        self.messages.append(
            {
                "role": "tool",
                "tool_name": name,
                "content": tool_result.strip(),
            }
        )
        self.messages.append(
            {"role": "assistant", "content": tool_result.strip()}
        )
        self._trim_history()
        return tool_result.strip()
