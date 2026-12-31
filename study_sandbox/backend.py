# In-memory stand-in for Supabase
from __future__ import annotations

import threading
from datetime import datetime, timezone

from app.services import SupabaseError

DB: dict = {}
LOCK = threading.RLock()
PASSWORD = "study"


def reset() -> None:
    DB.clear()
    DB.update(
        profiles={}, courses=[], enrollments=set(), folders=[], assignments=[], submissions=[],
        files={}, posts=[], plans=[], sets=[], items=[], links=[], progress=[], sessions=[],
        tests=[], attempts=[], study_assignments=[], study_submissions=[], codes={},
        class_plans=[], marks={},
    )


reset()


# Shared helpers
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def n(value):
    text = str(value)
    return int(text) if text.lstrip("-").isdigit() else value


def next_id(table: str) -> int:
    return max((int(r["id"]) for r in DB[table]), default=0) + 1


def uid(token: str) -> str:
    if not str(token).startswith("token-"):
        raise SupabaseError("JWT expired", 401, "PGRST301")
    return token.removeprefix("token-")


def denied() -> SupabaseError:
    return SupabaseError("new row violates row-level security policy", 403, "42501")


def role(user: str) -> str:
    return DB["profiles"].get(user, {}).get("role", "")


def course_row(course_id) -> dict | None:
    return next((c for c in DB["courses"] if c["id"] == n(course_id)), None)


def course_title(course_id) -> str:
    row = course_row(course_id)
    return row["title"] if row else ""


def teaches(user: str, course_id) -> bool:
    row = course_row(course_id)
    return bool(row) and row["teacher_id"] == user


def enrolled(user: str, course_id) -> bool:
    return (n(course_id), user) in DB["enrollments"]


def visible_course_ids(user: str) -> set:
    return {c["id"] for c in DB["courses"] if c["teacher_id"] == user or enrolled(user, c["id"])}


def session_for(user: str) -> dict:
    return {"access_token": f"token-{user}", "refresh_token": f"refresh-{user}",
            "user": {"id": user}}


# Auth and profiles
def sign_in(url, key, email, password):
    with LOCK:
        email = email.strip().lower()
        for user, p in DB["profiles"].items():
            if email in (p["email"], p["username"].lower()) and password == p["password"]:
                return session_for(user)
    raise SupabaseError("Invalid login credentials", 400, "invalid_credentials")


def refresh_session(url, key, refresh_token):
    user = refresh_token.removeprefix("refresh-")
    if user not in DB["profiles"]:
        raise SupabaseError("Invalid Refresh Token", 400, "refresh_token_not_found")
    return session_for(user)


def fetch_profile(url, key, access_token, user_id):
    p = DB["profiles"].get(user_id)
    if p is None:
        raise SupabaseError("This account has no profile yet.")
    return {"username": p["username"], "role": p["role"]}


def sign_up(url, key, email, password, username, role_name):
    with LOCK:
        if any(p["email"] == email.lower() for p in DB["profiles"].values()):
            raise SupabaseError("User already registered", 422, "user_already_exists")
        user = f"user-{username.lower()}"
        DB["profiles"][user] = {"username": username, "role": role_name,
                                "email": email.lower(), "password": password}
        return session_for(user)


def username_taken(url, key, username):
    return any(p["username"].lower() == username.lower() for p in DB["profiles"].values())


def verify_signup_code(url, key, email, code):
    raise SupabaseError("Token has expired or is invalid", 403, "otp_expired")


def resend_signup_code(url, key, email):
    return None


# Courses and enrollment
def fetch_courses(url, key, access_token):
    user = uid(access_token)
    ids = visible_course_ids(user)
    rows = [{k: c[k] for k in ("id", "title", "description")} for c in DB["courses"] if c["id"] in ids]
    return sorted(rows, key=lambda r: r["title"])


def create_course(url, key, access_token, title, description):
    user = uid(access_token)
    if role(user) != "teacher":
        raise denied()
    with LOCK:
        row = {"id": next_id("courses"), "title": title, "description": description,
               "teacher_id": user}
        DB["courses"].append(row)
    return {k: row[k] for k in ("id", "title", "description")}


