# Supabase auth and REST client

import functools
import http.client
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

TIMEOUT_SECONDS = 10
# App sets this, stale token in, fresh out
token_renewer: Callable[[str], str | None] | None = None

# Loading certificates takes 15 ms
_tls = functools.cache(ssl.create_default_context)


class SupabaseError(Exception):
    def __init__(self, message: str, status: int | None = None, code: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


def sign_in(url: str, key: str, email: str, password: str) -> dict:
    return _request(
        url, key, "POST", "/auth/v1/token?grant_type=password",
        body={"email": email, "password": password},
    )


def refresh_session(url: str, key: str, refresh_token: str) -> dict:
    return _request(
        url, key, "POST", "/auth/v1/token?grant_type=refresh_token",
        body={"refresh_token": refresh_token},
    )


def sign_up(url: str, key: str, email: str, password: str, username: str, role: str) -> dict:
    return _request(
        url, key, "POST", "/auth/v1/signup",
        body={"email": email, "password": password, "data": {"username": username, "role": role}},
    )


def username_taken(url: str, key: str, username: str) -> bool:
    try:
        return bool(
            _request(url, key, "POST", "/rest/v1/rpc/username_taken", body={"name": username})
        )
    except SupabaseError as exc:
        if exc.status == 404:
            return False
        raise


def verify_signup_code(url: str, key: str, email: str, code: str) -> dict:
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
        url, key, "GET", "/rest/v1/courses?select=id,title,description&order=title",
        access_token=access_token,
    )


def create_course(url: str, key: str, access_token: str, title: str, description: str) -> dict:
    rows = _request(
        url, key, "POST", "/rest/v1/courses?select=id,title,description",
        body={"title": title, "description": description},
        access_token=access_token,
        extra_headers={"Prefer": "return=representation"},
    )
    return rows[0]


def fetch_students(url: str, key: str, access_token: str) -> list[dict]:
    return _request(url, key, "POST", "/rest/v1/rpc/list_students", body={},
                    access_token=access_token)


def fetch_enrolled_student_ids(url: str, key: str, access_token: str, course_id: str) -> set[str]:
    query = urllib.parse.urlencode({"course_id": f"eq.{course_id}", "select": "student_id"})
    rows = _request(url, key, "GET", f"/rest/v1/enrollments?{query}", access_token=access_token)
    return {row["student_id"] for row in rows}


def fetch_enrollments(url: str, key: str, access_token: str) -> list[dict]:
    return _request(
        url, key, "GET", "/rest/v1/enrollments?select=course_id,student_id",
        access_token=access_token,
    )


def enroll_student(url: str, key: str, access_token: str, course_id: str, student_id: str) -> None:
    _request(
        url, key, "POST", "/rest/v1/enrollments",
        body={"course_id": int(course_id), "student_id": student_id},
        access_token=access_token,
        extra_headers={"Prefer": "return=minimal"},
    )


def fetch_folders(url: str, key: str, access_token: str, course_id: str) -> list[dict]:
    query = urllib.parse.urlencode(
        {"course_id": f"eq.{course_id}", "select": "id,parent_id,name", "order": "id"}
    )
    return _request(url, key, "GET", f"/rest/v1/folders?{query}", access_token=access_token)


def create_folder(
    url: str, key: str, access_token: str, course_id: str, name: str, parent_id: str = ""
) -> dict:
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


# Fetch assignments, soonest first
def fetch_assignments(url: str, key: str, access_token: str, course_id: str = "") -> list[dict]:
    params = {"select": f"{ASSIGNMENT_COLUMNS},courses(title)", "order": "due_at,id"}
    if course_id:
        params["course_id"] = f"eq.{course_id}"
    query = urllib.parse.urlencode(params)
    return _request(url, key, "GET", f"/rest/v1/assignments?{query}", access_token=access_token)


