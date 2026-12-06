

import tkinter as tk
from tkinter import ttk

from app import config
from app.views.base_view import BaseView

class CourseView(BaseView):
    def build(self):
        
        self.image_label = ttk.Label(self)
        self.image_label.grid(row=0, column=0, padx=10, pady=10, sticky="n")

        right = ttk.Frame(self)
        right.grid(row=0, column=1, sticky="n", pady=10)

        self.title_label = ttk.Label(right, font=("Segoe UI", 18, "bold"))
        self.title_label.pack(anchor="w")

        self.desc_label = ttk.Label(right, wraplength=400)
        self.desc_label.pack(anchor="w", pady=(8, 0))

        ttk.Button(
            self,
            text="Back",
            command=lambda: self.app.show_view("DashboardView"),
        ).grid(row=1, column=0, pady=10)

    def set_course(self, course):
        """Fill the view with a course's data."""
        self.course = course
        self.title_label.config(text=course.title)
        self.desc_label.config(text=course.description)

        if course.image_path:
            self.photo = tk.PhotoImage(file=course.image_path)  # PNG or GIF only
        else:
            self.photo = tk.PhotoImage(width=180, height=180)  # blank placeholder
        self.image_label.config(image=self.photo)
