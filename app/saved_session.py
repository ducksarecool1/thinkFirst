# Saved refresh token only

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
        pass


def clear() -> None:
    try:
        config.SESSION_FILE.unlink(missing_ok=True)
    except OSError:
        pass