def create_assignment(
    url: str, key: str, access_token: str, course_id: str, title: str, instructions: str,
    due_at: str, folder_id: str = "",
) -> dict:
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
    query = urllib.parse.urlencode({"id": f"eq.{assignment_id}", "select": ASSIGNMENT_COLUMNS})
    rows = _request(
        url, key, "PATCH", f"/rest/v1/assignments?{query}",
        body={"folder_id": int(folder_id) if folder_id else None},
        access_token=access_token,
        extra_headers={"Prefer": "return=representation"},
    )
    # Warning, zero rows means denied
    if not rows:
        raise SupabaseError("Only the course's teacher can move this assignment.", 403, "42501")
    return rows[0]


def fetch_submissions(url: str, key: str, access_token: str, assignment_id: str) -> list[dict]:
    query = urllib.parse.urlencode(
        {"assignment_id": f"eq.{assignment_id}", "select": SUBMISSION_COLUMNS}
    )
    return _request(url, key, "GET", f"/rest/v1/submissions?{query}", access_token=access_token)


def fetch_all_submissions(url: str, key: str, access_token: str) -> list[dict]:
    query = urllib.parse.urlencode(
        {"select": f"assignment_id,{SUBMISSION_COLUMNS}", "order": "submitted_at.desc"}
    )
    return _request(url, key, "GET", f"/rest/v1/submissions?{query}", access_token=access_token)


def upload_submission_file(
    url: str, key: str, access_token: str, bucket: str, path: str, data: bytes
) -> None:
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
        # Private bucket, authenticated route
        f"/storage/v1/object/authenticated/{bucket}/{urllib.parse.quote(path)}",
        access_token=access_token,
        raw_response=True,
    )


def save_submission(
    url: str, key: str, access_token: str, assignment_id: str, student_id: str,
    file_path: str, file_name: str, comment: str,
) -> dict:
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


# Set or clear grade
def save_grade(
    url: str, key: str, access_token: str, assignment_id: str, student_id: str,
    grade: float | None,
) -> dict:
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
    if not rows:  # RLS hides rows you can't change
        raise SupabaseError("Only the course's teacher can grade this work.", 403, "42501")
    return rows[0]


# Teacher marks by student
def fetch_marks(url: str, key: str, access_token: str, assignment_id: str) -> dict[str, str]:
    query = urllib.parse.urlencode({"assignment_id": f"eq.{assignment_id}",
                                    "select": "student_id,mark"})
    rows = _request(url, key, "GET", f"/rest/v1/assignment_marks?{query}",
                    access_token=access_token)
    return {row["student_id"]: row["mark"] for row in rows}


# Blank mark clears it
def save_mark(url: str, key: str, access_token: str, assignment_id: str, student_id: str,
              mark: str) -> None:
    if not mark:
        query = urllib.parse.urlencode({"assignment_id": f"eq.{assignment_id}",
                                        "student_id": f"eq.{student_id}"})
        _request(url, key, "DELETE", f"/rest/v1/assignment_marks?{query}",
                 access_token=access_token, extra_headers={"Prefer": "return=minimal"})
        return
    _request(
        url, key, "POST", "/rest/v1/assignment_marks?on_conflict=assignment_id,student_id",
        body={"assignment_id": int(assignment_id), "student_id": student_id, "mark": mark},
        access_token=access_token,
        extra_headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
    )


POST_COLUMNS = "id,course_id,body,created_at"
POST_LIMIT = 50


def fetch_posts(url: str, key: str, access_token: str, course_id: str = "") -> list[dict]:
    params = {
        "select": f"{POST_COLUMNS},courses(title)",
        "order": "created_at.desc",
        "limit": str(POST_LIMIT),
    }
    if course_id:
        params["course_id"] = f"eq.{course_id}"
    query = urllib.parse.urlencode(params)
    return _request(url, key, "GET", f"/rest/v1/posts?{query}", access_token=access_token)


def create_post(url: str, key: str, access_token: str, course_id: str, body: str) -> dict:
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
    "materials,progress,class_plan_id,created_at"
)
CLASS_PLAN_COLUMNS = (
    "id,course_id,title,topic,kind,start_date,due_date,days_per_week,minutes,pace,modes,"
    "materials,shared_at,created_at"
)
ENGINE_TIMEOUT_SECONDS = 180


def fetch_study_plans(url: str, key: str, access_token: str) -> list[dict]:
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