def fetch_students(url, key, access_token):
    rows = [{"id": u, "username": p["username"]} for u, p in DB["profiles"].items()
            if p["role"] == "student"]
    return sorted(rows, key=lambda r: r["username"].lower())


def fetch_enrolled_student_ids(url, key, access_token, course_id):
    return {s for c, s in DB["enrollments"] if c == n(course_id)}


def fetch_enrollments(url, key, access_token):
    user = uid(access_token)
    return [{"course_id": c, "student_id": s} for c, s in sorted(DB["enrollments"])
            if teaches(user, c)]


def enroll_student(url, key, access_token, course_id, student_id):
    if not teaches(uid(access_token), course_id):
        raise denied()
    pair = (n(course_id), student_id)
    if pair in DB["enrollments"]:
        raise SupabaseError("duplicate key value violates unique constraint", 409, "23505")
    DB["enrollments"].add(pair)


# Course folders
def fetch_folders(url, key, access_token, course_id):
    return [{k: r[k] for k in ("id", "parent_id", "name")}
            for r in DB["folders"] if r["course_id"] == n(course_id)]


def create_folder(url, key, access_token, course_id, name, parent_id=""):
    if not teaches(uid(access_token), course_id):
        raise denied()
    with LOCK:
        row = {"id": next_id("folders"), "course_id": n(course_id), "name": name,
               "parent_id": int(parent_id) if parent_id else None}
        DB["folders"].append(row)
    return {k: row[k] for k in ("id", "parent_id", "name")}


# Assignments and submissions
def _assignment_out(row: dict) -> dict:
    return {**row, "courses": {"title": course_title(row["course_id"])}}


def fetch_assignments(url, key, access_token, course_id=""):
    ids = visible_course_ids(uid(access_token))
    rows = [_assignment_out(r) for r in DB["assignments"] if r["course_id"] in ids
            and (not course_id or r["course_id"] == n(course_id))]
    return sorted(rows, key=lambda r: (r["due_at"], r["id"]))


def create_assignment(url, key, access_token, course_id, title, instructions, due_at, folder_id=""):
    if not teaches(uid(access_token), course_id):
        raise denied()
    with LOCK:
        row = {"id": next_id("assignments"), "course_id": n(course_id), "title": title,
               "instructions": instructions, "due_at": due_at, "points": 100,
               "folder_id": int(folder_id) if folder_id else None, "created_at": now_iso()}
        DB["assignments"].append(row)
    return dict(row)


def move_assignment(url, key, access_token, assignment_id, folder_id=""):
    row = next(r for r in DB["assignments"] if r["id"] == n(assignment_id))
    if not teaches(uid(access_token), row["course_id"]):
        raise SupabaseError("Not allowed", 403, "42501")
    row["folder_id"] = int(folder_id) if folder_id else None
    return dict(row)


def _can_see_submission(user: str, row: dict) -> bool:
    a = next((x for x in DB["assignments"] if x["id"] == row["assignment_id"]), None)
    return row["student_id"] == user or (a is not None and teaches(user, a["course_id"]))


def fetch_submissions(url, key, access_token, assignment_id):
    user = uid(access_token)
    return [{k: v for k, v in r.items() if k != "assignment_id"} for r in DB["submissions"]
            if r["assignment_id"] == n(assignment_id) and _can_see_submission(user, r)]


def fetch_all_submissions(url, key, access_token):
    user = uid(access_token)
    rows = [dict(r) for r in DB["submissions"] if _can_see_submission(user, r)]
    return sorted(rows, key=lambda r: r["submitted_at"], reverse=True)


def upload_submission_file(url, key, access_token, bucket, path, data):
    DB["files"][path] = data


def download_submission_file(url, key, access_token, bucket, path):
    if path not in DB["files"]:
        raise SupabaseError("Object not found", 404)
    return DB["files"][path]


def save_submission(url, key, access_token, assignment_id, student_id, file_path, file_name, comment):
    with LOCK:
        DB["submissions"][:] = [r for r in DB["submissions"] if not (
            r["assignment_id"] == n(assignment_id) and r["student_id"] == student_id)]
        row = {"assignment_id": n(assignment_id), "student_id": student_id,
               "file_path": file_path, "file_name": file_name, "comment": comment,
               "grade": None, "submitted_at": now_iso()}
        DB["submissions"].append(row)
    return {k: v for k, v in row.items() if k != "assignment_id"}


