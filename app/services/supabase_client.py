"""Supabase auth and REST client, the only module that talks to the network"""

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

TIMEOUT_SECONDS = 10


class SupabaseError(Exception):
    def __init__(self, message: str, status: int | None = None, code: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


def sign_in(url: str, key: str, email: str, password: str) -> dict:
    """Return the session dict with access_token and user id"""
    return _request(
        url, key, "POST", "/auth/v1/token?grant_type=password",
        body={"email": email, "password": password},
    )


def sign_up(url: str, key: str, email: str, password: str, username: str, role: str) -> dict:
    """Create an account, the profile row comes from the on_auth_user_created trigger

    Returns a session when email confirmation is off, otherwise the result omits
    access_token until the user confirms their email
    """
    return _request(
        url, key, "POST", "/auth/v1/signup",
        body={"email": email, "password": password, "data": {"username": username, "role": role}},
    )


def verify_signup_code(url: str, key: str, email: str, code: str) -> dict:
    """Confirm the code and sign the user in, returning the session dict"""
    return _request(
        url, key, "POST", "/auth/v1/verify",
        body={"type": "signup", "email": email, "token": code},
    )


def resend_signup_code(url: str, key: str, email: str) -> None:
    _request(url, key, "POST", "/auth/v1/resend", body={"type": "signup", "email": email})


def fetch_profile(url: str, key: str, access_token: str, user_id: str) -> dict:
    query = urllib.parse.urlencode({"id": f"eq.{user_id}", "select": "username,role"})
    rows = _request(url, key, "GET", f"/rest/v1/profiles?{query}", access_token=access_token)
    if not rows:
        raise SupabaseError("This account has no profile yet. Ask your teacher to set it up.")
    return rows[0]


def fetch_courses(url: str, key: str, access_token: str) -> list[dict]:
    return _request(
        url, key, "GET", "/rest/v1/courses?select=id,title&order=title",
        access_token=access_token,
    )


def _request(
    url: str,
    key: str,
    method: str,
    path: str,
    body: dict | None = None,
    access_token: str | None = None,
) -> Any:
    if not url or not key:
        raise SupabaseError(
            "Supabase is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY in .env."
        )

    headers = {"apikey": key, "Content-Type": "application/json"}
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url.rstrip("/") + path, data=data, headers=headers, method=method
    )

    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise _http_error(exc) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise SupabaseError("Could not reach Supabase. Check your internet connection.") from exc


def _http_error(exc: urllib.error.HTTPError) -> SupabaseError:
    fallback = f"Supabase returned HTTP {exc.code}."
    try:
        payload = json.load(exc)
    except ValueError:
        return SupabaseError(fallback, exc.code)
    if not isinstance(payload, dict):
        return SupabaseError(fallback, exc.code)
    # Auth errors use "msg" and "error_code", database errors use "message"
    message = payload.get("msg") or payload.get("error_description") or payload.get("message")
    return SupabaseError(message or fallback, exc.code, payload.get("error_code"))