def save_study_materials(
    url: str, key: str, access_token: str, plan_id: str, materials: dict
) -> None:
    query = urllib.parse.urlencode({"id": f"eq.{plan_id}"})
    _request(
        url, key, "PATCH", f"/rest/v1/study_plans?{query}", body={"materials": materials},
        access_token=access_token, extra_headers={"Prefer": "return=minimal"},
    )


def delete_study_plan(url: str, key: str, access_token: str, plan_id: str) -> None:
    query = urllib.parse.urlencode({"id": f"eq.{plan_id}"})
    _request(url, key, "DELETE", f"/rest/v1/study_plans?{query}", access_token=access_token)


def fetch_class_plans(url: str, key: str, access_token: str, course_id: str = "") -> list[dict]:
    params = {"select": CLASS_PLAN_COLUMNS, "order": "due_date,id"}
    if course_id:
        params["course_id"] = f"eq.{course_id}"
    query = urllib.parse.urlencode(params)
    return _request(url, key, "GET", f"/rest/v1/class_plans?{query}", access_token=access_token)


def create_class_plan(url: str, key: str, access_token: str, row: dict) -> dict:
    rows = _request(
        url, key, "POST", f"/rest/v1/class_plans?select={CLASS_PLAN_COLUMNS}",
        body=row, access_token=access_token,
        extra_headers={"Prefer": "return=representation"},
    )
    return rows[0]


# Database copies it to each student
def share_class_plan(url: str, key: str, access_token: str, plan_id: str) -> None:
    query = urllib.parse.urlencode({"id": f"eq.{plan_id}", "select": "id"})
    rows = _request(
        url, key, "PATCH", f"/rest/v1/class_plans?{query}",
        body={"shared_at": datetime.now(timezone.utc).isoformat()},
        access_token=access_token, extra_headers={"Prefer": "return=representation"},
    )
    if not rows:  # RLS hides rows you can't change
        raise SupabaseError("Only the course's teacher can share this plan.", 403, "42501")


def delete_class_plan(url: str, key: str, access_token: str, plan_id: str) -> None:
    query = urllib.parse.urlencode({"id": f"eq.{plan_id}"})
    _request(url, key, "DELETE", f"/rest/v1/class_plans?{query}", access_token=access_token)


def fetch_class_plan_progress(url: str, key: str, access_token: str, plan_id: str) -> list[dict]:
    return _request(url, key, "POST", "/rest/v1/rpc/class_plan_progress",
                    body={"plan": int(plan_id)}, access_token=access_token)


def generate_study_materials(
    url: str, key: str, access_token: str, request: dict,
    on_event: Callable[[dict], None] | None = None,
) -> dict:
    path = "/functions/v1/study-engine"
    if on_event is None:
        return _request(url, key, "POST", path, body=request, access_token=access_token,
                        timeout=ENGINE_TIMEOUT_SECONDS)
    return _stream(url, key, path, access_token, request, on_event, ENGINE_TIMEOUT_SECONDS)


# Study sets

STUDY_SET_COLUMNS = (
    "id,owner_id,title,description,language,source_kind,source_name,created_at,updated_at"
)
STUDY_ITEM_COLUMNS = (
    "id,set_id,position,term,definition,answers,distractors,explanation,topic,source_ref"
)
ITEM_PROGRESS_COLUMNS = (
    "user_id,item_id,set_id,mastery,starred,ease,interval_days,due_at,reps,lapses,correct,wrong,"
    "last_seen"
)
STUDY_ASSIGNMENT_COLUMNS = (
    "id,set_id,course_id,title,instructions,due_at,student_ids,modes,min_score,created_at"
)
STUDY_SUBMISSION_COLUMNS = (
    "assignment_id,student_id,status,reviewed,mastered,total,best_score,completed_at,updated_at"
)
GENERATE_TIMEOUT_SECONDS = 170  # Function stops at 150 s


# Bigint id as string
def _number(value):
    return int(value) if str(value).isdigit() else value


def fetch_study_sets(url: str, key: str, access_token: str) -> list[dict]:
    query = urllib.parse.urlencode({
        "select": f"{STUDY_SET_COLUMNS},study_items(count),study_set_courses(course_id)",
        "order": "updated_at.desc,id.desc",
    })
    return _request(url, key, "GET", f"/rest/v1/study_sets?{query}", access_token=access_token)


