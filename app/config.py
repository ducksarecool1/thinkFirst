import os
from pathlib import Path

APP_NAME = "ThinkFirst"
# CustomTkinter multiplies these by the display scale, so they are smaller than the ttk sizes
WINDOW_SIZE = "900x600"
MIN_SIZE = (640, 420)

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"

# Per-user folder for files the app writes, outside the repo so they are never committed
_appdata = os.environ.get("APPDATA")
DATA_DIR = Path(_appdata) / APP_NAME if _appdata else Path.home() / f".{APP_NAME.lower()}"
# Holds the refresh token when the user ticks "Keep me signed in"
SESSION_FILE = DATA_DIR / "session.json"


def read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("\"'")
    return values


_env_file = read_env_file(BASE_DIR / ".env")
# Real environment variables win over the local env file so a machine can override it
SUPABASE_URL = os.environ.get("SUPABASE_URL", _env_file.get("SUPABASE_URL", ""))
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY", _env_file.get("SUPABASE_ANON_KEY", ""))

# dev.py and the VS Code launch configs set this, so a plain main.py run never accepts the
# hardcoded testteach login in app/views/home_view.py
DEBUG_LOGIN = os.environ.get("THINKFIRST_DEBUG_LOGIN") == "1"

# Both families ship with Windows, so no font files need bundling
FONT_HANDWRITTEN = "Segoe Print"
FONT_SERIF = "Georgia"

# CustomTkinter reads font sizes as pixels, not points, so these run larger than ttk sizes
# Headings use the handwritten family for emphasis and everything else stays serif
FONT_LOGO = (FONT_HANDWRITTEN, 26, "bold")
FONT_TITLE = (FONT_HANDWRITTEN, 24, "bold")
FONT_HEADING = (FONT_HANDWRITTEN, 22)
FONT_BODY = (FONT_SERIF, 14)
FONT_SMALL = (FONT_SERIF, 12)
PADDING = 16

COLOR_BG = "#131314"
COLOR_SURFACE = "#1e1f20"
COLOR_SURFACE_ALT = "#282a2c"
COLOR_TEXT = "#e3e3e3"
COLOR_TEXT_MUTED = "#9aa0a6"
COLOR_BORDER = "#444746"
COLOR_ACCENT = "#a8c7fa"
COLOR_ACCENT_HOVER = "#d3e3fd"
COLOR_ON_ACCENT = "#062e6f"
COLOR_ERROR = "#f28b82"
COLOR_LOGO = "#4c8df6"
