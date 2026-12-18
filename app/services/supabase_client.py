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
    """Courses the signed-in user can see: row-level security gives a teacher the ones they own
    and a student the ones they are enrolled in"""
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


def fetch_enrollments(url: str, key: str, access_token: str) -> list[dict]:
    """course_id and student_id rows for every course the signed-in teacher owns"""
    return _request(
        url, key, "GET", "/rest/v1/enrollments?select=course_id,student_id",
        access_token=access_token,
    )


def enroll_student(url: str, key: str, access_token: str, course_id: str, student_id: str) -> None:
    """Add a student to one of the signed-in teacher's courses"""
    _request(
        url, key, "POST", "/rest/v1/enrollments",
        body={"course_id": int(course_id), "student_id": student_id},
        access_token=access_token,
        extra_headers={"Prefer": "return=minimal"},
    )


def fetch_folders(url: str, key: str, access_token: str, course_id: str) -> list[dict]:
    """A course's folders as id, parent_id and name rows, oldest first so parents come before children"""
    query = urllib.parse.urlencode(
        {"course_id": f"eq.{course_id}", "select": "id,parent_id,name", "order": "id"}
    )
    return _request(url, key, "GET", f"/rest/v1/folders?{query}", access_token=access_token)


def create_folder(
    url: str, key: str, access_token: str, course_id: str, name: str, parent_id: str = ""
) -> dict:
    """Add a folder to one of the signed-in teacher's courses and return the new row"""
    rows = _request(
        url, key, "POST", "/rest/v1/folders?select=id,parent_id,name",
        body={
            "course_id": int(course_id),
            "parent_id": int(parent_id) if parent_id else None,
            "name": name,
        },
        access_token=access_token,
        extra_headers={"Prefer": "return=representation"},
    )
    return rows[0]


ASSIGNMENT_COLUMNS = "id,course_id,folder_id,title,instructions,due_at,points,created_at"
SUBMISSION_COLUMNS = "student_id,file_path,file_name,comment,submitted_at,grade"


def fetch_assignments(url: str, key: str, access_token: str, course_id: str = "") -> list[dict]:
    """Assignments with their course title, soonest due first

    With no course_id this is every assignment the user can see, which row-level security
    limits to their own courses and the ones they are enrolled in
    """
    params = {"select": f"{ASSIGNMENT_COLUMNS},courses(title)", "order": "due_at,id"}
    if course_id:
        params["course_id"] = f"eq.{course_id}"
    query = urllib.parse.urlencode(params)
    return _request(url, key, "GET", f"/rest/v1/assignments?{query}", access_token=access_token)


def create_assignment(
    url: str, key: str, access_token: str, course_id: str, title: str, instructions: str,
    due_at: str, folder_id: str = "",
) -> dict:
    """Add an assignment to one of the signed-in teacher's courses, due_at is ISO 8601"""
    rows = _request(
        url, key, "POST", f"/rest/v1/assignments?select={ASSIGNMENT_COLUMNS}",
        body={
            "course_id": int(course_id),
            "folder_id": int(folder_id) if folder_id else None,
            "title": title,
            "instructions": instructions,
            "due_at": due_at,
        },
        access_token=access_token,
        extra_headers={"Prefer": "return=representation"},
    )
    return rows[0]


def move_assignment(
    url: str, key: str, access_token: str, assignment_id: str, folder_id: str = ""
) -> dict:
    """Put an assignment in a folder, or straight under Materials when folder_id is empty"""
    query = urllib.parse.urlencode({"id": f"eq.{assignment_id}", "select": ASSIGNMENT_COLUMNS})
    rows = _request(
        url, key, "PATCH", f"/rest/v1/assignments?{query}",
        body={"folder_id": int(folder_id) if folder_id else None},
        access_token=access_token,
        extra_headers={"Prefer": "return=representation"},
    )
    # row-level security never 403s an update it filters out. It just matches zero rows, so
    # an empty answer is the only sign the caller was not allowed
    if not rows:
        raise SupabaseError("Only the course's teacher can move this assignment.", 403, "42501")
    return rows[0]


def fetch_submissions(url: str, key: str, access_token: str, assignment_id: str) -> list[dict]:
    """Every submission the caller may see: all of them for the teacher, their own for a student"""
    query = urllib.parse.urlencode(
        {"assignment_id": f"eq.{assignment_id}", "select": SUBMISSION_COLUMNS}
    )
    return _request(url, key, "GET", f"/rest/v1/submissions?{query}", access_token=access_token)


def fetch_all_submissions(url: str, key: str, access_token: str) -> list[dict]:
    """Every submission the caller may see, across assignments, newest first

    Row-level security makes this the student's own hand-ins, or everything in a teacher's courses
    """
    query = urllib.parse.urlencode(
        {"select": f"assignment_id,{SUBMISSION_COLUMNS}", "order": "submitted_at.desc"}
    )
    return _request(url, key, "GET", f"/rest/v1/submissions?{query}", access_token=access_token)


def upload_submission_file(
    url: str, key: str, access_token: str, bucket: str, path: str, data: bytes
) -> None:
    """Put a file in the dropbox bucket, replacing one already at that path"""
    _request(
        url, key, "POST", f"/storage/v1/object/{bucket}/{urllib.parse.quote(path)}",
        raw_body=data,
        access_token=access_token,
        extra_headers={"Content-Type": "application/octet-stream", "x-upsert": "true"},
    )


def download_submission_file(
    url: str, key: str, access_token: str, bucket: str, path: str
) -> bytes:
    return _request(
        url, key, "GET",
        # private bucket: the authenticated route with the user's token, never /public/
        f"/storage/v1/object/authenticated/{bucket}/{urllib.parse.quote(path)}",
        access_token=access_token,
        raw_response=True,
    )