def create_study_set(url: str, key: str, access_token: str, row: dict) -> dict:
    rows = _request(
        url, key, "POST", f"/rest/v1/study_sets?select={STUDY_SET_COLUMNS}",
        body=row, access_token=access_token, extra_headers={"Prefer": "return=representation"},
    )
    return rows[0]


def update_study_set(url: str, key: str, access_token: str, set_id: str, fields: dict) -> dict:
    query = urllib.parse.urlencode({"id": f"eq.{set_id}", "select": STUDY_SET_COLUMNS})
    rows = _request(
        url, key, "PATCH", f"/rest/v1/study_sets?{query}", body=fields,
        access_token=access_token, extra_headers={"Prefer": "return=representation"},
    )
    if not rows:
        raise SupabaseError("Only the person who made this set can change it.", 403, "42501")
    return rows[0]


def delete_study_set(url: str, key: str, access_token: str, set_id: str) -> None:
    query = urllib.parse.urlencode({"id": f"eq.{set_id}", "select": "id"})
    rows = _request(url, key, "DELETE", f"/rest/v1/study_sets?{query}",
                    access_token=access_token, extra_headers={"Prefer": "return=representation"})
    if not rows:
        raise SupabaseError("Only the person who made this set can delete it.", 403, "42501")


def fetch_study_items(url: str, key: str, access_token: str, set_id: str) -> list[dict]:
    query = urllib.parse.urlencode({
        "set_id": f"eq.{set_id}", "select": STUDY_ITEM_COLUMNS, "order": "position,id",
    })
    return _request(url, key, "GET", f"/rest/v1/study_items?{query}", access_token=access_token)


def create_study_items(url: str, key: str, access_token: str, rows: list[dict]) -> list[dict]:
    if not rows:
        return []
    return _request(
        url, key, "POST", f"/rest/v1/study_items?select={STUDY_ITEM_COLUMNS}",
        body=rows, access_token=access_token, extra_headers={"Prefer": "return=representation"},
    )


def update_study_item(url: str, key: str, access_token: str, item_id: str, fields: dict) -> dict:
    query = urllib.parse.urlencode({"id": f"eq.{item_id}", "select": STUDY_ITEM_COLUMNS})
    rows = _request(
        url, key, "PATCH", f"/rest/v1/study_items?{query}", body=fields,
        access_token=access_token, extra_headers={"Prefer": "return=representation"},
    )
    if not rows:
        raise SupabaseError("Only the person who made this set can edit its terms.", 403, "42501")
    return rows[0]


def delete_study_item(url: str, key: str, access_token: str, item_id: str) -> None:
    query = urllib.parse.urlencode({"id": f"eq.{item_id}", "select": "id"})
    rows = _request(url, key, "DELETE", f"/rest/v1/study_items?{query}",
                    access_token=access_token, extra_headers={"Prefer": "return=representation"})
    if not rows:
        raise SupabaseError("Only the person who made this set can delete its terms.", 403,
                            "42501")


def publish_study_set(url: str, key: str, access_token: str, set_id: str, course_id: str) -> None:
    _request(
        url, key, "POST", "/rest/v1/study_set_courses?on_conflict=set_id,course_id",
        body={"set_id": _number(set_id), "course_id": _number(course_id)},
        access_token=access_token,
        extra_headers={"Prefer": "return=minimal,resolution=ignore-duplicates"},
    )


def unpublish_study_set(url: str, key: str, access_token: str, set_id: str, course_id: str) -> None:
    query = urllib.parse.urlencode({"set_id": f"eq.{set_id}", "course_id": f"eq.{course_id}"})
    _request(url, key, "DELETE", f"/rest/v1/study_set_courses?{query}",
             access_token=access_token)


def fetch_item_progress(
    url: str, key: str, access_token: str, user_id: str = "", set_id: str = "",
) -> list[dict]:
    params = {"select": ITEM_PROGRESS_COLUMNS}
    if user_id:
        params["user_id"] = f"eq.{user_id}"
    if set_id:
        params["set_id"] = f"eq.{set_id}"
    query = urllib.parse.urlencode(params)
    return _request(url, key, "GET", f"/rest/v1/item_progress?{query}", access_token=access_token)


