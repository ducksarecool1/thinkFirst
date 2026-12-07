import tkinter as tk
from tkinter import ttk

from app import config
from app.services import SupabaseError, fetch_profile, resend_signup_code, verify_signup_code
from app.views.base_view import BaseView
from app.views.home_view import ROLE_VIEWS


class VerifyEmailView(BaseView):
    def build(self) -> None:
        self.email = ""
        self.note = ""

        header = ttk.Frame(self)
        header.pack(fill="x", pady=(0, config.PADDING))

        ttk.Label(header, text="Confirm your email", style="Title.TLabel").pack(anchor="w")
        self.sent_to_label = ttk.Label(header, text="", font=config.FONT_BODY)
        self.sent_to_label.pack(anchor="w", pady=(4, 0))

        ttk.Separator(self, orient="horizontal").pack(fill="x", pady=(0, config.PADDING))

        form = ttk.Frame(self)
        form.pack(fill="x", pady=(0, config.PADDING))
        form.columnconfigure(1, weight=1)

        ttk.Label(form, text="Code:", font=config.FONT_BODY).grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.code_var = tk.StringVar()
        self.code_entry = ttk.Entry(form, textvariable=self.code_var)
        self.code_entry.grid(row=0, column=1, sticky="ew", pady=(0, 8))
        self.code_entry.bind("<Return>", lambda _e: self._on_confirm())

        buttons = ttk.Frame(form)
        buttons.grid(row=1, column=1, sticky="e")
        self.back_btn = ttk.Button(
            buttons, text="Back to login", command=lambda: self.app.show_view("HomeView")
        )
        self.back_btn.pack(side="left", padx=(0, 8))
        self.resend_btn = ttk.Button(buttons, text="Send a new code", command=self._on_resend)
        self.resend_btn.pack(side="left", padx=(0, 8))
        self.confirm_btn = ttk.Button(buttons, text="Confirm", command=self._on_confirm)
        self.confirm_btn.pack(side="left")

        self.feedback_label = ttk.Label(self, text="", font=config.FONT_BODY)
        self.feedback_label.pack(anchor="w", pady=(config.PADDING, 0))

    def open_for(self, email: str, note: str = "") -> None:
        self.email = email
        self.note = note
        self.app.show_view("VerifyEmailView")

    def on_show(self) -> None:
        self.sent_to_label.config(text=f"Enter the code we emailed to {self.email}.")
        self.feedback_label.config(text=self.note)
        self.code_var.set("")
        self.app.set_status("Waiting for email confirmation")
        self.code_entry.focus_set()

    def _set_busy(self, busy: bool) -> None:
        flag = "disabled" if busy else "!disabled"
        self.confirm_btn.state([flag])
        self.resend_btn.state([flag])

    def _on_confirm(self) -> None:
        # Enter in the code field can fire while a request is already running
        if self.confirm_btn.instate(["disabled"]):
            return

        code = self.code_var.get().replace(" ", "")
        if not code.isdigit():
            self._show_error("Enter the code from the email.")
            return

        email = self.email
        self._set_busy(True)
        self.feedback_label.config(text="")
        self.app.set_status("Confirming...")
        self.app.run_in_background(
            lambda: _verify_with_profile(email, code),
            lambda result, error: self._on_confirm_done(email, result, error),
        )

    def _on_confirm_done(
        self, email: str, result: tuple[dict, dict] | None, error: SupabaseError | None
    ) -> None:
        self._set_busy(False)
        # Back stays enabled during requests, so the user may have left or switched emails
        if self.app.current_view != "VerifyEmailView" or email != self.email:
            return
        if error is not None:
            self._show_error(_verify_error_text(error))
            return
        if result is None:
            self._show_error("Could not confirm the email.")
            return

        session, profile = result
        self.app.session = session
        self.app.current_user = profile["username"]
        self.app.show_view(ROLE_VIEWS[profile["role"]])

    def _on_resend(self) -> None:
        if self.resend_btn.instate(["disabled"]):
            return

        email = self.email
        self._set_busy(True)
        self.feedback_label.config(text="")
        self.app.set_status("Sending a new code...")
        self.app.run_in_background(
            lambda: resend_signup_code(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, email),
            lambda _result, error: self._on_resend_done(email, error),
        )

    def _on_resend_done(self, email: str, error: SupabaseError | None) -> None:
        self._set_busy(False)
        if self.app.current_view != "VerifyEmailView" or email != self.email:
            return
        if error is not None:
            self._show_error(_resend_error_text(error))
            return
        self.feedback_label.config(text=f"New code sent to {email}.")
        self.app.set_status("Code sent")

    def _show_error(self, text: str) -> None:
        self.feedback_label.config(text=text)
        self.app.set_status("Confirmation failed")


def _verify_with_profile(email: str, code: str) -> tuple[dict, dict]:
    session = verify_signup_code(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, email, code)
    profile = fetch_profile(
        config.SUPABASE_URL,
        config.SUPABASE_ANON_KEY,
        session["access_token"],
        session["user"]["id"],
    )
    return session, profile


def _verify_error_text(error: SupabaseError) -> str:
    # Supabase uses otp_expired for both wrong and expired codes
    if error.code == "otp_expired":
        return "That code is wrong or has expired. Check it or send a new one."
    return str(error)


def _resend_error_text(error: SupabaseError) -> str:
    if error.code == "over_email_send_rate_limit":
        return "Too many emails sent. Wait a minute, then try again."
    return str(error)
