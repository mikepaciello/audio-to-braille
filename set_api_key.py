"""
Put your Anthropic API key into the .env settings file, without showing it.

Run from the TalkTouch folder:   python3 set_api_key.py
Paste the key when asked (nothing appears on screen) and press Return.
The same steps replace an old key with a new one.
"""

import getpass
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV_FILE = HERE / ".env"
TEMPLATE = HERE / ".env.example"
LINE = re.compile(r"(?m)^ANTHROPIC_API_KEY=.*")


def main() -> int:
    if not ENV_FILE.exists():
        if TEMPLATE.exists():
            ENV_FILE.write_text(TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
            print("Created .env from .env.example.")
        else:
            ENV_FILE.write_text("", encoding="utf-8")

    key = getpass.getpass("Paste the key, then press Return (nothing will appear): ").strip()
    if not key:
        print("No key was pasted. Nothing was changed.")
        return 1
    if not key.startswith("sk-ant-") or any(c.isspace() for c in key):
        print("That does not look like an Anthropic API key (it should start with sk-ant-).")
        print("Nothing was changed.")
        return 1

    text = ENV_FILE.read_text(encoding="utf-8")
    line = f"ANTHROPIC_API_KEY={key}"
    if LINE.search(text):
        text = LINE.sub(lambda _: line, text, count=1)
    else:
        text = text.rstrip("\n") + ("\n" if text.strip() else "") + line + "\n"
    ENV_FILE.write_text(text, encoding="utf-8")
    try:
        ENV_FILE.chmod(0o600)  # readable only by you
    except OSError:
        pass

    print(f"Saved. The key ends in {key[-4:]}; compare that with the Claude Console.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
