import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from app.nlu.numbers import number_words_hi

from . import sarvam


BUNDLED_DIR = Path(__file__).resolve().parents[1] / "data" / "speech"
MAX_RUNTIME_FILES = 500
MEDIA_TYPES = {".mp3": "audio/mpeg", ".wav": "audio/wav"}
_ABBREVIATIONS = {"PHC": "पी एच सी", "ANM": "सुपरवाइज़र", "BP": "बी पी"}
_SPELLED_ANM_RE = re.compile(r"ए\s*\.?\s*एन\s*\.?\s*एम\.?|एएनएम(?:\s+दीदी)?")


def normalize_text(text):
    # Match the client's spoken expansions for direct API callers and offline baking.
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"₹\s*(\d[\d,]*(?:\.\d+)?)", r"\1 रुपये", text)
    text = re.sub(r"\s*₹", " रुपये", text)
    text = _SPELLED_ANM_RE.sub("सुपरवाइज़र", text)
    text = re.sub(r"(?<![A-Za-z0-9_])(PHC|ANM|BP)(?![A-Za-z0-9_])",
                  lambda match: _ABBREVIATIONS[match[0].upper()], text, flags=re.IGNORECASE)
    return " ".join(text.split())


def _number_hi(value: int) -> str:
    for size, name in ((100_000, "लाख"), (1000, "हज़ार")):
        if value >= size:
            high, low = divmod(value, size)
            return f"{_number_hi(high)} {name} {_number_hi(low) if low else ''}".strip()
    return number_words_hi(value)


def _digits_hi(digits: str) -> str:
    return " ".join(number_words_hi(int(digit)) for digit in digits)


def spoken_numbers(text: str) -> str:
    """Digits as Hindi words: 150/95, 102.4, 1,350. Decimals, leading zeros and phone numbers go digit by digit."""
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = re.sub(r"(\d), रुपये", r"\1 रुपये,", text)  # normalize_text takes "₹250," with its comma
    text = re.sub(r"(?<=\d)\s*/\s*(?=\d)", " बटे ", text)

    def words(match):
        whole, fraction = match[1], match[2]
        one_by_one = len(whole) > 6 or (len(whole) > 1 and int(whole[0]) == 0)
        spoken = _digits_hi(whole) if one_by_one else _number_hi(int(whole))
        return f" {spoken} दशमलव {_digits_hi(fraction)} " if fraction else f" {spoken} "

    text = " ".join(re.sub(r"(\d+)(?:\.(\d+))?", words, text).split())
    return re.sub(r" (?=[,.?!।])", "", text)


def cache_key(text, lang, voice=None):
    """One entry per (model, speaker). The default is Bulbul, whose keys the baked clips and the phone also use."""
    identity = "\0".join((*(voice or (sarvam.TTS_MODEL, sarvam.TTS_SPEAKER)), lang, normalize_text(text)))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def runtime_dir():
    configured = os.getenv("TTS_CACHE_DIR")
    return Path(configured or ("/data/tts-cache" if Path("/.dockerenv").is_file() else "./tts-cache"))


def find_audio(key, directory):
    for root, status, extensions in (
        (BUNDLED_DIR, "bundled", (".mp3",)),
        (directory, "hit", MEDIA_TYPES),
    ):
        for extension in extensions:
            path = root / f"{key}{extension}"
            try:
                audio = path.read_bytes()
            except OSError:
                continue
            if audio:
                if status == "hit":
                    try:
                        os.utime(path, None)
                    except OSError:
                        pass
                return audio, MEDIA_TYPES[extension], status
    return None


def convert_mp3(audio, ffmpeg):
    return subprocess.run(
        [ffmpeg, "-v", "error", "-f", "wav", "-i", "pipe:0", "-ac", "1",
         "-codec:a", "libmp3lame", "-b:a", "96k", "-f", "mp3", "pipe:1"],
        input=audio, capture_output=True, check=True, timeout=20,
    ).stdout


def is_mp3(audio: bytes) -> bool:
    return len(audio) >= 2 and (audio[:3] == b"ID3" or (audio[0] == 0xFF and (audio[1] & 0xE0) == 0xE0))


def runtime_format(audio):
    if is_mp3(audio):
        return audio, ".mp3"
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        try:
            mp3 = convert_mp3(audio, ffmpeg)
            if mp3:
                return mp3, ".mp3"
        except (OSError, subprocess.SubprocessError):
            pass
    return audio, ".wav"


def write_audio(path, audio):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(temp.name)
    try:
        with temp:
            temp.write(audio)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def store_runtime(directory, key, extension, audio):
    write_audio(directory / f"{key}{extension}", audio)
    entries = []
    for path in directory.iterdir():
        if path.suffix in MEDIA_TYPES and re.fullmatch(r"[0-9a-f]{64}", path.stem):
            try:
                entries.append((path.stat().st_mtime_ns, path))
            except FileNotFoundError:
                continue
    excess = len(entries) - MAX_RUNTIME_FILES
    if excess > 0:
        for _, path in sorted(entries)[:excess]:
            path.unlink(missing_ok=True)
