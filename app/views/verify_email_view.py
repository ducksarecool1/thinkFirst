import tkinter as tk

import customtkinter as ctk

from app import config
from app.services import SupabaseError, fetch_profile, resend_signup_code, verify_signup_code
from app.views.base_view import BaseView
from app.views.home_view import ROLE_VIEWS
from app.widgets import ui


class VerifyEmailView(BaseView):
    def build(self) -> None:
        self.email = ""
        self.note = ""

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, config.PADDING))

        ui.title_label(header, "Confirm your email").pack(anchor="w")
        self.sent_to_label = ui.body_label(header)
        self.sent_to_label.pack(anchor="w", pady=(4, 0))

        ui.separator(self).pack(fill="x", pady=(0, config.PADDING))

        form = ctk.CTkFrame(self, fg_color="transparent")
        form.pack(fill="x", pady=(0, config.PADDING))
        form.columnconfigure(1, weight=1)

        ui.body_label(form, "Code:").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8))
        self.code_var = tk.StringVar()
        self.code_entry = ui.entry(form, self.code_var)
        self.code_entry.grid(row=0, column=1, sticky="ew", pady=(0, 8))
        self.code_entry.bind("<Return>", lambda _e: self._on_confirm())

        buttons = ctk.CTkFrame(form, fg_color="transparent")
        buttons.grid(row=1, column=1, sticky="e")
        self.back_btn = ui.secondary_button(
            buttons, "Back to login", lambda: self.app.show_view("HomeView")
        )
        self.back_btn.pack(side="left", padx=(0, 8))
        self.resend_btn = ui.secondary_button(buttons, "Send a new code", self._on_resend)
        self.resend_btn.pack(side="left", padx=(0, 8))
        self.confirm_btn = ui.primary_button(buttons, "Confirm", self._on_confirm)
        self.confirm_btn.pack(side="left")

        self.feedback_label = ui.body_label(self)
        self.feedback_label.pack(anchor="w", pady=(config.PADDING, 0))

    def open_for(self, email: str, note: str = "") -> None:
        self.email = email
        self.note = note
        self.app.show_view("VerifyEmailView")

    def on_show(self) -> None:
        self.sent_to_label.configure(text=f"Enter the code we emailed to {self.email}.")
        self.feedback_label.configure(text=self.note)
        self.code_var.set("")
        self.app.set_status("Waiting for email confirmation")
        self.code_entry.focus_set()

    def _set_busy(self, busy: bool) -> None:
        ui.set_enabled(self.confirm_btn, not busy)
        ui.set_enabled(self.resend_btn, not busy)

    def _on_confirm(self) -> None:
        # Enter in the code field can fire while a request is already running
        if ui.is_disabled(self.confirm_btn):
            return

        code = self.code_var.get().replace(" ", "")
        if not code.isdigit():
            self._show_error("Enter the code from the email.")
            ui.mark_invalid(self.code_entry)
            return

        email = self.email
        self._set_busy(True)
        self.feedback_label.configure(text="")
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
            if error.code == "otp_expired":
                ui.mark_invalid(self.code_entry)
            return
        if result is None:
            self._show_error("Could not confirm the email.")
            return

        session, profile = result
        self.app.session = session
        self.app.current_user = profile["username"]
        self.app.show_view(ROLE_VIEWS[profile["role"]])

    def _on_resend(self) -> None:
        if ui.is_disabled(self.resend_btn):
            return

        email = self.email
        self._set_busy(True)
        self.feedback_label.configure(text="")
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
        self.feedback_label.configure(text=f"New code sent to {email}.")
        self.app.set_status("Code sent")

    def _show_error(self, text: str) -> None:
        self.feedback_label.configure(text=text)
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
