import tkinter as tk
from tkinter import ttk

from app import config
from app.services import SupabaseError, fetch_profile, sign_in
from app.views.base_view import BaseView

ROLE_VIEWS = {
    "student": "DashboardView",
    "teacher": "TeacherDashboardView",
}


class HomeView(BaseView):
    def build(self) -> None:
        header = ttk.Frame(self)
        header.pack(fill="x", pady=(0, config.PADDING))

        ttk.Label(header, text=config.APP_NAME, style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Welcome! Login.",
            font=config.FONT_BODY,
        ).pack(anchor="w", pady=(4, 0))

        ttk.Separator(self, orient="horizontal").pack(fill="x", pady=(0, config.PADDING))

        self.role = "student"

        role_bar = ttk.Frame(self)
        role_bar.pack(fill="x", pady=(0, 8))
        self.student_btn = ttk.Button(
            role_bar, text="Student", command=lambda: self._set_role("student")
        )
        self.student_btn.pack(side="left", padx=(0, 8))
        self.teacher_btn = ttk.Button(
            role_bar, text="Teacher", command=lambda: self._set_role("teacher")
        )
        self.teacher_btn.pack(side="left")

        self.mode_label = ttk.Label(
            self, text="Sign in as student", font=config.FONT_BODY
        )
        self.mode_label.pack(anchor="w", pady=(0, 8))

        form = ttk.Frame(self)
        form.pack(fill="x", pady=(0, config.PADDING))
        form.columnconfigure(1, weight=1)

        ttk.Label(form, text="Email:", font=config.FONT_BODY).grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.email_var = tk.StringVar()
        self.email_entry = ttk.Entry(form, textvariable=self.email_var)
        self.email_entry.grid(row=0, column=1, sticky="ew", pady=(0, 8))
        self.email_entry.bind("<Return>", lambda _e: self.password_entry.focus_set())

        ttk.Label(form, text="Password:", font=config.FONT_BODY).grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.password_var = tk.StringVar()
        self.password_entry = ttk.Entry(form, textvariable=self.password_var, show="*")
        self.password_entry.grid(row=1, column=1, sticky="ew", pady=(0, 8))
        self.password_entry.bind("<Return>", lambda _e: self._on_login())

        buttons = ttk.Frame(form)
        buttons.grid(row=2, column=1, sticky="e")
        self.signup_btn = ttk.Button(
            buttons, text="Create account", command=lambda: self.app.show_view("SignUpView")
        )
        self.signup_btn.pack(side="left", padx=(0, 8))
        self.login_btn = ttk.Button(buttons, text="Login", command=self._on_login)
        self.login_btn.pack(side="left")

        self.feedback_label = ttk.Label(self, text="", font=config.FONT_BODY)
        self.feedback_label.pack(anchor="w", pady=(config.PADDING, 0))

    def _set_role(self, role: str) -> None:
        self.role = role
        self.mode_label.config(text=f"Sign in as {role}")
        self.feedback_label.config(text="")
        self.app.set_status(f"Sign in as {role}")

    def on_show(self) -> None:
        self.app.set_status(f"Sign in as {self.role}")
        self.email_entry.focus_set()

    def _on_login(self) -> None:
        # Enter in the password field can fire while a sign-in is already running
        if self.login_btn.instate(["disabled"]):
            return

        email = self.email_var.get().strip()
        password = self.password_var.get()
        if not email or not password:
            self.feedback_label.config(text="Enter both email and password.")
            self.app.set_status("Login failed")
            return

        role = self.role
        self.login_btn.state(["disabled"])
        self.feedback_label.config(text="")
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
        self.login_btn.state(["!disabled"])
        self.password_var.set("")

        if error is not None and error.code == "email_not_confirmed":
            self.app.views["VerifyEmailView"].open_for(
                email,
                "Confirm your email before logging in. "
                "Use the code from the email, or send a new one.",
            )
            return
        if error is not None:
            self._show_login_error(_login_error_text(error))
            return

        if result is None:
            self._show_login_error("Login failed.")
            return

        session, profile = result
        if profile["role"] != role:
            self._show_login_error(f"This account is not a {role} account.")
            return

        self.app.session = session
        self.app.current_user = profile["username"]
        self.app.show_view(ROLE_VIEWS[role])

    def _show_login_error(self, text: str) -> None:
        self.feedback_label.config(text=text)
        self.app.set_status("Login failed")


def _sign_in_with_profile(email: str, password: str) -> tuple[dict, dict]:
    session = sign_in(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, email, password)
    profile = fetch_profile(
        config.SUPABASE_URL,
        config.SUPABASE_ANON_KEY,
        session["access_token"],
        session["user"]["id"],
    )
    return session, profile


def _login_error_text(error: SupabaseError) -> str:
    if error.code == "invalid_credentials":
        return "Invalid email or password."
    return str(error)