def save_item_progress(url: str, key: str, access_token: str, rows: list[dict]) -> None:
    if not rows:
        return
    _request(
        url, key, "POST", "/rest/v1/item_progress?on_conflict=user_id,item_id",
        body=rows, access_token=access_token,
        extra_headers={"Prefer": "return=minimal,resolution=merge-duplicates"},
    )


def log_study_session(url: str, key: str, access_token: str, row: dict) -> None:
    _request(url, key, "POST", "/rest/v1/study_sessions", body=row, access_token=access_token,
             extra_headers={"Prefer": "return=minimal"})


def fetch_study_sessions(
    url: str, key: str, access_token: str, user_id: str, since: str,
) -> list[dict]:
    query = urllib.parse.urlencode({
        "user_id": f"eq.{user_id}", "started_at": f"gte.{since}",
        "select": "set_id,mode,answered,correct,started_at", "order": "started_at.desc",
    })
    return _request(url, key, "GET", f"/rest/v1/study_sessions?{query}",
                    access_token=access_token)


def create_practice_test(url: str, key: str, access_token: str, row: dict) -> dict:
    rows = _request(
        url, key, "POST", "/rest/v1/practice_tests?select=id,set_id,title,created_at",
        body=row, access_token=access_token, extra_headers={"Prefer": "return=representation"},
    )
    return rows[0]


def save_test_attempt(url: str, key: str, access_token: str, row: dict) -> None:
    _request(url, key, "POST", "/rest/v1/test_attempts", body=row, access_token=access_token,
             extra_headers={"Prefer": "return=minimal"})


def fetch_test_attempts(
    url: str, key: str, access_token: str, set_id: str, user_id: str = "",
) -> list[dict]:
    params = {
        "set_id": f"eq.{set_id}",
        "select": "user_id,score,correct,total,weak_topics,finished_at",
        "order": "finished_at.desc",
    }
    if user_id:
        params["user_id"] = f"eq.{user_id}"
    query = urllib.parse.urlencode(params)
    return _request(url, key, "GET", f"/rest/v1/test_attempts?{query}",
                    access_token=access_token)


def fetch_study_assignments(url: str, key: str, access_token: str, set_id: str = "") -> list[dict]:
    params = {
        "select": f"{STUDY_ASSIGNMENT_COLUMNS},study_sets(title),courses(title)",
        "order": "due_at,id",
    }
    if set_id:
        params["set_id"] = f"eq.{set_id}"
    query = urllib.parse.urlencode(params)
    return _request(url, key, "GET", f"/rest/v1/study_assignments?{query}",
                    access_token=access_token)


def create_study_assignment(url: str, key: str, access_token: str, row: dict) -> dict:
    rows = _request(
        url, key, "POST",
        f"/rest/v1/study_assignments?select={STUDY_ASSIGNMENT_COLUMNS},study_sets(title),"
        "courses(title)",
        body=row, access_token=access_token, extra_headers={"Prefer": "return=representation"},
    )
    return rows[0]


def delete_study_assignment(url: str, key: str, access_token: str, assignment_id: str) -> None:
    query = urllib.parse.urlencode({"id": f"eq.{assignment_id}", "select": "id"})
    rows = _request(url, key, "DELETE", f"/rest/v1/study_assignments?{query}",
                    access_token=access_token, extra_headers={"Prefer": "return=representation"})
    if not rows:
        raise SupabaseError("Only the class's teacher can delete this assignment.", 403, "42501")


def fetch_study_submissions(
    url: str, key: str, access_token: str, assignment_id: str = "",
) -> list[dict]:
    params = {"select": STUDY_SUBMISSION_COLUMNS}
    if assignment_id:
        params["assignment_id"] = f"eq.{assignment_id}"
    query = urllib.parse.urlencode(params)
    return _request(url, key, "GET", f"/rest/v1/study_assignment_submissions?{query}",
                    access_token=access_token)


