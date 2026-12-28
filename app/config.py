"""Settings from the .env file.

The file is read again each time it is needed, so a new key works after reloading the page.
Editors on Windows like to rename the file or change its encoding, so the usual results are accepted.
"""
import codecs
import io
import os
from pathlib import Path

from dotenv import dotenv_values

from . import cloud

ROOT = Path(__file__).parent.parent
FILES = [".env", ".env.txt", "env.txt", "env", ".env.example", ".env.example.txt"]  # the first one with a setting wins


def _read(path):
    raw = path.read_bytes()
    utf16 = raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    text = raw.decode("utf-16" if utf16 else "utf-8-sig", errors="replace")
    values = {k.strip().upper(): (v or "").strip().strip("\"'“”‘’") for k, v in dotenv_values(stream=io.StringIO(text)).items()}
    return values.get("GOOGLE_API_KEY") or values.get("GEMINI_API_KEY") or "", values.get("AGENT_MODEL", "")


def load():
    """Return (model name or None, why there is none). Also hands the key to the Google library."""
    model, why_off = _from_files()
    if cloud.is_on() and not (model or "").startswith("ollama_chat/"):
        key = cloud.secret_key()  # a key in Secrets Manager wins over the one in .env
        if key:
            os.environ["GOOGLE_API_KEY"] = key
            return model or os.getenv("AGENT_MODEL", "").strip() or "gemini-flash-latest", ""
    return model, why_off


# Remembered from the start, because the key in use is written over GOOGLE_API_KEY.
START_KEY = os.getenv("GOOGLE_API_KEY", "")


def _from_files():
    key, model = (START_KEY if cloud.is_on() else os.getenv("GOOGLE_API_KEY", "")).strip(), os.getenv("AGENT_MODEL", "").strip()
    found = [ROOT / name for name in FILES if (ROOT / name).is_file()]
    for path in found:
        file_key, file_model = _read(path)
        if file_key or file_model:
            key, model = file_key or key, file_model
            break
    if model.startswith("ollama_chat/"):
        return model, ""
    if key:
        os.environ["GOOGLE_API_KEY"] = key
        return model or "gemini-flash-latest", ""
    if os.getenv("IN_DOCKER"):
        return None, "It needs a line like GOOGLE_API_KEY=yourkey in the .env file next to compose.yaml. Then run: docker compose up -d"
    own = [p for p in found if "example" not in p.name]
    if not own:
        return None, f"There is no .env file in {ROOT}."
    return None, f"The file {own[0]} has no key in it. It needs a line like GOOGLE_API_KEY=yourkey, with no # in front."


# All have a free tier and can call tools. When one is busy, the next is tried.
OTHER_GEMINI = ["gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]


def models(first):
    """The models to try, in order."""
    if first.startswith("ollama_chat/"):
        return [first]
    return [first, *(m for m in OTHER_GEMINI if m != first)]
