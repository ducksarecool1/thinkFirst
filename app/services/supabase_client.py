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


def refresh_session(url: str, key: str, refresh_token: str) -> dict:
    """Trade a saved refresh token for a new session, which carries a new refresh token"""
    return _request(
        url, key, "POST", "/auth/v1/token?grant_type=refresh_token",
        body={"refresh_token": refresh_token},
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


def username_taken(url: str, key: str, username: str) -> bool:
    """Ask the username_taken database function whether a profile already uses this name

    Returns False when the function has not been created yet, so sign-up still works and
    a clash falls through to the database error
    """
    try:
        return bool(
            _request(url, key, "POST", "/rest/v1/rpc/username_taken", body={"name": username})
        )
    except SupabaseError as exc:
        if exc.status == 404:
            return False
        raise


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
    """Courses the signed-in user can see, which row-level security limits to a teacher's own"""
    return _request(
        url, key, "GET", "/rest/v1/courses?select=id,title,description&order=title",
        access_token=access_token,
    )


def create_course(url: str, key: str, access_token: str, title: str, description: str) -> dict:
    """Insert a course owned by the signed-in teacher and return the new row"""
    rows = _request(
        url, key, "POST", "/rest/v1/courses?select=id,title,description",
        body={"title": title, "description": description},
        access_token=access_token,
        # PostgREST returns an empty body for inserts unless asked for the row
        extra_headers={"Prefer": "return=representation"},
    )
    return rows[0]


def fetch_students(url: str, key: str, access_token: str) -> list[dict]:
    """Every student account as id and username, from the list_students database function"""
    return _request(url, key, "POST", "/rest/v1/rpc/list_students", body={},
                    access_token=access_token)


def fetch_enrolled_student_ids(url: str, key: str, access_token: str, course_id: str) -> set[str]:
    query = urllib.parse.urlencode({"course_id": f"eq.{course_id}", "select": "student_id"})
    rows = _request(url, key, "GET", f"/rest/v1/enrollments?{query}", access_token=access_token)
    return {row["student_id"] for row in rows}


def enroll_student(url: str, key: str, access_token: str, course_id: str, student_id: str) -> None:
    """Add a student to one of the signed-in teacher's courses"""
    _request(
        url, key, "POST", "/rest/v1/enrollments",
        # The table's course_id is a bigint, the app keeps course ids as text
        body={"course_id": int(course_id), "student_id": student_id},
        access_token=access_token,
        extra_headers={"Prefer": "return=minimal"},
    )


def _request(
    url: str,
    key: str,
    method: str,
    path: str,
    body: dict | None = None,
    access_token: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> Any:
    if not url or not key:
        raise SupabaseError(
            "Supabase is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY in .env."
        )

    headers = {"apikey": key, "Content-Type": "application/json"}
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    if extra_headers:
        headers.update(extra_headers)
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url.rstrip("/") + path, data=data, headers=headers, method=method
    )

    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read()
            # return=minimal inserts answer 201 with no body
            return json.loads(raw) if raw else None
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
    # Auth errors use "msg" and "error_code", database errors use "message" and "code"
    message = payload.get("msg") or payload.get("error_description") or payload.get("message")
    code = payload.get("error_code") or payload.get("code")
    return SupabaseError(message or fallback, exc.code, code)
