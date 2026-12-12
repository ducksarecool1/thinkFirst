import tkinter as tk

import customtkinter as ctk

from app import config
from app.services import SupabaseError, fetch_profile, resend_signup_code, verify_signup_code
from app.views.base_view import BaseView
from app.views.home_view import ROLE_VIEWS
from app.widgets import ui
from app.widgets.sketch import LogoMark, RichText, Squiggle, scaling

CODE_LENGTH = 6
BOX_SIZE = (150, 170)


class VerifyEmailView(BaseView):
    """Supabase sends a 6 digit sign-up code (its shortest), so there are six boxes, not four"""

    def build(self) -> None:
        self.email = ""
        self.note = ""
        self._syncing = False

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="x", expand=True)
        ui.note_label(body, "We need to verify that this email is yours:").pack(
            anchor="w", padx=12
        )
        self.sent_to_label = RichText(body, font=config.FONT_TITLE, width=900)
        self.sent_to_label.pack(anchor="w", padx=6)
        Squiggle(body, width=None, color=config.COLOR_LINE, thickness=3.4, wave=2.4,
                 height=16).pack(fill="x", pady=(0, 18))
        self.bind("<Configure>", self._on_resize, add="+")

        boxes = ctk.CTkFrame(body, fg_color="transparent")
        boxes.pack(fill="x")
        boxes.columnconfigure(tuple(range(CODE_LENGTH)), weight=1, uniform="box")
        self.code_var = tk.StringVar()
        self.code_var.trace_add("write", lambda *_: self._spread_code())
        self.digit_vars = [tk.StringVar() for _ in range(CODE_LENGTH)]
        self.code_boxes: list[ctk.CTkEntry] = []
        for index, var in enumerate(self.digit_vars):
            box = ui.entry(boxes, var, width=BOX_SIZE[0], height=BOX_SIZE[1],
                           font=config.FONT_CODE, corner_radius=config.RADIUS_CARD,
                           justify="center")
            box.configure(fg_color=config.COLOR_SURFACE)
            box.grid(row=0, column=index, padx=6, sticky="ew")
            box.bind("<BackSpace>", lambda e, i=index: self._on_backspace(i), add="+")
            var.trace_add("write", lambda *_a, i=index: self._on_digit(i))
            self.code_boxes.append(box)
        self.code_entry = self.code_boxes[0]
        self.code_boxes[-1].bind("<Return>", lambda _e: self._on_confirm())

        buttons = ctk.CTkFrame(body, fg_color="transparent")
        buttons.pack(fill="x", pady=(18, 0))
        self.confirm_btn = ui.primary_button(buttons, "Confirm", self._on_confirm, width=120)
        self.confirm_btn.pack(side="right", padx=6)
        self.resend_btn = ui.secondary_button(buttons, "Send a new code", self._on_resend)
        self.resend_btn.pack(side="right", padx=(0, 6))
        self.back_btn = ui.link_button(
            buttons, "Back to sign in", lambda: self.app.show_view("HomeView")
        )
        self.back_btn.pack(side="left", padx=6)

        self.feedback_label = ui.error_label(body)
        self.feedback_label.pack(pady=(6, 0))

        self.small_logo = LogoMark(body, height=56)
        self.small_logo.pack(pady=(4, 0))

    def show_header(self) -> bool:
        return False

    def _on_resize(self, event) -> None:
        if event.widget is self:
            self.sent_to_label.set_width(max(300, event.width / scaling(self) - 20))

    def _show_sent_to(self) -> None:
        self.sent_to_label.set_runs([
            ("A ", config.COLOR_TEXT),
            (f"{CODE_LENGTH} digit code", config.COLOR_ACCENT),
            (" has been sent to ", config.COLOR_TEXT),
            (self.email, config.COLOR_ACCENT),
        ])

    def _spread_code(self) -> None:
        """code_var to the boxes: when it is set in one go, by a paste or by the app"""
        # code_var and the digit vars trace each other, this flag stops the ping-pong
        if self._syncing:
            return
        self._syncing = True
        characters = self.code_var.get().replace(" ", "")
        for index, var in enumerate(self.digit_vars):
            var.set(characters[index] if index < len(characters) else "")
        self._syncing = False

    def _on_digit(self, index: int) -> None:
        if self._syncing:
            return
        value = self.digit_vars[index].get()
        digits = "".join(ch for ch in value if ch.isdigit())
        self._syncing = True
        # a pasted code lands whole in the first box
        if len(digits) > 1 and index == 0 and len(digits) >= CODE_LENGTH:
            for i, var in enumerate(self.digit_vars):
                var.set(digits[i])
        else:
            self.digit_vars[index].set(digits[-1:] if digits else "")
        self.code_var.set("".join(var.get() for var in self.digit_vars))
        self._syncing = False
        for box in self.code_boxes:
            ui.clear_invalid(box)
        if digits and index < CODE_LENGTH - 1:
            self.code_boxes[index + 1].focus_set()
        code = self.code_var.get()
        if len(code) == CODE_LENGTH and code.isdigit():
            self.after(120, self._on_confirm)

    def _on_backspace(self, index: int) -> None:
        if not self.digit_vars[index].get() and index > 0:
            self.digit_vars[index - 1].set("")
            self.code_boxes[index - 1].focus_set()

    def open_for(self, email: str, note: str = "") -> None:
        self.email = email
        self.note = note
        self.app.show_view("VerifyEmailView")

    def on_show(self) -> None:
        self._show_sent_to()
        self.feedback_label.configure(text=self.note)
        self.code_var.set("")
        for box in self.code_boxes:
            ui.clear_invalid(box)
        self.app.set_status("Waiting for email confirmation")
        self.code_entry.focus_set()

    def _set_busy(self, busy: bool) -> None:
        ui.set_enabled(self.confirm_btn, not busy)
        ui.set_enabled(self.resend_btn, not busy)

    def _on_confirm(self) -> None:
        if ui.is_disabled(self.confirm_btn):
            return

        code = self.code_var.get().replace(" ", "")
        if not code.isdigit():
            self._show_error("Enter the code from the email.")
            ui.mark_invalid(*self.code_boxes)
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
        if self.app.current_view != "VerifyEmailView" or email != self.email:
            return
        if error is not None:
            self._show_error(_verify_error_text(error))
            if error.code == "otp_expired":
                ui.mark_invalid(*self.code_boxes)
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
    if error.code == "otp_expired":
        return "That code is wrong or has expired. Check it or send a new one."
    return str(error)


def _resend_error_text(error: SupabaseError) -> str:
    if error.code == "over_email_send_rate_limit":
        return "Too many emails sent. Wait a minute, then try again."
    return str(error)
