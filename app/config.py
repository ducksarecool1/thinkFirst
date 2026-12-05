"""Application-wide settings and constants."""

from pathlib import Path

APP_NAME = "ThinkFirst"
WINDOW_SIZE = "1024x680"
MIN_SIZE = (640, 420)

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"

FONT_TITLE = ("Segoe UI", 18, "bold")
FONT_BODY = ("Segoe UI", 10)
FONT_SMALL = ("Segoe UI", 9)
PADDING = 12

COLOR_BG = "#f8fafc"
COLOR_SURFACE = "#ffffff"
COLOR_SURFACE_ALT = "#f1f5f9"
COLOR_TEXT = "#0f172a"
COLOR_TEXT_MUTED = "#64748b"
COLOR_BORDER = "#cbd5e1"
COLOR_ACCENT = "#2563eb"
COLOR_ACCENT_HOVER = "#1d4ed8"
