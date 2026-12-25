"""Prepare .env for a new copy: python -m app.setup

Creates .env from the example, asks for a Groq API key if there is none, and makes the server's
access key. Everything else in an existing .env stays as it is, and no key is ever shown.
"""

import os
import re
import secrets
from collections.abc import Callable
from getpass import getpass
from io import StringIO
from pathlib import Path

from dotenv import dotenv_values

GROQ_MODEL = "openai/gpt-oss-120b"
QUESTION = "Groq API key (hidden while you paste it; press Enter to use Mock only): "


def _set(text: str, name: str, value: str) -> str:
    """Replace the setting's line, or add one, keeping the file's own line endings."""
    end = "\r\n" if "\r\n" in text else "\n"
    pattern = rf"(?m)^{name}=[^\r\n]*"
    if re.search(pattern, text):
        return re.sub(pattern, lambda _: f"{name}={value}", text)
    if text and not text.endswith("\n"):
        text += end
    return f"{text}{name}={value}{end}"


def prepare(folder: Path, ask: Callable[[str], str] = getpass) -> None:
    path = folder / ".env"
    is_new = not path.exists()
    source = folder / ".env.example" if is_new else path
    text = before = source.read_bytes().decode("utf-8")
    values = dotenv_values(stream=StringIO(text))

    def given(name: str) -> bool:
        value = (values.get(name) or "").strip()
        return bool(value) and not value.startswith("your-")

    if not given("GROQ_API_KEY") and not given("OPENAI_API_KEY"):
        if key := ask(QUESTION).strip():
            text = _set(text, "GROQ_API_KEY", key)
            if not given("GROQ_MODEL"):
                text = _set(text, "GROQ_MODEL", GROQ_MODEL)
            text = _set(text, "AGENTHELM_MOCK_MODE", "false")
            print("Your Groq key is saved in .env. Live mode is on.")
        else:
            print("No key given, so AgentHelm runs in Mock mode. Run this again to add one.")
    if not given("AGENTHELM_ACCESS_KEY") and not given("AGENTOS_ACCESS_KEY"):
        text = _set(text, "AGENTHELM_ACCESS_KEY", secrets.token_urlsafe(32))
        print("An access key was made and saved in .env.")
    if is_new or text != before:
        # Written beside the old file first, so a crash cannot lose the keys in it.
        draft = folder / ".env.new"
        draft.write_bytes(text.encode("utf-8"))
        os.replace(draft, path)
    print("Ready. Start it with: python -m uvicorn app.main:app")


if __name__ == "__main__":
    prepare(Path(__file__).resolve().parent.parent)