def save_submission(
    url: str, key: str, access_token: str, assignment_id: str, student_id: str,
    file_path: str, file_name: str, comment: str,
) -> dict:
    """Insert the student's submission, or replace the one they already handed in"""
    rows = _request(
        url, key, "POST",
        f"/rest/v1/submissions?on_conflict=assignment_id,student_id&select={SUBMISSION_COLUMNS}",
        body={
            "assignment_id": int(assignment_id),
            "student_id": student_id,
            "file_path": file_path,
            "file_name": file_name,
            "comment": comment,
        },
        access_token=access_token,
        extra_headers={"Prefer": "return=representation,resolution=merge-duplicates"},
    )
    return rows[0]


def save_grade(
    url: str, key: str, access_token: str, assignment_id: str, student_id: str,
    grade: float | None,
) -> dict:
    """Set, or with None clear, the grade on one student's submission"""
    query = urllib.parse.urlencode({
        "assignment_id": f"eq.{assignment_id}",
        "student_id": f"eq.{student_id}",
        "select": SUBMISSION_COLUMNS,
    })
    rows = _request(
        url, key, "PATCH", f"/rest/v1/submissions?{query}",
        body={"grade": grade},
        access_token=access_token,
        extra_headers={"Prefer": "return=representation"},
    )
    if not rows:  # zero rows = not allowed, same as move_assignment
        raise SupabaseError("Only the course's teacher can grade this work.", 403, "42501")
    return rows[0]


POST_COLUMNS = "id,course_id,body,created_at"
POST_LIMIT = 50


def fetch_posts(url: str, key: str, access_token: str) -> list[dict]:
    """The newest posts in every course the user teaches or is enrolled in, with the course title"""
    query = urllib.parse.urlencode({
        "select": f"{POST_COLUMNS},courses(title)",
        "order": "created_at.desc",
        "limit": str(POST_LIMIT),
    })
    return _request(url, key, "GET", f"/rest/v1/posts?{query}", access_token=access_token)


def create_post(url: str, key: str, access_token: str, course_id: str, body: str) -> dict:
    """Post an update to one of the signed-in teacher's courses and return the new row"""
    rows = _request(
        url, key, "POST", f"/rest/v1/posts?select={POST_COLUMNS},courses(title)",
        body={"course_id": int(course_id), "body": body},
        access_token=access_token,
        extra_headers={"Prefer": "return=representation"},
    )
    return rows[0]


def delete_post(url: str, key: str, access_token: str, post_id: str) -> None:
    query = urllib.parse.urlencode({"id": f"eq.{post_id}", "select": "id"})
    rows = _request(
        url, key, "DELETE", f"/rest/v1/posts?{query}",
        access_token=access_token,
        extra_headers={"Prefer": "return=representation"},
    )
    if not rows:
        raise SupabaseError("Only the teacher who wrote this update can delete it.", 403, "42501")


STUDY_PLAN_COLUMNS = (
    "id,course_id,title,topic,kind,start_date,due_date,days_per_week,minutes,pace,modes,"
    "materials,progress,created_at"
)
ENGINE_TIMEOUT_SECONDS = 180  # reading a whole course and writing a plan takes a while


def fetch_study_plans(url: str, key: str, access_token: str) -> list[dict]:
    """The signed-in user's own study plans, soonest due first"""
    query = urllib.parse.urlencode({
        "select": f"{STUDY_PLAN_COLUMNS},courses(title)", "order": "due_date,id",
    })
    return _request(url, key, "GET", f"/rest/v1/study_plans?{query}", access_token=access_token)


def create_study_plan(url: str, key: str, access_token: str, row: dict) -> dict:
    rows = _request(
        url, key, "POST", f"/rest/v1/study_plans?select={STUDY_PLAN_COLUMNS},courses(title)",
        body=row, access_token=access_token,
        extra_headers={"Prefer": "return=representation"},
    )
    return rows[0]


def save_study_progress(
    url: str, key: str, access_token: str, plan_id: str, progress: dict
) -> None:
    query = urllib.parse.urlencode({"id": f"eq.{plan_id}"})
    _request(
        url, key, "PATCH", f"/rest/v1/study_plans?{query}", body={"progress": progress},
        access_token=access_token, extra_headers={"Prefer": "return=minimal"},
    )


def delete_study_plan(url: str, key: str, access_token: str, plan_id: str) -> None:
    query = urllib.parse.urlencode({"id": f"eq.{plan_id}"})
    _request(url, key, "DELETE", f"/rest/v1/study_plans?{query}", access_token=access_token)


def generate_study_materials(url: str, key: str, access_token: str, request: dict) -> dict:
    """Ask the study-engine edge function for a plan's sessions, flashcards and test

    It reads the user's course materials with their own token, so it only sees what they can
    """
    return _request(
        url, key, "POST", "/functions/v1/study-engine", body=request,
        access_token=access_token, timeout=ENGINE_TIMEOUT_SECONDS,
    )


def _request(
    url: str,
    key: str,
    method: str,
    path: str,
    body: dict | None = None,
    access_token: str | None = None,
    extra_headers: dict[str, str] | None = None,
    raw_body: bytes | None = None,
    raw_response: bool = False,
    timeout: float = TIMEOUT_SECONDS,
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
    if raw_body is not None:
        data = raw_body
    else:
        data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url.rstrip("/") + path, data=data, headers=headers, method=method
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            if raw_response:
                return raw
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
    # auth errors come as msg / error_description, PostgREST ones as message
    message = (payload.get("msg") or payload.get("error_description") or payload.get("message")
               or payload.get("error"))
    code = payload.get("error_code") or payload.get("code")
    return SupabaseError(message or fallback, exc.code, code)
