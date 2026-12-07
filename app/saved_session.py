"""Keeps a signed-in user's refresh token between runs

Only the refresh token is stored, never the password. Logging out deletes the file.
Supabase replaces the refresh token on every use, so save() runs after each restore.
"""

import json

from app import config


def load() -> str | None:
    try:
        data = json.loads(config.SESSION_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    token = data.get("refresh_token") if isinstance(data, dict) else None
    return token if isinstance(token, str) and token else None


def save(session: dict) -> None:
    token = session.get("refresh_token")
    if not token:
        return
    try:
        config.SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.SESSION_FILE.write_text(json.dumps({"refresh_token": token}), encoding="utf-8")
    except OSError:
        # Staying signed in is a convenience, so a failed write should not block the login
        pass


def clear() -> None:
    try:
        config.SESSION_FILE.unlink(missing_ok=True)
    except OSError:
        pass
