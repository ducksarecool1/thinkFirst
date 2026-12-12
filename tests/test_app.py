import io
import json
import sys
import tempfile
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
from app.widgets import ui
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


POST_ROWS: list[dict] = []
GRADES_SAVED: list[tuple] = []


def fake_fetch_enrollments(url, key, access_token):
    owned = {row["id"] for row in COURSE_ROWS.get(access_token, [])}
    return [{"course_id": c, "student_id": s} for c, s in sorted(ENROLLMENTS) if c in owned]


def fake_fetch_posts(url, key, access_token):
    titles = _visible_course_titles(access_token)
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


def run_now(work, on_done):
    try:
        result = work()
    except SupabaseError as exc:
        on_done(None, exc)
        return
    on_done(result, None)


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
        STORED_FILES.clear()
        POST_ROWS.clear()
        GRADES_SAVED.clear()

        patches = [
            mock.patch.object(config, "SESSION_FILE", self.session_file),
            mock.patch.object(config, "SETTINGS_FILE", Path(temp_dir.name) / "settings.json"),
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
        # settings.current was read at import from this machine's real settings file. Start
        # every test from the defaults instead (SETTINGS_FILE now points at an empty folder)
        defaults = mock.patch.object(settings, "current", settings.load())
        defaults.start()
        self.addCleanup(defaults.stop)

        self.app = Application()
        self.app.withdraw()
        self.app.run_in_background = run_now

    def tearDown(self) -> None:
        self.app.destroy()

    def _login(self, role: str, email: str, password: str, remember: bool = False):
        home = self.app.views["HomeView"]
        (home.teacher_btn if role == "teacher" else home.student_btn).invoke()
        home.email_var.set(email)
        home.password_var.set(password)
        home.remember_var.set(remember)
        home.login_btn.invoke()
        return home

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
        home = self._login("student", "student@example.com", "testpass")

        self.assertEqual(self.app.current_user, "testuser")
        self.assertEqual(self.app.session["user"]["id"], "student-id")
        self.assertEqual(self.app.current_view, "DashboardView")
        self.assertEqual(home.password_var.get(), "")
        dashboard = self.app.views["DashboardView"]
        self.assertEqual(self.app.account_label.cget("text"), "Signed in as testuser")
        self.assertEqual(dashboard.courses_message.cget("text"), "")
        titles = [b.cget("text") for b in dashboard.courses_frame.winfo_children()]
        self.assertEqual(titles, [row["title"] for row in OTHER_TEACHER_COURSES])

    def test_teacher_login(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")

        self.assertEqual(self.app.current_user, "testteacher")
        self.assertEqual(self.app.current_view, "TeacherDashboardView")
        self.assertEqual(
            self.app.account_label.cget("text"),
            "Signed in as testteacher",
        )

    def test_debug_teacher_login_skips_supabase(self) -> None:
        with mock.patch.object(config, "DEBUG_LOGIN", True),                 mock.patch("app.views.home_view.sign_in") as sign_in:
            self._login("student", "testteach", "testteach")

        sign_in.assert_not_called()
        self.assertEqual(self.app.current_user, "testteach")
        self.assertEqual(self.app.current_view, "TeacherDashboardView")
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

        self.assertEqual(self.app.current_view, "TeacherDashboardView")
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
        offline = SupabaseError("Could not reach Supabase. Check your internet connection.")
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

        self.assertEqual(self.app.current_view, "DashboardView")
        self.assertEqual(self.app.current_user, "testuser")

    def test_teacher_sign_up_opens_teacher_dashboard(self) -> None:
        self._sign_up("teacher", "newteacher", "new@example.com", "secret1", "secret1")

        self.assertEqual(self.app.current_user, "newteacher")
        self.assertEqual(self.app.session["user"]["id"], "new-newteacher")
        self.assertEqual(self.app.current_view, "TeacherDashboardView")

    def test_student_sign_up_opens_student_dashboard(self) -> None:
        self._sign_up("student", "newstudent", "kid@example.com", "secret1", "secret1")

        self.assertEqual(self.app.current_user, "newstudent")
        self.assertEqual(self.app.current_view, "DashboardView")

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
        self.assertEqual(self.app.current_view, "TeacherDashboardView")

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
        self.assertEqual(self.app.current_view, "DashboardView")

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
        self.assertEqual(self.app.current_view, "DashboardView")

    def test_sign_up_password_mismatch_rejected(self) -> None:
        with mock.patch("app.views.signup_view.sign_up") as sign_up:
            signup = self._sign_up("student", "x", "x@example.com", "secret1", "secret2")

        sign_up.assert_not_called()
        self.assertEqual(signup.feedback_label.cget("text"), "Passwords do not match.")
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
        self.assertFalse(self.app.views["CourseView"].add_students_btn.grid_info())

    def test_course_view_places_materials_in_bordered_contrast_bar(self) -> None:
        course_view = self.app.views["CourseView"]

        self.assertIs(course_view.materials_label.master, course_view.contrast_box)
        self.assertIs(course_view.folder_list.master, course_view.contrast_box)
        self.assertIs(course_view.folder_controls.master, course_view.contrast_box)
        self.assertEqual(course_view.contrast_box.place_info(), {})

        for panel in (course_view.left_contrast_box, course_view.contrast_box):
            self.assertIsNotNone(getattr(panel, "_sketch", None))
            self.assertEqual(panel.cget("border_color"), config.COLOR_BORDER)

        left_grid = course_view.left_contrast_box.grid_info()
        materials_grid = course_view.contrast_box.grid_info()
        self.assertEqual(int(left_grid["row"]), 2)
        self.assertEqual(int(left_grid["column"]), 0)
        self.assertEqual(int(materials_grid["row"]), 2)
        self.assertEqual(int(materials_grid["column"]), 1)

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
        self.assertEqual(course_view.folder_target_label.cget("text"), "Adds to Materials")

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
        self.assertIn("has not passed", form.feedback_label.cget("text"))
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
        self.assertEqual(page.panel_message.cget("text"), "1 of 2 students submitted, 0 late. No grades yet")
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

        texts = [w.cget("text") for w in self.app.views["AssignmentView"].dropbox_list.winfo_children()
                 if isinstance(w, ctk.CTkLabel)]
        self.assertTrue(any(t.endswith("LATE") for t in texts))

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

    def test_grade_helpers_and_summary(self) -> None:
        from app.assignments import Assignment, Submission, format_grade, grade_summary, parse_grade
        due = datetime.now(timezone.utc)
        assignment = Assignment(title="Lab", due_at=due, points=50)
        self.assertEqual(parse_grade("42.5", 50), 42.5)
        self.assertIsNone(parse_grade("51", 50))
        self.assertIsNone(parse_grade("abc", 50))
        self.assertEqual(format_grade(40, 50), "40/50 (80.0%)")
        subs = [Submission("a", due, grade=40), Submission("b", due, grade=30), Submission("c", due)]
        self.assertIn("Graded 2 of 3, average 35/50 (70.0%)", grade_summary(subs, assignment))
        self.assertEqual(Submission("a", due).status(assignment), "On time")

    def test_save_grade_patches_submission(self) -> None:
        with mock.patch.object(supabase_client, "_request", return_value=[{"grade": 9}]) as req:
            supabase_client.save_grade("https://x.supabase.co", "key", "tok", "3", "stu", 9)
        self.assertEqual(req.call_args.args[2], "PATCH")
        self.assertEqual(req.call_args.kwargs["body"], {"grade": 9})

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

        dashboard.tab_bar.select(2)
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
        dashboard.tab_bar.select(2)
        book = dashboard.gradebook

        self.assertEqual([r.title for r in book.rows], ["testuser", "zoe"])
        self.assertEqual(book.cell_text(0, 0), "✓")
        self.assertEqual(book.cell_text(1, 0), "M")
        self.assertIn("1 waiting for a score", dashboard.grades_summary.cget("text"))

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
        dashboard.tab_bar.select(2)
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
            self.assertEqual(saved, {"animations": False, "squiggles": False, "walkthrough": False})
            self.assertFalse(self.app.menu_bar.choices["squiggles"].get())

            self.app.set_setting("walkthrough", True)
            self.assertTrue(self.app.views["HomeView"].walkthrough_var.get())
            self.assertTrue(self.app.coach.active)
            self.app.coach.turn_off()
            self.assertFalse(settings.current.walkthrough)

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
        # animations off, so the knob lands straight away instead of sliding over frames
        with mock.patch.object(settings, "current", settings.Settings(animations=False)):
            switch = self.app.views["HomeView"].walkthrough_switch
            self.assertIsInstance(switch, SketchSwitch)
            switch.toggle()
            self.assertTrue(settings.current.walkthrough)
            self.assertEqual(switch.progress, 1.0)

            self.app.set_setting("walkthrough", False)  # the View menu does this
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

            # the next screen has its own tour
            home.student_btn.invoke()
            self.assertEqual(coach.key, "HomeView:login")
            self.assertIs(coach.target(), home.email_entry)
            coach.next()
            coach.next()
            coach.back()
            self.assertEqual(coach.step_title, "Password")
            coach.skip()
            self.assertFalse(coach.active)

            # once seen, a screen's tour stays away, until the walkthrough is switched back on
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
        self.assertIn(course_view.contrast_box, targets)
        self.assertNotIn(course_view.add_students_btn, targets)  # teacher only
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

        # picking its own day lists it at the top instead, so it leaves Coming up
        due = datetime.fromisoformat(row["due_at"]).astimezone().date()
        dashboard.side_calendar.select(due, notify=True)
        self.assertIn("Sketch", _label_texts(dashboard.day_list))
        self.assertEqual(dashboard.upcoming_heading.winfo_manager(), "")

    def test_course_page_sums_up_the_course(self) -> None:
        course_view = self._open_teacher_course()
        self.assertEqual(course_view.stats_label.cget("text"), "0 assignments  ·  0 folders")
        self.assertEqual(course_view.image_label.cget("text"), "C")
        self._add_folder(course_view, "Week 1")
        self.assertEqual(course_view.stats_label.cget("text"), "0 assignments  ·  1 folder")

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
        day_texts = [w.cget("text") for row in page.day_list.winfo_children()
                     for w in row.winfo_children() if isinstance(w, ctk.CTkButton)]
        self.assertTrue(any("Art: Sketch" in t for t in day_texts))
        self.assertTrue(any("Biology: Leaf study" in t for t in day_texts))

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


class TestConfig(unittest.TestCase):
    def test_read_env_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text('# comment\nSUPABASE_URL="https://x.supabase.co"\n\nBROKEN\n', encoding="utf-8")
            self.assertEqual(config.read_env_file(path), {"SUPABASE_URL": "https://x.supabase.co"})

    def test_missing_env_file_is_empty(self) -> None:
        self.assertEqual(config.read_env_file(Path("does-not-exist.env")), {})


def _label_texts(widget) -> list[str]:
    """Text of every CTkLabel inside a widget, however deep"""
    found, stack = [], [widget]
    while stack:
        current = stack.pop()
        stack.extend(current.winfo_children())
        if isinstance(current, ctk.CTkLabel):
            found.append(current.cget("text"))
    return found


if __name__ == "__main__":
    unittest.main()
