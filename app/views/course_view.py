import tkinter as tk
from tkinter import ttk

from app.views.base_view import BaseView

class CourseView(BaseView):
    def build(self):
        self._nodes = {}

        
        self.image_label = ttk.Label(self)
        self.image_label.grid(row=0, column=0, padx=10, pady=10, sticky="n")

    
        right = ttk.Frame(self)
        right.grid(row=0, column=1, sticky="n", pady=10)

        self.title_label = ttk.Label(right, font=("Segoe UI", 18, "bold"))
        self.title_label.pack(anchor="w")

        self.desc_label = ttk.Label(right, wraplength=400)
        self.desc_label.pack(anchor="w", pady=(8, 0))

        ttk.Label(right, text="Folders", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", pady=(16, 4)
        )
        self.tree = ttk.Treeview(right, show="tree", height=8)
        self.tree.pack(anchor="w", fill="x")

        controls = ttk.Frame(right)
        controls.pack(anchor="w", pady=6)
        self.can_edit = False
        self.controls = controls
        self.folder_name = tk.StringVar()
        ttk.Entry(controls, textvariable=self.folder_name, width=20).pack(side="left")
        ttk.Button(controls, text="Add folder", command=self._on_add_folder).pack(
            side="left", padx=6
        )
        ttk.Button(
            controls,
            text="Deselect",
            command=lambda: self.tree.selection_remove(self.tree.selection()),
        ).pack(side="left")

        self.back_view = "DashboardView"
        ttk.Button(
            self,
            text="Back",
            command=lambda: self.app.show_view(self.back_view),
        ).grid(row=1, column=0, pady=10)

    def set_course(self, course, can_edit=False, back_view="DashboardView"):
        self.course = course
        self.can_edit = can_edit
        self.back_view = back_view

        if can_edit:
            self.controls.pack(anchor="w", pady=6)
        else:
            self.controls.pack_forget()

        try:
            self.photo = tk.PhotoImage(file=course.image_path)
        except (tk.TclError, ValueError):
            self.photo = tk.PhotoImage(width=180, height=180)
        self.image_label.config(image=self.photo)

        self._refresh_tree()

    def _refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        self._nodes = {}
        self._insert_folders("", self.course.folders)

    def _insert_folders(self, parent_id, folders):
        for folder in folders:
            item_id = self.tree.insert(parent_id, "end", text=folder.name, open=True)
            self._nodes[item_id] = folder
            self._insert_folders(item_id, folder.subfolders)

    def _on_add_folder(self):
        name = self.folder_name.get().strip()
        if not name:
            return
        selected = self.tree.selection()
        parent = self._nodes[selected[0]] if selected else None
        self.course.add_folder(name, parent)
        self.folder_name.set("")
        self._refresh_tree()