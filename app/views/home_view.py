import tkinter as tk

import customtkinter as ctk

from app import config, saved_session, settings
from app.services import SupabaseError, fetch_profile, refresh_session, sign_in
from app.views.base_view import BaseView
from app.widgets import ui
from app.widgets.sketch import ArrowNote, LogoMark, RichText, WavyDivider, hop, sketch

ROLE_VIEWS = {
    "student": "DashboardView",
    "teacher": "TeacherDashboardView",
}
# offline teacher for clicking around without Supabase. Only works with
# THINKFIRST_DEBUG_LOGIN=1, which dev.py sets
DEBUG_TEACHER_LOGIN = ("testteach", "testteach")
DEBUG_TEACHER_SESSION = {
    "access_token": "debug-testteach", "user": {"id": "debug-testteach"}, "offline": True,
}
DEBUG_TEACHER_PROFILE = {"username": "testteach", "role": "teacher"}

ROLE_CARD_SIZE = (360, 172)
ICON_SIZES = {"student": (128, 106), "teacher": (132, 134)}
HOP_ROOM = 10  # the hover bounce rises about half its 9px height; the frame clips anything above
ICON_ROW_HEIGHT = 140 + HOP_ROOM
FORM_WIDTH = 440


class RoleCard(ctk.CTkFrame):
    """'I'm a student' / 'I'm a teacher': a hand-drawn card that wobbles and bounces its picture"""

    def __init__(self, master, role: str, command, icon) -> None:
        width, height = ROLE_CARD_SIZE
        super().__init__(master, width=width, height=height, fg_color="transparent",
                         corner_radius=28, border_width=0, border_color=config.COLOR_BORDER)
        self.pack_propagate(False)
        self.grid_propagate(False)
        self.command = command
        self.icon = icon
        self.border = sketch(self, width=1.4, hover_color=config.COLOR_ACCENT)
        self.text = RichText(
            self, [("I\u2019m a ", config.COLOR_TEXT), (role, config.COLOR_ACCENT_SOFT)],
            font=config.FONT_ROLE, width=width - 40, align="center",
        )
        self.text.place(relx=0.5, rely=0.5, anchor="center")
        for widget in (self._canvas, self.text):
            widget.configure(cursor="hand2")
            widget.bind("<Enter>", self._on_enter, add="+")
            widget.bind("<Leave>", self._on_leave, add="+")
            widget.bind("<Button-1>", self._on_click, add="+")

    def cget(self, attribute_name: str):
        if attribute_name == "text":
            return self.text.cget("text")
        return super().cget(attribute_name)

    def invoke(self) -> None:
        self.command()

    def _pointer_inside(self) -> bool:
        x, y = self.winfo_pointerxy()
        left, top = self.winfo_rootx(), self.winfo_rooty()
        return left <= x < left + self.winfo_width() and top <= y < top + self.winfo_height()

    def _on_enter(self, _event=None) -> None:
        if self.border.hovered:
            return
        self.border._set_hover(True)
        hop(self.icon, base_y=HOP_ROOM)

    def _on_leave(self, _event=None) -> None:
        # moving onto the text fires <Leave> on the card underneath, so ask where the pointer is
        if not self._pointer_inside():
            self.border._set_hover(False)

    def _on_click(self, _event=None) -> None:
        self.border.kick(1.0)
        self.after(140, self.invoke)  # let the wobble start before the screen changes


