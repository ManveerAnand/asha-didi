import asyncio
import json
import os
import time
from dataclasses import dataclass, field

# Benchmarked on the 16-case stratified eval (free tier):
# gemini-3.5-flash-lite: 81.2% accuracy, 2.0 s median (0.9 s for visits), zero timeouts.
# gemini-3.5-flash: timed out (>4.5 s) on full tool+roster turns and hit tighter free-tier RPM limits.
GEMINI_PRIMARY_MODEL = "gemini-3.5-flash-lite"
GEMINI_FALLBACK_MODEL = "gemini-3.5-flash"
GEMINI_MODEL = GEMINI_PRIMARY_MODEL
SARVAM_MODEL = "sarvam-105b"
SARVAM_URL = "https://api.sarvam.ai/v1/chat/completions"
MODEL_SECONDS = 5.5
CALL_SECONDS = 4.0


GEMINI_KEY_ENV_VARS = (
    "GEMINI_API_KEY",
    "GEMINI_API_KEY_2",
    "GEMINI_API_KEY_3",
    "GEMINI_API_KEY_4",
    "GEMINI_API_KEY_5",
)


def configured_gemini_keys() -> list[str]:
    """Return configured Gemini keys in strict priority order, deduplicated."""
    seen: set[str] = set()
    keys: list[str] = []
    for env in GEMINI_KEY_ENV_VARS:
        val = os.getenv(env, "").strip()
        if val and val not in seen:
            seen.add(val)
            keys.append(val)
    return keys


def providers():
    # GEMINI_API_KEY..GEMINI_API_KEY_5 are tried in strict priority order when an earlier key is rate-limited or slow.
    # For Sarvam, only the single active non-exhausted key is yielded so backup credits are never burned accidentally.
    from app.voice import sarvam

    for key in configured_gemini_keys():
        yield "gemini", key
    if (sarvam_key := sarvam.active_key()) is not None:
        yield "sarvam", sarvam_key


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
    def __init__(self, client, name, key, system, context, tools, *, model=None):
        self.client = client
        self.name = name
        context = json.dumps(context, ensure_ascii=False)
        if name == "gemini":
            chosen = os.getenv("GEMINI_MODEL", "").strip().removeprefix("models/") or model or GEMINI_MODEL
            self.url = f"https://generativelanguage.googleapis.com/v1beta/models/{chosen}:generateContent"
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
        if self.name == "sarvam":
            from app.voice import sarvam

            if sarvam.is_quota_response(response.status_code, response.text):
                sarvam.mark_no_credits(self.headers.get("api-subscription-key", ""), f"LLM HTTP {response.status_code}")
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
