import tkinter as tk

import customtkinter as ctk

from app import config
from app.services import SupabaseError, fetch_profile, sign_up, username_taken
from app.views.base_view import BaseView
from app.views.home_view import ROLE_VIEWS
from app.widgets import ui

MIN_PASSWORD_LENGTH = 6
FORM_WIDTH = 500


class SignUpView(BaseView):
    def build(self) -> None:
        ui.title_label(self, "Create an Account", font=config.FONT_DISPLAY, align="center").pack(
            pady=(0, 8)
        )

        card = ui.panel(self, width=FORM_WIDTH)
        card.pack()
        form = ctk.CTkFrame(card, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=40, pady=(20, 22))
        form.columnconfigure((0, 1), weight=1, uniform="half")

        self.role_var = tk.StringVar(value="student")
        role_bar = ctk.CTkFrame(form, fg_color="transparent")
        role_bar.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        self.student_radio = ui.radio(role_bar, "I\u2019m a student", "student", self.role_var)
        self.student_radio.pack(side="left", padx=(0, 18))
        self.teacher_radio = ui.radio(role_bar, "I\u2019m a teacher", "teacher", self.role_var)
        self.teacher_radio.pack(side="left")

        self.username_var = tk.StringVar()
        self.email_var = tk.StringVar()
        self.password_var = tk.StringVar()
        self.confirm_var = tk.StringVar()
        fields = [
            ("Username", self.username_var, "", 1, 0, 2),
            ("Email", self.email_var, "", 3, 0, 2),
            ("Password", self.password_var, "*", 5, 0, 1),
            ("Confirm password", self.confirm_var, "*", 5, 1, 1),
        ]
        self.entries: list[ctk.CTkEntry] = []
        for label, var, show, row, column, span in fields:
            gap = (0, 10) if column == 0 and span == 1 else (0, 0)
            ui.body_label(form, label, font=config.FONT_HEADING).grid(
                row=row, column=column, columnspan=span, sticky="w", padx=gap
            )
            field = ui.entry(form, var, show=show)
            field.grid(row=row + 1, column=column, columnspan=span, sticky="ew", padx=gap,
                       pady=(2, 10))
            self.entries.append(field)
        self.fields: dict[str, ctk.CTkEntry] = dict(zip(("username", "email", "password", "confirm"), self.entries))

        for field, next_field in zip(self.entries, self.entries[1:]):
            field.bind("<Return>", lambda _e, nxt=next_field: nxt.focus_set())
        self.entries[-1].bind("<Return>", lambda _e: self._on_submit())

        buttons = ctk.CTkFrame(form, fg_color="transparent")
        buttons.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.submit_btn = ui.primary_button(buttons, "Create account", self._on_submit)
        self.submit_btn.pack(side="right")
        self.back_btn = ui.link_button(
            buttons, "Back to sign in", lambda: self.app.show_view("HomeView")
        )
        self.back_btn.pack(side="left")

        self.feedback_label = ui.error_label(self)
        self.feedback_label.pack(pady=(10, 0))

    def on_show(self) -> None:
        self.feedback_label.configure(text="")
        self.app.set_status("Create an account")
        ui.clear_invalid(*self.entries)
        self.entries[0].focus_set()

    def _on_submit(self) -> None:
        if ui.is_disabled(self.submit_btn):
            return

        username = self.username_var.get().strip()
        email = self.email_var.get().strip()
        password = self.password_var.get()
        role = self.role_var.get()

        ui.clear_invalid(*self.entries)
        problem = _form_problem(username, email, password, self.confirm_var.get())
        if problem:
            self._show_error(*problem)
            return

        ui.set_enabled(self.submit_btn, False)
        self.feedback_label.configure(text="")
        self.app.set_status("Creating account...")
        self.app.run_in_background(
            lambda: _sign_up_with_profile(email, password, username, role),
            lambda result, error: self._on_submit_done(email, result, error),
        )

    def _on_submit_done(
        self, email: str, result: tuple[dict, dict | None] | None, error: SupabaseError | None
    ) -> None:
        ui.set_enabled(self.submit_btn, True)
        self.password_var.set("")
        self.confirm_var.set("")

        if error is not None:
            self._show_error(*_signup_error(error))
            return
        if result is None:
            self._show_error("Could not create the account.", [])
            return

        self.username_var.set("")
        self.email_var.set("")
        session, profile = result
        if profile is None:
            self.app.views["VerifyEmailView"].open_for(email)
            return

        self.app.session = session
        self.app.current_user = profile["username"]
        self.app.show_view(ROLE_VIEWS[profile["role"]])

    def _show_error(self, text: str, field_names: list[str]) -> None:
        self.feedback_label.configure(text=text)
        self.app.set_status("Sign-up failed")
        ui.mark_invalid(*(self.fields[name] for name in field_names))


Problem = tuple[str, list[str]]


def _form_problem(username: str, email: str, password: str, confirm: str) -> Problem | None:
    empty = [name for name, value in
             (("username", username), ("email", email), ("password", password)) if not value]
    if empty:
        return "Fill in username, email, and password.", empty
    if "@" not in email:
        return "Enter a valid email address.", ["email"]
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters.", ["password"]
    if password != confirm:
        return "Passwords do not match.", ["confirm"]
    return None


def _sign_up_with_profile(
    email: str, password: str, username: str, role: str
) -> tuple[dict, dict | None]:
    if username_taken(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, username):
        raise SupabaseError("That username is taken.", code="username_taken")
    session = sign_up(
        config.SUPABASE_URL, config.SUPABASE_ANON_KEY, email, password, username, role
    )
    if "access_token" not in session:  # email confirmation is on, no session until the code
        return session, None
    profile = fetch_profile(
        config.SUPABASE_URL,
        config.SUPABASE_ANON_KEY,
        session["access_token"],
        session["user"]["id"],
    )
    return session, profile


def _signup_error(error: SupabaseError) -> Problem:
    if error.code in ("user_already_exists", "email_exists"):
        return "An account with this email already exists.", ["email"]
    # profiles_username_key: someone took the name between username_taken() and the insert
    if error.code == "username_taken" or "profiles_username_key" in str(error):
        return "That username is taken. Pick another one.", ["username"]
    if error.code == "weak_password":
        return "That password is too weak. Try a longer one.", ["password"]
    return str(error), []
