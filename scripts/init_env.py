"""Create a local .env with a generated secret. Never overwrite an existing .env."""

import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
destination = root / ".env"
if destination.exists():
    print(".env already exists; left unchanged")
else:
    content = (root / ".env.example").read_text(encoding="utf-8")
    content = content.replace("replace-this-with-a-random-secret-of-at-least-32-characters",
                              secrets.token_urlsafe(48))
    with destination.open("x", encoding="utf-8") as handle:
        handle.write(content)
    print("Created .env with a generated JWT secret")
