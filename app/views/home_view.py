"""Placeholder home screen."""

from tkinter import ttk

from app import config
from app.views.base_view import BaseView


class HomeView(BaseView):
    def build(self) -> None:
        ttk.Label(self, text=config.APP_NAME, style="Title.TLabel").pack(anchor="w")
        ttk.Label(self, text="Home view placeholder.", font=config.FONT_BODY).pack(
            anchor="w", pady=(config.PADDING, 0)
        )
