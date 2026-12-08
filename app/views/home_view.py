"""Home screen."""

import tkinter as tk
from tkinter import ttk

from app import config
from app.views.base_view import BaseView

USERS = {
    "student": {"teststudent": "studentpass"},
    "teacher": {"testteacher": "teacherpass"},
}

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
        form.columnconfigure(1, weight=1)  # stretch entry column with window

        ttk.Label(form, text="Username:", font=config.FONT_BODY).grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.username_var = tk.StringVar()
        self.username_entry = ttk.Entry(form, textvariable=self.username_var)
        self.username_entry.grid(row=0, column=1, sticky="ew", pady=(0, 8))
        self.username_entry.bind("<Return>", lambda _e: self.password_entry.focus_set())

        ttk.Label(form, text="Password:", font=config.FONT_BODY).grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.password_var = tk.StringVar()
        self.password_entry = ttk.Entry(form, textvariable=self.password_var, show="*")
        self.password_entry.grid(row=1, column=1, sticky="ew", pady=(0, 8))
        self.password_entry.bind("<Return>", lambda _e: self._on_login())

        self.login_btn = ttk.Button(form, text="Login", command=self._on_login)
        self.login_btn.grid(row=2, column=1, sticky="e")

        self.feedback_label = ttk.Label(self, text="", font=config.FONT_BODY)
        self.feedback_label.pack(anchor="w", pady=(config.PADDING, 0))

    def _set_role(self, role: str) -> None:
        self.role = role
        self.mode_label.config(text=f"Sign in as {role}")
        self.feedback_label.config(text="")
        self.app.set_status(f"Sign in as {role}")

    def on_show(self) -> None:
        self.app.set_status(f"Sign in as {self.role}")
        self.username_entry.focus_set()

    def _on_login(self) -> None:
        username = self.username_var.get().strip()
        password = self.password_var.get()
        if not username or not password:
            self.feedback_label.config(text="Enter both username and password.")
            self.app.set_status("Login failed")
            return

        if USERS[self.role].get(username) != password:
            self.feedback_label.config(text="Invalid username or password.")
            self.app.set_status("Login failed")
            self.password_var.set("")
            return

        self.app.current_user = username
        self.feedback_label.config(text="")
        self.password_var.set("")
        self.app.show_view(ROLE_VIEWS[self.role])
