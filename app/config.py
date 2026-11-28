"""Application-wide settings and constants."""

from pathlib import Path

APP_NAME = "ThinkFirst"
WINDOW_SIZE = "1024x680"
MIN_SIZE = (640, 420)

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"

# Fonts / padding used across views
FONT_TITLE = ("Segoe UI", 18, "bold")
FONT_BODY = ("Segoe UI", 10)
PADDING = 12
