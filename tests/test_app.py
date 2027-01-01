import io
import json
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, timedelta, timezone
import urllib.error
from pathlib import Path
from unittest import mock

import customtkinter as ctk

from app import activity, config, dev_reload, settings
from app.assignments import Assignment, Submission
from app.application import Application
from app.courses import MAX_TITLE_LENGTH, Course
from app.services import SupabaseError, supabase_client
from app.services.at_once import at_once
from app.study_sets import ItemProgress
from app.views.study_common import stage_detail
from app.widgets import sketch as sketch_module, ui
from app.widgets.coach import TOURS
from app.widgets.cross_off import CrossOff
from app.widgets.sketch import SketchSwitch

ACCOUNTS = {
    "student@example.com": ("testpass", "student-id", {"username": "testuser", "role": "student"}),
    "teacher@example.com": ("teacherpass", "teacher-id", {"username": "testteacher", "role": "teacher"}),
}
PENDING_CODES: dict[str, str] = {}
SPENT_TOKENS: set[str] = set()
COURSE_ROWS: dict[str, list[dict]] = {}
ENROLLMENTS: set[tuple[str, str]] = set()
STUDENTS = [{"id": "student-id", "username": "testuser"}, {"id": "student-2", "username": "zoe"}]
OTHER_TEACHER_COURSES = [
    {"id": "seed-1", "title": "Art", "description": "Drawing and paint"},
    {"id": "seed-2", "title": "Biology", "description": "Cells and plants"},
    {"id": "seed-3", "title": "Chemistry", "description": "Atoms and bonds"},
]


def fake_sign_in(url, key, email, password):
    account = ACCOUNTS.get(email)
    if account is None or account[0] != password:
        raise SupabaseError("Invalid login credentials", 400, "invalid_credentials")
    if email in PENDING_CODES:
        raise SupabaseError("Email not confirmed", 400, "email_not_confirmed")
    return _session_for(account[1])


def _session_for(user_id: str) -> dict:
    return {
        "access_token": f"token-{user_id}",
        "refresh_token": f"refresh-{user_id}-1",
        "user": {"id": user_id},
    }


def fake_refresh_session(url, key, refresh_token):
    user_id, _, count = refresh_token.removeprefix("refresh-").rpartition("-")
    if not refresh_token.startswith("refresh-") or refresh_token in SPENT_TOKENS:
        raise SupabaseError("Invalid Refresh Token: Already Used", 400, "refresh_token_already_used")
    SPENT_TOKENS.add(refresh_token)
    session = _session_for(user_id)
    session["refresh_token"] = f"refresh-{user_id}-{int(count) + 1}"
    return session


def fake_fetch_profile(url, key, access_token, user_id):
    for _password, account_id, profile in ACCOUNTS.values():
        if account_id == user_id:
            return profile
    raise SupabaseError("This account has no profile yet. Ask your teacher to set it up.")


def fake_sign_up(url, key, email, password, username, role):
    if email in ACCOUNTS:
        raise SupabaseError("User already registered", 422, "user_already_exists")
    user_id = f"new-{username}"
    ACCOUNTS[email] = (password, user_id, {"username": username, "role": role})
    if email.endswith("@confirm.example.com"):
        PENDING_CODES[email] = "123456"
        return {"id": user_id}
    return {"access_token": f"token-{user_id}", "user": {"id": user_id}}


def fake_username_taken(url, key, username):
    return any(profile["username"] == username for _pw, _id, profile in ACCOUNTS.values())


def fake_verify_signup_code(url, key, email, code):
    if PENDING_CODES.get(email) != code:
        raise SupabaseError("Token has expired or is invalid", 403, "otp_expired")
    del PENDING_CODES[email]
    user_id = ACCOUNTS[email][1]
    return {"access_token": f"token-{user_id}", "user": {"id": user_id}}


def fake_resend_signup_code(url, key, email):
    PENDING_CODES[email] = "654321"


def fake_fetch_courses(url, key, access_token):
    user_id = access_token.removeprefix("token-")
    all_rows = [row for rows in COURSE_ROWS.values() for row in rows]
    enrolled = [row for row in all_rows if (row["id"], user_id) in ENROLLMENTS]
    visible = COURSE_ROWS.get(access_token, []) + enrolled
    return sorted(visible, key=lambda row: row["title"])


def fake_create_course(url, key, access_token, title, description):
    if access_token != "token-teacher-id" and not access_token.startswith("token-new-"):
        raise SupabaseError("new row violates row-level security policy", 403, "42501")
    rows = COURSE_ROWS.setdefault(access_token, [])
    row = {"id": f"course-{len(rows) + 1}", "title": title, "description": description}
    rows.append(row)
    return row


def fake_fetch_students(url, key, access_token):
    return list(STUDENTS)


def fake_fetch_enrolled_student_ids(url, key, access_token, course_id):
    return {student for course, student in ENROLLMENTS if course == course_id}


def fake_enroll_student(url, key, access_token, course_id, student_id):
    if (course_id, student_id) in ENROLLMENTS:
        raise SupabaseError("duplicate key value violates unique constraint", 409, "23505")
    ENROLLMENTS.add((course_id, student_id))


FOLDER_ROWS: list[dict] = []


def fake_fetch_folders(url, key, access_token, course_id):
    return [
        {k: row[k] for k in ("id", "parent_id", "name")}
        for row in FOLDER_ROWS if row["course_id"] == course_id
    ]


def fake_create_folder(url, key, access_token, course_id, name, parent_id=""):
    owned = {row["id"] for row in COURSE_ROWS.get(access_token, [])}
    if course_id not in owned:
        raise SupabaseError("new row violates row-level security policy", 403, "42501")
    row = {
        "course_id": course_id,
        "id": len(FOLDER_ROWS) + 1,
        "parent_id": int(parent_id) if parent_id else None,
        "name": name,
    }
    FOLDER_ROWS.append(row)
    return {k: row[k] for k in ("id", "parent_id", "name")}


ASSIGNMENT_ROWS: list[dict] = []
SUBMISSION_ROWS: list[dict] = []
MARK_ROWS: dict[tuple[str, str], str] = {}
STORED_FILES: dict[str, bytes] = {}


def _visible_course_titles(access_token):
    return {row["id"]: row["title"] for row in fake_fetch_courses("", "", access_token)}


def fake_fetch_assignments(url, key, access_token, course_id=""):
    titles = _visible_course_titles(access_token)
    rows = [
        {**row, "courses": {"title": titles[row["course_id"]]}}
        for row in ASSIGNMENT_ROWS
        if row["course_id"] in titles and (not course_id or row["course_id"] == course_id)
    ]
    return sorted(rows, key=lambda r: (r["due_at"], r["id"]))


def fake_create_assignment(
    url, key, access_token, course_id, title, instructions, due_at, folder_id=""
):
    owned = {row["id"] for row in COURSE_ROWS.get(access_token, [])}
    if course_id not in owned:
        raise SupabaseError("new row violates row-level security policy", 403, "42501")
    row = {
        "id": len(ASSIGNMENT_ROWS) + 1, "course_id": course_id,
        "folder_id": int(folder_id) if folder_id else None, "title": title,
        "instructions": instructions, "due_at": due_at,
    }
    ASSIGNMENT_ROWS.append(row)
    return dict(row)


def fake_move_assignment(url, key, access_token, assignment_id, folder_id=""):
    row = next(r for r in ASSIGNMENT_ROWS if str(r["id"]) == assignment_id)
    row["folder_id"] = int(folder_id) if folder_id else None
    return dict(row)


def fake_fetch_marks(url, key, access_token, assignment_id):
    return {s: m for (a, s), m in MARK_ROWS.items() if a == str(assignment_id)}


def fake_save_mark(url, key, access_token, assignment_id, student_id, mark):
    if mark:
        MARK_ROWS[(str(assignment_id), student_id)] = mark
    else:
        MARK_ROWS.pop((str(assignment_id), student_id), None)


def fake_fetch_submissions(url, key, access_token, assignment_id):
    user_id = access_token.removeprefix("token-")
    is_teacher = access_token in COURSE_ROWS
    return [
        dict(row) for row in SUBMISSION_ROWS
        if str(row["assignment_id"]) == assignment_id and (is_teacher or row["student_id"] == user_id)
    ]


def fake_save_submission(
    url, key, access_token, assignment_id, student_id, file_path, file_name, comment
):
    SUBMISSION_ROWS[:] = [
        r for r in SUBMISSION_ROWS
        if not (str(r["assignment_id"]) == assignment_id and r["student_id"] == student_id)
    ]
    row = {
        "assignment_id": int(assignment_id), "student_id": student_id, "file_path": file_path,
        "file_name": file_name, "comment": comment,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
    }
    SUBMISSION_ROWS.append(row)
    return {k: v for k, v in row.items() if k != "assignment_id"}


def fake_fetch_all_submissions(url, key, access_token):
    user_id = access_token.removeprefix("token-")
    is_teacher = access_token in COURSE_ROWS
    visible = [r for r in SUBMISSION_ROWS if is_teacher or r["student_id"] == user_id]
    return sorted((dict(r) for r in visible), key=lambda r: r["submitted_at"], reverse=True)


STUDY_ROWS: list[dict] = []
ENGINE_REQUESTS: list[dict] = []
PROGRESS_SAVED: list[tuple] = []


def fake_generate_study_materials(url, key, access_token, request, on_event=None):
    ENGINE_REQUESTS.append(request)
    if on_event is not None:
        on_event({"step": "materials", "state": "finished", "courses": 1, "assignments": 2})
        on_event({"thought": "Division comes before the stages, so start there."})
        on_event({"step": "levels", "section": "Cell division"})
        on_event({"step": "levels", "wrote": "Mitosis step by step"})
        on_event({"step": "questions", "done": 6, "total": 24})
    if request.get("action") == "questions":
        return {"practice_test": [
            {"question": f"A cell copies its DNA then splits once. Case {i + 1}: what is it?",
             "choices": ["Mitosis", "Meiosis", "Fertilisation", "Mutation"], "answer": 0,
             "explanation": "One split, identical cells."}
            for i in range(request["count"])
        ] + [{"question": "broken", "choices": ["a"], "answer": 3}]}
    count = len(request["session_dates"])
    return {
        "summary": f"Focus on {request['topic']}.",
        "sessions": [
            {"title": f"Day {i + 1}", "focus": "Build the basics", "mode": "learn",
             "tasks": ["Read the notes", "Make a list"]}
            for i in range(count)
        ],
        "flashcards": [
            {"front": "Mitosis", "back": "Cell division into two identical cells"},
            {"front": "Meiosis", "back": "Cell division that makes gametes"},
            {"front": "Chromosome", "back": "DNA wound around proteins"},
            {"front": "Gamete", "back": "A sex cell"},
        ],
        "practice_test": [
            {"question": "How many cells does mitosis make?", "choices": ["1", "2", "4", "8"],
             "answer": 1, "explanation": "Two identical daughter cells."},
            {"question": "Which makes gametes?", "choices": ["Mitosis", "Meiosis"],
             "answer": 1, "explanation": "Meiosis halves the chromosomes."},
            {"question": "Broken", "choices": ["only one"], "answer": 0},
        ],
    }


# Reply with topic sections and seven items a level
def sectioned_reply(request, per_level: int = 7) -> dict:
    reply = {"title": "Cells and heredity", "summary": "Division first.", "sessions": [],
             "flashcards": [], "practice_test": []}
    topics = ("Cell division", "Heredity", "DNA", "Evolution")
    for number, size in enumerate(request["sections"]):
        for step in range(size):
            level = len(reply["sessions"])
            mode = request["session_modes"][level]
            reply["sessions"].append({
                "title": f"{topics[number]} skill {'abcde'[step]}", "focus": "Do it unaided",
                "practice": "problems", "mode": mode, "section": topics[number],
                "tasks": ["Answer all 7"]})
            for i in range(per_level):
                ask, right = f"Case {level}.{i}: what happens?", f"Outcome {level}.{i}"
                wrong = [f"Mix-up {n}" for n in "xyz"]
                if mode == "test":
                    reply["practice_test"].append({"question": ask, "choices": [*wrong, right],
                                                   "answer": 3, "explanation": "", "level": level})
                else:
                    reply["flashcards"].append({"front": ask, "back": right,
                                                "distractors": wrong, "level": level})
    return reply


def fake_create_study_plan(url, key, access_token, row):
    saved = dict(row, id=len(STUDY_ROWS) + 1, user=access_token, courses=None)
    STUDY_ROWS.append(saved)
    return {k: v for k, v in saved.items() if k != "user"}


def fake_fetch_study_plans(url, key, access_token):
    return [{k: v for k, v in r.items() if k != "user"}
            for r in STUDY_ROWS if r["user"] == access_token]


CLASS_PLANS: list[dict] = []


def fake_fetch_class_plans(url, key, access_token, course_id=""):
    return [dict(r) for r in CLASS_PLANS if not course_id or str(r["course_id"]) == course_id]


def fake_create_class_plan(url, key, access_token, row):
    assert "progress" not in row
    saved = dict(row, id=len(CLASS_PLANS) + 1, shared_at=None)
    CLASS_PLANS.append(saved)
    return dict(saved)


# Stands in for the database trigger
def fake_share_class_plan(url, key, access_token, plan_id):
    row = next(r for r in CLASS_PLANS if str(r["id"]) == plan_id)
    row["shared_at"] = "2026-12-31T00:00:00+00:00"
    for course, student in sorted(ENROLLMENTS):
        if course == str(row["course_id"]):
            STUDY_ROWS.append(dict(row, id=len(STUDY_ROWS) + 100, user=f"token-{student}",
                                   class_plan_id=row["id"], progress={}, courses=None))


def fake_delete_class_plan(url, key, access_token, plan_id):
    CLASS_PLANS[:] = [r for r in CLASS_PLANS if str(r["id"]) != plan_id]
    STUDY_ROWS[:] = [r for r in STUDY_ROWS if str(r.get("class_plan_id")) != plan_id]


def fake_fetch_class_plan_progress(url, key, access_token, plan_id):
    return [{"student_id": r["user"], "username": r["user"].removeprefix("token-"),
             "done": r["progress"].get("done", [])}
            for r in STUDY_ROWS if str(r.get("class_plan_id")) == plan_id]


MATERIALS_SAVED: list[tuple] = []


def fake_save_study_materials(url, key, access_token, plan_id, materials):
    MATERIALS_SAVED.append((plan_id, materials))


def fake_save_study_progress(url, key, access_token, plan_id, progress):
    PROGRESS_SAVED.append((plan_id, progress))
    for row in STUDY_ROWS:
        if str(row["id"]) == str(plan_id):
            row["progress"] = progress


def fake_delete_study_plan(url, key, access_token, plan_id):
    STUDY_ROWS[:] = [r for r in STUDY_ROWS if str(r["id"]) != str(plan_id)]


POST_ROWS: list[dict] = []
GRADES_SAVED: list[tuple] = []


def fake_fetch_enrollments(url, key, access_token):
    owned = {row["id"] for row in COURSE_ROWS.get(access_token, [])}
    return [{"course_id": c, "student_id": s} for c, s in sorted(ENROLLMENTS) if c in owned]


def fake_fetch_posts(url, key, access_token, course_id=""):
    titles = _visible_course_titles(access_token)
    if course_id:
        titles = {key: title for key, title in titles.items() if key == course_id}
    rows = [{**row, "courses": {"title": titles[row["course_id"]]}}
            for row in POST_ROWS if row["course_id"] in titles]
    return sorted(rows, key=lambda r: r["created_at"], reverse=True)


def fake_create_post(url, key, access_token, course_id, body):
    owned = {row["id"] for row in COURSE_ROWS.get(access_token, [])}
    if course_id not in owned:
        raise SupabaseError("new row violates row-level security policy", 403, "42501")
    row = {"id": len(POST_ROWS) + 1, "course_id": course_id, "body": body,
           "created_at": datetime.now(timezone.utc).isoformat()}
    POST_ROWS.append(row)
    return {**row, "courses": {"title": _visible_course_titles(access_token)[course_id]}}


def fake_delete_post(url, key, access_token, post_id):
    POST_ROWS[:] = [r for r in POST_ROWS if str(r["id"]) != str(post_id)]


def fake_save_grade(url, key, access_token, assignment_id, student_id, grade):
    GRADES_SAVED.append((assignment_id, student_id, grade))
    for row in SUBMISSION_ROWS:
        if str(row["assignment_id"]) == assignment_id and row["student_id"] == student_id:
            row["grade"] = grade
            return dict(row)
    raise SupabaseError("Only the course's teacher can grade this work.", 403, "42501")


def fake_upload_submission_file(url, key, access_token, bucket, path, data):
    STORED_FILES[path] = data


def fake_download_submission_file(url, key, access_token, bucket, path):
    return STORED_FILES[path]


STUDY_DB: dict[str, list] = {}
STUDY_ENGINE_CALLS: list[dict] = []


def _reset_study_db() -> None:
    STUDY_DB.clear()
    STUDY_DB.update(sets=[], items=[], links=[], progress=[], sessions=[], tests=[],
                    attempts=[], assignments=[], submissions=[])
    STUDY_ENGINE_CALLS.clear()


def _uid(token: str) -> str:
    return token.removeprefix("token-")


def _next_id(table: str) -> int:
    return max((int(r["id"]) for r in STUDY_DB[table]), default=0) + 1


def _course_title(course_id: str) -> str:
    for rows in COURSE_ROWS.values():
        for row in rows:
            if row["id"] == course_id:
                return row["title"]
    return ""


def _teaches(token: str, course_id: str) -> bool:
    return any(r["id"] == course_id for r in COURSE_ROWS.get(token, []))


def _can_read_set(token: str, set_id) -> bool:
    user = _uid(token)
    row = next((r for r in STUDY_DB["sets"] if str(r["id"]) == str(set_id)), None)
    if row is None:
        return False
    if row["owner_id"] == user:
        return True
    courses = {c for c, s in ENROLLMENTS if s == user}
    if any(str(l["set_id"]) == str(set_id) and l["course_id"] in courses for l in STUDY_DB["links"]):
        return True
    return any(str(a["set_id"]) == str(set_id) and a["course_id"] in courses
               and (a["student_ids"] is None or user in a["student_ids"])
               for a in STUDY_DB["assignments"])


def fake_fetch_study_sets(url, key, access_token):
    rows = []
    for row in STUDY_DB["sets"]:
        if not _can_read_set(access_token, row["id"]):
            continue
        count = sum(1 for i in STUDY_DB["items"] if i["set_id"] == row["id"])
        links = [{"course_id": l["course_id"]} for l in STUDY_DB["links"]
                 if l["set_id"] == row["id"]]
        rows.append({**row, "study_items": [{"count": count}], "study_set_courses": links})
    return sorted(rows, key=lambda r: r["updated_at"], reverse=True)


def fake_create_study_set(url, key, access_token, row):
    now = datetime.now(timezone.utc).isoformat()
    stored = {**row, "id": _next_id("sets"), "owner_id": _uid(access_token),
              "created_at": now, "updated_at": now}
    STUDY_DB["sets"].append(stored)
    return dict(stored)


def fake_delete_study_set(url, key, access_token, set_id):
    row = next((r for r in STUDY_DB["sets"] if str(r["id"]) == str(set_id)), None)
    if row is None or row["owner_id"] != _uid(access_token):
        raise SupabaseError("Only the set's owner can delete it.", 403, "42501")
    STUDY_DB["sets"].remove(row)
    for table in ("items", "links", "progress", "assignments"):
        STUDY_DB[table] = [r for r in STUDY_DB[table] if str(r["set_id"]) != str(set_id)]


def fake_fetch_study_items(url, key, access_token, set_id):
    if not _can_read_set(access_token, set_id):
        return []
    rows = [dict(r) for r in STUDY_DB["items"] if str(r["set_id"]) == str(set_id)]
    return sorted(rows, key=lambda r: (r["position"], r["id"]))


def fake_create_study_items(url, key, access_token, rows):
    made = []
    for row in rows:
        stored = {"answers": [], "distractors": [], "explanation": "", "topic": "",
                  "source_ref": "", **row, "id": _next_id("items")}
        stored["set_id"] = int(stored["set_id"])
        STUDY_DB["items"].append(stored)
        made.append(dict(stored))
    return made


def fake_update_study_item(url, key, access_token, item_id, fields):
    row = next(r for r in STUDY_DB["items"] if str(r["id"]) == str(item_id))
    row.update(fields)
    return dict(row)


def fake_delete_study_item(url, key, access_token, item_id):
    STUDY_DB["items"] = [r for r in STUDY_DB["items"] if str(r["id"]) != str(item_id)]


def fake_publish_study_set(url, key, access_token, set_id, course_id):
    if not _teaches(access_token, course_id):
        raise SupabaseError("new row violates row-level security policy", 403, "42501")
    link = {"set_id": int(set_id), "course_id": course_id}
    if link not in STUDY_DB["links"]:
        STUDY_DB["links"].append(link)


def fake_unpublish_study_set(url, key, access_token, set_id, course_id):
    STUDY_DB["links"] = [l for l in STUDY_DB["links"]
                         if not (str(l["set_id"]) == str(set_id) and l["course_id"] == course_id)]


def fake_fetch_item_progress(url, key, access_token, user_id="", set_id=""):
    user = _uid(access_token)
    rows = []
    for row in STUDY_DB["progress"]:
        if user_id and row["user_id"] != user_id:
            continue
        if set_id and str(row["set_id"]) != str(set_id):
            continue
        owner = next((s["owner_id"] for s in STUDY_DB["sets"] if s["id"] == row["set_id"]), "")
        if row["user_id"] == user or owner == user:
            rows.append(dict(row))
    return rows


def fake_save_item_progress(url, key, access_token, rows):
    for row in rows:
        row = {**row, "user_id": row.get("user_id") or _uid(access_token),
               "set_id": int(row["set_id"]), "item_id": int(row["item_id"])}
        STUDY_DB["progress"] = [
            r for r in STUDY_DB["progress"]
            if not (r["user_id"] == row["user_id"] and r["item_id"] == row["item_id"])
        ] + [row]


def fake_log_study_session(url, key, access_token, row):
    STUDY_DB["sessions"].append({**row, "user_id": _uid(access_token),
                                 "started_at": datetime.now(timezone.utc).isoformat()})


def fake_fetch_study_sessions(url, key, access_token, user_id, since):
    return [dict(r) for r in STUDY_DB["sessions"] if r["user_id"] == user_id]


def fake_create_practice_test(url, key, access_token, row):
    stored = {**row, "id": _next_id("tests"), "created_at": datetime.now(timezone.utc).isoformat()}
    STUDY_DB["tests"].append(stored)
    return dict(stored)


def fake_save_test_attempt(url, key, access_token, row):
    STUDY_DB["attempts"].append({**row, "user_id": _uid(access_token),
                                 "finished_at": datetime.now(timezone.utc).isoformat()})


def fake_fetch_test_attempts(url, key, access_token, set_id, user_id=""):
    rows = [dict(r) for r in STUDY_DB["attempts"] if str(r["set_id"]) == str(set_id)
            and (not user_id or r["user_id"] == user_id)]
    return sorted(rows, key=lambda r: r["finished_at"], reverse=True)


def _assignment_out(row: dict) -> dict:
    title = next((s["title"] for s in STUDY_DB["sets"] if s["id"] == row["set_id"]), "")
    return {**row, "study_sets": {"title": title},
            "courses": {"title": _course_title(row["course_id"])}}


def fake_fetch_study_assignments(url, key, access_token, set_id=""):
    user = _uid(access_token)
    rows = []
    for row in STUDY_DB["assignments"]:
        if set_id and str(row["set_id"]) != str(set_id):
            continue
        if _teaches(access_token, row["course_id"]) or (row["course_id"], user) in ENROLLMENTS:
            rows.append(_assignment_out(row))
    return sorted(rows, key=lambda r: r["due_at"])


def fake_create_study_assignment(url, key, access_token, row):
    row = {**row, "course_id": str(row["course_id"])}
    if not _teaches(access_token, row["course_id"]):
        raise SupabaseError("new row violates row-level security policy", 403, "42501")
    stored = {"instructions": "", "student_ids": None, "modes": ["learn"], "min_score": 80,
              **row, "id": _next_id("assignments"),
              "created_at": datetime.now(timezone.utc).isoformat()}
    stored["set_id"] = int(stored["set_id"])
    STUDY_DB["assignments"].append(stored)
    return _assignment_out(stored)


def fake_delete_study_assignment(url, key, access_token, assignment_id):
    STUDY_DB["assignments"] = [r for r in STUDY_DB["assignments"]
                               if str(r["id"]) != str(assignment_id)]


def fake_fetch_study_submissions(url, key, access_token, assignment_id=""):
    user = _uid(access_token)
    rows = []
    for row in STUDY_DB["submissions"]:
        if assignment_id and str(row["assignment_id"]) != str(assignment_id):
            continue
        a = next((x for x in STUDY_DB["assignments"] if x["id"] == row["assignment_id"]), None)
        if row["student_id"] == user or (a and _teaches(access_token, a["course_id"])):
            rows.append(dict(row))
    return rows


