import base64

import httpx


STT_MODEL = "saaras:v4"
TTS_MODEL = "bulbul:v4-flash"
TTS_SPEAKER = "simran_hi_conversation"
_BASE_URL = "https://api.sarvam.ai"


async def transcribe(key: str, audio: bytes, filename: str, content_type: str) -> str:
    async with httpx.AsyncClient(timeout=12.0) as client:
        response = await client.post(
            f"{_BASE_URL}/speech-to-text",
            headers={"api-subscription-key": key},
            files={"file": (filename, audio, content_type)},
            data={"model": STT_MODEL, "language_code": "hi-IN", "mode": "codemix"},
        )
        response.raise_for_status()
        transcript = response.json()["transcript"]
        if not isinstance(transcript, str):
            raise ValueError("Invalid Sarvam transcript")
        return transcript.strip()


async def synthesize(key: str, text: str, language: str) -> bytes:
    async with httpx.AsyncClient(timeout=12.0) as client:
        response = await client.post(
            f"{_BASE_URL}/text-to-speech",
            headers={"api-subscription-key": key},
            json={
                "text": text,
                "language_code": language,
                "model": TTS_MODEL,
                "speaker": TTS_SPEAKER,
                "output_audio_codec": "wav",
                "pace": 1.0,
                "temperature": 0.5,
            },
        )
        response.raise_for_status()
        audio = base64.b64decode(response.json()["audios"][0], validate=True)
        if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
            raise ValueError("Invalid Sarvam WAV")
        return audio
