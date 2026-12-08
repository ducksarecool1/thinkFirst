import tkinter as tk

import customtkinter as ctk

from app import config, saved_session
from app.services import SupabaseError, fetch_profile, refresh_session, sign_in
from app.views.base_view import BaseView
from app.widgets import ui

ROLE_VIEWS = {
    "student": "DashboardView",
    "teacher": "TeacherDashboardView",
}
# Offline teacher login for debugging the UI without a Supabase account, only with DEBUG_LOGIN
DEBUG_TEACHER_LOGIN = ("testteach", "testteach")
# Its token is not a real JWT, so views check "offline" and never send it to Supabase
DEBUG_TEACHER_SESSION = {
    "access_token": "debug-testteach", "user": {"id": "debug-testteach"}, "offline": True,
}
DEBUG_TEACHER_PROFILE = {"username": "testteach", "role": "teacher"}


class HomeView(BaseView):
    def build(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, config.PADDING))

        ui.title_label(header, config.APP_NAME).pack(anchor="w")
        ui.body_label(header, "Welcome! Login.").pack(anchor="w", pady=(4, 0))

        ui.separator(self).pack(fill="x", pady=(0, config.PADDING))

        self.role = "student"

        role_bar = ctk.CTkFrame(self, fg_color="transparent")
        role_bar.pack(fill="x", pady=(0, 8))
        self.student_btn = ui.secondary_button(
            role_bar, "Student", lambda: self._set_role("student")
        )
        self.student_btn.pack(side="left", padx=(0, 8))
        self.teacher_btn = ui.secondary_button(
            role_bar, "Teacher", lambda: self._set_role("teacher")
        )
        self.teacher_btn.pack(side="left")

        self.mode_label = ui.body_label(self, "Sign in as student")
        self.mode_label.pack(anchor="w", pady=(0, 8))

        form = ctk.CTkFrame(self, fg_color="transparent")
        form.pack(fill="x", pady=(0, config.PADDING))
        form.columnconfigure(1, weight=1)

        ui.body_label(form, "Email:").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8))
        self.email_var = tk.StringVar()
        self.email_entry = ui.entry(form, self.email_var)
        self.email_entry.grid(row=0, column=1, sticky="ew", pady=(0, 8))
        self.email_entry.bind("<Return>", lambda _e: self.password_entry.focus_set())

        ui.body_label(form, "Password:").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.password_var = tk.StringVar()
        self.password_entry = ui.entry(form, self.password_var, show="*")
        self.password_entry.grid(row=1, column=1, sticky="ew", pady=(0, 8))
        self.password_entry.bind("<Return>", lambda _e: self._on_login())

        # Off by default because students may share school computers
        self.remember_var = tk.BooleanVar(value=False)
        self.remember_box = ctk.CTkCheckBox(
            form, text="Keep me signed in", variable=self.remember_var,
            font=config.FONT_BODY, text_color=config.COLOR_TEXT,
        )
        self.remember_box.grid(row=2, column=1, sticky="w", pady=(0, 8))

        buttons = ctk.CTkFrame(form, fg_color="transparent")
        buttons.grid(row=3, column=1, sticky="e")
        self.signup_btn = ui.secondary_button(
            buttons, "Create account", lambda: self.app.show_view("SignUpView")
        )
        self.signup_btn.pack(side="left", padx=(0, 8))
        self.login_btn = ui.primary_button(buttons, "Login", self._on_login)
        self.login_btn.pack(side="left")

        self.feedback_label = ui.body_label(self)
        self.feedback_label.pack(anchor="w", pady=(config.PADDING, 0))

    def _set_role(self, role: str) -> None:
        self.role = role
        self.mode_label.configure(text=f"Sign in as {role}")
        self.feedback_label.configure(text="")
        self.app.set_status(f"Sign in as {role}")

    def on_show(self) -> None:
        self.app.set_status(f"Sign in as {self.role}")
        ui.clear_invalid(self.email_entry, self.password_entry)
        self.email_entry.focus_set()

    def restore_saved_session(self) -> None:
        """Sign back in with the token saved by "Keep me signed in", if there is one"""
        token = saved_session.load()
        if token is None:
            return
        ui.set_enabled(self.login_btn, False)
        self.app.set_status("Signing you back in...")
        self.app.run_in_background(lambda: _restore_with_profile(token), self._on_restore_done)

    def _on_restore_done(self, result: tuple[dict, dict] | None, error: SupabaseError | None) -> None:
        ui.set_enabled(self.login_btn, True)
        if error is not None:
            # Supabase answered, so the token is spent or revoked. Without an answer the
            # network may be down, and the token is kept for the next start
            if error.status is not None:
                saved_session.clear()
                self._show_login_error("Your saved sign-in has expired. Log in again.")
            else:
                self._show_login_error(str(error))
            return
        # The user may have gone to the sign-up page while this ran
        if result is None or self.app.current_view != "HomeView":
            return

        session, profile = result
        saved_session.save(session)
        self._enter(session, profile)

    def _on_login(self) -> None:
        # Enter in the password field can fire while a sign-in is already running
        if ui.is_disabled(self.login_btn):
            return

        ui.clear_invalid(self.email_entry, self.password_entry)
        email = self.email_var.get().strip()
        password = self.password_var.get()
        if not email or not password:
            empty = [field for field, value in
                     ((self.email_entry, email), (self.password_entry, password)) if not value]
            self._show_login_error("Enter both email and password.", *empty)
            return

        if config.DEBUG_LOGIN and (email, password) == DEBUG_TEACHER_LOGIN:
            self.password_var.set("")
            self._enter(dict(DEBUG_TEACHER_SESSION), dict(DEBUG_TEACHER_PROFILE))
            return

        role = self.role
        ui.set_enabled(self.login_btn, False)
        self.feedback_label.configure(text="")
        self.app.set_status("Signing in...")
        self.app.run_in_background(
            lambda: _sign_in_with_profile(email, password),
            lambda result, error: self._on_login_done(email, role, result, error),
        )

    def _on_login_done(
        self,
        email: str,
        role: str,
        result: tuple[dict, dict] | None,
        error: SupabaseError | None,
    ) -> None:
        ui.set_enabled(self.login_btn, True)
        self.password_var.set("")

        if error is not None and error.code == "email_not_confirmed":
            self.app.views["VerifyEmailView"].open_for(
                email,
                "Confirm your email before logging in. "
                "Use the code from the email, or send a new one.",
            )
            return
        if error is not None and error.code == "invalid_credentials":
            # Supabase does not say which one is wrong, so both are marked
            self._show_login_error(
                "Invalid email or password.", self.email_entry, self.password_entry
            )
            return
        if error is not None:
            self._show_login_error(str(error))
            return

        if result is None:
            self._show_login_error("Login failed.")
            return

        session, profile = result
        if profile["role"] != role:
            self._show_login_error(f"This account is not a {role} account.")
            return

        if self.remember_var.get():
            saved_session.save(session)
        else:
            saved_session.clear()
        self._enter(session, profile)

    def _enter(self, session: dict, profile: dict) -> None:
        self.feedback_label.configure(text="")
        self.app.session = session
        self.app.current_user = profile["username"]
        self.app.show_view(ROLE_VIEWS[profile["role"]])

    def _show_login_error(self, text: str, *fields) -> None:
        self.feedback_label.configure(text=text)
        self.app.set_status("Login failed")
        ui.mark_invalid(*fields)


def _sign_in_with_profile(email: str, password: str) -> tuple[dict, dict]:
    session = sign_in(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, email, password)
    profile = fetch_profile(
        config.SUPABASE_URL,
        config.SUPABASE_ANON_KEY,
        session["access_token"],
        session["user"]["id"],
    )
    return session, profile


def _restore_with_profile(refresh_token: str) -> tuple[dict, dict]:
    session = refresh_session(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, refresh_token)
    profile = fetch_profile(
        config.SUPABASE_URL,
        config.SUPABASE_ANON_KEY,
        session["access_token"],
        session["user"]["id"],
    )
    return session, profile
