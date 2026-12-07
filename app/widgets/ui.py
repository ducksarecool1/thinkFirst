import tkinter as tk

import customtkinter as ctk

from app import config


def title_label(master, text: str = "") -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=text, font=config.FONT_TITLE, text_color=config.COLOR_TEXT)


def body_label(master, text: str = "", muted: bool = False, **kwargs) -> ctk.CTkLabel:
    color = config.COLOR_TEXT_MUTED if muted else config.COLOR_TEXT
    return ctk.CTkLabel(
        master, text=text, font=config.FONT_BODY, text_color=color, justify="left", **kwargs
    )


def primary_button(master, text: str, command, **kwargs) -> ctk.CTkButton:
    return ctk.CTkButton(
        master,
        text=text,
        command=command,
        font=config.FONT_BODY,
        fg_color=config.COLOR_ACCENT,
        hover_color=config.COLOR_ACCENT_HOVER,
        **kwargs,
    )


def secondary_button(master, text: str, command, **kwargs) -> ctk.CTkButton:
    return ctk.CTkButton(
        master,
        text=text,
        command=command,
        font=config.FONT_BODY,
        fg_color=config.COLOR_SURFACE,
        hover_color=config.COLOR_SURFACE_ALT,
        text_color=config.COLOR_TEXT,
        border_width=1,
        border_color=config.COLOR_BORDER,
        **kwargs,
    )


def entry(master, variable, show: str = "") -> ctk.CTkEntry:
    return ctk.CTkEntry(
        master,
        textvariable=variable,
        show=show,
        font=config.FONT_BODY,
        height=34,
        fg_color=config.COLOR_SURFACE,
        border_color=config.COLOR_BORDER,
        text_color=config.COLOR_TEXT,
    )


def separator(master) -> tk.Frame:
    # A CTkFrame this thin draws nothing, so a plain Tk frame makes the line
    return tk.Frame(master, height=1, bg=config.COLOR_BORDER)


def is_disabled(widget) -> bool:
    return widget.cget("state") == "disabled"


def set_enabled(widget, enabled: bool) -> None:
    widget.configure(state="normal" if enabled else "disabled")
