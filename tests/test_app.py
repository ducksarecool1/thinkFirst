import io
import json
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from app import config
from app.application import Application
from app.services import SupabaseError, supabase_client

ACCOUNTS = {
    "student@example.com": ("testpass", "student-id", {"username": "testuser", "role": "student"}),
    "teacher@example.com": ("teacherpass", "teacher-id", {"username": "testteacher", "role": "teacher"}),
}
COURSES = [{"id": 1, "title": "Algebra"}, {"id": 2, "title": "Biology"}]
PENDING_CODES: dict[str, str] = {}


def fake_sign_in(url, key, email, password):
    account = ACCOUNTS.get(email)
    if account is None or account[0] != password:
        raise SupabaseError("Invalid login credentials", 400, "invalid_credentials")
    if email in PENDING_CODES:
        raise SupabaseError("Email not confirmed", 400, "email_not_confirmed")
    return {"access_token": f"token-{account[1]}", "user": {"id": account[1]}}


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


def fake_verify_signup_code(url, key, email, code):
    if PENDING_CODES.get(email) != code:
        raise SupabaseError("Token has expired or is invalid", 403, "otp_expired")
    del PENDING_CODES[email]
    user_id = ACCOUNTS[email][1]
    return {"access_token": f"token-{user_id}", "user": {"id": user_id}}


def fake_resend_signup_code(url, key, email):
    PENDING_CODES[email] = "654321"


def run_now(work, on_done):
    try:
        result = work()
    except SupabaseError as exc:
        on_done(None, exc)
        return
    on_done(result, None)


class TestApplication(unittest.TestCase):
    def setUp(self) -> None:
        patches = [
            mock.patch("app.views.home_view.sign_in", fake_sign_in),
            mock.patch("app.views.home_view.fetch_profile", fake_fetch_profile),
            mock.patch("app.views.signup_view.sign_up", fake_sign_up),
            mock.patch("app.views.signup_view.fetch_profile", fake_fetch_profile),
            mock.patch("app.views.verify_email_view.verify_signup_code", fake_verify_signup_code),
            mock.patch("app.views.verify_email_view.resend_signup_code", fake_resend_signup_code),
            mock.patch("app.views.verify_email_view.fetch_profile", fake_fetch_profile),
            mock.patch("app.views.dashboard_view_student.fetch_courses", return_value=COURSES),
            mock.patch.dict(ACCOUNTS),
            mock.patch.dict(PENDING_CODES, clear=True),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

        self.app = Application()
        self.app.withdraw()
        self.app.run_in_background = run_now

    def tearDown(self) -> None:
        self.app.destroy()

    def _login(self, role: str, email: str, password: str):
        home = self.app.views["HomeView"]
        (home.teacher_btn if role == "teacher" else home.student_btn).invoke()
        home.email_var.set(email)
        home.password_var.set(password)
        home.login_btn.invoke()
        return home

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
        self.assertEqual(home.mode_label.cget("text"), "Sign in as student")

    def test_student_login_shows_courses(self) -> None:
        home = self._login("student", "student@example.com", "testpass")

        self.assertEqual(self.app.current_user, "testuser")
        self.assertEqual(self.app.session["user"]["id"], "student-id")
        self.assertEqual(self.app.current_view, "DashboardView")
        self.assertEqual(home.password_var.get(), "")
        dashboard = self.app.views["DashboardView"]
        self.assertEqual(dashboard.welcome_label.cget("text"), "Signed in as testuser")
        titles = [b.cget("text") for b in dashboard.courses_frame.winfo_children()]
        self.assertEqual(titles, ["Algebra", "Biology"])

    def test_teacher_login(self) -> None:
        self._login("teacher", "teacher@example.com", "teacherpass")

        self.assertEqual(self.app.current_user, "testteacher")
        self.assertEqual(self.app.current_view, "TeacherDashboardView")
        self.assertEqual(
            self.app.views["TeacherDashboardView"].welcome_label.cget("text"),
            "Signed in as testteacher",
        )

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
        self.assertTrue(home.login_btn.instate(["!disabled"]))

    def test_empty_fields_rejected(self) -> None:
        home = self._login("student", "", "")
        self.assertEqual(home.feedback_label.cget("text"), "Enter both email and password.")

    def test_logout_clears_session(self) -> None:
        self._login("student", "student@example.com", "testpass")
        self.app.log_out()

        self.assertIsNone(self.app.current_user)
        self.assertIsNone(self.app.session)
        self.assertEqual(self.app.current_view, "HomeView")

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
        self.assertTrue(verify.confirm_btn.instate(["!disabled"]))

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
        self.assertTrue(verify.resend_btn.instate(["!disabled"]))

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

    def test_sign_up_existing_email_rejected(self) -> None:
        signup = self._sign_up("student", "dup", "student@example.com", "secret1", "secret1")

        self.assertIsNone(self.app.session)
        self.assertEqual(
            signup.feedback_label.cget("text"), "An account with this email already exists."
        )
        self.assertTrue(signup.submit_btn.instate(["!disabled"]))

    def test_course_load_failure_shown(self) -> None:
        with mock.patch(
            "app.views.dashboard_view_student.fetch_courses",
            side_effect=SupabaseError("Could not reach Supabase. Check your internet connection."),
        ):
            self._login("student", "student@example.com", "testpass")

        dashboard = self.app.views["DashboardView"]
        self.assertIn("Could not reach Supabase", dashboard.courses_status_label.cget("text"))
        self.assertEqual(dashboard.courses_frame.winfo_children(), [])

    def test_late_course_results_ignored_after_logout(self) -> None:
        pending = []
        self.app.run_in_background = lambda work, on_done: pending.append((work, on_done))
        self._login("student", "student@example.com", "testpass")
        _work, on_login_done = pending.pop()
        on_login_done(
            ({"access_token": "t", "user": {"id": "student-id"}}, ACCOUNTS["student@example.com"][2]),
            None,
        )
        _work, on_courses_done = pending.pop()

        self.app.log_out()
        on_courses_done(COURSES, None)

        dashboard = self.app.views["DashboardView"]
        self.assertEqual(dashboard.courses_frame.winfo_children(), [])

    def test_run_in_background_delivers_on_tk_thread(self) -> None:
        app = Application()
        app.withdraw()
        self.addCleanup(app.destroy)
        results = []
        app.run_in_background(lambda: 42, lambda result, error: results.append((result, error)))

        deadline = time.monotonic() + 5
        while not results and time.monotonic() < deadline:
            app.update()
        self.assertEqual(results, [(42, None)])


class TestSupabaseClient(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