def fake_sync_study_assignment(url, key, access_token, assignment_id):
    user = _uid(access_token)
    a = next(x for x in STUDY_DB["assignments"] if str(x["id"]) == str(assignment_id))
    items = [i for i in STUDY_DB["items"] if i["set_id"] == a["set_id"]]
    mine = {r["item_id"]: r for r in STUDY_DB["progress"]
            if r["user_id"] == user and r["set_id"] == a["set_id"]}
    reviewed = sum(1 for i in items if mine.get(i["id"], {}).get("reps", 0) > 0)
    mastered = sum(1 for i in items if mine.get(i["id"], {}).get("mastery", 0) >= 3)
    scores = [float(t["score"]) for t in STUDY_DB["attempts"]
              if t["user_id"] == user and t["set_id"] == a["set_id"]]
    best = max(scores) if scores else None
    done = (("flashcards" not in a["modes"] or reviewed >= len(items))
            and ("learn" not in a["modes"] or mastered >= len(items))
            and ("test" not in a["modes"] or (best is not None and best >= a["min_score"])))
    touched = bool(mine) or best is not None
    row = {"assignment_id": a["id"], "student_id": user,
           "status": "complete" if done and items else ("in_progress" if touched else "not_started"),
           "reviewed": reviewed, "mastered": mastered, "total": len(items), "best_score": best,
           "completed_at": datetime.now(timezone.utc).isoformat() if done else None,
           "updated_at": datetime.now(timezone.utc).isoformat()}
    STUDY_DB["submissions"] = [r for r in STUDY_DB["submissions"]
                               if not (r["assignment_id"] == a["id"] and r["student_id"] == user)]
    STUDY_DB["submissions"].append(row)
    return dict(row)


ENGINE_TERMS = [
    ("Mitochondria", "The part of the cell that makes energy"),
    ("Nucleus", "Holds the cell's DNA"),
    ("Ribosome", "Builds proteins"),
    ("Cell membrane", "Controls what enters and leaves the cell"),
]


def fake_study_generate(url, key, access_token, request, on_event=None):
    STUDY_ENGINE_CALLS.append(request)
    if on_event is not None:
        for stage in ("reading", "ideas"):
            on_event({"stage": stage})
        on_event({"stage": "writing", "done": 2, "total": 4})
        on_event({"stage": "checking"})
    kind = request["type"]
    if kind in ("flashcards", "learn"):
        others = [d for _t, d in ENGINE_TERMS]
        return {"title": "Cell parts", "items": [
            {"term": t, "definition": d, "topic": "Cells",
             "distractors": [o for o in others if o != d][:3]} for t, d in ENGINE_TERMS]}
    if kind == "test":
        return {"questions": [
            {"type": "mc", "prompt": "What makes energy?", "topic": "Cells",
             "choices": ["Mitochondria", "Nucleus", "Ribosome"], "answer_index": 0},
            {"type": "tf", "prompt": "Ribosomes build proteins.", "topic": "Cells",
             "answer_bool": True},
            {"type": "short", "prompt": "What holds the DNA?", "topic": "Genetics",
             "answer_text": "Nucleus"},
        ]}
    if kind == "grade":
        return {"correct": True, "explanation": "Same meaning."}
    if kind == "explain":
        return {"explanation": "The nucleus holds DNA, not the ribosome."}
    raise SupabaseError("unknown request", 400)


def run_now(work, on_done):
    try:
        result = work()
    except SupabaseError as exc:
        on_done(None, exc)
        return
    on_done(result, None)


def _all_children(widget):
    for child in widget.winfo_children():
        yield child
        yield from _all_children(child)


