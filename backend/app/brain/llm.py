import asyncio
import json
import os
import time
from dataclasses import dataclass, field

GEMINI_MODEL = "gemini-3.5-flash-lite"
SARVAM_MODEL = "sarvam-105b"
SARVAM_URL = "https://api.sarvam.ai/v1/chat/completions"
MODEL_SECONDS = 7.0
CALL_SECONDS = 4.0


def providers():
    # GEMINI_API_KEY_2 (another free-tier account) is tried when the first key is rate-limited or slow.
    from app.voice import sarvam

    for env in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY"):
        key = os.getenv(env, "").strip()
        if not key:
            continue
        if env == "SARVAM_API_KEY" and sarvam.sarvam_status() == "no_credits":
            continue
        yield env.split("_")[0].lower(), key


@dataclass
class TurnBudget:
    started: float = field(default_factory=time.monotonic)
    rounds: int = 0
    fallback_reason: str = "none"

    def remaining(self):
        return max(0.0, MODEL_SECONDS - (time.monotonic() - self.started))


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

    async def complete(self, budget):
        remaining = min(CALL_SECONDS, budget.remaining())
        if remaining <= 0:
            raise TimeoutError
        budget.rounds += 1
        async with asyncio.timeout(remaining):
            response = await self.client.post(self.url, headers=self.headers, json=self.payload, timeout=remaining)
        response.raise_for_status()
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
