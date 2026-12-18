import os
from pathlib import Path

APP_NAME = "ThinkFirst"
WINDOW_SIZE = "1120x700"
MIN_SIZE = (940, 620)

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"
ASSIGNMENT_ICON_FILE = "assignment_icon.png"
LOGO_FILE = "logo_text.png"
ASSIGNMENT_OVERDUE_ICON_FILE = "assignment_overdue.png"
GRAD_CAP_FILE = "grad_cap.png"
CLASSROOM_FILE = "classroom.png"

_appdata = os.environ.get("APPDATA")
DATA_DIR = Path(_appdata) / APP_NAME if _appdata else Path.home() / f".{APP_NAME.lower()}"
SESSION_FILE = DATA_DIR / "session.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
STUDY_NOTES_FILE = DATA_DIR / "study_notes.json"  # the old single notes box, read once
NOTES_FILE = DATA_DIR / "notes.json"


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


# The team project, so a fresh clone runs with no setup. The publishable key is meant to ship
# inside apps: row-level security is what guards the data, not this key. Never put the
# service_role / secret key here
DEFAULT_SUPABASE_URL = "https://wewmxxpatckfwudifgsh.supabase.co"
DEFAULT_SUPABASE_ANON_KEY = "sb_publishable_iFVAk_JZ9HxMBy_n1dcZsw_4yfee0P_"

_env_file = read_env_file(BASE_DIR / ".env")
# environment variable, then .env, then the defaults. `or` rather than a get() default so an
# empty value (a blank system variable, a half-filled .env) falls through instead of winning
SUPABASE_URL = (
    os.environ.get("SUPABASE_URL") or _env_file.get("SUPABASE_URL") or DEFAULT_SUPABASE_URL
)
SUPABASE_ANON_KEY = (
    os.environ.get("SUPABASE_ANON_KEY")
    or _env_file.get("SUPABASE_ANON_KEY")
    or DEFAULT_SUPABASE_ANON_KEY
)

DEBUG_LOGIN = os.environ.get("THINKFIRST_DEBUG_LOGIN") == "1"

FONTS_DIR = ASSETS_DIR / "fonts"
BUNDLED_FONTS = ("DMSans-Medium.ttf", "DMSans-MediumItalic.ttf", "DMSans-Bold.ttf")


def load_bundled_fonts() -> None:
    # Tk only sees fonts Windows knows about. FR_PRIVATE registers these for this process
    # alone: nothing gets installed, and they go away when the app closes
    if os.name != "nt":
        return
    import ctypes

    fr_private = 0x10
    for name in BUNDLED_FONTS:
        path = FONTS_DIR / name
        if path.is_file():
            ctypes.windll.gdi32.AddFontResourceExW(str(path), fr_private, 0)


load_bundled_fonts()

FONT_HANDWRITTEN = "Ink Free"
# Tk can only ask for normal or bold, so Medium has to come in as a family of its own.
# Bold text uses the real DM Sans Bold: "DM Sans Medium" + bold is a smeared fake bold.
# The italic file shows up in Tk as its own family too, so ask for it by that name
FONT_SANS = "DM Sans Medium"
FONT_SANS_BOLD = "DM Sans"
FONT_SANS_ITALIC = "DM Sans Medium Italic"

FONT_DISPLAY = (FONT_HANDWRITTEN, 46)
FONT_TITLE = (FONT_HANDWRITTEN, 36)
FONT_HEADING = (FONT_HANDWRITTEN, 26)
FONT_CARD_TITLE = (FONT_HANDWRITTEN, 22)
FONT_BODY = (FONT_SANS, 14)
FONT_SMALL = (FONT_SANS, 12)
FONT_NOTE = (FONT_SANS_ITALIC, 13)
FONT_ROLE = (FONT_SANS, 34)
FONT_CODE = (FONT_SANS, 56)
PADDING = 16

COLOR_BG = "#1c2120"
COLOR_SURFACE = "#191d1c"
COLOR_SURFACE_ALT = "#222827"
COLOR_HOVER = "#262d2c"
COLOR_TEXT = "#f4f6f5"
COLOR_TEXT_MUTED = "#8e9897"
COLOR_BORDER = "#434a49"
COLOR_LINE = "#ffffff"
COLOR_ACCENT = "#5ce1e6"
COLOR_ACCENT_SOFT = "#8ef0f3"
COLOR_ACCENT_HOVER = "#21393a"
COLOR_ON_ACCENT = "#0f2526"
COLOR_ERROR = "#ff66c4"
COLOR_SCROLLBAR = "#dfe5e4"

RADIUS_CARD = 22
RADIUS_FIELD = 18
RADIUS_BUTTON = 14