class TestApplication(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.session_file = Path(temp_dir.name) / "session.json"
        SPENT_TOKENS.clear()
        ENROLLMENTS.clear()
        FOLDER_ROWS.clear()
        ASSIGNMENT_ROWS.clear()
        SUBMISSION_ROWS.clear()
        CLASS_PLANS.clear()
        STORED_FILES.clear()
        POST_ROWS.clear()
        GRADES_SAVED.clear()
        STUDY_ROWS.clear()
        ENGINE_REQUESTS.clear()
        PROGRESS_SAVED.clear()
        MATERIALS_SAVED.clear()
        _reset_study_db()

        patches = [
            mock.patch.object(config, "SESSION_FILE", self.session_file),
            mock.patch.object(config, "SETTINGS_FILE", Path(temp_dir.name) / "settings.json"),
            mock.patch.object(
                config, "STUDY_NOTES_FILE", Path(temp_dir.name) / "study_notes.json"
            ),
            mock.patch("app.views.study_view.fetch_assignments", fake_fetch_assignments),
            mock.patch(
                "app.views.study_view.fetch_all_submissions", fake_fetch_all_submissions
            ),
            mock.patch("app.views.study_view.MIN_LOADING_MS", 0),
            mock.patch("app.views.study_view.PLAY_INTRO", False),
            mock.patch("app.views.study_view.fetch_study_sets", fake_fetch_study_sets),
            mock.patch("app.views.study_view.fetch_item_progress", fake_fetch_item_progress),
            mock.patch("app.views.study_view.fetch_study_assignments", fake_fetch_study_assignments),
            mock.patch("app.views.study_view.fetch_study_submissions", fake_fetch_study_submissions),
            mock.patch("app.views.study_view.fetch_study_sessions", fake_fetch_study_sessions),
            mock.patch("app.views.create_study_set_view.create_study_set", fake_create_study_set),
            mock.patch("app.views.create_study_set_view.create_study_items", fake_create_study_items),
            mock.patch("app.views.study_set_view.create_practice_test", fake_create_practice_test),
            mock.patch("app.views.study_set_view.create_study_items", fake_create_study_items),
            mock.patch("app.views.study_set_view.delete_study_item", fake_delete_study_item),
            mock.patch("app.views.study_set_view.delete_study_set", fake_delete_study_set),
            mock.patch("app.views.study_set_view.fetch_item_progress", fake_fetch_item_progress),
            mock.patch("app.views.study_set_view.fetch_study_items", fake_fetch_study_items),
            mock.patch("app.views.study_set_view.fetch_test_attempts", fake_fetch_test_attempts),
            mock.patch("app.views.study_set_view.log_study_session", fake_log_study_session),
            mock.patch("app.views.study_common.publish_study_set", fake_publish_study_set),
            mock.patch("app.views.course_materials.fetch_study_sets", fake_fetch_study_sets),
            mock.patch("app.views.course_materials.fetch_study_assignments",
                       fake_fetch_study_assignments),
            mock.patch("app.views.study_view.fetch_class_plans", fake_fetch_class_plans),
            mock.patch("app.views.study_set_view.save_item_progress", fake_save_item_progress),
            mock.patch("app.views.study_set_view.save_test_attempt", fake_save_test_attempt),
            mock.patch("app.views.study_set_view.sync_study_assignment", fake_sync_study_assignment),
            mock.patch("app.views.study_common.unpublish_study_set", fake_unpublish_study_set),
            mock.patch("app.views.study_set_view.update_study_item", fake_update_study_item),
            mock.patch("app.views.study_assign_view.create_study_assignment", fake_create_study_assignment),
            mock.patch("app.views.study_analytics_view.delete_study_assignment", fake_delete_study_assignment),
            mock.patch("app.views.study_analytics_view.fetch_item_progress", fake_fetch_item_progress),
            mock.patch("app.views.study_analytics_view.fetch_study_assignments", fake_fetch_study_assignments),
            mock.patch("app.views.study_analytics_view.fetch_study_items", fake_fetch_study_items),
            mock.patch("app.views.study_analytics_view.fetch_study_submissions", fake_fetch_study_submissions),
            mock.patch("app.views.study_common.study_generate", fake_study_generate),
            mock.patch("app.views.study_assign_view.fetch_enrollments", fake_fetch_enrollments),
            mock.patch("app.views.study_assign_view.fetch_students", fake_fetch_students),
            mock.patch("app.views.study_analytics_view.fetch_enrollments", fake_fetch_enrollments),
            mock.patch("app.views.study_analytics_view.fetch_students", fake_fetch_students),
            mock.patch.object(config, "NOTES_FILE", Path(temp_dir.name) / "notes.json"),
            mock.patch("app.views.study_view.fetch_courses", fake_fetch_courses),
            mock.patch("app.views.study_view.fetch_study_plans", fake_fetch_study_plans),
            mock.patch("app.views.create_study_plan_view.generate_study_materials",
                       fake_generate_study_materials),
            mock.patch("app.views.create_study_plan_view.create_study_plan",
                       fake_create_study_plan),
            mock.patch("app.views.create_study_plan_view.fetch_assignments",
                       fake_fetch_assignments),
            mock.patch("app.views.create_study_plan_view.fetch_all_submissions",
                       fake_fetch_all_submissions),
            mock.patch("app.views.create_study_plan_view.fetch_study_assignments",
                       fake_fetch_study_assignments),
            mock.patch("app.views.create_study_plan_view.fetch_study_submissions",
                       fake_fetch_study_submissions),
            mock.patch("app.views.course_view.fetch_study_plans", fake_fetch_study_plans),
            mock.patch("app.views.course_view.fetch_posts", fake_fetch_posts),
            mock.patch("app.views.course_view.create_post", fake_create_post),
            mock.patch("app.views.course_view.delete_post", fake_delete_post),
            mock.patch("app.views.course_view.fetch_students", fake_fetch_students),
            mock.patch("app.views.course_view.fetch_enrolled_student_ids",
                       fake_fetch_enrolled_student_ids),
            mock.patch("app.views.course_view.fetch_all_submissions", fake_fetch_all_submissions),
            mock.patch("app.views.study_plan_view.create_study_plan", fake_create_study_plan),
            mock.patch("app.views.study_plan_view.save_study_progress",
                       fake_save_study_progress),
            mock.patch("app.views.study_plan_view.generate_study_materials",
                       fake_generate_study_materials),
            mock.patch("app.views.study_plan_view.save_study_materials",
                       fake_save_study_materials),
            mock.patch("app.views.study_plan_view.delete_study_plan", fake_delete_study_plan),
            mock.patch("app.views.course_list_view.fetch_assignments", fake_fetch_assignments),
            mock.patch(
                "app.views.course_list_view.fetch_all_submissions", fake_fetch_all_submissions
            ),
            mock.patch("app.views.course_list_view.fetch_students", fake_fetch_students),
            mock.patch("app.views.course_list_view.fetch_enrollments", fake_fetch_enrollments),
            mock.patch("app.views.course_list_view.fetch_posts", fake_fetch_posts),
            mock.patch("app.views.course_list_view.create_post", fake_create_post),
            mock.patch("app.views.course_list_view.delete_post", fake_delete_post),
            mock.patch("app.views.course_list_view.save_grade", fake_save_grade),
            mock.patch("app.views.home_view.sign_in", fake_sign_in),
            mock.patch("app.views.home_view.refresh_session", fake_refresh_session),
            mock.patch("app.views.home_view.fetch_profile", fake_fetch_profile),
            mock.patch("app.views.signup_view.sign_up", fake_sign_up),
            mock.patch("app.views.signup_view.fetch_profile", fake_fetch_profile),
            mock.patch("app.views.signup_view.username_taken", fake_username_taken),
            mock.patch("app.views.verify_email_view.verify_signup_code", fake_verify_signup_code),
            mock.patch("app.views.verify_email_view.resend_signup_code", fake_resend_signup_code),
            mock.patch("app.views.verify_email_view.fetch_profile", fake_fetch_profile),
            mock.patch.dict(ACCOUNTS),
            mock.patch("app.views.course_list_view.fetch_courses", fake_fetch_courses),
            mock.patch("app.views.create_course_view.create_course", fake_create_course),
            mock.patch.dict(PENDING_CODES, clear=True),
            mock.patch.dict(MARK_ROWS, clear=True),
            mock.patch("app.views.course_view.fetch_class_plans", fake_fetch_class_plans),
            mock.patch("app.views.create_study_plan_view.create_class_plan",
                       fake_create_class_plan),
            mock.patch("app.views.create_study_plan_view.delete_class_plan",
                       fake_delete_class_plan),
            mock.patch("app.views.class_plan_view.share_class_plan", fake_share_class_plan),
            mock.patch("app.views.class_plan_view.delete_class_plan", fake_delete_class_plan),
            mock.patch("app.views.class_plan_view.fetch_class_plan_progress",
                       fake_fetch_class_plan_progress),
            mock.patch("app.views.assignment_view.fetch_marks", fake_fetch_marks),
            mock.patch("app.views.assignment_view.save_mark", fake_save_mark),
            mock.patch.dict(COURSE_ROWS, clear=True),
            mock.patch("app.views.add_student_view.fetch_students", fake_fetch_students),
            mock.patch(
                "app.views.add_student_view.fetch_enrolled_student_ids",
                fake_fetch_enrolled_student_ids,
            ),
            mock.patch("app.views.add_student_view.enroll_student", fake_enroll_student),
            mock.patch("app.views.course_view.fetch_folders", fake_fetch_folders),
            mock.patch("app.views.course_view.create_folder", fake_create_folder),
            mock.patch("app.views.course_view.fetch_assignments", fake_fetch_assignments),
            mock.patch("app.views.calendar_view.fetch_assignments", fake_fetch_assignments),
            mock.patch(
                "app.views.create_assignment_view.create_assignment", fake_create_assignment
            ),
            mock.patch("app.views.assignment_view.move_assignment", fake_move_assignment),
            mock.patch("app.views.assignment_view.fetch_submissions", fake_fetch_submissions),
            mock.patch("app.views.assignment_view.save_submission", fake_save_submission),
            mock.patch(
                "app.views.assignment_view.upload_submission_file", fake_upload_submission_file
            ),
            mock.patch(
                "app.views.assignment_view.download_submission_file",
                fake_download_submission_file,
            ),
            mock.patch("app.views.assignment_view.fetch_students", fake_fetch_students),
            mock.patch(
                "app.views.assignment_view.fetch_enrolled_student_ids",
                fake_fetch_enrolled_student_ids,
            ),
            mock.patch("app.views.assignment_view.fetch_folders", fake_fetch_folders),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        defaults = mock.patch.object(settings, "current", settings.load())
        defaults.start()
        self.addCleanup(defaults.stop)

        self.app = Application()
        self.app.withdraw()
        self.app.run_in_background = run_now

    def tearDown(self) -> None:
        self.app.destroy()

    def _login(self, role: str, email: str, password: str, remember: bool = False,
               stay: bool = False, study: bool = False):
        home = self.app.views["HomeView"]
        (home.teacher_btn if role == "teacher" else home.student_btn).invoke()
        home.email_var.set(email)
        home.password_var.set(password)
        home.remember_var.set(remember)
        home.login_btn.invoke()
        if not stay and self.app.current_view == "StudyView":
            self.app.views["StudyView"].back_btn.invoke()
        # Teachers start on Dashboard
        if study and self.app.current_view == "TeacherDashboardView":
            self.app.views["TeacherDashboardView"]._open_study()
        return home

    # Teachers land on Dashboard, students on Study
    def _assert_home(self, dashboard: str) -> None:
        if dashboard == "TeacherDashboardView":
            self.assertEqual(self.app.current_view, dashboard)
        else:
            self.assertEqual(self.app.current_view, "StudyView")
            self.assertEqual(self.app.views["StudyView"].back_view, dashboard)
        self.assertEqual(self.app.home_dashboard, dashboard)

    def _saved_token(self) -> str | None:
        if not self.session_file.exists():
            return None
        return json.loads(self.session_file.read_text(encoding="utf-8"))["refresh_token"]

    def _enroll_test_student(self) -> None:
        COURSE_ROWS["token-other-teacher"] = [dict(row) for row in OTHER_TEACHER_COURSES]
        ENROLLMENTS.update((row["id"], "student-id") for row in OTHER_TEACHER_COURSES)

    def _sign_up(self, role: str, username: str, email: str, password: str, confirm: str):
        self.app.views["HomeView"].signup_btn.invoke()
        signup = self.app.views["SignUpView"]
        (signup.teacher_radio if role == "teacher" else signup.student_radio).invoke()
        signup.username_var.set(username)
        signup.email_var.set(email)
        signup.password_var.set(password)
        signup.confirm_var.set(confirm)
        signup.submit_btn.invoke()
        return signup

    def test_starts_on_home_view(self) -> None:
        home = self.app.views["HomeView"]
        self.assertEqual(self.app.current_view, "HomeView")
        self.assertEqual(home.role, "student")
        self.assertEqual(home.step, "choose")
        self.assertEqual(home.mode_label.cget("text"), "Sign in as a student")
        self.assertFalse(self.app.header.winfo_manager())

    def test_logo_stays_above_every_view(self) -> None:
        self._login("student", "student@example.com", "testpass")
        self.assertIs(self.app.logo.master, self.app.header)
        packed = self.app.pack_slaves()
        self.assertLess(packed.index(self.app.header), packed.index(self.app.container))

    def test_student_login_shows_courses(self) -> None:
        self._enroll_test_student()
        home = self._login("student", "student@example.com", "testpass", stay=True)

        self.assertEqual(self.app.current_user, "testuser")
        self.assertEqual(self.app.session["user"]["id"], "student-id")
        self._assert_home("DashboardView")
        self.assertEqual(home.password_var.get(), "")
        self.app.views["StudyView"].back_btn.invoke()
        dashboard = self.app.views["DashboardView"]
        self.assertEqual(self.app.account_label.cget("text"), "Signed in as testuser")
        self.assertEqual(dashboard.courses_message.cget("text"), "")
        titles = [b.cget("text") for b in dashboard.courses_frame.winfo_children()]
        self.assertEqual(titles, [row["title"] for row in OTHER_TEACHER_COURSES])

    def test_teacher_login(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass", stay=True)

        self.assertEqual(self.app.current_user, "testteacher")
        self._assert_home("TeacherDashboardView")
        self.assertEqual(
            self.app.account_label.cget("text"),
            "Signed in as testteacher",
        )

    def test_debug_teacher_login_skips_supabase(self) -> None:
        with mock.patch.object(config, "DEBUG_LOGIN", True),                 mock.patch("app.views.home_view.sign_in") as sign_in:
            self._login("student", "testteach", "testteach", stay=True)

        sign_in.assert_not_called()
        self.assertEqual(self.app.current_user, "testteach")
        self._assert_home("TeacherDashboardView")
        self.assertIsNone(self._saved_token())

    def test_debug_teacher_login_never_sends_its_token(self) -> None:
        with mock.patch.object(config, "DEBUG_LOGIN", True),                 mock.patch("app.views.course_list_view.fetch_courses") as fetch,                 mock.patch("app.views.create_course_view.create_course") as create:
            self._login("teacher", "testteach", "testteach")
            dashboard = self.app.views["TeacherDashboardView"]
            message = dashboard.courses_message.cget("text")
            dashboard.new_course_btn.invoke()
            form = self.app.views["CreateCourseView"]
            form.title_var.set("Algebra")
            form.submit_btn.invoke()

        fetch.assert_not_called()
        create.assert_not_called()
        self.assertNotIn("expired", message)
        self.assertIn("offline", message)
        self.assertIn("offline", form.feedback_label.cget("text"))

    def test_debug_teacher_login_off_outside_dev_runs(self) -> None:
        with mock.patch.object(config, "DEBUG_LOGIN", False):
            home = self._login("teacher", "testteach", "testteach")

        self.assertIsNone(self.app.session)
        self.assertEqual(home.feedback_label.cget("text"), "Invalid email or password.")

    def test_wrong_role_login_rejected(self) -> None:
        home = self._login("teacher", "student@example.com", "testpass")

        self.assertIsNone(self.app.current_user)
        self.assertIsNone(self.app.session)
        self.assertEqual(self.app.current_view, "HomeView")
        self.assertEqual(home.feedback_label.cget("text"), "This account is not a teacher account.")

    def test_wrong_password_rejected(self) -> None:
        home = self._login("student", "student@example.com", "nope")

        self.assertIsNone(self.app.session)
        self.assertEqual(home.feedback_label.cget("text"), "Invalid email or password.")
        self.assertEqual(home.login_btn.cget("state"), "normal")
        self.assertTrue(ui.is_invalid(home.email_entry))
        self.assertTrue(ui.is_invalid(home.password_entry))

    def test_empty_fields_rejected(self) -> None:
        home = self._login("student", "", "")
        self.assertEqual(home.feedback_label.cget("text"), "Enter both email and password.")

    def test_only_the_empty_login_field_is_highlighted(self) -> None:
        home = self._login("student", "student@example.com", "")

        self.assertFalse(ui.is_invalid(home.email_entry))
        self.assertTrue(ui.is_invalid(home.password_entry))

    def test_typing_in_a_highlighted_field_clears_it(self) -> None:
        home = self._login("student", "", "")
        home.email_var.set("s")

        self.assertFalse(ui.is_invalid(home.email_entry))
        self.assertTrue(ui.is_invalid(home.password_entry))

    def test_logout_clears_session(self) -> None:
        self._login("student", "student@example.com", "testpass")
        self.app.log_out()

        self.assertIsNone(self.app.current_user)
        self.assertIsNone(self.app.session)
        self.assertEqual(self.app.current_view, "HomeView")

    def test_keep_me_signed_in_saves_only_the_refresh_token(self) -> None:
        self._login("student", "student@example.com", "testpass", remember=True)

        saved = json.loads(self.session_file.read_text(encoding="utf-8"))
        self.assertEqual(saved, {"refresh_token": "refresh-student-id-1"})

    def test_login_without_keep_me_signed_in_saves_nothing(self) -> None:
        self.session_file.write_text('{"refresh_token": "refresh-teacher-id-1"}', encoding="utf-8")
        self._login("student", "student@example.com", "testpass")

        self.assertIsNone(self._saved_token())

    def test_saved_sign_in_opens_dashboard_and_keeps_new_token(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass", remember=True)
        self.app.session = None
        self.app.current_user = None
        self.app.show_view("HomeView")

        self.app.views["HomeView"].restore_saved_session()

        self._assert_home("TeacherDashboardView")
        self.assertEqual(self.app.current_user, "testteacher")
        self.assertEqual(self._saved_token(), "refresh-teacher-id-2")

    def test_expired_saved_sign_in_is_forgotten(self) -> None:
        self.session_file.write_text('{"refresh_token": "refresh-student-id-1"}', encoding="utf-8")
        SPENT_TOKENS.add("refresh-student-id-1")
        home = self.app.views["HomeView"]

        home.restore_saved_session()

        self.assertEqual(self.app.current_view, "HomeView")
        self.assertIsNone(self._saved_token())
        self.assertEqual(
            home.feedback_label.cget("text"), "Your saved sign-in has expired. Log in again."
        )

    def test_saved_sign_in_kept_when_offline(self) -> None:
        self.session_file.write_text('{"refresh_token": "refresh-student-id-1"}', encoding="utf-8")
        offline = SupabaseError("Couldn't reach the server. Check your internet connection.")
        with mock.patch("app.views.home_view.refresh_session", side_effect=offline):
            self.app.views["HomeView"].restore_saved_session()

        self.assertEqual(self.app.current_view, "HomeView")
        self.assertEqual(self._saved_token(), "refresh-student-id-1")

    def test_logout_forgets_saved_sign_in(self) -> None:
        self._login("student", "student@example.com", "testpass", remember=True)
        self.app.log_out()

        self.assertIsNone(self._saved_token())

    def test_app_start_restores_saved_sign_in(self) -> None:
        self.session_file.write_text('{"refresh_token": "refresh-student-id-1"}', encoding="utf-8")
        self.app.destroy()
        with mock.patch.object(Application, "run_in_background", lambda _self, w, d: run_now(w, d)):
            self.app = Application()
        self.app.withdraw()

        self._assert_home("DashboardView")
        self.assertEqual(self.app.current_user, "testuser")

    def test_teacher_sign_up_opens_teacher_dashboard(self) -> None:
        self._sign_up("teacher", "newteacher", "new@example.com", "secret1", "secret1")

        self.assertEqual(self.app.current_user, "newteacher")
        self.assertEqual(self.app.session["user"]["id"], "new-newteacher")
        self._assert_home("TeacherDashboardView")

    def test_student_sign_up_opens_student_dashboard(self) -> None:
        self._sign_up("student", "newstudent", "kid@example.com", "secret1", "secret1")

        self.assertEqual(self.app.current_user, "newstudent")
        self._assert_home("DashboardView")

    def _enter_code(self, code: str):
        verify = self.app.views["VerifyEmailView"]
        verify.code_var.set(code)
        verify.confirm_btn.invoke()
        return verify

    def test_sign_up_needing_email_confirmation_asks_for_code(self) -> None:
        self._sign_up("student", "pending", "a@confirm.example.com", "secret1", "secret1")

        verify = self.app.views["VerifyEmailView"]
        self.assertIsNone(self.app.session)
        self.assertEqual(self.app.current_view, "VerifyEmailView")
        self.assertIn("a@confirm.example.com", verify.sent_to_label.cget("text"))

    def test_correct_code_opens_dashboard_for_role(self) -> None:
        self._sign_up("teacher", "pending", "t@confirm.example.com", "secret1", "secret1")
        self._enter_code("123 456")

        self.assertEqual(self.app.current_user, "pending")
        self.assertEqual(self.app.session["user"]["id"], "new-pending")
        self._assert_home("TeacherDashboardView")

    def test_wrong_code_rejected(self) -> None:
        self._sign_up("student", "pending", "a@confirm.example.com", "secret1", "secret1")
        verify = self._enter_code("000000")

        self.assertIsNone(self.app.session)
        self.assertEqual(self.app.current_view, "VerifyEmailView")
        self.assertIn("wrong or has expired", verify.feedback_label.cget("text"))
        self.assertEqual(verify.confirm_btn.cget("state"), "normal")

    def test_non_numeric_code_rejected_without_request(self) -> None:
        self._sign_up("student", "pending", "a@confirm.example.com", "secret1", "secret1")
        with mock.patch("app.views.verify_email_view.verify_signup_code") as verify_call:
            verify = self._enter_code("abc")

        verify_call.assert_not_called()
        self.assertEqual(verify.feedback_label.cget("text"), "Enter the code from the email.")

    def test_resent_code_replaces_old_one(self) -> None:
        self._sign_up("student", "pending", "a@confirm.example.com", "secret1", "secret1")
        verify = self.app.views["VerifyEmailView"]
        verify.resend_btn.invoke()

        self.assertEqual(verify.feedback_label.cget("text"), "New code sent to a@confirm.example.com.")
        self._enter_code("654321")
        self._assert_home("DashboardView")

    def test_resend_rate_limit_explained(self) -> None:
        self._sign_up("student", "pending", "a@confirm.example.com", "secret1", "secret1")
        verify = self.app.views["VerifyEmailView"]
        with mock.patch(
            "app.views.verify_email_view.resend_signup_code",
            side_effect=SupabaseError("rate limited", 429, "over_email_send_rate_limit"),
        ):
            verify.resend_btn.invoke()

        self.assertIn("Too many emails", verify.feedback_label.cget("text"))
        self.assertEqual(verify.resend_btn.cget("state"), "normal")

    def test_login_before_confirming_asks_for_code(self) -> None:
        self._sign_up("student", "pending", "a@confirm.example.com", "secret1", "secret1")
        self.app.views["VerifyEmailView"].back_btn.invoke()
        self._login("student", "a@confirm.example.com", "secret1")

        verify = self.app.views["VerifyEmailView"]
        self.assertIsNone(self.app.session)
        self.assertEqual(self.app.current_view, "VerifyEmailView")
        self.assertIn("Confirm your email before logging in", verify.feedback_label.cget("text"))
        self._enter_code("123456")
        self._assert_home("DashboardView")

    def test_sign_up_password_mismatch_rejected(self) -> None:
        with mock.patch("app.views.signup_view.sign_up") as sign_up:
            signup = self._sign_up("student", "x", "x@example.com", "secret1", "secret2")

        sign_up.assert_not_called()
        self.assertEqual(signup.feedback_label.cget("text"), "Passwords don't match.")
        self.assertTrue(ui.is_invalid(signup.fields["confirm"]))
        self.assertFalse(ui.is_invalid(signup.fields["username"]))

    def test_sign_up_existing_email_rejected(self) -> None:
        signup = self._sign_up("student", "dup", "student@example.com", "secret1", "secret1")

        self.assertIsNone(self.app.session)
        self.assertEqual(
            signup.feedback_label.cget("text"), "An account with this email already exists."
        )
        self.assertEqual(signup.submit_btn.cget("state"), "normal")

    def test_sign_up_taken_username_rejected(self) -> None:
        with mock.patch("app.views.signup_view.sign_up") as sign_up:
            signup = self._sign_up("student", "testuser", "fresh@example.com", "secret1", "secret1")

        sign_up.assert_not_called()
        self.assertIsNone(self.app.session)
        self.assertEqual(
            signup.feedback_label.cget("text"), "That username is taken. Pick another one."
        )
        self.assertTrue(ui.is_invalid(signup.fields["username"]))
        self.assertFalse(ui.is_invalid(signup.fields["email"]))

    def test_sign_up_username_clash_from_database_is_explained(self) -> None:
        clash = SupabaseError(
            'duplicate key value violates unique constraint "profiles_username_key"', 500
        )
        with mock.patch("app.views.signup_view.sign_up", side_effect=clash):
            signup = self._sign_up("student", "racer", "racer@example.com", "secret1", "secret1")

        self.assertEqual(
            signup.feedback_label.cget("text"), "That username is taken. Pick another one."
        )

    def test_student_with_no_courses_is_told_why(self) -> None:
        self._login("student", "student@example.com", "testpass")

        dashboard = self.app.views["DashboardView"]
        self.assertEqual(dashboard.courses_frame.winfo_children(), [])
        self.assertIn("not in any courses", dashboard.courses_message.cget("text"))

    def test_student_sees_course_after_teacher_adds_them(self) -> None:
        page = self._open_add_students("Geometry")
        page.add_buttons["student-id"].invoke()
        self.app.log_out()

        self._login("student", "student@example.com", "testpass")
        dashboard = self.app.views["DashboardView"]
        titles = [b.cget("text") for b in dashboard.courses_frame.winfo_children()]
        self.assertEqual(titles, ["Geometry"])

    def test_student_course_load_error_explained(self) -> None:
        expired = SupabaseError("JWT expired", 401, "PGRST303")
        with mock.patch("app.views.course_list_view.fetch_courses", side_effect=expired):
            self._login("student", "student@example.com", "testpass")

        message = self.app.views["DashboardView"].courses_message.cget("text")
        self.assertEqual(message, "Your session has expired. Log out and sign in again.")

    def test_open_course_and_go_back(self) -> None:
        self._enroll_test_student()
        self._login("student", "student@example.com", "testpass")
        dashboard = self.app.views["DashboardView"]

        dashboard.courses_frame.winfo_children()[1].invoke()

        course_view = self.app.views["CourseView"]
        self.assertEqual(self.app.current_view, "CourseView")
        self.assertEqual(course_view.title_label.cget("text"), "Biology")
        self.assertEqual(course_view.desc_label.cget("text"), "Cells and plants")

        course_view.back_btn.invoke()
        self.assertEqual(self.app.current_view, "DashboardView")

    def _create_course(self, title: str, description: str = ""):
        self.app.views["TeacherDashboardView"].new_course_btn.invoke()
        form = self.app.views["CreateCourseView"]
        form.title_var.set(title)
        form.description_box.insert("1.0", description)
        form.submit_btn.invoke()
        return form

    def _teacher_course_titles(self) -> list[str]:
        frame = self.app.views["TeacherDashboardView"].courses_frame
        return [card.cget("text") for card in frame.winfo_children()]

    def test_teacher_with_no_courses_sees_prompt(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")

        dashboard = self.app.views["TeacherDashboardView"]
        self.assertEqual(self._teacher_course_titles(), [])
        self.assertIn("No courses yet", dashboard.courses_message.cget("text"))

    def test_teacher_creates_course(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")
        self._create_course("  Algebra I  ", "Linear equations\nand graphs\n")

        self.assertEqual(self.app.current_view, "TeacherDashboardView")
        self.assertEqual(self._teacher_course_titles(), ["Algebra I"])
        self.assertEqual(
            COURSE_ROWS["token-teacher-id"][0]["description"], "Linear equations\nand graphs"
        )
        self.assertEqual(self.app.status_bar._label.cget("text"), "Created Algebra I")
        self.assertEqual(self.app.views["TeacherDashboardView"].courses_message.cget("text"), "")

    def test_create_course_form_starts_empty_each_time(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")
        self._create_course("Biology", "Cells")
        self.app.views["TeacherDashboardView"].new_course_btn.invoke()

        form = self.app.views["CreateCourseView"]
        self.assertEqual(form.title_var.get(), "")
        self.assertEqual(form.description, "")

    def test_course_without_title_rejected_without_request(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")
        with mock.patch("app.views.create_course_view.create_course") as create_call:
            form = self._create_course("   ", "Only a description")

        create_call.assert_not_called()
        self.assertEqual(self.app.current_view, "CreateCourseView")
        self.assertEqual(form.feedback_label.cget("text"), "Enter a title for the course.")
        self.assertTrue(ui.is_invalid(form.title_entry))
        self.assertFalse(ui.is_invalid(form.description_box))

    def test_overlong_title_rejected(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")
        form = self._create_course("x" * (MAX_TITLE_LENGTH + 1))

        self.assertIn("characters or fewer", form.feedback_label.cget("text"))
        self.assertEqual(COURSE_ROWS, {})

    def test_create_course_refused_by_database_explained(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")
        self.app.session = {"access_token": "token-student-id", "user": {"id": "student-id"}}
        form = self._create_course("Sneaky course")

        self.assertEqual(self.app.current_view, "CreateCourseView")
        self.assertEqual(form.feedback_label.cget("text"), "Only teacher accounts can create courses.")
        self.assertEqual(form.submit_btn.cget("state"), "normal")

    def test_missing_courses_table_explained(self) -> None:
        missing = SupabaseError("Could not find the table", 404, "PGRST205")
        with mock.patch("app.views.course_list_view.fetch_courses", side_effect=missing):
            self._login("teacher", "teacher@example.com", "teacherpass")

        message = self.app.views["TeacherDashboardView"].courses_message.cget("text")
        self.assertIn("create_courses_table.sql", message)

    def test_cancel_create_course_returns_to_dashboard(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")
        self.app.views["TeacherDashboardView"].new_course_btn.invoke()
        self.app.views["CreateCourseView"].cancel_btn.invoke()

        self.assertEqual(self.app.current_view, "TeacherDashboardView")
        self.assertEqual(COURSE_ROWS, {})

    def test_teacher_opens_course_and_goes_back_to_teacher_dashboard(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")
        self._create_course("Chemistry", "Atoms and bonds")
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()

        course_view = self.app.views["CourseView"]
        self.assertEqual(self.app.current_view, "CourseView")
        self.assertEqual(course_view.title_label.cget("text"), "Chemistry")
        self.assertEqual(course_view.desc_label.cget("text"), "Atoms and bonds")

        course_view.back_btn.invoke()
        self.assertEqual(self.app.current_view, "TeacherDashboardView")

    def _open_add_students(self, title: str = "Chemistry"):
        self._login("teacher", "teacher@example.com", "teacherpass")
        self._create_course(title)
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        self.app.views["CourseView"].add_students_btn.invoke()
        return self.app.views["AddStudentView"]

    def test_teacher_adds_student_to_course(self) -> None:
        page = self._open_add_students()

        self.assertEqual(self.app.current_view, "AddStudentView")
        self.assertEqual(page.heading_label.cget("text"), "Add students to Chemistry")
        self.assertEqual(set(page.add_buttons), {"student-id", "student-2"})

        page.add_buttons["student-2"].invoke()
        self.assertEqual(ENROLLMENTS, {("course-1", "student-2")})
        self.assertEqual(page.add_buttons["student-2"].cget("text"), "Added")
        self.assertTrue(ui.is_disabled(page.add_buttons["student-2"]))
        self.assertFalse(ui.is_disabled(page.add_buttons["student-id"]))
        self.assertEqual(self.app.status_bar._label.cget("text"), "Added zoe")

        page.done_btn.invoke()
        self.assertEqual(self.app.current_view, "CourseView")

    def test_enrolled_students_show_as_added(self) -> None:
        ENROLLMENTS.add(("course-1", "student-id"))
        page = self._open_add_students()

        self.assertEqual(page.add_buttons["student-id"].cget("text"), "Added")
        self.assertTrue(ui.is_disabled(page.add_buttons["student-id"]))

    def test_adding_a_student_twice_counts_as_added(self) -> None:
        page = self._open_add_students()
        ENROLLMENTS.add(("course-1", "student-id"))

        page.add_buttons["student-id"].invoke()
        self.assertEqual(page.add_buttons["student-id"].cget("text"), "Added")
        self.assertEqual(page.message_label.cget("text"), "")

    def test_finding_a_student_filters_and_counts(self) -> None:
        ENROLLMENTS.add(("course-1", "student-id"))
        page = self._open_add_students()
        rows = dict(page.rows)
        self.assertEqual(page.count_label.cget("text"), "Students | 1 of 2 added")
        # Students left to add first
        self.assertEqual(page.rows[0][0], "zoe")

        page.search_var.set("ZO")
        self.assertTrue(rows["zoe"].grid_info())
        self.assertFalse(any(row.grid_info() for name, row in rows.items() if name != "zoe"))

        page.search_var.set("nobody")
        self.assertIn("nobody", page.message_label.cget("text"))
        page.search_var.set("")
        self.assertTrue(all(row.grid_info() for row in rows.values()))
        self.assertEqual(page.message_label.cget("text"), "")

    def test_refused_enrollment_explained_and_button_reenabled(self) -> None:
        page = self._open_add_students()
        refused = SupabaseError("new row violates row-level security policy", 403, "42501")
        with mock.patch("app.views.add_student_view.enroll_student", side_effect=refused):
            page.add_buttons["student-2"].invoke()

        self.assertEqual(
            page.message_label.cget("text"), "Only the course's teacher can add students to it."
        )
        self.assertEqual(page.add_buttons["student-2"].cget("text"), "Add")
        self.assertFalse(ui.is_disabled(page.add_buttons["student-2"]))

    def test_missing_student_list_function_explained(self) -> None:
        missing = SupabaseError("Could not find the function", 404, "PGRST202")
        with mock.patch("app.views.add_student_view.fetch_students", side_effect=missing):
            page = self._open_add_students()

        self.assertIn("create_enrollment_policies.sql", page.message_label.cget("text"))
        self.assertEqual(page.add_buttons, {})

    def test_student_course_page_has_no_add_students_button(self) -> None:
        self._enroll_test_student()
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[0].invoke()

        self.assertFalse(self.app.views["CourseView"].add_students_btn.winfo_ismapped())
        self.assertEqual(self.app.views["CourseView"].add_students_btn.winfo_manager(), "")
        self.assertEqual(self.app.views["CourseView"].tab_bar.tabs,
                         ["Upcoming", "Classwork", "Materials"])

    def test_course_tabs_swap_pages_and_slim_the_banner(self) -> None:
        course_view = self._open_teacher_course()
        pages = course_view.tab_frames
        self.assertEqual(course_view.tab_bar.tabs, ["Upcoming", "Classwork", "Materials", "People"])
        self.assertEqual(course_view.stats_label.winfo_manager(), "pack")

        course_view.show_tab("Classwork")
        self.assertEqual([n for n, f in pages.items() if f.winfo_manager()], ["Classwork"])
        self.assertEqual(course_view.stats_label.winfo_manager(), "")
        # Making work returns to Classwork
        self._new_assignment(course_view, "Essay")
        self.assertEqual(course_view.current_tab, "Classwork")

        course_view.back_btn.invoke()
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        self.assertEqual([n for n, f in pages.items() if f.winfo_manager()], ["Upcoming"])

    def test_teacher_posts_and_deletes_in_the_course_stream(self) -> None:
        course_view = self._open_teacher_course()
        self.assertIn("Nothing posted yet", course_view.stream_empty.cget("text"))
        box = course_view.composer
        self.assertFalse(box.is_open)
        box.open()
        box.post_btn.invoke()
        self.assertEqual(box.error.cget("text"), "Write something to post first.")
        box.box.insert("1.0", "Goggles tomorrow")
        box.post_btn.invoke()

        self.assertEqual([r["body"] for r in POST_ROWS], ["Goggles tomorrow"])
        self.assertFalse(box.is_open)
        (card,) = course_view.stream_cards
        self.assertIn("Goggles tomorrow", _label_texts(card))
        delete = next(w for w in card.winfo_children()[-2].winfo_children()
                      if isinstance(w, ctk.CTkButton))
        delete.invoke()
        self.assertEqual(len(POST_ROWS), 1)
        delete.invoke()
        self.assertEqual((POST_ROWS, course_view.stream_cards), ([], []))

    def test_stream_mixes_posts_and_new_work_for_one_course(self) -> None:
        self._enroll_test_student()
        now = datetime.now(timezone.utc)
        for index in range(9):
            POST_ROWS.append({"id": index + 1, "course_id": "seed-1", "body": f"Note {index}",
                              "created_at": (now - timedelta(hours=index + 1)).isoformat()})
        POST_ROWS.append({"id": 50, "course_id": "seed-2", "body": "Other class",
                          "created_at": now.isoformat()})
        self._seed_assignment("seed-1", "Sketch")["created_at"] = now.isoformat()
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[0].invoke()
        course_view = self.app.views["CourseView"]

        self.assertEqual(course_view.composer.winfo_manager(), "")
        self.assertIn("Sketch", _label_texts(course_view.stream_cards[0]))
        self.assertEqual(len(course_view.stream_cards), 8)
        course_view._show_older()
        self.assertEqual(len(course_view.stream_cards), 10)
        self.assertNotIn("Other class", _label_texts(course_view.stream_list))

    def test_classwork_says_where_each_assignment_stands(self) -> None:
        lab = self._teacher_course_with_hand_ins()
        self._seed_assignment("course-1", "Old quiz", days=-3)
        self._seed_assignment("course-1", "Essay", days=3)
        self._login("teacher", "teacher@example.com", "teacherpass")
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        course_view = self.app.views["CourseView"]
        rows = course_view.assignment_buttons
        self.assertEqual(rows["/Lab"].status_label.cget("text"),
                         "1 of 2 handed in  |  1 to score")
        self.assertEqual(rows["/Essay"].status_label.cget("text"), "0 of 2 handed in")
        people = _label_texts(course_view.people_list)
        self.assertIn("1 missing", people)
        self.assertIn("2 missing", people)

        SUBMISSION_ROWS[0]["grade"] = 18
        self.app.log_out()
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[0].invoke()
        states = {path: row.status_label.cget("text")
                  for path, row in course_view.assignment_buttons.items()}
        self.assertEqual(states, {"/Lab": "18/20", "/Old quiz": "Missing", "/Essay": "Assigned"})
        self.assertEqual(lab["points"], 20)

    def test_grades_button_opens_that_courses_gradebook(self) -> None:
        self._enroll_test_student()
        self._login("student", "student@example.com", "testpass")
        dashboard = self.app.views["DashboardView"]
        cards = dashboard.courses_frame.winfo_children()
        next(c for c in cards if c.cget("text") == "Biology").invoke()
        self.app.views["CourseView"].grades_btn.invoke()

        self.assertEqual(self.app.current_view, "DashboardView")
        self.assertEqual(dashboard.tab_frames["Grades"].winfo_manager(), "pack")
        self.assertEqual(dashboard.grades_course_var.get(), "Biology")

    def test_dashboard_tiles_open_what_they_count(self) -> None:
        self._teacher_course_with_hand_ins()
        self._login("teacher", "teacher@example.com", "teacherpass")
        dashboard = self.app.views["TeacherDashboardView"]
        self.assertEqual(dashboard.stat_numbers()["to_score"], 1)
        self.assertIn("1 hand-in to score", dashboard.summary_label.cget("text"))
        dashboard._open_stat("to_score")
        self.assertEqual(dashboard.tab_frames["Grades"].winfo_manager(), "pack")
        self.assertEqual(dashboard.current_book().count("turned_in"), 1)
        self.assertEqual(dashboard.tiles.winfo_manager(), "")
        self.assertIn("1 to score", _label_texts(dashboard.overdue_list))
        dashboard._open_stat("courses")
        self.assertEqual(dashboard.tiles.winfo_manager(), "pack")
        self.assertEqual(dashboard.course_actions.winfo_manager(), "pack")
        dashboard._open_stat("upcoming")
        self.assertEqual(self.app.current_view, "CalendarView")

    def _open_teacher_course(self, title: str = "Chemistry"):
        self._login("teacher", "teacher@example.com", "teacherpass")
        self._create_course(title)
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        return self.app.views["CourseView"]

    def _add_folder(self, course_view, name: str) -> None:
        course_view.folder_name_var.set(name)
        course_view.add_folder_btn.invoke()

    def test_teacher_adds_folder_and_subfolder(self) -> None:
        course_view = self._open_teacher_course()
        self.assertTrue(course_view.folder_controls.winfo_manager())

        self._add_folder(course_view, "Week 1")
        course_view.folder_buttons["/Week 1"].invoke()
        self.assertEqual(course_view.folder_target_label.cget("text"), "Adds inside Week 1")
        self._add_folder(course_view, "Notes")

        self.assertEqual(set(course_view.folder_buttons), {"/Week 1", "/Week 1/Notes"})
        self.assertEqual(course_view.folder_name_var.get(), "")
        self.assertEqual(self.app.status_bar._label.cget("text"), "Added folder Notes")

        course_view.folder_buttons["/Week 1"].invoke()
        self.assertIsNone(course_view.selected_folder)
        self.assertEqual(course_view.folder_target_label.cget("text"), "Click a folder to add inside it")

    def test_blank_folder_name_rejected(self) -> None:
        course_view = self._open_teacher_course()
        self._add_folder(course_view, "   ")

        self.assertEqual(course_view.course.folders, [])
        self.assertTrue(ui.is_invalid(course_view.folder_entry))

    def test_folders_survive_returning_to_dashboard(self) -> None:
        course_view = self._open_teacher_course()
        self._add_folder(course_view, "Week 1")

        course_view.back_btn.invoke()
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        self.assertEqual(set(course_view.folder_buttons), {"/Week 1"})

    def test_added_folders_are_saved_to_supabase(self) -> None:
        course_view = self._open_teacher_course()
        self._add_folder(course_view, "Week 1")
        course_view.folder_buttons["/Week 1"].invoke()
        self._add_folder(course_view, "Notes")

        week, notes = FOLDER_ROWS
        self.assertEqual((week["name"], week["parent_id"]), ("Week 1", None))
        self.assertEqual((notes["name"], notes["parent_id"]), ("Notes", week["id"]))
        self.assertEqual(course_view.course.folders[0].id, str(week["id"]))

    def test_students_see_folders_but_cannot_add_them(self) -> None:
        self._enroll_test_student()
        FOLDER_ROWS.extend([
            {"course_id": "seed-1", "id": 1, "parent_id": None, "name": "Week 1"},
            {"course_id": "seed-1", "id": 2, "parent_id": 1, "name": "Notes"},
            {"course_id": "seed-2", "id": 3, "parent_id": None, "name": "Other course"},
        ])
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[0].invoke()
        course_view = self.app.views["CourseView"]

        self.assertEqual(set(course_view.folder_buttons), {"/Week 1", "/Week 1/Notes"})
        self.assertFalse(course_view.folder_controls.winfo_manager())
        course_view.folder_buttons["/Week 1"].invoke()
        self.assertIsNone(course_view.selected_folder)

    def test_missing_folders_table_explained(self) -> None:
        missing = SupabaseError("Could not find the table", 404, "PGRST205")
        with mock.patch("app.views.course_view.fetch_folders", side_effect=missing):
            course_view = self._open_teacher_course()

        labels = [w.cget("text") for w in course_view.folder_list.winfo_children()]
        self.assertTrue(any("create_folders_table.sql" in text for text in labels))
        self.assertEqual(course_view.folder_buttons, {})

    def test_failed_folder_save_keeps_name(self) -> None:
        course_view = self._open_teacher_course()
        denied = SupabaseError("new row violates row-level security policy", 403, "42501")
        with mock.patch("app.views.course_view.create_folder", side_effect=denied):
            self._add_folder(course_view, "Week 1")

        self.assertEqual(course_view.course.folders, [])
        self.assertEqual(course_view.folder_name_var.get(), "Week 1")
        self.assertEqual(
            self.app.status_bar._label.cget("text"),
            "Only the course's teacher can add folders to it.",
        )
        self.assertFalse(ui.is_disabled(course_view.add_folder_btn))


    def _new_assignment(self, course_view, title: str, due: date | None = None,
                        due_time: str = "23:59", instructions: str = ""):
        course_view.new_assignment_btn.invoke()
        form = self.app.views["CreateAssignmentView"]
        form.title_var.set(title)
        form.instructions_box.insert("1.0", instructions)
        form.time_var.set(due_time)
        due = due or date.today() + timedelta(days=7)
        form.calendar.select(due, notify=True)
        form.submit_btn.invoke()
        return form

    def _seed_assignment(self, course_id: str, title: str, days: int = 3, folder_id=None) -> dict:
        due = datetime.now(timezone.utc) + timedelta(days=days)
        row = {
            "id": len(ASSIGNMENT_ROWS) + 1, "course_id": course_id, "folder_id": folder_id,
            "title": title, "instructions": "Write it up", "due_at": due.isoformat(),
        }
        ASSIGNMENT_ROWS.append(row)
        return row

    def test_teacher_creates_assignment_in_selected_folder(self) -> None:
        course_view = self._open_teacher_course()
        self._add_folder(course_view, "Week 1")
        course_view.folder_buttons["/Week 1"].invoke()
        due = date.today() + timedelta(days=5)
        form = self._new_assignment(course_view, "Essay", due, "17:30", "Two pages")

        self.assertEqual(form.feedback_label.cget("text"), "")
        self.assertEqual(self.app.current_view, "CourseView")
        (row,) = ASSIGNMENT_ROWS
        self.assertEqual(row["folder_id"], FOLDER_ROWS[0]["id"])
        self.assertEqual(row["instructions"], "Two pages")
        due_at = datetime.fromisoformat(row["due_at"])
        self.assertEqual((due_at.date(), due_at.hour, due_at.minute), (due, 17, 30))
        self.assertIn("/Week 1/Essay", course_view.assignment_buttons)
        self.assertEqual(self.app.status_bar._label.cget("text"), "Created Essay")

    def test_assignment_form_checks_title_date_and_time(self) -> None:
        course_view = self._open_teacher_course()
        course_view.new_assignment_btn.invoke()
        form = self.app.views["CreateAssignmentView"]

        form.submit_btn.invoke()
        self.assertTrue(ui.is_invalid(form.title_entry))
        form.title_var.set("Essay")
        form.submit_btn.invoke()
        self.assertEqual(form.feedback_label.cget("text"), "Pick a due date on the calendar.")
        form.calendar.select(date.today() + timedelta(days=2), notify=True)
        form.time_var.set("25:00")
        form.submit_btn.invoke()
        self.assertTrue(ui.is_invalid(form.time_entry))
        form.time_var.set("23:59")
        form.calendar.select(date.today() - timedelta(days=1), notify=True)
        form.submit_btn.invoke()
        self.assertIn("in the future", form.feedback_label.cget("text"))
        self.assertEqual(ASSIGNMENT_ROWS, [])

    def test_teacher_moves_assignment_between_folders(self) -> None:
        course_view = self._open_teacher_course()
        self._add_folder(course_view, "Week 1")
        self._new_assignment(course_view, "Essay")
        self.assertIn("/Essay", course_view.assignment_buttons)

        course_view.assignment_buttons["/Essay"].invoke()
        page = self.app.views["AssignmentView"]
        self.assertTrue(page.folder_bar.winfo_manager())
        page.folder_menu.set("Week 1")
        page._on_move("Week 1")
        self.assertEqual(ASSIGNMENT_ROWS[0]["folder_id"], FOLDER_ROWS[0]["id"])

        page.back_btn.invoke()
        self.assertIn("/Week 1/Essay", course_view.assignment_buttons)

    def test_student_submits_file_and_teacher_downloads_it(self) -> None:
        course_view = self._open_teacher_course()
        course_id = course_view.course.id
        ENROLLMENTS.update({(course_id, "student-id"), (course_id, "student-2")})
        self._new_assignment(course_view, "Essay")
        self.app.log_out()

        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        work_file = Path(temp_dir.name) / "my essay.txt"
        work_file.write_bytes(b"my work")

        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[0].invoke()
        self.assertFalse(course_view.folder_controls.winfo_manager())
        course_view.assignment_buttons["/Essay"].invoke()
        page = self.app.views["AssignmentView"]
        self.assertFalse(page.folder_bar.winfo_manager())
        with mock.patch(
            "app.views.assignment_view.filedialog.askopenfilename", return_value=str(work_file)
        ):
            page.choose_btn.invoke()
        page.comment_box.insert("1.0", "Done early")
        page.submit_btn.invoke()

        (row,) = SUBMISSION_ROWS
        self.assertEqual(row["student_id"], "student-id")
        self.assertEqual(row["file_path"], f"{course_id}/1/student-id/my_essay.txt")
        self.assertEqual(STORED_FILES[row["file_path"]], b"my work")
        self.assertEqual(page.submit_btn.cget("text"), "Resubmit")
        self.assertIn("my essay.txt", page.panel_message.cget("text"))
        self.app.log_out()

        self._login("teacher", "teacher@example.com", "teacherpass")
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        course_view.assignment_buttons["/Essay"].invoke()
        tiles = {key: label.cget("text") for key, label in page.tile_values.items()}
        self.assertEqual(tiles, {"handed": "1/2", "to_score": "1", "late": "0", "average": "–"})
        saved = Path(temp_dir.name) / "downloaded.txt"
        with mock.patch(
            "app.views.assignment_view.filedialog.asksaveasfilename", return_value=str(saved)
        ):
            page.download_buttons["student-id"].invoke()
        self.assertEqual(saved.read_bytes(), b"my work")

    def test_student_cannot_submit_nothing(self) -> None:
        self._enroll_test_student()
        self._seed_assignment("seed-1", "Sketch")
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[0].invoke()
        self.app.views["CourseView"].assignment_buttons["/Sketch"].invoke()
        self.app.views["AssignmentView"].submit_btn.invoke()

        self.assertEqual(SUBMISSION_ROWS, [])
        self.assertEqual(
            self.app.status_bar._label.cget("text"), "Choose a file or write a comment to submit"
        )

    def test_late_submission_marked_in_dropbox(self) -> None:
        course_view = self._open_teacher_course()
        course_id = course_view.course.id
        ENROLLMENTS.add((course_id, "student-id"))
        row = self._seed_assignment(course_id, "Lab", days=-1)
        SUBMISSION_ROWS.append({
            "assignment_id": row["id"], "student_id": "student-id", "file_path": "",
            "file_name": "", "comment": "Sorry",
            "submitted_at": datetime.now(timezone.utc).isoformat(),
        })
        course_view.back_btn.invoke()
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        course_view.assignment_buttons["/Lab"].invoke()

        self.assertIn("Late", _label_texts(self.app.views["AssignmentView"].dropbox_list))

    def test_teacher_marks_work_nobody_handed_in(self) -> None:
        course_view = self._open_teacher_course()
        course_id = course_view.course.id
        ENROLLMENTS.add((course_id, "student-id"))
        row = self._seed_assignment(course_id, "Lab", days=2)
        course_view.back_btn.invoke()
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        course_view.assignment_buttons["/Lab"].invoke()
        view = self.app.views["AssignmentView"]
        self.assertIn("student-id", view.mark_menus)
        self.assertEqual(view.mark_labels["student-id"].cget("text"), "Not handed in yet")

        view._on_mark("student-id", "Missing")
        self.assertEqual(MARK_ROWS, {(str(row["id"]), "student-id"): "missing"})
        self.assertEqual(view.mark_labels["student-id"].cget("text"), "Marked missing")
        view._on_mark("student-id", "No mark")
        self.assertEqual(MARK_ROWS, {})

        # Student sees the mark
        MARK_ROWS[(str(row["id"]), "student-id")] = "excused"
        self.app.log_out()
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[0].invoke()
        self.app.views["CourseView"].assignment_buttons["/Lab"].invoke()
        self.assertIn("excused", view.panel_message.cget("text"))

    def test_enter_saves_a_score_and_moves_to_the_next_student(self) -> None:
        course_view = self._open_teacher_course()
        course_id = course_view.course.id
        row = self._seed_assignment(course_id, "Lab", days=1)
        for student in ("student-id", "student-2"):
            ENROLLMENTS.add((course_id, student))
            SUBMISSION_ROWS.append({
                "assignment_id": row["id"], "student_id": student, "file_path": "",
                "file_name": "", "comment": "Done",
                "submitted_at": datetime.now(timezone.utc).isoformat(),
            })
        course_view.back_btn.invoke()
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        course_view.assignment_buttons["/Lab"].invoke()
        view = self.app.views["AssignmentView"]
        first, second = view.grade_entries
        self.assertTrue(ui.is_disabled(view.grade_buttons[first]))

        view.grade_entries[first].variable.set("999")
        with mock.patch("app.views.assignment_view.save_grade", fake_save_grade), \
                mock.patch.object(view.grade_entries[second], "focus_set") as moved:
            view._grade_and_next(first, "a")
            self.assertTrue(ui.is_invalid(view.grade_entries[first]))
            moved.assert_not_called()

            view.grade_entries[first].variable.set("8")
            self.assertFalse(ui.is_disabled(view.grade_buttons[first]))
            view._grade_and_next(first, "a")
            moved.assert_called_once()
        self.assertEqual(view.grade_buttons[first].cget("text"), "Saved")
        self.assertEqual(view.tile_values["to_score"].cget("text"), "1")
        self.assertEqual([r["grade"] for r in SUBMISSION_ROWS if r["student_id"] == first], [8])

    def test_grade_saved_after_dropbox_reload_is_ignored(self) -> None:
        course_view = self._open_teacher_course()
        course_id = course_view.course.id
        ENROLLMENTS.add((course_id, "student-id"))
        row = self._seed_assignment(course_id, "Lab", days=1)
        SUBMISSION_ROWS.append({
            "assignment_id": row["id"], "student_id": "student-id", "file_path": "",
            "file_name": "", "comment": "Done",
            "submitted_at": datetime.now(timezone.utc).isoformat(),
        })
        course_view.back_btn.invoke()
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        course_view.assignment_buttons["/Lab"].invoke()
        view = self.app.views["AssignmentView"]
        view.grade_entries["student-id"].variable.set("8")

        pending = []
        self.app.run_in_background = lambda work, on_done: pending.append((work, on_done))
        with mock.patch("app.views.assignment_view.save_grade", fake_save_grade):
            view._on_grade("student-id", "testuser")
            work, on_done = pending.pop()
            self.app.run_in_background = run_now
            view._load()
            on_done(work(), None)

        self.assertTrue(view.grade_buttons["student-id"].winfo_exists())

    def test_grade_helpers(self) -> None:
        from app.assignments import Assignment, Submission, format_grade, parse_grade
        due = datetime.now(timezone.utc)
        assignment = Assignment(title="Lab", due_at=due, points=50)
        self.assertEqual(parse_grade("42.5", 50), 42.5)
        self.assertIsNone(parse_grade("51", 50))
        self.assertIsNone(parse_grade("abc", 50))
        self.assertEqual(format_grade(40, 50), "40/50 (80.0%)")
        self.assertEqual(Submission("a", due).status(assignment), "On time")

    def test_save_grade_patches_submission(self) -> None:
        with mock.patch.object(supabase_client, "_request", return_value=[{"grade": 9}]) as req:
            supabase_client.save_grade("https://x.supabase.co", "key", "tok", "3", "stu", 9)
        self.assertEqual(req.call_args.args[2], "PATCH")
        self.assertEqual(req.call_args.kwargs["body"], {"grade": 9})

    def test_expired_token_is_renewed_and_the_request_retried(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass", remember=True)
        session = self.app.session
        session["refresh_token"] = "refresh-1"
        stale = session["access_token"]
        expired = SupabaseError("JWT expired", 401, "PGRST303")
        sent = []

        def send(url, key, method, path, body, token, *rest):
            sent.append(token)
            if token == stale:
                raise expired
            return [{"ok": True}]

        fresh = {"access_token": "token-new", "refresh_token": "refresh-2", "expires_in": 3600}
        with mock.patch.object(supabase_client, "_send", send), \
                mock.patch("app.session_keeper.refresh_session", return_value=fresh):
            rows = supabase_client._request("https://x.supabase.co", "key", "GET", "/rest/v1/x",
                                            access_token=stale)
        self.assertEqual(rows, [{"ok": True}])
        self.assertEqual(sent, [stale, "token-new"])
        self.assertEqual(session["access_token"], "token-new")
        self.assertEqual(self._saved_token(), "refresh-2")  # Rotated token kept

        # Dead refresh token signs out
        dead = SupabaseError("Invalid Refresh Token", 400, "refresh_token_not_found")
        with mock.patch.object(supabase_client, "_send", side_effect=expired), \
                mock.patch("app.session_keeper.refresh_session", side_effect=dead), \
                self.assertRaises(SupabaseError):
            supabase_client._request("https://x.supabase.co", "key", "GET", "/rest/v1/x",
                                     access_token="token-new")
        self.assertTrue(self.app.session_keeper.lapsed)
        self.app._finish_jobs([])
        self.assertIsNone(self.app.session)
        self.assertIn("ran out", self.app.views["HomeView"].feedback_label.cget("text"))

    def test_role_card_opens_sign_in_step_with_logo_bar(self) -> None:
        home = self.app.views["HomeView"]
        home.teacher_btn.invoke()

        self.assertEqual(home.step, "login")
        self.assertEqual(home.role, "teacher")
        self.assertEqual(home.mode_label.cget("text"), "Sign in as a teacher")
        self.assertTrue(self.app.header.winfo_manager())
        home.back_btn.invoke()
        self.assertEqual(home.step, "choose")
        self.assertFalse(self.app.header.winfo_manager())

    def test_dashboard_tabs_swap_content(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")
        dashboard = self.app.views["TeacherDashboardView"]
        self.assertTrue(dashboard.tab_frames["Updates"].winfo_manager())

        dashboard.tab_bar.select(3)
        self.assertTrue(dashboard.tab_frames["Grades"].winfo_manager())
        self.assertFalse(dashboard.tab_frames["Updates"].winfo_manager())

    def test_dashboard_lists_due_and_overdue_work(self) -> None:
        self._enroll_test_student()
        sketch_row = self._seed_assignment("seed-1", "Sketch", days=2)
        late = self._seed_assignment("seed-2", "Leaf study", days=-2)
        self._login("student", "student@example.com", "testpass")
        dashboard = self.app.views["DashboardView"]

        def texts(frame):
            found, stack = [], [frame]
            while stack:
                for child in stack.pop().winfo_children():
                    stack.append(child)
                    if isinstance(child, ctk.CTkLabel):
                        found.append(child.cget("text"))
            return found

        due = datetime.fromisoformat(sketch_row["due_at"]).astimezone().date()
        late_day = datetime.fromisoformat(late["due_at"]).astimezone().date()
        calendar = dashboard.side_calendar
        self.assertEqual(calendar.mark_colors[due], config.COLOR_ACCENT)
        self.assertEqual(calendar.mark_colors[late_day], config.COLOR_ERROR)
        self.assertEqual(calendar.selected, date.today())
        calendar.select(due, notify=True)
        self.assertIn("Sketch", texts(dashboard.day_list))
        self.assertIn("Art", texts(dashboard.day_list))
        self.assertIn(late["title"], texts(dashboard.overdue_list))
        self.assertNotIn("Sketch", texts(dashboard.overdue_list))

    def _open_study(self, role: str = "student"):
        if role == "teacher":
            self._login("teacher", "teacher@example.com", "teacherpass")
            dashboard = self.app.views["TeacherDashboardView"]
        else:
            self._login("student", "student@example.com", "testpass")
            dashboard = self.app.views["DashboardView"]
        dashboard.tab_bar.select(0)
        return dashboard, self.app.views["StudyView"]

    def test_study_tab_opens_its_own_screen_and_back_returns(self) -> None:
        dashboard, study = self._open_study("teacher")

        self.assertEqual(self.app.current_view, "StudyView")
        self.assertEqual(study.back_view, "TeacherDashboardView")
        self.assertTrue(study.is_teacher)
        self.assertTrue(study.desk.winfo_manager())
        self.assertFalse(study.pencil.winfo_manager())
        # Keep previous tab
        self.assertEqual(dashboard.tab_bar.selected, 1)
        self.assertTrue(dashboard.tab_frames["Updates"].winfo_manager())
        self.assertNotIn("Materials", dashboard.tab_frames)
        self.assertEqual(dashboard.tab_bar.tabs[0], "Materials")
        self.assertEqual(study.title_label.cget("text"), "Materials")
        self.assertEqual(study.current_tab, "Materials")

        study.back_btn.invoke()
        self.assertEqual(self.app.current_view, "TeacherDashboardView")

    def test_study_shows_pencil_until_work_loads(self) -> None:
        self._login("student", "student@example.com", "testpass")
        pending = []
        self.app.run_in_background = lambda work, on_done: pending.append((work, on_done))
        study = self.app.views["StudyView"]
        study._desk_of = None  # First visit
        study.open_for("DashboardView", is_teacher=False)

        self.assertTrue(study.pencil.winfo_manager())
        self.assertFalse(study.desk.winfo_manager())
        self.assertEqual(study.coach_key(), "")
        work, on_done = pending.pop()
        on_done(work(), None)
        self.assertFalse(study.pencil.winfo_manager())
        self.assertFalse(study.pencil.running)
        self.assertTrue(study.desk.winfo_manager())
        self.assertEqual(study.coach_key(), "StudyView:student")  # Sets tab tour
        study.show_tab("Plans")
        self.assertEqual(study.coach_key(), "StudyView")

        # Later visits refresh behind the finished desk
        study.open_for("DashboardView", is_teacher=False)
        self.assertEqual(len(pending), 1)
        self.assertFalse(study.pencil.winfo_manager())
        self.assertTrue(study.desk.winfo_manager())

    def test_study_lists_open_work_late_first(self) -> None:
        self._enroll_test_student()
        soon = self._seed_assignment("seed-1", "Sketch", days=2)
        later = self._seed_assignment("seed-2", "Leaf study", days=9)
        late = self._seed_assignment("seed-3", "Bonds quiz", days=-1)
        done = self._seed_assignment("seed-1", "Handed in", days=1)
        SUBMISSION_ROWS.append({
            "assignment_id": done["id"], "student_id": "student-id", "file_path": "",
            "file_name": "", "comment": "Done",
            "submitted_at": datetime.now(timezone.utc).isoformat(),
        })
        _dashboard, study = self._open_study()

        self.assertEqual(list(study.up_next_buttons),
                         [str(late["id"]), str(soon["id"]), str(later["id"])])
        self.assertIn("1 due this week", study.stats_label.cget("text"))
        self.assertIn("1 overdue", study.stats_label.cget("text"))

        self.assertIn(str(soon["id"]), study.up_next_buttons)
        study._open_assignment(next(a for a in study.assignments if a.id == str(soon["id"])))
        self.assertEqual(self.app.current_view, "AssignmentView")
        self.assertEqual(self.app.views["AssignmentView"].back_view, "StudyView")

    def test_study_offline_login_shows_message_without_pencil(self) -> None:
        self.app.session = {"offline": True}
        self.app.current_user = "testteach"
        study = self.app.views["StudyView"]
        study.open_for("TeacherDashboardView", is_teacher=True)

        self.assertFalse(study.pencil.winfo_manager())
        self.assertIn("real account", study.up_next_message.cget("text"))
        self.assertIn("real account", study.plans_message.cget("text"))

    def test_study_timer_counts_down_and_finishes_a_session(self) -> None:
        _dashboard, study = self._open_study()
        self.assertEqual(study.ring.cget("text"), "25:00")

        study.start_btn.invoke()
        self.assertEqual(study.start_btn.cget("text"), "Pause")
        study._deadline -= 60  # One minute later
        study._tick()
        self.assertEqual(study.ring.cget("text"), "24:00")
        study.start_btn.invoke()
        self.assertEqual(study.start_btn.cget("text"), "Start")
        self.assertEqual(study.ring.cget("text"), "24:00")

        study.start_btn.invoke()
        study._deadline = time.monotonic() - 1
        with mock.patch.object(study, "bell"):
            study._tick()
        self.assertEqual(study.mode, "Break")
        self.assertEqual(study.ring.cget("text"), "05:00")
        self.assertIn("1 focus session today", study.sessions_label.cget("text"))
        self.assertIn("1 focus session done", study.stats_label.cget("text"))

        study.set_mode("Focus")
        study.reset_btn.invoke()
        self.assertEqual(study.ring.cget("text"), "25:00")

    def _make_plan(self, study, title="Cells test", topic="Mitosis and meiosis", days=6,
                   pace="steady"):
        study.new_plan_btn.invoke()
        form = self.app.views["CreateStudyPlanView"]
        self.assertEqual(self.app.current_view, "CreateStudyPlanView")
        form.title_var.set(title)
        form.topic_box.insert("1.0", topic)
        form.pace_var.set(pace)
        form.calendar.select(date.today() + timedelta(days=days), notify=True)
        form.submit_btn.invoke()
        return form

    # Real course ids are numbers
    def _open_numbered_course(self):
        COURSE_ROWS["token-teacher-id"] = [{"id": "7", "title": "Biology", "description": ""}]
        self._login("teacher", "teacher@example.com", "teacherpass")
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        return self.app.views["CourseView"]

    def _make_class_plan(self, course_view):
        course_view.new_plan_btn.invoke()
        form = self.app.views["CreateStudyPlanView"]
        self.assertTrue(form.for_class)
        self.assertEqual(form.course_var.get(), course_view.course.title)
        form.title_var.set("Cells test")
        form.topic_box.insert("1.0", "Mitosis")
        form.calendar.select(date.today() + timedelta(days=6), notify=True)
        form.submit_btn.invoke()
        return form

    def test_teacher_makes_and_shares_a_class_plan(self) -> None:
        course_view = self._open_numbered_course()
        course_id = course_view.course.id
        ENROLLMENTS.add((course_id, "student-id"))
        self._make_class_plan(course_view)
        page = self.app.views["ClassPlanView"]
        self.assertEqual(self.app.current_view, "ClassPlanView")
        self.assertEqual(STUDY_ROWS, [])  # Draft reaches nobody
        self.assertIn("draft", " ".join(_label_texts(page.student_rows)))
        self.assertTrue(page.share_btn.winfo_manager())

        # Preview saves nothing
        page.preview_btn.invoke()
        preview = self.app.views["StudyPlanView"]
        self.assertEqual(preview.delete_btn.winfo_manager(), "")
        saves = len(PROGRESS_SAVED)
        preview.set_session_done(0, True)
        preview.back_btn.invoke()
        self.assertEqual(self.app.current_view, "ClassPlanView")
        self.assertEqual(len(PROGRESS_SAVED), saves)
        self.assertEqual(page.plan.done_sessions, set())

        page.share_btn.invoke()
        self.assertEqual(page.share_btn.winfo_manager(), "")
        self.assertIn("Not started", _label_texts(page.student_rows))
        page.back_btn.invoke()
        self.assertEqual(len(course_view.plan_rows), 1)
        self.assertEqual(course_view.plans_heading.cget("text"), "Class Plans  |  1")

        # Student studies their copy
        self.app.log_out()
        self._login("student", "student@example.com", "testpass", stay=True)
        study = self.app.views["StudyView"]
        (copy,) = study.plans
        self.assertEqual(copy.class_plan_id, page.plan.id)
        view = self.app.views["StudyPlanView"]
        view.open_for(copy)
        self.assertIn("From your teacher", view.course_label.cget("text"))
        self.assertEqual(view.delete_btn.winfo_manager(), "")
        view.set_session_done(0, True)
        view.save_progress()

        # Teacher sees it, then deletes
        self.app.log_out()
        self._login("teacher", "teacher@example.com", "teacherpass")
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        course_view._open_plan(course_view.class_plans[0])
        self.assertIn(f"1 of {len(page.plan.sessions)} levels done",
                      _label_texts(page.student_rows))
        self.assertIn("1 of 1 started", page.students_heading.cget("text"))
        page.delete_btn.invoke()
        self.assertIn("every student's copy", page.message.cget("text"))
        self.assertEqual(len(CLASS_PLANS), 1)
        page.delete_btn.invoke()
        self.assertEqual((CLASS_PLANS, STUDY_ROWS), ([], []))
        self.assertEqual(self.app.current_view, "CourseView")
        self.assertEqual(course_view.plan_rows, {})

    def test_class_plan_save_failure_retries_without_writing_it_again(self) -> None:
        course_view = self._open_numbered_course()
        down = SupabaseError("Couldn't reach the server.")
        with mock.patch("app.views.create_study_plan_view.create_class_plan", side_effect=down):
            form = self._make_class_plan(course_view)
        self.assertTrue(form.working)
        asked = len(ENGINE_REQUESTS)
        form._retry()
        self.assertEqual(len(ENGINE_REQUESTS), asked)
        self.assertEqual(self.app.current_view, "ClassPlanView")
        self.assertEqual(len(CLASS_PLANS), 1)

        # Personal plans go back to normal
        form.open_for([course_view.course])
        self.assertFalse(form.for_class)
        self.assertEqual(form.submit_btn.cget("text"), "Make my plan")

    def test_study_plan_is_made_by_the_engine_and_opened(self) -> None:
        _dashboard, study = self._open_study()
        self.assertIn("No study plans yet", study.plans_empty.cget("text"))

        form = self._make_plan(study)
        self.assertEqual(self.app.current_view, "StudyPlanView")
        request = ENGINE_REQUESTS[-1]
        self.assertEqual(request["topic"], "Mitosis and meiosis")
        self.assertIsNone(request["course_id"])
        self.assertEqual(len(request["session_dates"]), 6)  # Four days, six levels
        self.assertEqual(request["session_dates"][0], date.today().isoformat())
        for provider in ("openai", "openrouter", "gpt", "gemini"):
            self.assertNotIn(provider, json.dumps(request).lower())

        page = self.app.views["StudyPlanView"]
        plan = page.plan
        self.assertEqual(plan.title, "Cells test")
        self.assertEqual(len(plan.sessions), 6)
        self.assertEqual(len(plan.flashcards), 4)
        self.assertEqual(len(plan.questions), 2)  # Broken question dropped
        self.assertEqual(page.mode_names, ["flashcards", "test", "learn"])
        self.assertIn(plan, study.plans)
        self.assertFalse(form.working)

        page.set_session_done(0, True)
        page.save_progress()
        self.assertEqual(PROGRESS_SAVED[-1][1]["done"], [0])
        self.assertIn("1 of 6 levels done", page.roadmap_label.cget("text"))

        page.back_btn.invoke()
        self.assertEqual(self.app.current_view, "StudyView")
        self.assertEqual(len(study.plan_cards), 1)

    def _make_sectioned_plan(self, study, title: str = "", per_level: int = 7):
        def reply(_url, _key, _token, request, on_event=None):
            ENGINE_REQUESTS.append(request)
            return sectioned_reply(request, per_level)
        with mock.patch("app.views.create_study_plan_view.generate_study_materials", reply):
            self._make_plan(study, title=title)
        return self.app.views["StudyPlanView"]

    def test_plan_is_named_and_split_into_topic_sections(self) -> None:
        _dashboard, study = self._open_study()
        page = self._make_sectioned_plan(study)
        request = ENGINE_REQUESTS[-1]
        self.assertEqual((request["title"], request["sections"]), ("", [3, 3]))
        self.assertEqual(request["session_modes"], ["learn", "flashcards", "test"] * 2)
        self.assertEqual(page.plan.title, "Cells and heredity")
        self.assertEqual(STUDY_ROWS[-1]["title"], "Cells and heredity")
        self.assertEqual([name for name, _detail in page._sections],
                         ["Section 1: Cell division", "Section 2: Heredity", "Finish line"])
        self.assertEqual(page.section_title.cget("text"), "Section 1: Cell division")
        self.assertEqual(len(page.level_path.gates), 2)
        self.assertEqual(self._make_sectioned_plan(study, "Unit 3 test").plan.title, "Unit 3 test")

    def test_each_level_has_its_own_questions(self) -> None:
        _dashboard, study = self._open_study()
        page = self._make_sectioned_plan(study)
        plan = page.plan
        for index, session in enumerate(plan.sessions):
            page._open_level(index)
            shown = page.mode_widgets[session.mode].plan
            asks = [q.question for q in shown.questions] or [c.front for c in shown.flashcards]
            self.assertEqual(asks, [f"Case {index}.{i}: what happens?" for i in range(7)])
        # Whole plan again outside levels
        page._study("flashcards")
        self.app.update()
        self.assertEqual(len(page.mode_widgets["flashcards"].plan.flashcards), 28)

    def test_level_scores_stay_with_the_level_and_count_for_the_plan(self) -> None:
        _dashboard, study = self._open_study()
        page = self._make_sectioned_plan(study)
        plan = page.plan
        page._open_level(1)
        page.mode_widgets["flashcards"].mark(True)
        self.assertEqual((plan.known_cards, page.scope.known_cards), ({7}, {0}))
        page._open_level(0)
        learn = page.mode_widgets["learn"]
        learn.answer(learn.question.answer)
        self.assertEqual(plan.progress["learn"], page.scope.progress["learn"])
        page._open_level(2)
        test = page.mode_widgets["test"]
        test.answers[0].set(3)
        test.check()
        self.assertEqual(page.scope.progress["best"], 14.3)
        self.assertNotIn("best", plan.progress)
        page.save_progress()
        saved = json.loads(json.dumps(PROGRESS_SAVED[-1][1]))
        self.assertEqual(saved["levels"]["2"]["best"], 14.3)

        # New questions replace only this level's
        test.new_btn.invoke()
        self.app.update()
        self.assertIn("Cell division", ENGINE_REQUESTS[-1]["topic"])
        self.assertTrue(page.scope.questions[0].question.startswith("A cell copies"))
        page._open_level(5)
        self.assertEqual(page.scope.questions[0].question, "Case 5.0: what happens?")
        self.assertEqual(len(plan.sessions), 6)

    def test_practice_test_asks_the_engine_for_new_questions(self) -> None:
        _dashboard, study = self._open_study()
        self._make_plan(study)
        page = self.app.views["StudyPlanView"]
        page.show_mode("test")
        test = page.mode_widgets["test"]
        self.assertFalse(test.new_btn.winfo_manager())
        test.answers[0].set(0)  # Wrong on purpose
        test.check()
        self.assertTrue(test.new_btn.winfo_manager())
        missed = test.missed()
        test.new_btn.invoke()
        self.app.update()
        request = ENGINE_REQUESTS[-1]
        self.assertEqual(request["action"], "questions")
        self.assertEqual(request["missed"], [q.question for q in missed])
        self.assertIn("How many cells does mitosis make?", request["seen"])
        self.assertEqual(len(request["cards"]), 4)
        for provider in ("openai", "openrouter", "gpt", "gemini"):
            self.assertNotIn(provider, json.dumps(request).lower())
        # Show new set, drop broken
        plan = page.plan
        self.assertEqual(len(plan.questions), request["count"])
        self.assertTrue(plan.questions[0].question.startswith("A cell copies"))
        self.assertEqual(len(test.answers), request["count"])
        self.assertFalse(test.graded)
        self.assertTrue(test.submit_btn.winfo_manager())
        self.assertEqual(MATERIALS_SAVED[-1][0], plan.id)
        self.assertEqual(len(MATERIALS_SAVED[-1][1]["practice_test"]), request["count"] + 1)
        self.assertEqual(len(MATERIALS_SAVED[-1][1]["flashcards"]), 4)

    def test_study_plan_sessions_today_show_on_the_side(self) -> None:
        _dashboard, study = self._open_study()
        self._make_plan(study, days=1)
        self.app.views["StudyPlanView"].back_btn.invoke()
        plan = study.plans[0]
        self.assertEqual(plan.sessions[0].day, date.today())
        self.assertIn((plan.id, 0), study.session_boxes)
        study.set_session_done(plan, 0, True)
        self.assertIn(0, plan.done_sessions)
        self.assertEqual(PROGRESS_SAVED[-1][1]["done"], [0])

    def test_ticking_a_session_crosses_it_off(self) -> None:
        _dashboard, study = self._open_study()
        self._make_plan(study, days=1)
        self.app.views["StudyPlanView"].back_btn.invoke()
        plan = study.plans[0]
        study.session_boxes[(plan.id, 0)].toggle()
        self.assertEqual(PROGRESS_SAVED[-1][1]["done"], [0])

        def crossed() -> list[float]:
            return [w.share for w in _all_children(study.side_list) if isinstance(w, CrossOff)]

        end = time.monotonic() + 5
        while crossed().count(1.0) != 1 and time.monotonic() < end:
            self.app.update()
            time.sleep(0.01)
        self.assertEqual(crossed().count(1.0), 1)
        study.session_boxes[(plan.id, 0)].toggle()
        self.assertEqual(PROGRESS_SAVED[-1][1]["done"], [])

    def test_sign_up_tour_never_promises_a_code(self) -> None:
        for screen in ("HomeView:login", "SignUpView"):
            words = " ".join(step[2] for step in TOURS[screen]).lower()
            self.assertNotIn("code", words)
            self.assertNotIn("inbox", words)

    def test_retrying_stays_on_the_writing_step(self) -> None:
        self.assertEqual(stage_detail({"stage": "retrying"})[0], "writing")

    def test_study_plans_load_from_the_server(self) -> None:
        dashboard, study = self._open_study()
        self._make_plan(study)
        self.app.views["StudyPlanView"].back_btn.invoke()
        study.back_btn.invoke()
        study.plans = []
        dashboard.tab_bar.select(0)
        self.assertEqual([p.title for p in study.plans], ["Cells test"])

    def test_study_plan_form_checks_before_calling_the_engine(self) -> None:
        _dashboard, study = self._open_study()
        study.new_plan_btn.invoke()
        form = self.app.views["CreateStudyPlanView"]
        form.submit_btn.invoke()
        self.assertIn("covers", form.feedback_label.cget("text"))
        form.topic_box.insert("1.0", "Fractions")
        form.submit_btn.invoke()
        self.assertIn("date", form.feedback_label.cget("text"))
        self.assertEqual(ENGINE_REQUESTS, [])
        self.assertEqual(form.build_plan().modes, ["flashcards", "test", "learn"])

    def test_study_plan_start_date_can_be_moved(self) -> None:
        _dashboard, study = self._open_study()
        study.new_plan_btn.invoke()
        form = self.app.views["CreateStudyPlanView"]
        form.pick_var.set("Start date")
        start = date.today() + timedelta(days=2)
        form.calendar.select(start, notify=True)
        self.assertEqual(form.start_date, start)
        self.assertEqual(form.pick_var.get(), "Test date")
        form.kind_radios["project"].invoke()
        self.assertEqual(form.pick_var.get(), "Due date")

    def _open_student_course(self):
        COURSE_ROWS["token-teacher-id"] = [
            {"id": "course-1", "title": "Physics", "description": ""},
            {"id": "course-2", "title": "Art", "description": ""},
        ]
        ENROLLMENTS.update({("course-1", "student-id"), ("course-2", "student-id")})
        self._login("student", "student@example.com", "testpass")
        cards = self.app.views["DashboardView"].courses_frame.winfo_children()
        next(c for c in cards if c.cget("text") == "Physics").invoke()
        return self.app.views["CourseView"]

    def _seed_plan(self, title: str, course_id: str, days: int = 5,
                   user: str = "token-student-id") -> None:
        today = date.today()
        STUDY_ROWS.append({
            "id": len(STUDY_ROWS) + 1, "user": user, "title": title, "topic": "Forces",
            "kind": "test", "start_date": today.isoformat(),
            "due_date": (today + timedelta(days=days)).isoformat(),
            "course_id": course_id, "courses": {"title": course_id}, "progress": {},
            "materials": {"sessions": [{"title": "One", "mode": "learn", "tasks": []}]},
        })

    def test_course_page_links_to_my_plans_for_that_course(self) -> None:
        self._seed_plan("Old quiz", "course-1", days=-3)
        self._seed_plan("Forces test", "course-1")
        self._seed_plan("Color wheel", "course-2")
        self._seed_plan("Someone else's", "course-1", user="token-student-2")
        course_view = self._open_student_course()
        self.assertEqual([p.title for p in course_view.course_plans()],
                         ["Forces test", "Old quiz"])
        self.assertEqual(list(course_view.plan_rows), ["2", "1"])

        course_view._open_plan(course_view.course_plans()[0])
        page = self.app.views["StudyPlanView"]
        self.assertEqual((self.app.current_view, page.plan.title),
                         ("StudyPlanView", "Forces test"))
        page.delete_btn.invoke()
        page.delete_btn.invoke()
        self.assertEqual(self.app.current_view, "CourseView")
        self.assertEqual(list(course_view.plan_rows), ["1"])

    def test_plan_made_from_a_course_comes_back_to_it(self) -> None:
        course_view = self._open_student_course()
        self.assertEqual(course_view.plan_rows, {})
        course_view.new_plan_btn.invoke()
        form = self.app.views["CreateStudyPlanView"]
        self.assertEqual(form.course_var.get(), "Physics")
        form.title_var.set("Forces")
        form.topic_box.insert("1.0", "Newton's laws")
        form.calendar.select(date.today() + timedelta(days=6), notify=True)
        form.submit_btn.invoke()
        self.app.views["StudyPlanView"].back_btn.invoke()
        self.assertEqual(self.app.current_view, "CourseView")
        self.assertEqual(len(course_view.plan_rows), 1)

    def test_plan_list_failure_leaves_the_course_page_working(self) -> None:
        down = SupabaseError("Couldn't reach the server.")
        self._seed_assignment("course-1", "Lab")
        with mock.patch("app.views.course_view.fetch_study_plans", side_effect=down):
            course_view = self._open_student_course()
        self.assertIn("reach the server", course_view.plans_message)
        self.assertEqual(len(course_view.assignment_buttons), 1)

    def test_plan_form_suggests_dates_from_the_linked_course(self) -> None:
        lab = self._seed_assignment("course-1", "Lab", days=4)
        done = self._seed_assignment("course-1", "Handed in", days=2)
        self._seed_assignment("course-1", "Late", days=-2)
        self._seed_assignment("course-2", "Collage", days=3)
        SUBMISSION_ROWS.append({
            "assignment_id": done["id"], "student_id": "student-id", "comment": "done",
            "submitted_at": datetime.now(timezone.utc).isoformat(),
        })
        course_view = self._open_student_course()
        course_view.new_plan_btn.invoke()
        form = self.app.views["CreateStudyPlanView"]
        due = datetime.fromisoformat(lab["due_at"]).astimezone().date()
        self.assertEqual(list(form.idea_rows), [(due, "Lab")])

        form._use_date(due)
        self.assertEqual((form.due_date, form.calendar.selected), (due, due))
        form.course_var.set("Art")
        self.assertEqual([title for _day, title in form.idea_rows], ["Collage"])
        form.course_var.set("All my courses")
        self.assertEqual(form.idea_rows, {})
        self.assertFalse(form.ideas_box.winfo_manager())

    def test_late_course_reply_never_replaces_the_new_course(self) -> None:
        self._seed_assignment("course-1", "Lab", days=4)
        self._seed_assignment("course-2", "Collage", days=3)
        course_view = self._open_student_course()
        pending = []
        self.app.run_in_background = lambda work, on_done: pending.append((work, on_done))
        course_view.new_plan_btn.invoke()
        form = self.app.views["CreateStudyPlanView"]
        form.course_var.set("Art")
        physics, art = pending
        art[1](art[0](), None)
        physics[1](physics[0](), None)
        self.assertEqual([title for _day, title in form.idea_rows], ["Collage"])

    def test_study_engine_errors_show_on_the_form(self) -> None:
        _dashboard, study = self._open_study()
        missing = SupabaseError("Requested function was not found", 404, "NOT_FOUND")
        with mock.patch("app.views.create_study_plan_view.generate_study_materials",
                        side_effect=missing):
            form = self._make_plan(study)
        self.assertEqual(self.app.current_view, "CreateStudyPlanView")
        self.assertIn("study engine isn't set up", form.feedback_label.cget("text"))
        self.assertTrue(form.body.winfo_manager())
        no_table = SupabaseError("not in the schema cache", 404, "PGRST205")
        with mock.patch("app.views.create_study_plan_view.create_study_plan",
                        side_effect=no_table):
            form.submit_btn.invoke()
        self.assertIn("create_study_plans_table.sql", form.feedback_label.cget("text"))

    def test_plan_form_shows_live_progress_while_the_engine_works(self) -> None:
        _dashboard, study = self._open_study()
        pending = []
        self.app.run_in_background = lambda work, on_done: pending.append((work, on_done))
        form = self._make_plan(study)
        timeline = form.timeline
        self.assertTrue(form.working)
        self.assertEqual(timeline.state["materials"], "active")
        work, on_done = pending.pop()
        on_done(work(), None)
        self.assertEqual(timeline.feed, [
            ("thought", "Division comes before the stages, so start there."),
            ("section", "Section 1: Cell division"),
            ("level", "Level 1: Mitosis step by step")])
        self.assertEqual(timeline.state["saving"], "active")
        self.assertIn("1 course, 2 assignments", timeline.rows["materials"][2].cget("text"))
        self.assertIn("% done", timeline.progress_label.cget("text"))
        self.assertLess(timeline.fraction(), 1)
        work, on_done = pending.pop()
        on_done(work(), None)
        self.assertFalse(form.working)
        self.assertIsNone(timeline._after)  # Clock stopped
        self.assertEqual(self.app.current_view, "StudyPlanView")
        self.assertFalse(self.app.views["StudyPlanView"].banner.winfo_manager())

    def test_live_progress_never_goes_backwards(self) -> None:
        from app.widgets.plan_timeline import PlanTimeline

        timeline = PlanTimeline(self.app.container, lambda: None, lambda: None)
        timeline.start("Cells")
        timeline.on_event({"step": "questions", "done": 20, "total": 24})
        high = timeline.shown
        timeline.on_event({"step": "questions", "done": 2, "total": 24})
        self.assertGreaterEqual(timeline.shown, high)
        for odd in ({}, {"step": "new-step", "done": 1, "total": 2}, {"step": None}):
            timeline.on_event(odd)
        timeline.stop()

    def test_plan_failures_can_be_retried_without_losing_the_form(self) -> None:
        _dashboard, study = self._open_study()
        page = self.app.views["StudyPlanView"]
        for bad in (None, "oops", {}, {"sessions": 3, "flashcards": 5},
                    {"practice_test": [{"question": "q", "choices": 4, "answer": 0}]},
                    {"flashcards": [{"front": "Explain in your own words: cells",
                                     "back": "Check your notes."}]},
                    SupabaseError("Check your internet connection."),
                    SupabaseError("busy", 429), SupabaseError("slow", 502)):
            effect = {"side_effect": bad} if isinstance(bad, Exception) else {"return_value": bad}
            with mock.patch("app.views.create_study_plan_view.generate_study_materials", **effect):
                form = self._make_plan(study)
            self.assertTrue(form.timeline.failed, bad)
            self.assertEqual((STUDY_ROWS, study.plans), ([], []))
            form.timeline.cancel_btn.invoke()
            self.assertEqual(form.title_var.get(), "Cells test")
            self.app.show_view("StudyView")
        with mock.patch("app.views.create_study_plan_view.generate_study_materials",
                        side_effect=SupabaseError("slow", 502)):
            form = self._make_plan(study)
        form.timeline.retry_btn.invoke()
        self.assertEqual(self.app.current_view, "StudyPlanView")
        self.assertEqual(len(page.plan.flashcards), 4)

    def test_plan_that_did_not_save_stays_open_and_saves_later(self) -> None:
        _dashboard, study = self._open_study()
        down = SupabaseError("Couldn't reach the server. Check your internet connection.")
        with mock.patch("app.views.create_study_plan_view.create_study_plan", side_effect=down):
            self._make_plan(study)
        page = self.app.views["StudyPlanView"]
        self.assertIn("internet", page.banner_label.cget("text"))
        study.reload()
        self.assertIn(page.plan, study.plans)
        page.banner_btn.invoke()
        self.assertTrue(page.plan.id)
        self.assertFalse(page.banner.winfo_manager())

    def test_logging_out_drops_a_plan_still_being_written(self) -> None:
        _dashboard, study = self._open_study()
        pending = []
        self.app.run_in_background = lambda work, on_done: pending.append((work, on_done))
        form = self._make_plan(study)
        self.app.session = None
        work, on_done = pending.pop()
        on_done(work(), None)
        self.assertFalse(form.working)
        self.assertEqual(STUDY_ROWS, [])

    def test_level_icons_follow_the_kind_of_practice(self) -> None:
        from app.study import PRACTICES
        from app.widgets.level_path import DONE, GOAL, LOCKED, PRACTICE_ICONS, Level
        from app.widgets.sketch import ICONS

        self.assertEqual(set(PRACTICE_ICONS), set(PRACTICES))
        self.assertEqual(len(set(PRACTICE_ICONS.values())), len(PRACTICES))
        self.assertLessEqual(set(PRACTICE_ICONS.values()), set(ICONS))
        self._open_study()
        path = self.app.views["StudyPlanView"].level_path
        path.set_levels([Level("Slope", state=DONE, practice="graphing"),
                         Level("Labs", state=LOCKED, practice="experiment"),
                         Level("End", state=GOAL)])
        self.assertEqual([path._icon_name(lv) for lv in path.levels], ["graph", "flask", "trophy"])

    def test_animations_leave_everything_where_it_was(self) -> None:
        from app.widgets.bounce import bounce_out, hop, hop_height, shake

        self.assertEqual((bounce_out(0), bounce_out(1), hop_height(0), hop_height(1)), (0, 1, 0, 0))
        _dashboard, study = self._open_study()
        self._make_plan(study)
        page = self.app.views["StudyPlanView"]
        path = page.level_path
        self.addCleanup(setattr, settings.current, "animations", settings.current.animations)

        def finish() -> None:
            settings.current.animations = False
            self.app.animator.refresh_all()
            settings.current.animations = True

        settings.current.animations = True
        path.hop(0)
        path.celebrate(0)
        path.drop_in(0)
        self.assertTrue(path.find_withtag("confetti"))
        finish()
        self.assertFalse([lift for lift in path._lift.values() if lift])
        self.assertEqual(path.find_withtag("confetti"), ())
        page.show_mode("learn")
        area = page.mode_widgets["learn"].answer_area
        before = area.pack_info()
        hop(area)
        shake(area)
        finish()
        self.assertEqual(area.pack_info(), before)

    def test_making_a_plan_can_be_cancelled(self) -> None:
        _dashboard, study = self._open_study()
        pending = []
        self.app.run_in_background = lambda work, on_done: pending.append((work, on_done))
        form = self._make_plan(study)
        form.timeline.cancel_btn.invoke()
        self.assertFalse(form.working)
        self.assertEqual(form.title_var.get(), "Cells test")
        work, on_done = pending.pop()
        on_done(work(), None)
        self.assertEqual(self.app.current_view, "CreateStudyPlanView")
        self.assertEqual((STUDY_ROWS, study.plans), ([], []))

    def test_study_plan_can_be_deleted(self) -> None:
        _dashboard, study = self._open_study()
        self._make_plan(study)
        page = self.app.views["StudyPlanView"]
        page.delete_btn.invoke()
        self.assertEqual(len(STUDY_ROWS), 1)  # First click arms
        page.delete_btn.invoke()
        self.assertEqual(STUDY_ROWS, [])
        self.assertEqual(study.plans, [])
        self.assertEqual(self.app.current_view, "StudyView")

    def test_study_modes_flashcards_test_and_learn(self) -> None:
        _dashboard, study = self._open_study()
        self._make_plan(study)
        page = self.app.views["StudyPlanView"]
        plan = page.plan

        deck = page.mode_widgets["flashcards"]
        self.assertEqual(deck.text_label.cget("text"), "Mitosis")
        deck.flip()
        self.assertEqual(deck.text_label.cget("text"), "Cell division into two identical cells")
        deck.know_btn.invoke()
        self.assertEqual(plan.known_cards, {0})
        self.assertEqual(deck.text_label.cget("text"), "Meiosis")
        deck.only_learning_var.set(True)
        deck._filter()
        self.assertNotIn(0, deck.order)

        page.show_mode("test")
        self.assertEqual(page.current_mode, "test")
        test = page.mode_widgets["test"]
        test.answers[0].set(1)
        test.answers[1].set(0)
        self.assertEqual(test.check(), (1, 50.0))
        self.assertEqual(plan.progress["best"], 50.0)
        test.retake()
        test.answers[0].set(1)
        test.answers[1].set(1)
        test.check()
        self.assertEqual(plan.progress["best"], 100.0)

        learn = page.mode_widgets["learn"]
        question = learn.question
        self.assertFalse(question.written)
        self.assertEqual(len(learn.choice_buttons), 4)
        self.assertTrue(learn.answer(question.answer))
        learn.advance()
        while learn.question is not None and not learn.question.written:
            learn.answer(learn.question.answer)
            learn.advance()
        self.assertTrue(learn.question.written)
        # First miss hints, never tells
        card, answer = learn.question.card, learn.question.answer
        before = plan.thinking
        self.assertFalse(learn.answer("no idea"))
        self.assertEqual(learn.trail.lit, "Hint")
        self.assertNotIn(answer, learn.feedback_label.cget("text"))
        self.assertIsNotNone(learn.question)
        # Hinted answers skip mastery
        self.assertTrue(learn.answer(answer))
        self.assertEqual(learn.learn.levels[card], 1)
        self.assertEqual(plan.thinking, {"attempts": before["attempts"] + 2,
                                         "hints": before["hints"] + 1, "solo": before["solo"]})
        learn.advance()
        self.assertEqual(learn.trail.lit, "Attempt")
        self.assertTrue(learn.answer(learn.question.answer))
        self.assertEqual(learn.trail.lit, "Mastery")
        learn.advance()
        self.assertFalse(learn.answer("no idea"))
        self.assertFalse(learn.answer("still no idea"))
        self.assertIn("The answer is", learn.feedback_label.cget("text"))
        self.assertTrue(plan.progress["learn"])

    def test_learn_rules(self) -> None:
        from app.study import Flashcard, Learn, answer_matches
        cards = [Flashcard(f"term {i}", f"answer {i}") for i in range(10)]
        learn = Learn(cards, {"0": 2, "1": 1, "junk": 2}, seed=3)
        self.assertEqual(learn.learned, 1)
        learn.start_round()
        self.assertEqual(learn.queue[0], 1)  # Half-learned first
        self.assertEqual(len(learn.queue), 7)
        q = learn.next_question()
        self.assertTrue(q.written)
        self.assertTrue(learn.answer(q, "Answer 1!"))
        self.assertEqual(learn.levels[1], 2)
        q = learn.next_question()
        self.assertFalse(q.written)
        self.assertEqual(len(q.choices), 4)
        self.assertIn(q.answer, q.choices)
        self.assertFalse(learn.answer(q, "wrong"))
        self.assertEqual(learn.queue[-1], q.card)  # Asked again later
        self.assertTrue(answer_matches("photosynthesys", "Photosynthesis"))
        self.assertFalse(answer_matches("", "anything"))
        self.assertFalse(answer_matches("mitosis", "meiosis and more"))

    def test_schedule_and_plan_rules(self) -> None:
        from app.study import StudyPlan, level_days, plan_form_problem, schedule_sessions
        start = date(2026, 3, 2)
        steady = schedule_sessions(start, start + timedelta(days=14), 3, "steady")
        self.assertEqual(len(steady), 6)
        self.assertEqual(len(set(steady)), 6)
        self.assertTrue(all(start <= d < start + timedelta(days=14) for d in steady))
        build = schedule_sessions(start, start + timedelta(days=14), 3, "build")
        self.assertGreater(sum(d.toordinal() for d in build),
                           sum(d.toordinal() for d in steady))
        final = schedule_sessions(start, start + timedelta(days=14), 3, "final")
        self.assertEqual(final[-1], start + timedelta(days=13))
        self.assertEqual((final[-1] - final[0]).days, len(final) - 1)
        self.assertEqual(schedule_sessions(start, start, 4, "steady"), [start])
        self.assertEqual(level_days(start, start + timedelta(days=1), 4, "steady"), [start] * 6)
        short = level_days(start, start + timedelta(days=3), 7, "steady")
        self.assertEqual(short, [start + timedelta(days=n) for n in (0, 0, 1, 1, 2, 2)])
        self.assertEqual(level_days(start, start + timedelta(days=14), 7, "steady"),
                         schedule_sessions(start, start + timedelta(days=14), 7, "steady"))
        self.assertEqual(len(schedule_sessions(start, start + timedelta(days=170), 7,
                                               "steady")), 40)

        self.assertIn("after", plan_form_problem("T", "x", start, start - timedelta(days=1),
                                                 ["test"], start))
        self.assertEqual(plan_form_problem("T", "x", start, start + timedelta(days=3),
                                           ["test"], start), "")

        row = {"id": 4, "title": "Quiz", "topic": "x", "kind": "project",
               "start_date": "2026-03-02", "due_date": "2026-03-05", "days_per_week": 7,
               "modes": ["flashcards"], "progress": {"done": [0, "bad"]},
               "materials": {"sessions": [{"title": "One", "mode": "test"}, "junk"],
                             "flashcards": [{"front": "a", "back": ""},
                                            {"front": "b", "back": "c"}],
                             "practice_test": [{"question": "q", "choices": ["a", "b"],
                                                "answer": 5}]}}
        plan = StudyPlan.from_row(row)
        self.assertEqual(len(plan.sessions), 6)
        self.assertEqual(plan.sessions[0].title, "One")
        self.assertEqual(plan.sessions[0].mode, "flashcards")  # Test not picked
        self.assertEqual(len(plan.flashcards), 1)
        self.assertEqual(plan.questions, [])
        self.assertEqual(plan.done_sessions, {0})
        self.assertEqual(plan.percent_done(), 17)
        self.assertEqual(plan.due_text(date(2026, 3, 4)), "Due tomorrow")

    def test_learn_choices_are_believable(self) -> None:
        import random
        from app.study import Flashcard, Learn, StudyPlan, similar_answers
        cards = [
            Flashcard("0 = 5 after solving", "No solution, the lines are parallel",
                      ["Infinitely many solutions", "x = 5", "x = 0"]),
            Flashcard("Slope-intercept form", "y = mx + b"),
            Flashcard("Point-slope form", "y - y1 = m(x - x1)"),
            Flashcard("Tickets sold", "100 adult and 100 student"),
            Flashcard("Same line twice", "Infinitely many solutions, the lines overlap"),
        ]
        # Written distractors first
        learn = Learn(cards, seed=1)
        learn.queue = [0]
        q = learn.next_question()
        self.assertEqual(set(q.choices), {cards[0].back, *cards[0].distractors})
        # Look-alikes fill in
        picked = similar_answers("y = mx + b", [c.back for c in cards], 2, random.Random(0))
        self.assertIn("y - y1 = m(x - x1)", picked)
        self.assertNotIn("y = mx + b", picked)
        self.assertEqual(similar_answers("No solution, the lines are parallel",
                                         [c.back for c in cards], 1, random.Random(0)),
                         ["Infinitely many solutions, the lines overlap"])
        # Parse distractors, drop answer copies
        plan = StudyPlan("T", "x", "test", date(2026, 3, 2), date(2026, 3, 5))
        plan.apply_materials({"flashcards": [
            {"front": "a", "back": "b", "distractors": ["c", "B", "", "d"]}]})
        self.assertEqual(plan.flashcards[0].distractors, ["c", "d"])

    def test_levels_mix_all_three_modes_with_spacing(self) -> None:
        from app.study import mix_modes
        self.assertEqual(mix_modes(3), ["learn", "flashcards", "test"])
        for count in range(3, 41):
            modes = mix_modes(count)
            self.assertEqual(set(modes), {"learn", "flashcards", "test"}, count)
            self.assertEqual(modes[0], "learn")
            # No mode twice running
            self.assertTrue(all(a != b for a, b in zip(modes, modes[1:])), modes)
            # Learn early, tests late
            half = count // 2
            self.assertGreaterEqual(modes[:half].count("learn"), modes[half:].count("learn"))
            self.assertGreaterEqual(modes[half:].count("test"), modes[:half].count("test"))
        self.assertEqual(mix_modes(4, ["flashcards"]), ["flashcards"] * 4)
        self.assertEqual(mix_modes(0), [])

    def test_notes_board_makes_pins_reorders_and_keeps_notes(self) -> None:
        _dashboard, study = self._open_study()
        study.show_tab("Notes")
        self.assertEqual(study.current_tab, "Notes")
        board = study.notes_board
        self.assertTrue(board.empty.winfo_manager())

        first = board.add(False)
        first.title = "Read chapter 4"
        todo = board.add(True)
        board.add_item(todo.id, "Flashcards for cells")
        board.add_item(todo.id, "Practice test")
        board.check_item(todo.id, 0, True)
        self.assertTrue(todo.items[0].done)
        third = board.add(False)
        third.title = "Ask about the essay"
        board.save_now()

        ids = lambda: [n.id for n in self.app.notes_store.notes]  # noqa: E731
        self.assertEqual(ids(), [third.id, todo.id, first.id])  # Newest first
        board.drop(first.id, third.id)
        self.assertEqual(ids()[0], first.id)
        board.drop(first.id, todo.id, after=True)
        self.assertEqual(ids(), [third.id, todo.id, first.id])
        board.set_pinned(first.id, True)
        self.assertEqual(ids()[0], first.id)
        board.set_color(third.id, "mint")
        board.make_checklist(third.id, True)
        self.assertTrue(third.checklist)
        board.remove_item(todo.id, 1)
        self.assertEqual(len(todo.items), 1)
        self.assertEqual(len(board.cards), 3)

        # Same user only
        study.back_btn.invoke()
        self.app.log_out()
        _dashboard, study = self._open_study("teacher")
        self.assertEqual(self.app.notes_store.notes, [])
        study.back_btn.invoke()
        self.app.log_out()
        _dashboard, study = self._open_study()
        notes = self.app.notes_store.notes
        self.assertEqual([n.id for n in notes], [first.id, third.id, todo.id])
        self.assertTrue(notes[0].pinned)
        self.assertEqual(notes[1].color, "mint")

    def test_old_notes_box_text_becomes_a_note(self) -> None:
        config.STUDY_NOTES_FILE.write_text(json.dumps({"testuser": "Old thoughts"}),
                                           encoding="utf-8")
        self._open_study()
        notes = self.app.notes_store.notes
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].body, "Old thoughts")

    def test_reminder_pops_up_once_and_opens_notes(self) -> None:
        from app.notes import upcoming_reminders
        _dashboard, study = self._open_study()
        board = study.notes_board
        note = board.add(True)
        board.add_item(note.id, "Bring calculator")
        board.set_reminder(note.id, datetime.now().astimezone() + timedelta(hours=2))
        self.assertEqual(self.app.reminders.check(), [])
        self.assertEqual(upcoming_reminders(self.app.notes_store.notes), [note])

        note.remind_at = (datetime.now().astimezone() - timedelta(minutes=1)).isoformat()
        study.back_btn.invoke()
        with mock.patch.object(self.app, "bell"):
            fired = self.app.reminders.check()
        self.assertEqual([n.id for n in fired], [note.id])
        self.assertTrue(note.reminded)
        self.assertEqual(len(self.app.reminders.toasts), 1)
        toast = self.app.reminders.toasts[0]
        self.assertEqual(toast.title_label.cget("text"), "Bring calculator")
        self.assertEqual(self.app.reminders.check(), [])  # Once only

        toast.open_btn.invoke()
        self.assertEqual(self.app.current_view, "StudyView")
        self.assertEqual(study.current_tab, "Notes")
        self.assertEqual(self.app.reminders.toasts, [])

    def test_note_model_rules(self) -> None:
        from app.notes import Note, due_reminders, format_reminder, move, ordered
        a, b, c = Note(title="a"), Note(title="b", pinned=True), Note(title="c")
        self.assertEqual([n.title for n in ordered([a, b, c])], ["b", "a", "c"])
        self.assertEqual([n.title for n in move([a, b, c], c.id, a.id)], ["c", "a", "b"])
        self.assertEqual([n.title for n in move([a, b, c], a.id, None)], ["b", "c", "a"])
        a.body = "milk\neggs"
        a.make_checklist(True)
        self.assertEqual([i.text for i in a.items], ["milk", "eggs"])
        a.make_checklist(False)
        self.assertEqual(a.body, "milk\neggs")
        now = datetime(2026, 3, 2, 9, 0).astimezone()
        a.set_reminder(now - timedelta(minutes=5))
        self.assertEqual(due_reminders([a, b], now), [a])
        self.assertEqual(format_reminder(now + timedelta(days=1), now), "Tomorrow 9:00 AM")
        self.assertEqual(Note.from_dict({"color": "neon", "items": [{"text": " "}]}).color,
                         "default")

    def test_open_work_rules(self) -> None:
        from app.views.study_view import format_clock, open_work
        now = datetime.now(timezone.utc)
        late = Assignment("Late", now - timedelta(days=1), id="1")
        soon = Assignment("Soon", now + timedelta(days=1), id="2")
        done = Assignment("Done", now + timedelta(days=2), id="3")
        mine = [Submission("me", now, assignment_id="3")]

        student = open_work([soon, done, late], mine, is_teacher=False, now=now)
        self.assertEqual([(a.title, overdue) for a, overdue in student],
                         [("Late", True), ("Soon", False)])
        teacher = open_work([soon, done, late], mine, is_teacher=True, now=now)
        self.assertEqual([a.title for a, _ in teacher], ["Soon", "Done"])
        self.assertEqual(format_clock(25 * 60), "25:00")
        self.assertEqual(format_clock(-3), "00:00")

    def test_pencil_loader_runs_only_while_shown(self) -> None:
        from app.widgets.sketch import PencilLoader
        holder = ctk.CTkFrame(self.app.container)
        loader = PencilLoader(holder, "Loading")
        self.assertFalse(loader.running)
        self.assertEqual(loader.cget("text"), "Loading")
        loader.show()
        self.assertTrue(loader.running)
        for phase in (0.0, 0.2, 0.46, 0.6, 0.8, 0.95):
            loader._draw(phase, still=False)
        loader.hide()
        self.assertFalse(loader.running)
        self.assertFalse(loader.winfo_manager())

        settings.current.animations = False
        loader.show()
        self.assertFalse(loader.running)  # Motion off, done
        loader.destroy()

    def test_dashboard_shows_pencil_while_courses_load(self) -> None:
        self._login("student", "student@example.com", "testpass")
        dashboard = self.app.views["DashboardView"]
        pending = []
        self.app.run_in_background = lambda work, on_done: pending.append((work, on_done))
        dashboard.tab_bar.select(2)
        dashboard._load_courses()
        self.assertTrue(dashboard.courses_pencil.winfo_manager())
        self.assertEqual(dashboard.courses_message.cget("text"), "")
        work, on_done = pending.pop()
        on_done(work(), None)
        self.assertFalse(dashboard.courses_pencil.winfo_manager())

    def test_activity_updates_lists_and_averages(self) -> None:
        now = datetime.now(timezone.utc)
        soon = Assignment("Essay", now + timedelta(days=1), id="1", course_id="c", course_title="Art", points=50)
        past = Assignment("Quiz", now - timedelta(days=1), id="2", course_id="c", course_title="Art", points=20)
        mine = [Submission("me", now - timedelta(days=2), grade=15, assignment_id="2")]

        assigned, overdue = activity.calendar_lists([soon, past], mine, is_teacher=False)
        self.assertEqual([a.title for a in assigned], ["Essay"])
        self.assertEqual(overdue, [])
        books = activity.student_books([soon, past], mine, "me")
        self.assertEqual(books[0].standing.text(), "75.0% C")
        self.assertEqual([m.state for m in books[0].marks], [activity.GRADED, activity.NOT_DUE])
        updates = activity.build_updates([soon, past], mine, {}, is_teacher=False)
        self.assertTrue(any(u.text.startswith("Quiz was graded: 15/20") for u in updates))
        teacher_updates = activity.build_updates([past], mine, {"me": "sam"}, is_teacher=True)
        self.assertEqual(teacher_updates[0].text, "sam handed in Quiz for Art.")

    def test_letters_and_teacher_gradebook_rows(self) -> None:
        self.assertEqual(activity.letter(93), "A")
        self.assertEqual(activity.letter(89.9), "B+")
        self.assertEqual(activity.letter(12), "F")
        now = datetime.now(timezone.utc)
        quiz = Assignment("Quiz", now - timedelta(days=1), id="1", course_id="c", points=20)
        essay = Assignment("Essay", now - timedelta(days=2), id="2", course_id="c", points=80)
        subs = [
            Submission("a", now - timedelta(days=3), grade=18, assignment_id="1"),
            Submission("a", now - timedelta(days=1), grade=60, assignment_id="2"),
            Submission("b", now, assignment_id="1"),
        ]
        books = activity.teacher_books(
            [("c", "Art"), ("d", "Empty")], [quiz, essay], subs, {"c": ["a", "b", "z"]},
            {"a": "Ana", "b": "Ben", "z": "Zed"},
        )
        art = books[0]
        self.assertEqual([a.title for a in art.assignments], ["Essay", "Quiz"])
        self.assertEqual([name for _id, name in art.students], ["Ana", "Ben", "Zed"])
        self.assertEqual(art.totals[0].text(), "78.0% C+")
        self.assertTrue(art.marks[0][0].late)
        self.assertEqual(art.marks[1][1].state, activity.TURNED_IN)
        self.assertEqual(art.marks[2][0].state, activity.MISSING)
        self.assertEqual(art.count(activity.MISSING), 3)
        self.assertEqual(art.column_average(1), 90.0)
        self.assertEqual(books[1].title, "Empty")

    def _teacher_course_with_hand_ins(self):
        COURSE_ROWS["token-teacher-id"] = [{"id": "course-1", "title": "Physics", "description": ""}]
        ENROLLMENTS.update({("course-1", "student-id"), ("course-1", "student-2")})
        lab = self._seed_assignment("course-1", "Lab", days=-1)
        lab["points"] = 20
        SUBMISSION_ROWS.append({
            "assignment_id": lab["id"], "student_id": "student-id", "file_path": "",
            "file_name": "", "comment": "done", "grade": None,
            "submitted_at": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),
        })
        return lab

    def test_teacher_gradebook_saves_a_typed_score(self) -> None:
        lab = self._teacher_course_with_hand_ins()
        self._login("teacher", "teacher@example.com", "teacherpass")
        dashboard = self.app.views["TeacherDashboardView"]
        dashboard.tab_bar.select(3)
        book = dashboard.gradebook

        self.assertEqual([r.title for r in book.rows], ["testuser", "zoe"])
        self.assertEqual(book.cell_text(0, 0), "✓")
        self.assertEqual(book.cell_text(1, 0), "M")
        self.assertIn("1 to score", dashboard.grades_summary.cget("text"))

        self.assertFalse(book.begin_edit(1, 0))
        self.assertTrue(book.begin_edit(0, 0))
        book.editor.delete(0, "end")
        book.editor.insert(0, "25")
        self.assertFalse(book.commit_edit())
        self.assertIn("0 to 20", dashboard.grades_error.cget("text"))
        book.editor.delete(0, "end")
        book.editor.insert(0, "17")
        self.assertTrue(book.commit_edit())

        self.assertEqual(GRADES_SAVED, [(str(lab["id"]), "student-id", 17.0)])
        self.assertEqual(book.cell_text(0, 0), "17")
        self.assertEqual(book.cell_text(0, 1), "85.0% B")
        self.assertEqual(book.footer_text(0), "85%")

    def test_teacher_posts_an_update_students_see_it(self) -> None:
        self._teacher_course_with_hand_ins()
        self._login("teacher", "teacher@example.com", "teacherpass")
        dashboard = self.app.views["TeacherDashboardView"]
        self.assertEqual(dashboard.post_course_var.get(), "Physics")

        dashboard.post_btn.invoke()
        self.assertEqual(dashboard.post_error.cget("text"), "Write something to post first.")
        dashboard.post_box.insert("1.0", "Lab goggles tomorrow!")
        dashboard.post_btn.invoke()
        self.assertEqual(POST_ROWS[0]["body"], "Lab goggles tomorrow!")
        self.assertEqual(dashboard.post_box.get("1.0", "end").strip(), "")

        def texts(frame):
            found, stack = [], [frame]
            while stack:
                for child in stack.pop().winfo_children():
                    stack.append(child)
                    if isinstance(child, ctk.CTkLabel):
                        found.append(child.cget("text"))
            return found

        self.assertIn("You posted to Physics", texts(dashboard.updates_list))
        self.app.log_out()
        self._login("student", "student@example.com", "testpass")
        student_feed = texts(self.app.views["DashboardView"].updates_list)
        self.assertIn("Lab goggles tomorrow!", student_feed)
        self.assertIn("Your teacher posted in Physics", student_feed)

    def test_missing_posts_table_turns_posting_off(self) -> None:
        COURSE_ROWS["token-teacher-id"] = [{"id": "course-1", "title": "Physics", "description": ""}]
        missing = SupabaseError("relation does not exist", 404, "PGRST205")
        with mock.patch("app.views.course_list_view.fetch_posts", side_effect=missing):
            self._login("teacher", "teacher@example.com", "teacherpass")
        dashboard = self.app.views["TeacherDashboardView"]
        self.assertIn("create_posts_table.sql", dashboard.post_error.cget("text"))
        self.assertTrue(ui.is_disabled(dashboard.post_btn))

    def test_student_gradebook_lists_own_work(self) -> None:
        self._enroll_test_student()
        self._seed_assignment("seed-1", "Sketch", days=2)
        self._seed_assignment("seed-1", "Old sketch", days=-3)
        self._login("student", "student@example.com", "testpass")
        dashboard = self.app.views["DashboardView"]
        dashboard.tab_bar.select(3)
        self.assertEqual(dashboard.grades_course_var.get(), "Art")
        book = dashboard.gradebook
        self.assertEqual([r.title for r in book.rows], ["Old sketch", "Sketch"])
        self.assertEqual(book.cell_text(0, 1), "Missing")
        self.assertEqual(book.cell_text(1, 1), "Not due yet")

    def test_post_requests(self) -> None:
        with mock.patch.object(supabase_client, "_request", return_value=[{"id": 1}]) as req:
            supabase_client.create_post("https://x.supabase.co", "key", "tok", "4", "Hi")
            self.assertEqual(req.call_args.kwargs["body"], {"course_id": 4, "body": "Hi"})
            supabase_client.delete_post("https://x.supabase.co", "key", "tok", "1")
            self.assertEqual(req.call_args.args[2], "DELETE")
        with mock.patch.object(supabase_client, "_request", return_value=[]):
            with self.assertRaises(SupabaseError):
                supabase_client.delete_post("https://x.supabase.co", "key", "tok", "1")

    def test_code_boxes_fill_code_one_digit_at_a_time(self) -> None:
        verify = self.app.views["VerifyEmailView"]
        verify.open_for("a@example.com")
        for var, digit in zip(verify.digit_vars, "1234"):
            var.set(digit)
        self.assertEqual(verify.code_var.get(), "1234")
        verify.digit_vars[0].set("17")
        self.assertEqual(verify.digit_vars[0].get(), "7")
        verify.code_var.set("654321")
        self.assertEqual([v.get() for v in verify.digit_vars], list("654321"))

    def test_display_settings_are_saved_and_redraw(self) -> None:
        with mock.patch.object(settings, "current", settings.Settings()):
            self.app.set_setting("squiggles", False)
            self.app.set_setting("animations", False)
            saved = json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8"))
            self.assertEqual(saved, {"animations": False, "squiggles": False,
                                     "walkthrough": False, "focus_minutes": 25,
                                     "break_minutes": 5})
            self.assertFalse(self.app.menu_bar.choices["squiggles"].get())

            self.app.set_setting("walkthrough", True)
            self.assertTrue(self.app.views["HomeView"].walkthrough_var.get())
            self.assertTrue(self.app.coach.active)
            self.app.coach.turn_off()
            self.assertFalse(settings.current.walkthrough)

    def test_swap_holds_one_frame_until_the_page_is_painted(self) -> None:
        animator, held = self.app.animator, []

        class FakeStill:
            def __init__(self, _app) -> None:
                self.dropped = False
                held.append(self)

            def fits(self) -> bool:
                return True

            def begin(self, _morph) -> bool:
                return False

            def paint_below(self) -> None:
                pass

            def drop(self) -> None:
                self.dropped = True

        def broken() -> None:
            raise ValueError

        with mock.patch.object(sketch_module, "Still", FakeStill), \
                mock.patch.object(self.app, "winfo_viewable", return_value=True):
            animator.swap(lambda: None)
            animator.swap(lambda: None)  # Joins the first swap
            self.assertEqual(len(held), 1)
            self.assertTrue(animator.swapping)
            self._wait(lambda: not animator.swapping)
            self.assertTrue(held[0].dropped)

            # Failed change still lets go
            with self.assertRaises(ValueError):
                animator.swap(broken)
            self._wait(lambda: not animator.swapping)
            self.assertTrue(held[1].dropped)

    def test_pages_are_built_on_first_use(self) -> None:
        pages = self.app.views
        self.assertIn("HomeView", pages)
        self.assertNotIn("CalendarView", pages)
        self.assertTrue(pages.known("CalendarView"))
        self.assertFalse(pages.known("NoSuchView"))
        built = pages["CalendarView"]
        self.assertIs(pages["CalendarView"], built)

    def test_clicked_card_grows_and_back_shrinks_it(self) -> None:
        app = self.app
        card = ((40, 60, 200, 120), "#112233", config.COLOR_BG)
        app.current_view = "HomeView"
        self.assertIsNone(app._morph_for("SignUpView"))

        app._clicked = (card, time.monotonic())
        grow = app._morph_for("SignUpView")()
        self.assertEqual((grow.start, grow.start_color), (card[0], card[1]))

        app.current_view = "SignUpView"
        shrink = app._morph_for("HomeView")()
        self.assertEqual((shrink.end, shrink.end_color), (card[0], card[1]))
        # Old clicks explain nothing
        app._clicked = (card, time.monotonic() - 5)
        self.assertIsNone(app._morph_for("SignUpView"))

    def test_new_outlines_start_fully_drawn(self) -> None:
        with mock.patch.object(settings, "current", settings.Settings()):
            self.app.show_view("HomeView")
            button = ui.primary_button(self.app.views["HomeView"], "Go", lambda: None)
            self.assertEqual(button._sketch.reveal, 1.0)

    def _wait(self, ready) -> None:
        end = time.monotonic() + 3
        while not ready() and time.monotonic() < end:
            self.app.update()
            time.sleep(0.005)

    def test_tutorial_note_turns_walkthrough_on(self) -> None:
        with mock.patch.object(settings, "current", settings.Settings()):
            home = self.app.views["HomeView"]
            self.app.set_setting("walkthrough", False)
            self.app.update()
            self.assertIn("tutorial", home.tutorial_note.cget("text"))
            self.assertEqual(home.tutorial_note.winfo_manager(), "place")
            self.assertEqual(home.walkthrough_label.winfo_manager(), "")

            home.tutorial_note.invoke()
            self.assertTrue(settings.current.walkthrough)
            self.assertTrue(home.walkthrough_var.get())
            self.assertEqual(home.tutorial_note.winfo_manager(), "")
            self.assertEqual(home.walkthrough_label.winfo_manager(), "pack")

            self.app.coach.turn_off()
            self.assertEqual(home.tutorial_note.winfo_manager(), "place")

    def test_walkthrough_switch_follows_the_setting_both_ways(self) -> None:
        # No knob animation
        with mock.patch.object(settings, "current", settings.Settings(animations=False)):
            switch = self.app.views["HomeView"].walkthrough_switch
            self.assertIsInstance(switch, SketchSwitch)
            switch.toggle()
            self.assertTrue(settings.current.walkthrough)
            self.assertEqual(switch.progress, 1.0)

            self.app.set_setting("walkthrough", False)  # Like the View menu
            self.assertFalse(switch.get())
            self.assertEqual(switch.progress, 0.0)

    def test_guided_tour_steps_through_each_screen(self) -> None:
        with mock.patch.object(settings, "current", settings.Settings(animations=False)):
            home = self.app.views["HomeView"]
            coach = self.app.coach
            self.app.set_setting("walkthrough", True)
            self.assertTrue(coach.active)
            self.assertIs(coach.target(), home.student_btn)

            titles = []
            while coach.active:
                titles.append(coach.step_title)
                coach.next()
            self.assertEqual(titles, ["I'm a student", "I'm a teacher", "This tour"])
            self.assertIn("HomeView:choose", coach.dismissed)

            # Next screen's tour
            home.student_btn.invoke()
            self.assertEqual(coach.key, "HomeView:login")
            self.assertIs(coach.target(), home.email_entry)
            coach.next()
            coach.next()
            coach.back()
            self.assertEqual(coach.step_title, "Password")
            coach.skip()
            self.assertFalse(coach.active)

            # Seen tours stay away
            home.show_step("choose")
            self.assertFalse(coach.active)
            self.app.set_setting("walkthrough", False)
            self.app.set_setting("walkthrough", True)
            self.assertTrue(coach.active)
            self.assertEqual(coach.key, "HomeView:choose")

    def test_tour_leaves_out_what_this_user_cannot_see(self) -> None:
        self._enroll_test_student()
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[0].invoke()
        course_view = self.app.views["CourseView"]
        with mock.patch.object(settings, "current", settings.Settings(animations=False)):
            self.app.set_setting("walkthrough", True)
            targets = [widget for widget, _title, _text in self.app.coach.steps]
        self.assertIn(course_view.left_contrast_box, targets)
        self.assertNotIn(course_view.composer, targets)  # Teacher only
        course_view.show_tab("Classwork")
        with mock.patch.object(settings, "current", settings.Settings(animations=False)):
            self.app.coach.show_for(course_view.coach_key())
            targets = [widget for widget, _title, _text in self.app.coach.steps]
        self.assertNotIn(course_view.folder_controls, targets)

    def test_empty_course_list_shows_picture_and_next_step(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")
        dashboard = self.app.views["TeacherDashboardView"]
        self.assertEqual(dashboard.courses_empty.winfo_manager(), "pack")
        self.assertEqual(dashboard.courses_frame._parent_frame.winfo_manager(), "")
        self.assertIn("No courses yet", dashboard.courses_empty.cget("text"))

        dashboard.courses_empty.button.invoke()
        self.assertEqual(self.app.current_view, "CreateCourseView")
        form = self.app.views["CreateCourseView"]
        form.title_var.set("Physics")
        self.assertEqual(form.preview_card.cget("text"), "Physics")
        form.submit_btn.invoke()
        self.assertEqual(dashboard.courses_empty.winfo_manager(), "")
        self.assertEqual(dashboard.courses_frame._parent_frame.winfo_manager(), "pack")

    def test_side_panel_lists_work_coming_up(self) -> None:
        self._enroll_test_student()
        row = self._seed_assignment("seed-1", "Sketch", days=3)
        self._login("student", "student@example.com", "testpass")
        dashboard = self.app.views["DashboardView"]
        self.assertEqual(dashboard.upcoming_heading.winfo_manager(), "pack")
        self.assertIn("Sketch", _label_texts(dashboard.upcoming_list))

        # Picked day moves up
        due = datetime.fromisoformat(row["due_at"]).astimezone().date()
        dashboard.side_calendar.select(due, notify=True)
        self.assertIn("Sketch", _label_texts(dashboard.day_list))
        self.assertEqual(dashboard.upcoming_heading.winfo_manager(), "")

    def test_course_page_sums_up_the_course(self) -> None:
        course_view = self._open_teacher_course()
        self.assertEqual(course_view.stats_label.cget("text"), "0 assignments  |  0 students")
        ENROLLMENTS.add((course_view.course.id, "student-id"))
        self._new_assignment(course_view, "Essay")
        self.assertTrue(course_view.stats_label.cget("text").startswith(
            "1 assignment  |  1 student  |  next due "))

    def test_calendar_page_counts_the_month(self) -> None:
        self._enroll_test_student()
        row = self._seed_assignment("seed-1", "Sketch", days=2)
        self._seed_assignment("seed-2", "Leaf study", days=2)
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].calendar_btn.invoke()
        page = self.app.views["CalendarView"]
        due = datetime.fromisoformat(row["due_at"]).astimezone().date()
        page.calendar.select(due, notify=True)

        counts = {key: label.cget("text") for key, label in page.summary_counts.items()}
        self.assertEqual(counts, {"total": "2", "ahead": "2", "past": "0"})
        self.assertTrue(page.summary_next.cget("text").startswith("Next up: "))

        page.calendar.step_month(1)
        self.assertEqual(page.summary_counts["total"].cget("text"), "0")
        self.assertEqual(page.summary_next.cget("text"), "Nothing is due this month.")

    def test_calendar_marks_due_dates_across_courses(self) -> None:
        self._enroll_test_student()
        art = self._seed_assignment("seed-1", "Sketch", days=2)
        self._seed_assignment("seed-2", "Leaf study", days=2)
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].calendar_btn.invoke()
        page = self.app.views["CalendarView"]

        due = datetime.fromisoformat(art["due_at"]).astimezone().date()
        self.assertIn(due, page.calendar.marks)
        page.calendar.select(due, notify=True)
        day_texts = _label_texts(page.day_list)
        for text in ("Art", "Sketch", "Biology", "Leaf study"):
            self.assertIn(text, day_texts)

        page.assignment_buttons[str(art["id"])].invoke()
        self.assertEqual(self.app.current_view, "AssignmentView")
        self.app.views["AssignmentView"].back_btn.invoke()
        self.assertEqual(self.app.current_view, "CalendarView")
        page.back_btn.invoke()
        self.assertEqual(self.app.current_view, "DashboardView")

    def test_course_calendar_shows_only_that_course(self) -> None:
        self._enroll_test_student()
        self._seed_assignment("seed-1", "Sketch")
        self._seed_assignment("seed-2", "Leaf study")
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[0].invoke()
        course_view = self.app.views["CourseView"]
        upcoming = [w.cget("text") for w in course_view.upcoming_list.winfo_children()]
        self.assertTrue(any(t.startswith("Sketch") for t in upcoming))

        course_view.calendar_btn.invoke()
        page = self.app.views["CalendarView"]
        self.assertEqual(page.heading_label.cget("text"), "Calendar: Art")
        self.assertEqual([a.title for a in page.assignments], ["Sketch"])

    def test_missing_assignments_table_explained(self) -> None:
        missing = SupabaseError("Could not find the table", 404, "PGRST205")
        with mock.patch("app.views.course_view.fetch_assignments", side_effect=missing):
            course_view = self._open_teacher_course()
        labels = [w.cget("text") for w in course_view.folder_list.winfo_children()]
        self.assertTrue(any("create_assignments_table.sql" in t for t in labels))

    def test_assignment_icon_placeholder_until_asset_added(self) -> None:
        with mock.patch.object(config, "ASSIGNMENT_ICON_FILE", "does-not-exist.png"):
            icon = ui.assignment_icon((20, 20))
        self.assertEqual(icon.cget("size"), (20, 20))

    def test_dev_reload_reopens_course_from_assignment_page(self) -> None:
        course_view = self._open_teacher_course("Physics")
        self._new_assignment(course_view, "Essay")
        course_view.assignment_buttons["/Essay"].invoke()
        state = json.loads(json.dumps(dev_reload.snapshot(self.app)))
        dev_reload.restore(self.app, state)
        self.assertEqual(self.app.current_view, "CourseView")

    def test_dev_reload_restores_add_students_page(self) -> None:
        self._open_add_students("Physics")
        state = json.loads(json.dumps(dev_reload.snapshot(self.app)))

        self.app.destroy()
        self.app = reloaded = Application()
        reloaded.withdraw()
        reloaded.run_in_background = run_now
        dev_reload.restore(reloaded, state)

        page = reloaded.views["AddStudentView"]
        self.assertEqual(reloaded.current_view, "AddStudentView")
        self.assertEqual(page.heading_label.cget("text"), "Add students to Physics")

    def test_dev_reload_restores_teacher_course(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")
        self._create_course("Physics", "Forces")
        self.app.views["TeacherDashboardView"].courses_frame.winfo_children()[0].invoke()
        state = json.loads(json.dumps(dev_reload.snapshot(self.app)))

        self.app.destroy()
        self.app = reloaded = Application()
        reloaded.withdraw()
        reloaded.run_in_background = run_now
        dev_reload.restore(reloaded, state)

        course_view = reloaded.views["CourseView"]
        self.assertEqual(reloaded.current_view, "CourseView")
        self.assertEqual(course_view.title_label.cget("text"), "Physics")
        course_view.back_btn.invoke()
        self.assertEqual(reloaded.current_view, "TeacherDashboardView")

    def test_dev_reload_restores_course_and_login(self) -> None:
        self._enroll_test_student()
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[2].invoke()
        state = dev_reload.snapshot(self.app)
        session = self.app.session

        self.app.destroy()
        self.app = reloaded = Application()
        reloaded.withdraw()
        dev_reload.restore(reloaded, state)

        self.assertEqual(reloaded.current_view, "CourseView")
        self.assertEqual(reloaded.current_user, "testuser")
        self.assertEqual(reloaded.session, session)
        self.assertEqual(
            reloaded.views["CourseView"].title_label.cget("text"), "Chemistry"
        )

    def test_hot_reload_rebuilds_views_and_keeps_screen(self) -> None:
        self._enroll_test_student()
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[1].invoke()
        old_view = self.app.views["CourseView"]
        saved = {n: dict(m.__dict__) for n, m in sys.modules.items() if n.startswith("app.")}
        self.addCleanup(lambda: [sys.modules[n].__dict__.update(d) for n, d in saved.items()])
        self.app.run_in_background = lambda work, on_done: None

        dev_reload.hot_reload(self.app)

        course_view = self.app.views["CourseView"]
        self.assertIsNot(course_view, old_view)
        self.assertFalse(old_view.winfo_exists())
        self.assertEqual(self.app.current_view, "CourseView")
        self.assertEqual(self.app.current_user, "testuser")
        self.assertEqual(course_view.title_label.cget("text"), "Biology")

    def test_reload_order_puts_imports_first(self) -> None:
        order = dev_reload.reload_order()
        self.assertLess(order.index("app.config"), order.index("app.views.course_view"))
        self.assertLess(order.index("app.views.home_view"), order.index("app.views.signup_view"))
        self.assertLess(order.index("app.views"), order.index("app.application"))

    def test_dev_reload_signed_out_state_stays_on_login(self) -> None:
        dev_reload.restore(self.app, {"view": "DashboardView", "session": None})
        self.assertEqual(self.app.current_view, "HomeView")

    def test_dev_reload_off_without_runner(self) -> None:
        with mock.patch.dict("os.environ", clear=True):
            dev_reload.install(self.app)
        self.assertNotEqual(self.app.status_bar._label.cget("text"), "Live reload on")

    def test_course_folder_icon_uses_allowed_random_color(self) -> None:
        from app.views.course_view import FOLDER_COLORS

        course_view = self.app.views["CourseView"]
        self.assertIn(course_view.folder_color, FOLDER_COLORS)

        with mock.patch("app.views.course_view.random.choice", return_value="green"):
            course_view.set_course(Course("Art", "Drawing"))
        self.assertEqual(course_view.folder_color, "green")

    def test_run_in_background_delivers_on_tk_thread(self) -> None:
        self.app.destroy()
        self.app = Application()
        self.app.withdraw()
        results = []
        self.app.run_in_background(
            lambda: 42, lambda result, error: results.append((result, error))
        )

        deadline = time.monotonic() + 5
        while not results and time.monotonic() < deadline:
            self.app.update()
        self.assertEqual(results, [(42, None)])

    def test_background_bugs_reach_the_view_as_a_message(self) -> None:
        self.app.destroy()
        self.app = Application()
        self.app.withdraw()
        results = []

        def broken():
            raise KeyError("oops")

        with mock.patch("app.application.traceback.print_exception") as printed:
            self.app.run_in_background(broken, lambda *outcome: results.append(outcome))
            deadline = time.monotonic() + 5
            while not results and time.monotonic() < deadline:
                self.app.update()
        self.assertIsNone(results[0][0])
        self.assertIsInstance(results[0][1], SupabaseError)
        self.assertNotIn("oops", str(results[0][1]))
        printed.assert_called_once()

    def test_flow_uses_fewer_columns_when_narrow(self) -> None:
        import customtkinter as ctk

        frame = ctk.CTkFrame(self.app)
        for _ in range(4):
            ctk.CTkFrame(frame)
        fit = ui.flow(frame, 100)
        scale = ui.scaling(frame)
        for width, columns in ((500, 4), (250, 2), (90, 1)):
            with mock.patch.object(frame, "winfo_width", return_value=width * scale):
                fit()
            used = {child.grid_info()["column"] for child in frame.winfo_children()
                    if child.winfo_manager() == "grid"}
            self.assertEqual(len(used), columns)

    def test_rich_text_editor_reads_back_as_markdown(self) -> None:
        from app.widgets.rich_text import RichText

        box = RichText(self.app.container, 100)
        source = "# Cells\n\nThe **mitochondria** make _energy_, not $DNA$.\n\n- One\n- Two"
        box.set_markdown(source)
        self.assertEqual(box.get("1.0", "end-1c").strip(), source)
        shown = box.plain_text()
        self.assertIn("The mitochondria make energy", shown)
        self.assertNotIn("**", shown)

    def test_typed_cards_become_a_set_and_blanks_are_skipped(self) -> None:
        self._login("student", "student@example.com", "testpass", stay=True)
        settings.current.animations = False
        study = self.app.views["StudyView"]
        study.new_set("cards")
        create = self.app.views["CreateStudySetView"]
        maker = create.card_maker
        create.submit_btn.invoke()
        self.assertIn("at least one card", create.feedback_label.cget("text"))
        maker.term_box.insert("1.0", "Osmosis")
        maker.swipe(1)
        maker.term_box.insert("1.0", "Nucleus")
        maker.definition_box.insert("1.0", "Holds the **DNA**")
        maker.swipe(1)  # Blank last card
        create.submit_btn.invoke()
        self.assertTrue(create.feedback_label.cget("text").startswith("Card 1:"))
        self.assertEqual(maker.index, 0)
        maker.definition_box.insert("1.0", "Water crossing a membrane")
        # Other sources keep the cards
        create.source_var.set("Write notes")
        create._sync_source()
        create.source_var.set("Make cards")
        create._sync_source()
        create.submit_btn.invoke()
        self.assertEqual(self.app.current_view, "StudySetView")
        page = self.app.views["StudySetView"]
        self.assertEqual([(i.term, i.definition) for i in page.items],
                         [("Osmosis", "Water crossing a membrane"),
                          ("Nucleus", "Holds the **DNA**")])
        self.assertEqual(maker.filled, [])

    def test_plan_page_fills_the_window_and_paths_have_weeks(self) -> None:
        from app.widgets.level_path import LOCKED

        _dashboard, study = self._open_study()
        self._make_plan(study)
        page = self.app.views["StudyPlanView"]
        self.assertFalse(self.app.header.winfo_manager())
        self.assertEqual(page.section_title.cget("text"), "Week 1")
        path = page.level_path
        self.assertEqual(len(path.levels), len(page.plan.sessions) + 1)
        locked = next(level for level in path.levels if level.state == LOCKED)
        face, under, _icon = path._colors(locked)
        self.assertNotEqual(face, under)  # Coin has a visible side
        tops = [path.center(i)[1] for i in range(len(path.levels))]
        self.assertEqual(tops, sorted(tops))

    def test_reading_passages_show_with_their_questions(self) -> None:
        from app.study import StudyPlan

        plan = StudyPlan("Poe", "English", "test", date.today(), date.today())
        plan.apply_materials({"readings": [
            {"title": "The Raven", "author": "Edgar Allan Poe", "text": "Once upon a midnight " * 20,
             "source": "https://www.gutenberg.org/ebooks/1", "questions": [
                 {"question": "When?", "choices": ["Midnight", "Noon"], "answer": 0,
                  "explanation": "First line."}]},
            {"title": "Too short", "text": "Hi"}, "junk"]})
        self.assertEqual([r.title for r in plan.readings], ["The Raven"])
        from app.widgets.study_modes import ReadingPanel

        saved = []
        panel = ReadingPanel(self.app.container, plan, lambda: saved.append(True))
        panel.questions.answers[0].set(0)
        panel.questions.check()
        self.assertEqual(plan.progress["readings"], {"The Raven": 100})
        self.assertNotIn("best", plan.progress)  # Practice test score untouched
        self.assertTrue(saved)

    def test_figures_parse_and_bad_lines_are_skipped(self) -> None:
        from app.graphing import parse_figure
        from app.widgets.graph_view import FigureView

        figure = parse_figure('title: Ladder\npolygon (0,0) (6,0) (0,8) filled\n'
                              'line (0,0) (6,0) "6 m" yellow\nangle (0,8) (0,0) (6,0)\n'
                              'circle (1,1) 2 dashed\nblob (1,1)\ncircle (0,0)\ncircle (0,0) -1')
        self.assertEqual([p.kind for p in figure.parts], ["polygon", "line", "angle", "circle"])
        self.assertEqual(figure.parts[1].label, "6 m")
        self.assertEqual(figure.parts[1].color, "yellow")
        self.assertEqual(figure.parts[3].sizes, [2.0])
        self.assertEqual(len(figure.problems), 3)
        view = FigureView(self.app.container, figure)
        view.redraw()

    def test_note_templates_fill_a_checklist(self) -> None:
        self._open_study()
        board = self.app.views["StudyView"].notes_board
        before = len(board.store.notes)
        note = board.add_template("Test checklist")
        self.assertEqual(len(board.store.notes), before + 1)
        self.assertTrue(note.checklist and len(note.items) == 4)
        board.delete(note.id)

    NOTES_MD = (
        "# Cells\n\nThe **mitochondria** make energy. The nucleus holds $DNA$.\n\n"
        "- Ribosomes build proteins\n- The membrane controls what gets in\n"
    )

    def _make_set_from_markdown(self):
        settings.current.animations = False  # Instant flips
        study = self.app.views["StudyView"]
        study.new_set_btn.invoke()
        create = self.app.views["CreateStudySetView"]
        self.assertEqual(self.app.current_view, "CreateStudySetView")
        notes = Path(tempfile.mkdtemp()) / "cells.md"
        self.addCleanup(lambda: notes.unlink(missing_ok=True))
        notes.write_text(self.NOTES_MD, encoding="utf-8")
        create.source_var.set("Open a file")
        create._sync_source()
        create.load_file(str(notes))
        self.assertIn("cells.md", create.file_label.cget("text"))
        create.submit_btn.invoke()
        return study, self.app.views["StudySetView"]

    # Master every term
    def _learn_until_mastered(self, learn, wrong_once: bool = False) -> None:
        for _ in range(80):
            if learn.run.finished:
                return
            q = learn.question
            if q is None or learn.actions.winfo_manager():
                learn.continue_btn.invoke()  # Summary or wrong answer
                continue
            if q.kind == "mc":
                learn.pick(q.answer)
            elif q.kind == "tf":
                learn.pick_tf(q.statement_true)
            else:
                learn.typed_var.set("energy maker" if wrong_once else q.answer)
                learn.submit_typed()
                wrong_once = False
            if learn._next_after is not None:
                learn.after_cancel(learn._next_after)
                learn._next_after = None
                learn.advance()
        self.fail("Learn never finished")

    def test_sign_in_lands_on_study_sets_and_back_goes_to_the_dashboard(self) -> None:
        self._login("student", "student@example.com", "testpass", stay=True)
        study = self.app.views["StudyView"]
        self.assertEqual(self.app.current_view, "StudyView")
        self.assertEqual(study.current_tab, "Sets")
        self.assertEqual(study.coach_key(), "StudyView:student")
        self.assertEqual(study.study_sets, [])
        self.assertTrue(study.sets_empty.winfo_manager())
        study.back_btn.invoke()
        self.assertEqual(self.app.current_view, "DashboardView")
        dashboard = self.app.views["DashboardView"]
        self.assertEqual(dashboard.tab_bar.tabs[0], "Study")
        self.assertTrue(dashboard.tab_frames["Updates"].winfo_manager())

    def test_study_intro_plays_once_a_session_and_any_key_skips_it(self) -> None:
        with mock.patch("app.views.study_view.PLAY_INTRO", True):
            settings.current.animations = True
            self._login("student", "student@example.com", "testpass", stay=True)
            study = self.app.views["StudyView"]
            self.assertIsNotNone(study._intro)
            self.assertEqual(study.coach_key(), "")  # No tour over intro
            study._intro.event_generate("<Key>")
            study._intro.skip()
            self.assertIsNone(study._intro)
            self.assertEqual(study.coach_key(), "StudyView:student")
            study.back_btn.invoke()
            self.app.views["DashboardView"].tab_bar.select(0)
            self.assertIsNone(study._intro)  # Once a session

    def test_student_makes_a_set_from_markdown_and_studies_it_every_way(self) -> None:
        self._login("student", "student@example.com", "testpass", stay=True)
        study, page = self._make_set_from_markdown()

        # Engine got Markdown
        request = STUDY_ENGINE_CALLS[0]
        self.assertEqual(request["type"], "learn")
        self.assertEqual(request["source"]["kind"], "file")
        self.assertEqual(request["source"]["name"], "cells.md")
        self.assertIn("$DNA$", request["source"]["text"])
        self.assertEqual(self.app.current_view, "StudySetView")
        self.assertEqual(len(page.items), 4)
        self.assertEqual(page.study_set.source_kind, "file")
        self.assertEqual([s.title for s in study.study_sets], [page.study_set.title])
        self.assertEqual(page.coach_key(), "StudySetView:student")

        # Flashcards, star and rate
        page.show_mode("flashcards")
        cards = page.modes["flashcards"]
        cards.toggle_star()
        starred = cards.run.current.id
        for _ in range(10):
            if cards.run.finished:
                break
            cards.flip()
            self.assertTrue(cards.run.flipped)
            cards.rate("good")
        self.assertTrue(cards.run.finished)
        page.flush()
        saved = {r["item_id"]: r for r in STUDY_DB["progress"]}
        self.assertEqual(len(saved), 4)
        self.assertTrue(saved[int(starred)]["starred"])
        self.assertTrue(all(r["reps"] == 1 and r["due_at"] for r in saved.values()))

        # Learn, engine accepts rewording
        page.show_mode("learn")
        learn = page.modes["learn"]
        self._learn_until_mastered(learn, wrong_once=True)
        self.assertTrue(any(c["type"] == "grade" for c in STUDY_ENGINE_CALLS))
        page.flush()
        self.assertTrue(all(r["mastery"] == 3 for r in STUDY_DB["progress"]))
        learn.leave()

        # Engine-made test
        page.show_mode("test")
        test = page.modes["test"]
        test.start({"count": 3, "types": ["mc", "tf", "short"], "minutes": 5, "source": "ai",
                    "weak_topics": [], "focus_ids": []})
        self.assertEqual(STUDY_ENGINE_CALLS[-1]["type"], "test")
        self.assertIn("left", test.timer_label.cget("text"))
        test.inputs[0].set(0)
        test.inputs[1].set("true")
        test.inputs[2].set("nucleus")
        test.submit()
        self.assertEqual(len(STUDY_DB["attempts"]), 1)
        self.assertEqual(float(STUDY_DB["attempts"][0]["score"]), 100.0)
        self.assertEqual(len(STUDY_DB["tests"]), 1)

        # Desk numbers updated
        page.back_btn.invoke()
        self.assertEqual(self.app.current_view, "StudyView")
        self.assertEqual(study.tile_values["streak"].cget("text"), "1")
        self.assertEqual(study.tile_values["mastery"].cget("text"), "100%")
        self.assertIn(page.study_set.id, study.set_cards)

    def test_typed_answer_wrong_gets_an_ai_explanation_and_can_be_overruled(self) -> None:
        self._login("student", "student@example.com", "testpass", stay=True)
        _study, page = self._make_set_from_markdown()
        page.show_mode("learn")
        learn = page.modes["learn"]
        item = learn.items[0]
        learn.progress.setdefault(item.id, ItemProgress(item.id, item.set_id)).mastery = 2
        learn.run.queue = [0]
        learn.run.round_number = 1
        learn.advance()
        self.assertEqual(learn.question.kind, "typed")
        with mock.patch("app.views.study_common.study_generate",
                        lambda *a, **k: {"correct": False, "explanation": "Close, but no."}):
            learn.typed_var.set("something else")
            learn.submit_typed()
        self.assertIn("Not quite", learn.verdict.cget("text"))
        self.assertTrue(learn.why.winfo_manager())
        learn.override_btn.invoke()  # I was right
        self.assertEqual(learn.progress[item.id].mastery, 3)

    def test_teacher_assigns_a_set_and_sees_the_student_finish_it(self) -> None:
        COURSE_ROWS["token-teacher-id"] = [{"id": "course-1", "title": "Biology", "description": ""}]
        ENROLLMENTS.update({("course-1", "student-id"), ("course-1", "student-2")})
        self._login("teacher", "teacher@example.com", "teacherpass", stay=True, study=True)
        study, page = self._make_set_from_markdown()
        self.assertEqual(page.coach_key(), "StudySetView:teacher")
        self.assertTrue(page.assign_btn.winfo_manager())

        # Share and assign
        page.set_published("course-1", True)
        self.assertEqual(STUDY_DB["links"], [{"set_id": int(page.study_set.id),
                                              "course_id": "course-1"}])
        page.assign_btn.invoke()
        assign = self.app.views["StudyAssignView"]
        self.assertEqual(self.app.current_view, "StudyAssignView")
        self.assertTrue(assign.course_vars["course-1"].get())  # Only class ticked
        rows, problem = assign.build_rows()
        self.assertIn("due date", problem)
        assign._on_pick(date.today() + timedelta(days=3))
        assign.submit_btn.invoke()
        self.assertEqual(len(STUDY_DB["assignments"]), 1)
        self.assertEqual(STUDY_DB["assignments"][0]["modes"], ["learn"])

        # Nobody started yet
        analytics = self.app.views["StudyAnalyticsView"]
        self.assertEqual(self.app.current_view, "StudyAnalyticsView")
        self.assertEqual(analytics.report.count("not_started"), 2)
        self.assertEqual(analytics.report.completion_rate, 0.0)

        # Student completes in Learn
        self.app.log_out()
        self._login("student", "student@example.com", "testpass", stay=True)
        student_desk = self.app.views["StudyView"]
        self.assertEqual([a.title for a in student_desk.study_assignments],
                         [STUDY_DB["assignments"][0]["title"]])
        self.assertEqual(student_desk.tile_values["assigned"].cget("text"), "1")
        self.assertEqual(student_desk.coach_key(), "StudyView:student")
        student_desk.open_assignment(student_desk.study_assignments[0])
        page = self.app.views["StudySetView"]
        self.assertEqual(page.mode, "learn")
        self.assertIn("Learn", page.banner_text.cget("text"))
        learn = page.modes["learn"]
        self._learn_until_mastered(learn)
        learn.leave()  # End and sync session
        page.flush()
        self.assertEqual(STUDY_DB["submissions"][0]["status"], "complete")
        page.back_btn.invoke()
        self.assertEqual(student_desk.tile_values["assigned"].cget("text"), "0")

        # One of two done
        self.app.log_out()
        self._login("teacher", "teacher@example.com", "teacherpass", stay=True, study=True)
        teacher_desk = self.app.views["StudyView"]
        teacher_desk.open_assignment(teacher_desk.study_assignments[0])
        self.assertEqual(self.app.current_view, "StudyAnalyticsView")
        self.assertEqual(analytics.report.count("complete"), 1)
        self.assertEqual(analytics.report.completion_rate, 0.5)
        analytics.back_btn.invoke()
        self.assertEqual(self.app.current_view, "StudySetView")

    def test_teacher_makes_material_from_a_course_and_students_find_it_there(self) -> None:
        course_view = self._open_numbered_course()
        ENROLLMENTS.add(("7", "student-id"))
        course_view.show_tab("Materials")
        self.assertEqual(course_view.add_material_btn.winfo_manager(), "")  # None to add yet
        course_view.new_material_btn.invoke()
        create = self.app.views["CreateStudySetView"]
        self.assertEqual(create.course_var.get(), "Biology")
        create.source_var.set("Write notes")
        create._sync_source()
        create.notes_box.insert("1.0", self.NOTES_MD)
        create.submit_btn.invoke()

        # Made, placed and ready to assign
        page = self.app.views["StudySetView"]
        self.assertEqual(self.app.current_view, "StudySetView")
        set_id = page.study_set.id
        self.assertEqual(STUDY_DB["links"], [{"set_id": int(set_id), "course_id": "7"}])
        self.assertTrue(page.assign_btn.winfo_manager())
        self.assertTrue(page.publish_boxes["7"].get())
        page.back_btn.invoke()
        self.assertEqual(self.app.current_view, "CourseView")
        self.assertEqual(course_view.current_tab, "Materials")

        # Assign just this course
        course_view.material_rows[set_id].assign_btn.invoke()
        assign = self.app.views["StudyAssignView"]
        assign.back_btn.invoke()
        self.assertEqual(self.app.current_view, "CourseView")
        course_view.material_rows[set_id].assign_btn.invoke()
        self.assertEqual(assign.chosen_courses(), ["7"])
        assign._on_pick(date.today() + timedelta(days=3))
        assign.submit_btn.invoke()
        analytics = self.app.views["StudyAnalyticsView"]
        self.assertEqual(self.app.current_view, "StudyAnalyticsView")
        analytics.back_btn.invoke()
        self.assertEqual(page.study_set.id, set_id)
        page.back_btn.invoke()
        self.assertIn("Assigned, due", " ".join(_label_texts(course_view.material_rows[set_id])))

        self.app.log_out()
        COURSE_ROWS["token-other-teacher"] = COURSE_ROWS["token-teacher-id"]
        self._login("student", "student@example.com", "testpass")
        self.app.views["DashboardView"].courses_frame.winfo_children()[0].invoke()
        # Assigned set is due like any other work
        self.assertIn("Study: ", " ".join(_label_texts(course_view.upcoming_list)))
        self.assertIn("next due", course_view.stats_label.cget("text"))
        course_view.show_tab("Materials")
        self.assertEqual(list(course_view.material_rows), [set_id])
        self.assertEqual(course_view.new_material_btn.winfo_manager(), "")
        self.assertFalse(hasattr(course_view.material_rows[set_id], "assign_btn"))
        course_view._open_upcoming(course_view.upcoming()[0])
        self.assertEqual(page.mode, "learn")
        self.assertFalse(page.assign_btn.winfo_manager())
        # Banner shows without a trip through Study
        self.assertEqual(page.assignment_banner.winfo_manager(), "pack")
        work = page.assignments[0]
        STUDY_DB["submissions"] = [{"assignment_id": int(work.id), "student_id": "student-id",
                                    "status": "complete"}]
        page.back_btn.invoke()
        self.assertEqual(course_view.upcoming(), [])
        self.assertIn("No work due soon.", _label_texts(course_view.upcoming_list))

    def test_first_card_of_the_day_counts_for_the_streak(self) -> None:
        course_view = self._open_numbered_course()
        course_view.show_tab("Materials")
        course_view.new_material_btn.invoke()
        create = self.app.views["CreateStudySetView"]
        create.source_var.set("Write notes")
        create._sync_source()
        create.notes_box.insert("1.0", self.NOTES_MD)
        create.submit_btn.invoke()
        page = self.app.views["StudySetView"]
        page.open_mode("flashcards")
        deck = page.modes["flashcards"]
        for _ in range(2):
            deck.run.flip()
            deck.rate("good")
        # Logged before leaving
        self.assertEqual([r["answered"] for r in STUDY_DB["sessions"]], [1])
        self.assertIn(date.today(), self.app.views["StudyView"].session_days)
        self.assertEqual(deck.run.remembered, 2)
        deck.leave()
        deck.leave()
        self.assertEqual([r["answered"] for r in STUDY_DB["sessions"]], [1, 1])

    def test_flashcard_buttons_keep_their_height(self) -> None:
        from app.study_sets import StudyItem
        from app.widgets.set_modes import SetFlashcards
        host = mock.Mock(can_edit=True, studied_today=True)
        deck = SetFlashcards(self.app, [StudyItem("Hola", "Hello", id="1", set_id="1")], {}, host)
        # Order matters, card packs last
        for tight in (False, True, False):
            deck._squeeze(tight)
            deck.run.flip()
            deck._show()
            order = deck.pack_slaves()
            self.assertIs(order[-1], deck.card)
            self.assertIn(deck.controls, order)
            self.assertEqual(deck.bar in order, not tight)

    def test_materials_home_places_sets_in_courses(self) -> None:
        COURSE_ROWS["token-teacher-id"] = [{"id": "7", "title": "Biology", "description": ""}]
        self._login("teacher", "teacher@example.com", "teacherpass", stay=True, study=True)
        study, page = self._make_set_from_markdown()
        page.back_btn.invoke()
        made = study.study_sets[0]
        count = lambda key: study.material_values[key].cget("text")
        self.assertEqual((count("All"), count("Not shared")), ("1", "1"))
        self.assertIn("Not in a course yet", _label_texts(study.materials_cards[made.id]))

        study.put_in_course(made, study.courses[0], True)
        self.assertEqual((count("In courses"), count("Not shared")), ("1", "0"))
        self.assertIn("In Biology", _label_texts(study.materials_cards[made.id]))
        study._pick("Not shared")
        self.assertEqual(study.current_tab, "Library")
        self.assertEqual(study.set_cards, {})
        study._pick("In courses")
        self.assertEqual(list(study.set_cards), [made.id])

        # A refused change says so
        study._pick("Materials")
        with mock.patch("app.views.study_common.unpublish_study_set",
                        side_effect=SupabaseError("no", 403, "42501")):
            study.put_in_course(made, study.courses[0], False)
        self.assertEqual(made.course_ids, ["7"])
        self.assertIn("change this set's courses", study.materials_message.cget("text"))
        study.put_in_course(made, study.courses[0], False)
        self.assertEqual(STUDY_DB["links"], [])

    def test_materials_home_makes_and_lists_class_plans(self) -> None:
        COURSE_ROWS["token-teacher-id"] = [{"id": "7", "title": "Biology", "description": ""},
                                           {"id": "8", "title": "Chemistry", "description": ""}]
        self._login("teacher", "teacher@example.com", "teacherpass", stay=True, study=True)
        study = self.app.views["StudyView"]
        study.new_class_plan()
        form = self.app.views["CreateStudyPlanView"]
        self.assertTrue(form.for_class)
        self.assertEqual(form.course_var.get(), "Biology")
        form.course_var.set("Chemistry")
        form.topic_box.insert("1.0", "Bonds")
        form.calendar.select(date.today() + timedelta(days=6), notify=True)
        form.submit_btn.invoke()
        self.assertEqual(str(CLASS_PLANS[0]["course_id"]), "8")
        page = self.app.views["ClassPlanView"]
        page.share_btn.invoke()
        page.back_btn.invoke()
        self.assertEqual(self.app.current_view, "StudyView")
        card, = study.class_plan_cards.values()
        self.assertIn("Chemistry", _label_texts(card))
        self.assertTrue(study.class_plans[0].shared)
        page.open_for(study.class_plans[0], "Chemistry", back_view="StudyView")
        page.delete_btn.invoke()
        page.delete_btn.invoke()
        self.assertEqual((CLASS_PLANS, study.class_plans), ([], []))
        self.assertEqual(self.app.current_view, "StudyView")

    def test_study_sets_without_their_tables_still_open_the_desk(self) -> None:
        missing = SupabaseError("relation does not exist", 404, "PGRST205")
        with mock.patch("app.views.study_view.fetch_study_sets", side_effect=missing):
            self._login("student", "student@example.com", "testpass", stay=True)
        study = self.app.views["StudyView"]
        self.assertTrue(study.desk.winfo_manager())
        self.assertIn("create_study_sets.sql", study.sets_message.cget("text"))

    def test_engine_failure_shows_the_stage_and_retry_keeps_the_notes(self) -> None:
        self._login("student", "student@example.com", "testpass", stay=True)
        failing = SupabaseError("The study engine couldn't make that right now.", 502)
        with mock.patch("app.views.study_common.study_generate", side_effect=failing):
            self._make_set_from_markdown()
        create = self.app.views["CreateStudySetView"]
        self.assertEqual(self.app.current_view, "CreateStudySetView")
        self.assertTrue(create.loader.failed)
        self.assertIn("couldn't make that", create.loader.status_text)
        self.assertEqual(STUDY_DB["sets"], [])
        create._retry()  # Engine works again
        self.assertEqual(self.app.current_view, "StudySetView")
        self.assertEqual(len(STUDY_DB["sets"]), 1)

    def test_replay_tutorial_plays_the_study_tours_even_with_tours_off(self) -> None:
        settings.current.walkthrough = False
        self._login("teacher", "teacher@example.com", "teacherpass", stay=True, study=True)
        study = self.app.views["StudyView"]
        coach = self.app.coach
        self.assertFalse(coach.active)
        study.materials_replay_btn.invoke()
        self.assertTrue(coach.active)
        self.assertEqual(coach.key, "StudyView:teacher")
        self.assertEqual(coach.step_title, "Your materials")
        # No plan or timer links
        self.assertEqual(study.sidebar.rows["Plans"][0].winfo_manager(), "")
        self.assertEqual(study.sidebar.rows["Focus"][0].winfo_manager(), "")
        self.assertEqual(study.side_fill.buttons, [])
        self.assertEqual(study.sidebar.rows["To review"][0].winfo_manager(), "")
        self.assertNotIn("Study Sessions", _label_texts(study.side_list))
        self.assertNotIn("Due for Review", _label_texts(study.side_list))
        titles = [title for _w, title, _t in coach.steps]
        self.assertIn("Make something", titles)
        coach.skip()
        self.assertFalse(coach.active)
        coach.turn_off()
        self.assertEqual(coach.forced, ())


class TestSupabaseClient(unittest.TestCase):
    def test_upload_submission_sends_raw_bytes_with_upsert(self) -> None:
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(b'{"Key":"x"}')
            supabase_client.upload_submission_file(
                "https://x.supabase.co", "key", "tok", "submissions", "1/2/u/a b.txt", b"data"
            )
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url,
                         "https://x.supabase.co/storage/v1/object/submissions/1/2/u/a%20b.txt")
        self.assertEqual(request.data, b"data")
        self.assertEqual(request.get_header("X-upsert"), "true")
        self.assertEqual(request.get_header("Content-type"), "application/octet-stream")

    def test_download_submission_returns_bytes(self) -> None:
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(b"\x00\x01raw")
            data = supabase_client.download_submission_file(
                "https://x.supabase.co", "key", "tok", "submissions", "1/2/u/f.bin"
            )
        self.assertEqual(data, b"\x00\x01raw")
        self.assertIn("/storage/v1/object/authenticated/submissions/",
                      urlopen.call_args.args[0].full_url)

    def test_save_submission_upserts(self) -> None:
        body = json.dumps([{"student_id": "u", "submitted_at": "2026-01-01T00:00:00+00:00"}])
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(body.encode())
            supabase_client.save_submission(
                "https://x.supabase.co", "key", "tok", "7", "u", "", "", "hi"
            )
        request = urlopen.call_args.args[0]
        self.assertIn("on_conflict=assignment_id,student_id", request.full_url)
        self.assertIn("resolution=merge-duplicates", request.get_header("Prefer"))
        self.assertEqual(json.loads(request.data)["assignment_id"], 7)

    def test_move_assignment_hidden_row_is_refused(self) -> None:
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(b"[]")
            with self.assertRaises(SupabaseError) as caught:
                supabase_client.move_assignment("https://x.supabase.co", "key", "tok", "3", "")
        self.assertEqual(caught.exception.code, "42501")

    def test_sign_in_returns_session(self) -> None:
        body = json.dumps({"access_token": "abc", "user": {"id": "u1"}}).encode()
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(body)
            session = supabase_client.sign_in("https://x.supabase.co/", "key", "a@b.c", "pw")

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://x.supabase.co/auth/v1/token?grant_type=password")
        self.assertEqual(request.get_header("Apikey"), "key")
        self.assertEqual(session["access_token"], "abc")

    def test_sign_up_sends_role_as_metadata(self) -> None:
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(b'{"id": "u1"}')
            supabase_client.sign_up("https://x.supabase.co", "key", "a@b.c", "pw", "ann", "teacher")

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://x.supabase.co/auth/v1/signup")
        self.assertEqual(
            json.loads(request.data),
            {"email": "a@b.c", "password": "pw", "data": {"username": "ann", "role": "teacher"}},
        )

    def test_refresh_session_sends_refresh_token(self) -> None:
        body = json.dumps({"access_token": "abc", "refresh_token": "r2", "user": {"id": "u1"}})
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(body.encode())
            session = supabase_client.refresh_session("https://x.supabase.co", "key", "r1")

        request = urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url, "https://x.supabase.co/auth/v1/token?grant_type=refresh_token"
        )
        self.assertEqual(json.loads(request.data), {"refresh_token": "r1"})
        self.assertEqual(session["refresh_token"], "r2")

    def test_username_taken_calls_rpc(self) -> None:
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(b"true")
            taken = supabase_client.username_taken("https://x.supabase.co", "key", "ann")

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://x.supabase.co/rest/v1/rpc/username_taken")
        self.assertEqual(json.loads(request.data), {"name": "ann"})
        self.assertTrue(taken)

    def test_username_taken_missing_function_allows_sign_up(self) -> None:
        missing = urllib.error.HTTPError(
            "https://x.supabase.co/rest/v1/rpc/username_taken", 404, "Not Found", {},
            io.BytesIO(b'{"code": "PGRST202", "message": "Could not find the function"}'),
        )
        with mock.patch("urllib.request.urlopen", side_effect=missing):
            self.assertFalse(supabase_client.username_taken("https://x.supabase.co", "key", "ann"))

    def test_verify_signup_code_sends_email_and_token(self) -> None:
        body = json.dumps({"access_token": "abc", "user": {"id": "u1"}}).encode()
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(body)
            session = supabase_client.verify_signup_code("https://x.supabase.co", "key", "a@b.c", "123456")

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://x.supabase.co/auth/v1/verify")
        self.assertEqual(
            json.loads(request.data), {"type": "signup", "email": "a@b.c", "token": "123456"}
        )
        self.assertEqual(session["access_token"], "abc")

    def test_resend_signup_code_request(self) -> None:
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(b"{}")
            supabase_client.resend_signup_code("https://x.supabase.co", "key", "a@b.c")

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://x.supabase.co/auth/v1/resend")
        self.assertEqual(json.loads(request.data), {"type": "signup", "email": "a@b.c"})

    def test_create_course_asks_for_the_new_row(self) -> None:
        body = json.dumps([{"id": "c1", "title": "Art", "description": "Paint"}]).encode()
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(body)
            row = supabase_client.create_course("https://x.supabase.co", "key", "tok", "Art", "Paint")

        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(
            request.full_url, "https://x.supabase.co/rest/v1/courses?select=id,title,description"
        )
        self.assertEqual(request.get_header("Authorization"), "Bearer tok")
        self.assertEqual(request.get_header("Prefer"), "return=representation")
        self.assertEqual(json.loads(request.data), {"title": "Art", "description": "Paint"})
        self.assertEqual(row["id"], "c1")

    def test_enroll_student_sends_numeric_course_id(self) -> None:
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(b"")
            supabase_client.enroll_student("https://x.supabase.co", "key", "tok", "7", "s1")

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://x.supabase.co/rest/v1/enrollments")
        self.assertEqual(request.get_header("Authorization"), "Bearer tok")
        self.assertEqual(json.loads(request.data), {"course_id": 7, "student_id": "s1"})

    def test_fetch_students_calls_rpc(self) -> None:
        body = json.dumps([{"id": "s1", "username": "ann"}]).encode()
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(body)
            students = supabase_client.fetch_students("https://x.supabase.co", "key", "tok")

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://x.supabase.co/rest/v1/rpc/list_students")
        self.assertEqual(students, [{"id": "s1", "username": "ann"}])

    def test_database_error_keeps_postgres_code(self) -> None:
        error = urllib.error.HTTPError(
            "https://x.supabase.co", 403, "Forbidden", None,
            io.BytesIO(b'{"code":"42501","message":"new row violates row-level security policy"}'),
        )
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(SupabaseError) as ctx:
                supabase_client.create_course("https://x.supabase.co", "key", "tok", "Art", "")

        self.assertEqual(ctx.exception.code, "42501")
        self.assertEqual(ctx.exception.status, 403)

    def test_bad_credentials_raise_with_code(self) -> None:
        error = urllib.error.HTTPError(
            "https://x.supabase.co", 400, "Bad Request", None,
            io.BytesIO(b'{"error_code":"invalid_credentials","msg":"Invalid login credentials"}'),
        )
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(SupabaseError) as ctx:
                supabase_client.sign_in("https://x.supabase.co", "key", "a@b.c", "pw")

        self.assertEqual(ctx.exception.code, "invalid_credentials")
        self.assertEqual(str(ctx.exception), "Invalid login credentials")

    def test_missing_config_fails_before_network(self) -> None:
        with mock.patch("urllib.request.urlopen") as urlopen:
            with self.assertRaises(SupabaseError):
                supabase_client.sign_in("", "", "a@b.c", "pw")
        urlopen.assert_not_called()

    def test_missing_profile_raises(self) -> None:
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(b"[]")
            with self.assertRaises(SupabaseError):
                supabase_client.fetch_profile("https://x.supabase.co", "key", "t", "u1")


class TestLevelNames(unittest.TestCase):
    def test_sections_always_add_up(self) -> None:
        from app.study import section_modes, section_sizes

        for count in range(1, 41):
            sizes = section_sizes(count)
            self.assertEqual(sum(sizes), count)
            self.assertLessEqual(len(sizes), 10)
            self.assertTrue(count < 6 or min(sizes) >= 3, sizes)
            modes = section_modes(sizes, ["flashcards", "test", "learn"])
            self.assertEqual(len(modes), count)
            self.assertEqual(modes[sizes[0] - 1], "test")
        self.assertEqual(section_modes([3], ["flashcards"]), ["flashcards"] * 3)

    def test_short_levels_borrow_from_their_section_only(self) -> None:
        from app.study import StudyPlan, section_modes, section_sizes

        plan = StudyPlan("T", "x", "test", date(2026, 3, 2), date(2026, 3, 4))
        request = {"sections": section_sizes(6), "session_modes": section_modes([3, 3], plan.modes)}
        plan.apply_materials(sectioned_reply(request, per_level=3))
        for index in range(6):
            level = plan.study_level(index)
            asks = [q.question for q in level.questions] or [c.front for c in level.flashcards]
            self.assertEqual((len(asks), len(set(asks))), (5, 5))
            section = range(index // 3 * 3, index // 3 * 3 + 3)
            self.assertTrue(all(int(a[5]) in section for a in asks), asks)
            for q in level.questions:
                self.assertTrue(q.choices[q.answer].startswith("Outcome"))
        # Plan-wide questions leave the levels alone
        self.assertEqual(plan.replace_questions([{"question": "New?", "choices": ["a", "b"],
                                                  "answer": 0, "level": 2}]), 1)
        self.assertEqual([q.question for q in plan.questions], ["New?"])
        self.assertEqual(plan.study_level(2).questions[0].question, "Case 2.0: what happens?")

    def test_long_plans_get_a_short_mastery_check(self) -> None:
        from app.study import MASTERY_QUESTIONS, StudyPlan, section_modes

        plan = StudyPlan("T", "x", "test", date(2026, 3, 2), date(2026, 4, 2))
        plan.apply_materials(sectioned_reply(
            {"sections": [3] * 4, "session_modes": section_modes([3] * 4, plan.modes)}))
        self.assertEqual(len(plan.sessions), 12)
        self.assertEqual(len(plan.questions), MASTERY_QUESTIONS)
        self.assertEqual({q.level for q in plan.questions}, {2, 5, 8, 11})

    def test_blank_plan_names_come_from_the_topic(self) -> None:
        from app.study import plan_title

        self.assertEqual(plan_title("Algebra 1: lines to quadratics", "x"),
                         "Algebra 1: lines to quadratics")
        self.assertEqual(plan_title("", "Cell division\nand more"), "Cell division")
        self.assertEqual(plan_title("Study practice", "..."), "Study plan")
        self.assertLessEqual(len(plan_title("", "word " * 90)), 60)

    def test_vague_and_repeated_names_are_replaced(self) -> None:
        from app.study import level_names

        raw = ["Level 1: Factoring trinomials", "Everything in Algebra 1", "Session 3",
               "Flashcards: slope", "Factoring trinomials", "Practice test"]
        kinds = ["problems", "concept", "graphing", "recall", "mistakes", "test", "test"]
        names = level_names(raw, kinds, ["Quadratics"] * 7, ("Everything in Algebra 1", "Unit 1"))
        self.assertEqual(names[0], "Factoring trinomials")
        self.assertEqual(names[3], "slope")
        self.assertEqual(len({n.lower() for n in names}), 7)
        self.assertFalse([n for n in names if "Session" in n or "Everything" in n])

    def test_names_survive_a_missing_roadmap(self) -> None:
        from app.study import level_names

        # Named after the practice, never a question inside
        self.assertEqual(level_names(["What is mitosis?"], ["graphing", "test", "test"],
                                     ["Cells"] * 3),
                         ["Cells: graphing", "Cells: practice test", "Cells: practice test 2"])
        self.assertEqual(level_names([], ["recall", "concept"]), ["From memory", "Key idea"])
        real = ["Test anxiety", "The French Revolution", "Practice effect", "Week of the comet"]
        self.assertEqual(level_names(real, ["concept"] * 4), real)

    def test_practice_comes_from_the_engine_or_the_name(self) -> None:
        from app.study import practice_kind

        self.assertEqual(practice_kind("experiment", "learn", "Slope"), "experiment")
        self.assertEqual(practice_kind("nonsense", "learn", "Graphing lines"), "graphing")
        self.assertEqual(practice_kind(None, "flashcards", "Osmosis", "Know it"), "recall")

    def test_study_advice_is_not_a_question(self) -> None:
        from app.study import real_question

        for ask, answer in (("Explain in your own words: cells", "x"),
                            ("Make up a test question about: cells", "x"),
                            ("Osmosis", "Check it in your notes"), ("Describe it", "Answers will vary")):
            self.assertFalse(real_question(ask, answer), ask)
        for ask, answer in (("Why does ice float?", "It is less dense"),
                            ("Study the graph. What is its slope?", "2"),
                            ("Practice effect", "Scoring better after taking a test before")):
            self.assertTrue(real_question(ask, answer), ask)


class TestAtOnce(unittest.TestCase):
    def test_results_keep_their_order(self) -> None:
        slow = lambda: time.sleep(0.05) or "slow"
        self.assertEqual(at_once(slow, lambda: "quick"), ["slow", "quick"])

    def test_calls_overlap(self) -> None:
        meeting = threading.Barrier(3, timeout=5)
        self.assertEqual(sorted(at_once(*[meeting.wait] * 3)), [0, 1, 2])

    def test_first_failed_call_wins(self) -> None:
        def fail(text: str, wait: float) -> None:
            time.sleep(wait)
            raise SupabaseError(text)

        with self.assertRaisesRegex(SupabaseError, "first"):
            at_once(lambda: 1, lambda: fail("first", 0.05), lambda: fail("second", 0))


class TestTimeMark(unittest.TestCase):
    def test_changes_when_a_due_time_passes(self) -> None:
        now = datetime(2026, 3, 2, 10, 15).astimezone()
        due = [now + timedelta(minutes=5), None]
        mark = activity.time_mark(due, now)
        self.assertEqual(mark, activity.time_mark(due, now + timedelta(minutes=1)))
        self.assertNotEqual(mark, activity.time_mark(due, now + timedelta(minutes=5)))
        self.assertNotEqual(mark, activity.time_mark(due, now + timedelta(hours=1)))

    def test_changes_when_work_comes_within_a_week(self) -> None:
        now = datetime(2026, 3, 2, 10, 15).astimezone()
        due = [now + timedelta(days=7, minutes=5)]
        self.assertNotEqual(activity.time_mark(due, now),
                            activity.time_mark(due, now + timedelta(minutes=5)))


class TestCramped(unittest.TestCase):
    def test_changes_once_and_back(self) -> None:
        changes: list[bool] = []
        with mock.patch.object(ui.tk.Misc, "bind") as bind, \
                mock.patch.object(ui, "scaling", return_value=1.25):
            ui.on_cramped(mock.Mock(), 300, changes.append)
            fit = bind.call_args.args[2]
            # Real pixels, 1 before layout
            for height in (1, 500, 370, 200, 380):
                fit(mock.Mock(height=height))
        self.assertEqual(changes, [True, False])


class TestConfig(unittest.TestCase):
    def test_read_env_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text('# comment\nSUPABASE_URL="https://x.supabase.co"\n\nBROKEN\n', encoding="utf-8")
            self.assertEqual(config.read_env_file(path), {"SUPABASE_URL": "https://x.supabase.co"})

    def test_missing_env_file_is_empty(self) -> None:
        self.assertEqual(config.read_env_file(Path("does-not-exist.env")), {})


def _label_texts(widget) -> list[str]:
    found, stack = [], [widget]
    while stack:
        current = stack.pop()
        stack.extend(current.winfo_children())
        if isinstance(current, ctk.CTkLabel):
            found.append(current.cget("text"))
    return found


if __name__ == "__main__":
    unittest.main()