def sync_study_assignment(url: str, key: str, access_token: str, assignment_id: str) -> dict:
    return _request(
        url, key, "POST", "/rest/v1/rpc/sync_study_assignment",
        body={"assignment": _number(assignment_id)}, access_token=access_token,
    )


def study_generate(
    url: str, key: str, access_token: str, request: dict,
    on_event: Callable[[dict], None] | None = None,
) -> dict:
    path = "/functions/v1/study-generate"
    if on_event is None:
        return _request(url, key, "POST", path, body=request, access_token=access_token,
                        timeout=GENERATE_TIMEOUT_SECONDS)
    try:
        return _stream(url, key, path, access_token, request, on_event, GENERATE_TIMEOUT_SECONDS)
    except SupabaseError as exc:
        fresh = _renewed(access_token, exc)
        if fresh is None:
            raise
    return _stream(url, key, path, fresh, request, on_event, GENERATE_TIMEOUT_SECONDS)


# Progress lines, then the result
def _stream(
    url: str, key: str, path: str, access_token: str, request: dict,
    on_event: Callable[[dict], None], timeout: float,
) -> dict:
    if not url or not key:
        raise SupabaseError(
            "Supabase is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY in .env."
        )
    request = {**request, "stream": True}
    http_request = urllib.request.Request(
        url.rstrip("/") + path,
        data=json.dumps(request).encode(),
        headers={"apikey": key, "Content-Type": "application/json",
                 "Authorization": f"Bearer {access_token}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(http_request, timeout=timeout, context=_tls()) as response:
            # Older engines reply all at once
            if response.headers.get_content_type() == "application/json":
                return json.loads(response.read())
            for raw_line in response:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                if "result" in event:
                    return event["result"]
                if "error" in event:
                    raise SupabaseError(str(event["error"]), event.get("status") or 502)
                on_event(event)
    except urllib.error.HTTPError as exc:
        raise _http_error(exc) from exc
    except (OSError, http.client.HTTPException) as exc:
        raise SupabaseError("Couldn't reach the server. Check your internet connection.") from exc
    except ValueError as exc:
        raise SupabaseError("The study engine sent a reply the app can't read.", 502) from exc
    raise SupabaseError("The study engine stopped before it finished. Try again.", 502)


# Expired token, renew and retry once
def _renewed(access_token: str | None, error: SupabaseError) -> str | None:
    if error.status != 401 or not access_token or token_renewer is None:
        return None
    fresh = token_renewer(access_token)
    return fresh if fresh and fresh != access_token else None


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
    try:
        return _send(url, key, method, path, body, access_token, extra_headers, raw_body,
                     raw_response, timeout)
    except SupabaseError as exc:
        fresh = _renewed(access_token, exc)
        if fresh is None:
            raise
    return _send(url, key, method, path, body, fresh, extra_headers, raw_body, raw_response,
                 timeout)


def _send(
    url: str,
    key: str,
    method: str,
    path: str,
    body: dict | None,
    access_token: str | None,
    extra_headers: dict[str, str] | None,
    raw_body: bytes | None,
    raw_response: bool,
    timeout: float,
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
        with urllib.request.urlopen(request, timeout=timeout, context=_tls()) as response:
            raw = response.read()
            if raw_response:
                return raw
    except urllib.error.HTTPError as exc:
        raise _http_error(exc) from exc
    # HTTPException covers a connection that drops mid-reply
    except (OSError, http.client.HTTPException) as exc:
        raise SupabaseError("Couldn't reach the server. Check your internet connection.") from exc
    try:
        return json.loads(raw) if raw else None
    except ValueError as exc:
        raise SupabaseError("The server sent back something unreadable. Try again.") from exc


def _http_error(exc: urllib.error.HTTPError) -> SupabaseError:
    fallback = f"The server returned an error (HTTP {exc.code}."
    try:
        payload = json.load(exc)
    except ValueError:
        return SupabaseError(fallback, exc.code)
    if not isinstance(payload, dict):
        return SupabaseError(fallback, exc.code)
    # Auth and PostgREST messages
    message = (payload.get("msg") or payload.get("error_description") or payload.get("message")
               or payload.get("error"))
    code = payload.get("error_code") or payload.get("code")
    return SupabaseError(message or fallback, exc.code, code)