def save_grade(url, key, access_token, assignment_id, student_id, grade):
    for row in DB["submissions"]:
        if row["assignment_id"] == n(assignment_id) and row["student_id"] == student_id:
            if not _can_see_submission(uid(access_token), row) or row["student_id"] == uid(access_token):
                break
            row["grade"] = grade
            return {k: v for k, v in row.items() if k != "assignment_id"}
    raise SupabaseError("Only the course's teacher can grade this work.", 403, "42501")


# Course posts
def fetch_marks(url, key, access_token, assignment_id):
    return {s: m for (a, s), m in DB["marks"].items() if a == n(assignment_id)}


def save_mark(url, key, access_token, assignment_id, student_id, mark):
    if mark:
        DB["marks"][(n(assignment_id), student_id)] = mark
    else:
        DB["marks"].pop((n(assignment_id), student_id), None)


def fetch_posts(url, key, access_token, course_id=""):
    ids = visible_course_ids(uid(access_token))
    if course_id:
        ids = ids & {n(course_id)}
    rows = [{**r, "courses": {"title": course_title(r["course_id"])}}
            for r in DB["posts"] if r["course_id"] in ids]
    return sorted(rows, key=lambda r: r["created_at"], reverse=True)


def create_post(url, key, access_token, course_id, body):
    if not teaches(uid(access_token), course_id):
        raise denied()
    with LOCK:
        row = {"id": next_id("posts"), "course_id": n(course_id), "body": body,
               "created_at": now_iso()}
        DB["posts"].append(row)
    return {**row, "courses": {"title": course_title(course_id)}}


def delete_post(url, key, access_token, post_id):
    DB["posts"][:] = [r for r in DB["posts"] if r["id"] != n(post_id)]


# Study plans
def fetch_study_plans(url, key, access_token):
    user = uid(access_token)
    rows = [{**{k: v for k, v in r.items() if k != "user_id"},
             "courses": {"title": course_title(r["course_id"])} if r.get("course_id") else None}
            for r in DB["plans"] if r["user_id"] == user]
    return sorted(rows, key=lambda r: (str(r.get("due_date")), r["id"]))


def create_study_plan(url, key, access_token, row):
    with LOCK:
        stored = {**row, "id": next_id("plans"), "user_id": uid(access_token),
                  "created_at": now_iso()}
        DB["plans"].append(stored)
    out = {k: v for k, v in stored.items() if k != "user_id"}
    out["courses"] = {"title": course_title(row["course_id"])} if row.get("course_id") else None
    return out


def save_study_progress(url, key, access_token, plan_id, progress):
    for r in DB["plans"]:
        if r["id"] == n(plan_id):
            r["progress"] = progress


def save_study_materials(url, key, access_token, plan_id, materials):
    for r in DB["plans"]:
        if r["id"] == n(plan_id):
            r["materials"] = materials


def delete_study_plan(url, key, access_token, plan_id):
    DB["plans"][:] = [r for r in DB["plans"] if r["id"] != n(plan_id)]


# Class plans, copied to students on share
def fetch_class_plans(url, key, access_token, course_id=""):
    user = uid(access_token)
    rows = [dict(r) for r in DB["class_plans"] if teaches(user, r["course_id"])
            and (not course_id or n(r["course_id"]) == n(course_id))]
    return sorted(rows, key=lambda r: (str(r["due_date"]), r["id"]))


def _own_class_plan(token: str, plan_id) -> dict:
    row = next((r for r in DB["class_plans"] if r["id"] == n(plan_id)), None)
    if row is None or not teaches(uid(token), row["course_id"]):
        raise denied()
    return row


def create_class_plan(url, key, access_token, row):
    if not teaches(uid(access_token), row["course_id"]):
        raise denied()
    with LOCK:
        stored = {**row, "id": next_id("class_plans"), "shared_at": None, "created_at": now_iso()}
        DB["class_plans"].append(stored)
    return dict(stored)


