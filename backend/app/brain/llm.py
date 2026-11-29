import json
import os
from dataclasses import dataclass

GEMINI_MODEL = "gemini-3.5-flash-lite"
SARVAM_MODEL = "sarvam-105b"
SARVAM_URL = "https://api.sarvam.ai/v1/chat/completions"


def provider():
    for name in ("gemini", "sarvam"):
        key = os.getenv(f"{name.upper()}_API_KEY", "").strip()
        if key:
            return name, key
    return None


@dataclass
class Completion:
    message: dict
    calls: list
    text: str


class Chat:
    def __init__(self, client, name, key, system, context, tools):
        self.client = client
        self.name = name
        context = json.dumps(context, ensure_ascii=False)
        if name == "gemini":
            model = os.getenv("GEMINI_MODEL", "").strip().removeprefix("models/") or GEMINI_MODEL
            self.url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            self.headers = {"x-goog-api-key": key}
            self.messages = [{"role": "user", "parts": [{"text": context}]}]
            self.payload = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": self.messages,
                "tools": [{"functionDeclarations": [
                    {"name": tool["name"], "description": tool["description"],
                     "parametersJsonSchema": tool["parameters"]}
                    for tool in tools
                ]}],
                "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}},
                # Tool picking needs little reasoning; minimal thinking cuts ~0.3 s per round.
                "generationConfig": {"thinkingConfig": {"thinkingLevel": "minimal"}},
            }
        else:
            self.url = SARVAM_URL
            self.headers = {"api-subscription-key": key}
            self.messages = [{"role": "system", "content": system}, {"role": "user", "content": context}]
            self.payload = {
                "model": SARVAM_MODEL,
                "messages": self.messages,
                "tools": [{"type": "function", "function": tool} for tool in tools],
                "tool_choice": "auto",
                "reasoning_effort": None,
                "max_tokens": 1024,
            }

    def complete(self):
        for attempt in range(2):
            response = self.client.post(self.url, headers=self.headers, json=self.payload, timeout=10.0)
            if attempt == 0 and (response.status_code == 429 or response.status_code >= 500):
                continue
            response.raise_for_status()
            break
        if self.name == "gemini":
            body = response.json()
            candidates = body.get("candidates") or []
            if not candidates:
                reason = (body.get("promptFeedback") or {}).get("blockReason", "unspecified")
                raise ValueError(f"Gemini returned no candidate ({reason})")
            candidate = candidates[0]
            message = candidate.get("content") or {}
            parts = message.get("parts") or []
            if not parts:
                raise ValueError(f"Gemini returned no content parts ({candidate.get('finishReason', 'unspecified')})")
            calls = [part["functionCall"] for part in parts if "functionCall" in part]
            text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        else:
            message = response.json()["choices"][0]["message"]
            calls = message.get("tool_calls") or []
            text = message.get("content") or ""
        return Completion(message, calls, text)

    def respond(self, completion, dispatch):
        # Preserve Gemini's original model parts, including thought signatures.
        self.messages.append(completion.message)
        if self.name == "gemini":
            parts = []
            for call in completion.calls:
                result = {"name": call["name"], "response": dispatch(call["name"], call.get("args", {}))}
                if "id" in call:
                    result["id"] = call["id"]
                parts.append({"functionResponse": result})
            self.messages.append({"role": "user", "parts": parts})
        else:
            for call in completion.calls:
                function = call["function"]
                try:
                    args = json.loads(function["arguments"])
                except (TypeError, ValueError):
                    args = None
                result = dispatch(function["name"], args)
                self.messages.append({
                    "role": "tool", "tool_call_id": call["id"],
                    "content": json.dumps(result, ensure_ascii=False),
                })
