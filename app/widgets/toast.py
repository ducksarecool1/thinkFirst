import sys
import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from app import config
from app.notes import Note, NotesStore, due_reminders
from app.widgets import ui
from app.widgets.sketch import sketch

CHECK_MS = 20_000
TOAST_WIDTH = 330
TOAST_GAP = 12


def flash_taskbar(window) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class FlashInfo(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND),
                        ("dwFlags", wintypes.DWORD), ("uCount", wintypes.UINT),
                        ("dwTimeout", wintypes.DWORD)]

        flash_all, until_focused = 0x3, 0xC
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        info = FlashInfo(ctypes.sizeof(FlashInfo), hwnd, flash_all | until_focused, 5, 0)
        ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
    except (AttributeError, OSError, tk.TclError):
        pass


class Toast(ctk.CTkToplevel):
    def __init__(self, master, note: Note, slot: int, on_open: Callable[[], None],
                 on_close: Callable[["Toast"], None], heading: str = "Reminder",
                 open_text: str = "Open notes") -> None:
        super().__init__(master, fg_color=config.COLOR_BG)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.note = note
        self.on_close = on_close
        frame = ctk.CTkFrame(self, fg_color="transparent", corner_radius=config.RADIUS_CARD,
                             border_width=0, border_color=config.COLOR_ACCENT)
        sketch(frame, width=2.0, color=config.COLOR_ACCENT)
        frame.pack(fill="both", expand=True, padx=2, pady=2)
        ctk.CTkLabel(frame, text=heading, font=config.FONT_SMALL,
                     text_color=config.COLOR_ACCENT_SOFT).pack(anchor="w", padx=18, pady=(12, 0))
        self.title_label = ctk.CTkLabel(frame, text=note.label, font=config.FONT_CARD_TITLE,
                                        text_color=config.COLOR_TEXT, wraplength=TOAST_WIDTH - 40,
                                        justify="left")
        self.title_label.pack(anchor="w", padx=18)
        open_items = [i.text for i in note.items if not i.done][:3] if note.checklist else []
        detail = "\n".join(f"•  {t}" for t in open_items) or note.body.strip()[:140]
        if detail:
            ui.body_label(frame, detail, muted=True, font=config.FONT_SMALL,
                          wraplength=TOAST_WIDTH - 40).pack(anchor="w", padx=18)
        buttons = ctk.CTkFrame(frame, fg_color="transparent")
        buttons.pack(fill="x", padx=14, pady=(8, 12))
        self.open_btn = ui.primary_button(buttons, open_text, lambda: self._close(on_open),
                                          width=110, height=32)
        self.open_btn.pack(side="right")
        self.dismiss_btn = ui.secondary_button(buttons, "Dismiss", lambda: self._close(None),
                                               width=90, height=32)
        self.dismiss_btn.pack(side="right", padx=8)
        self.update_idletasks()
        height = self.winfo_reqheight()
        x = self.winfo_screenwidth() - TOAST_WIDTH - 24
        y = self.winfo_screenheight() - 80 - (slot + 1) * (height + TOAST_GAP)
        self.geometry(f"{TOAST_WIDTH}x{height}+{x}+{max(0, y)}")

    def _close(self, then: Callable[[], None] | None) -> None:
        self.on_close(self)
        self.destroy()
        if then is not None:
            then()


# Check due reminders
class ReminderClock:

    def __init__(self, app, store: NotesStore, on_open: Callable[[], None]) -> None:
        self.app = app
        self.store = store
        self.on_open = on_open
        self.toasts: list[Toast] = []
        self._after: str | None = None
        self.schedule()

    def schedule(self) -> None:
        try:
            self._after = self.app.after(CHECK_MS, self.check)
        except (tk.TclError, RuntimeError):
            self._after = None

    def check(self) -> list[Note]:
        self._after = None
        fired: list[Note] = []
        if self.app.current_user and self.app.session:
            self.store.use(self.app.current_user)
            fired = due_reminders(self.store.notes)
            for note in fired:
                note.reminded = True
                self.announce(note)
            if fired:
                self.store.save()
                self.store.changed_elsewhere()
        self.schedule()
        return fired

    def announce(self, note: Note) -> None:
        toast = Toast(self.app, note, len(self.toasts), self.on_open, self._closed)
        self.toasts.append(toast)
        self.app.bell()
        flash_taskbar(self.app)
        self.app.set_status(f"Reminder: {note.label}")

    # Pop-up outside reminders
    def alert(self, heading: str, title: str, detail: str, open_text: str,
              on_open: Callable[[], None]) -> Toast:
        toast = Toast(self.app, Note(title=title, body=detail), len(self.toasts), on_open,
                      self._closed, heading=heading, open_text=open_text)
        self.toasts.append(toast)
        self.app.bell()
        flash_taskbar(self.app)
        return toast

    def _closed(self, toast: Toast) -> None:
        if toast in self.toasts:
            self.toasts.remove(toast)

    def dismiss_all(self) -> None:
        for toast in list(self.toasts):
            toast.destroy()
        self.toasts = []