def share_class_plan(url, key, access_token, plan_id):
    row = _own_class_plan(access_token, plan_id)
    if row["shared_at"]:
        return
    row["shared_at"] = now_iso()
    kept = {k: v for k, v in row.items() if k != "shared_at"}
    for course_id, student in sorted(DB["enrollments"]):
        if course_id == n(row["course_id"]):
            DB["plans"].append({**kept, "id": next_id("plans"), "user_id": student,
                                "class_plan_id": row["id"], "progress": {}})


def delete_class_plan(url, key, access_token, plan_id):
    DB["class_plans"].remove(_own_class_plan(access_token, plan_id))
    DB["plans"][:] = [r for r in DB["plans"] if r.get("class_plan_id") != n(plan_id)]


def fetch_class_plan_progress(url, key, access_token, plan_id):
    _own_class_plan(access_token, plan_id)
    return [{"student_id": r["user_id"], "username": DB["profiles"][r["user_id"]]["username"],
             "done": (r["progress"] or {}).get("done", [])}
            for r in DB["plans"] if r.get("class_plan_id") == n(plan_id)]


# Study sets
def set_row(set_id) -> dict | None:
    return next((r for r in DB["sets"] if r["id"] == n(set_id)), None)


def can_read_set(user: str, set_id) -> bool:
    row = set_row(set_id)
    if row is None:
        return False
    if row["owner_id"] == user:
        return True
    if any(l["set_id"] == row["id"] and enrolled(user, l["course_id"]) for l in DB["links"]):
        return True
    return any(a["set_id"] == row["id"] and enrolled(user, a["course_id"])
               and (a["student_ids"] is None or user in a["student_ids"])
               for a in DB["study_assignments"])


def owns_set(user: str, set_id) -> bool:
    row = set_row(set_id)
    return bool(row) and row["owner_id"] == user


def fetch_study_sets(url, key, access_token):
    user = uid(access_token)
    rows = []
    for row in DB["sets"]:
        if not can_read_set(user, row["id"]):
            continue
        count = sum(1 for i in DB["items"] if i["set_id"] == row["id"])
        links = [{"course_id": l["course_id"]} for l in DB["links"] if l["set_id"] == row["id"]]
        rows.append({**row, "study_items": [{"count": count}], "study_set_courses": links})
    return sorted(rows, key=lambda r: r["updated_at"], reverse=True)


def create_study_set(url, key, access_token, row):
    with LOCK:
        stored = {"description": "", "language": "", "source_kind": "manual", "source_name": "",
                  **row, "id": next_id("sets"), "owner_id": uid(access_token),
                  "created_at": now_iso(), "updated_at": now_iso()}
        DB["sets"].append(stored)
    return dict(stored)


def update_study_set(url, key, access_token, set_id, fields):
    row = set_row(set_id)
    if row is None or row["owner_id"] != uid(access_token):
        raise SupabaseError("Only the set's owner can change it.", 403, "42501")
    row.update(fields, updated_at=now_iso())
    return dict(row)


def delete_study_set(url, key, access_token, set_id):
    row = set_row(set_id)
    if row is None or row["owner_id"] != uid(access_token):
        raise SupabaseError("Only the set's owner can delete it.", 403, "42501")
    with LOCK:
        DB["sets"].remove(row)
        gone = {a["id"] for a in DB["study_assignments"] if a["set_id"] == row["id"]}
        for table in ("items", "links", "progress", "study_assignments", "tests", "attempts"):
            DB[table] = [r for r in DB[table] if r["set_id"] != row["id"]]
        DB["study_submissions"] = [r for r in DB["study_submissions"]
                                   if r["assignment_id"] not in gone]


def fetch_study_items(url, key, access_token, set_id):
    if not can_read_set(uid(access_token), set_id):
        return []
    rows = [dict(r) for r in DB["items"] if r["set_id"] == n(set_id)]
    return sorted(rows, key=lambda r: (r["position"], r["id"]))


def _touch(set_id) -> None:
    row = set_row(set_id)
    if row:
        row["updated_at"] = now_iso()