class HomeView(BaseView):
    def build(self) -> None:
        self.role = "student"
        self.step = "choose"

        self.choose_page = ctk.CTkFrame(self, fg_color="transparent")
        top = ctk.CTkFrame(self.choose_page, fg_color="transparent")
        top.pack(fill="x")
        top.columnconfigure((0, 2), weight=1, uniform="side")

        guide = ctk.CTkFrame(top, fg_color="transparent")
        guide.grid(row=0, column=0, sticky="nw", padx=(8, 0), pady=(6, 0))
        self.walkthrough_var = tk.BooleanVar(value=settings.current.walkthrough)
        self.walkthrough_switch = ctk.CTkSwitch(
            guide, text="", variable=self.walkthrough_var, width=70,
            switch_width=66, switch_height=30, corner_radius=15, border_width=2,
            fg_color=config.COLOR_BORDER, progress_color=config.COLOR_ACCENT,
            button_color="#050606", button_hover_color="#000000",
            command=lambda: self.app.set_setting("walkthrough", self.walkthrough_var.get()),
        )
        self.walkthrough_switch.pack(anchor="w")
        self.walkthrough_label = ctk.CTkLabel(
            guide, text="I want a guided walkthrough", font=config.FONT_SMALL,
            text_color=config.COLOR_TEXT,
        )

        # parented to `top`, not `guide`: guide is only as wide as its label and would clip it
        self.tutorial_note = ArrowNote(
            top, ["First time?", "Click here for a tutorial"], self._start_tutorial,
            tip_y=15,
        )
        self.walkthrough_var.trace_add("write", lambda *_a: self._sync_tutorial_note())
        self._sync_tutorial_note()

        self.big_logo = LogoMark(top, height=150)
        self.big_logo.grid(row=0, column=1, pady=(4, 10))

        roles = ctk.CTkFrame(self.choose_page, fg_color="transparent")
        roles.pack(expand=True)
        self.role_cards: dict[str, RoleCard] = {}
        for column, role, picture in ((0, "student", config.GRAD_CAP_FILE),
                                      (2, "teacher", config.CLASSROOM_FILE)):
            holder = ctk.CTkFrame(roles, fg_color="transparent", height=ICON_ROW_HEIGHT,
                                  width=ROLE_CARD_SIZE[0])
            holder.grid(row=0, column=column, sticky="ew")
            holder.grid_propagate(False)
            icon = ctk.CTkLabel(holder, text="", image=ui.image(picture, ICON_SIZES[role]))
            icon.place(relx=0.5, y=HOP_ROOM, anchor="n")
            card = RoleCard(roles, role, lambda r=role: self._set_role(r), icon)
            card.grid(row=1, column=column, pady=(4, 0))
            self.role_cards[role] = card
        self.student_btn = self.role_cards["student"]
        self.teacher_btn = self.role_cards["teacher"]
        WavyDivider(roles).grid(row=0, column=1, rowspan=2, sticky="ns", padx=46, pady=(30, 0))

        self.login_page = ctk.CTkFrame(self, fg_color="transparent")
        self.mode_label = ui.title_label(self.login_page, "Sign in as a student",
                                         font=config.FONT_DISPLAY, align="center")
        self.mode_label.pack(pady=(0, 10))

        card = ui.panel(self.login_page, width=FORM_WIDTH)
        card.pack()
        form = ctk.CTkFrame(card, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=40, pady=(26, 28))

        ui.body_label(form, "Email", font=config.FONT_HEADING).pack(anchor="w")
        self.email_var = tk.StringVar()
        self.email_entry = ui.entry(form, self.email_var, width=FORM_WIDTH - 80)
        self.email_entry.pack(fill="x", pady=(2, 14))
        self.email_entry.bind("<Return>", lambda _e: self.password_entry.focus_set())

        ui.body_label(form, "Password", font=config.FONT_HEADING).pack(anchor="w")
        self.password_var = tk.StringVar()
        self.password_entry = ui.entry(form, self.password_var, show="*")
        self.password_entry.pack(fill="x", pady=(2, 14))
        self.password_entry.bind("<Return>", lambda _e: self._on_login())

        self.remember_var = tk.BooleanVar(value=False)
        self.remember_box = ui.checkbox(form, "Keep me signed in", self.remember_var)
        self.remember_box.pack(anchor="w", pady=(0, 18))

        buttons = ctk.CTkFrame(form, fg_color="transparent")
        buttons.pack(fill="x")
        self.login_btn = ui.primary_button(buttons, "Log in", self._on_login, width=110)
        self.login_btn.pack(side="right")
        self.signup_btn = ui.secondary_button(buttons, "Create an account", self._on_sign_up)
        self.signup_btn.pack(side="right", padx=(0, 10))

        self.back_btn = ui.link_button(
            self.login_page, "Not a student? Go back", lambda: self.show_step("choose")
        )
        self.back_btn.pack(pady=(12, 0))

        self.feedback_label = ui.error_label(self)
        self.feedback_label.pack(side="bottom", pady=(0, 6))
        self.choose_page.pack(fill="both", expand=True)

    def show_step(self, step: str) -> None:
        self.step = step
        shown, hidden = (
            (self.choose_page, self.login_page) if step == "choose"
            else (self.login_page, self.choose_page)
        )
        hidden.pack_forget()
        shown.pack(fill="both", expand=True)
        if self.app.current_view == "HomeView":
            self.app.refresh_chrome()
            self.app.animator.play_entrance(shown)
        if step == "login":
            self.email_entry.focus_set()

    def _start_tutorial(self) -> None:
        self.walkthrough_var.set(True)
        self.app.set_setting("walkthrough", True)

    def _sync_tutorial_note(self) -> None:
        # the note hangs down over where the label goes, so it's one or the other. The note is
        # only there to get people to turn the walkthrough on; once it's on, the plain label
        # says what the switch is
        if self.walkthrough_var.get():
            self.tutorial_note.place_forget()
            self.walkthrough_label.pack(anchor="w", pady=(4, 0))
        else:
            self.walkthrough_label.pack_forget()
            self.tutorial_note.place(in_=self.walkthrough_switch, relx=1.0, x=2, y=0,
                                     anchor="nw")

    def show_header(self) -> bool:
        return self.step == "login"

    def coach_key(self) -> str:
        return f"HomeView:{self.step}"

    def _set_role(self, role: str) -> None:
        self.role = role
        self.mode_label.configure(text=f"Sign in as a {role}")
        self.back_btn.configure(text=f"Not a {role}? Go back")
        self.feedback_label.configure(text="")
        self.app.set_status(f"Sign in as a {role}")
        self.show_step("login")

    def _on_sign_up(self) -> None:
        self.app.views["SignUpView"].role_var.set(self.role)
        self.app.show_view("SignUpView")

    def on_show(self) -> None:
        self.app.set_status(
            f"Sign in as a {self.role}" if self.step == "login" else "Pick student or teacher"
        )
        ui.clear_invalid(self.email_entry, self.password_entry)
        if self.step == "login":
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
            # Supabase answered and said no, so the token is dead. No status means no
            # network, and the token is worth keeping for next time
            if error.status is not None:
                saved_session.clear()
                self._show_login_error("Your saved sign-in has expired. Log in again.")
            else:
                self._show_login_error(str(error))
            return
        # they may have logged in by hand while this was running
        if result is None or self.app.current_view != "HomeView":
            return

        session, profile = result
        saved_session.save(session)
        self._enter(session, profile)

    def _on_login(self) -> None:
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
        self.show_step("choose")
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