def create_study_items(url, key, access_token, rows):
    user = uid(access_token)
    made = []
    with LOCK:
        for row in rows:
            if not owns_set(user, row["set_id"]):
                raise denied()
            stored = {"answers": [], "distractors": [], "explanation": "", "topic": "",
                      "source_ref": "", "position": 0, **row, "id": next_id("items")}
            stored["set_id"] = n(stored["set_id"])
            DB["items"].append(stored)
            made.append(dict(stored))
            _touch(stored["set_id"])
    return made


def update_study_item(url, key, access_token, item_id, fields):
    row = next(r for r in DB["items"] if r["id"] == n(item_id))
    if not owns_set(uid(access_token), row["set_id"]):
        raise SupabaseError("Only the set's owner can edit its terms.", 403, "42501")
    row.update(fields)
    _touch(row["set_id"])
    return dict(row)


def delete_study_item(url, key, access_token, item_id):
    row = next((r for r in DB["items"] if r["id"] == n(item_id)), None)
    if row is None:
        return
    if not owns_set(uid(access_token), row["set_id"]):
        raise SupabaseError("Only the set's owner can delete its terms.", 403, "42501")
    DB["items"].remove(row)
    DB["progress"] = [r for r in DB["progress"] if r["item_id"] != row["id"]]


def publish_study_set(url, key, access_token, set_id, course_id):
    user = uid(access_token)
    if not (owns_set(user, set_id) and teaches(user, course_id)):
        raise denied()
    link = {"set_id": n(set_id), "course_id": n(course_id)}
    if link not in DB["links"]:
        DB["links"].append(link)


def unpublish_study_set(url, key, access_token, set_id, course_id):
    DB["links"] = [l for l in DB["links"]
                   if not (l["set_id"] == n(set_id) and l["course_id"] == n(course_id))]


# Progress, sessions and tests
def fetch_item_progress(url, key, access_token, user_id="", set_id=""):
    user = uid(access_token)
    rows = []
    for row in DB["progress"]:
        if user_id and row["user_id"] != user_id:
            continue
        if set_id and row["set_id"] != n(set_id):
            continue
        if row["user_id"] == user or owns_set(user, row["set_id"]):
            rows.append(dict(row))
    return rows


def save_item_progress(url, key, access_token, rows):
    user = uid(access_token)
    with LOCK:
        for row in rows:
            row = {**row, "user_id": user, "set_id": n(row["set_id"]), "item_id": n(row["item_id"])}
            DB["progress"] = [r for r in DB["progress"] if not (
                r["user_id"] == user and r["item_id"] == row["item_id"])] + [row]


def log_study_session(url, key, access_token, row):
    DB["sessions"].append({**row, "set_id": n(row.get("set_id")), "user_id": uid(access_token),
                           "started_at": now_iso()})


def fetch_study_sessions(url, key, access_token, user_id, since):
    start = datetime.fromisoformat(since.replace("Z", "+00:00"))
    rows = [dict(r) for r in DB["sessions"] if r["user_id"] == user_id
            and datetime.fromisoformat(r["started_at"]) >= start]
    return sorted(rows, key=lambda r: r["started_at"], reverse=True)


def create_practice_test(url, key, access_token, row):
    with LOCK:
        stored = {**row, "set_id": n(row["set_id"]), "id": next_id("tests"),
                  "user_id": uid(access_token), "created_at": now_iso()}
        DB["tests"].append(stored)
    return {k: stored[k] for k in ("id", "set_id", "title", "created_at") if k in stored}


def save_test_attempt(url, key, access_token, row):
    DB["attempts"].append({**row, "set_id": n(row["set_id"]), "user_id": uid(access_token),
                           "finished_at": now_iso()})


def fetch_test_attempts(url, key, access_token, set_id, user_id=""):
    user = uid(access_token)
    rows = [dict(r) for r in DB["attempts"] if r["set_id"] == n(set_id)
            and (not user_id or r["user_id"] == user_id)
            and (r["user_id"] == user or owns_set(user, r["set_id"]))]
    return sorted(rows, key=lambda r: r["finished_at"], reverse=True)


# Study assignments
def _study_assignment_out(row: dict) -> dict:
    s = set_row(row["set_id"])
    return {**row, "study_sets": {"title": s["title"] if s else ""},
            "courses": {"title": course_title(row["course_id"])}}


def fetch_study_assignments(url, key, access_token, set_id=""):
    user = uid(access_token)
    rows = []
    for row in DB["study_assignments"]:
        if set_id and row["set_id"] != n(set_id):
            continue
        mine = enrolled(user, row["course_id"]) and (
            row["student_ids"] is None or user in row["student_ids"])
        if teaches(user, row["course_id"]) or mine:
            rows.append(_study_assignment_out(row))
    return sorted(rows, key=lambda r: r["due_at"])


def create_study_assignment(url, key, access_token, row):
    if not teaches(uid(access_token), row["course_id"]):
        raise denied()
    with LOCK:
        stored = {"instructions": "", "student_ids": None, "modes": ["learn"], "min_score": 80,
                  **row, "id": next_id("study_assignments"), "created_at": now_iso()}
        stored["set_id"], stored["course_id"] = n(stored["set_id"]), n(stored["course_id"])
        DB["study_assignments"].append(stored)
    return _study_assignment_out(stored)


def delete_study_assignment(url, key, access_token, assignment_id):
    row = next((r for r in DB["study_assignments"] if r["id"] == n(assignment_id)), None)
    if row is None:
        return
    if not teaches(uid(access_token), row["course_id"]):
        raise denied()
    DB["study_assignments"].remove(row)
    DB["study_submissions"] = [r for r in DB["study_submissions"]
                               if r["assignment_id"] != row["id"]]


def fetch_study_submissions(url, key, access_token, assignment_id=""):
    user = uid(access_token)
    rows = []
    for row in DB["study_submissions"]:
        if assignment_id and row["assignment_id"] != n(assignment_id):
            continue
        a = next((x for x in DB["study_assignments"] if x["id"] == row["assignment_id"]), None)
        if row["student_id"] == user or (a and teaches(user, a["course_id"])):
            rows.append(dict(row))
    return rows


# Work out assignment status
def submission_for(assignment: dict, student: str) -> dict:
    items = [i for i in DB["items"] if i["set_id"] == assignment["set_id"]]
    mine = {r["item_id"]: r for r in DB["progress"]
            if r["user_id"] == student and r["set_id"] == assignment["set_id"]}
    reviewed = sum(1 for i in items if (mine.get(i["id"]) or {}).get("reps", 0) > 0)
    mastered = sum(1 for i in items if (mine.get(i["id"]) or {}).get("mastery", 0) >= 3)
    scores = [float(t["score"]) for t in DB["attempts"]
              if t["user_id"] == student and t["set_id"] == assignment["set_id"]
              and t["finished_at"] >= assignment["created_at"]]
    best = max(scores) if scores else None
    modes = assignment["modes"]
    done = bool(items) and (
        ("flashcards" not in modes or reviewed >= len(items))
        and ("learn" not in modes or mastered >= len(items))
        and ("test" not in modes or (best is not None and best >= assignment["min_score"])))
    touched = bool(mine) or best is not None
    old = next((r for r in DB["study_submissions"] if r["assignment_id"] == assignment["id"]
                and r["student_id"] == student), None)
    completed = (old or {}).get("completed_at") or (now_iso() if done else None)
    return {"assignment_id": assignment["id"], "student_id": student,
            "status": "complete" if done else ("in_progress" if touched else "not_started"),
            "reviewed": reviewed, "mastered": mastered, "total": len(items),
            "best_score": best, "completed_at": completed if done else None,
            "updated_at": now_iso()}


def sync_study_assignment(url, key, access_token, assignment_id):
    user = uid(access_token)
    a = next((x for x in DB["study_assignments"] if x["id"] == n(assignment_id)), None)
    if a is None or not enrolled(user, a["course_id"]):
        raise SupabaseError("study_assignment_not_found", 400, "P0001")
    row = submission_for(a, user)
    with LOCK:
        DB["study_submissions"] = [r for r in DB["study_submissions"] if not (
            r["assignment_id"] == a["id"] and r["student_id"] == user)] + [row]
    return dict(row)
