import os
from pathlib import Path

APP_NAME = "ThinkFirst"
WINDOW_SIZE = (1240, 780)
MIN_SIZE = (1080, 620)

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"
ASSIGNMENT_ICON_FILE = "assignment_icon.png"
LOGO_FILE = "logo_text.png"
ICON_FILE = "app.ico"
ASSIGNMENT_OVERDUE_ICON_FILE = "assignment_overdue.png"
GRAD_CAP_FILE = "grad_cap.png"
CLASSROOM_FILE = "classroom.png"

_appdata = os.environ.get("APPDATA")
DATA_DIR = Path(_appdata) / APP_NAME if _appdata else Path.home() / f".{APP_NAME.lower()}"
SESSION_FILE = DATA_DIR / "session.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
STUDY_NOTES_FILE = DATA_DIR / "study_notes.json"  # Legacy notes file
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


# Warning, never service_role key here
DEFAULT_SUPABASE_URL = "https://wewmxxpatckfwudifgsh.supabase.co"
DEFAULT_SUPABASE_ANON_KEY = "sb_publishable_iFVAk_JZ9HxMBy_n1dcZsw_4yfee0P_"

_env_file = read_env_file(BASE_DIR / ".env")
# a blank value falls through to the next source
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
    # Load fonts for this process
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
# Warning, Medium and Italic are own families
FONT_SANS = "DM Sans Medium"
FONT_SANS_BOLD = "DM Sans"
FONT_SANS_ITALIC = "DM Sans Medium Italic"

FONT_DISPLAY = (FONT_HANDWRITTEN, 46)
FONT_TITLE = (FONT_HANDWRITTEN, 36)
FONT_HEADING = (FONT_HANDWRITTEN, 26)
FONT_CARD_TITLE = (FONT_HANDWRITTEN, 22)
FONT_BODY = (FONT_SANS, 16)
FONT_SMALL = (FONT_SANS, 13)
FONT_BUTTON = (FONT_SANS_BOLD, 16, "bold")
FONT_STAT = (FONT_SANS_BOLD, 28, "bold")
FONT_NOTE = (FONT_SANS_ITALIC, 13)
FONT_ROLE = (FONT_SANS, 34)
FONT_CODE = (FONT_SANS, 56)
PADDING = 16

# Surfaces, darkest to lightest
COLOR_BG = "#0e1211"
COLOR_SURFACE = "#0b0f0e"
COLOR_PANEL = "#1a2120"
COLOR_SURFACE_ALT = "#28312f"
COLOR_HOVER = "#2a3547"
COLOR_TEXT = "#f7f9f8"
COLOR_TEXT_MUTED = "#a8b3b1"
COLOR_BORDER = "#5a6765"
COLOR_LINE = "#ffffff"
COLOR_ACCENT = "#5ce1e6"
COLOR_ACCENT_SOFT = "#8ef0f3"
COLOR_ACCENT_DEEP = "#2a9ea3"
# Blue card shades
COLOR_BLUE_DEEP = "#11262e"
COLOR_BLUE = "#15303b"
COLOR_BLUE_MID = "#1a3a47"
COLOR_BLUE_LIGHT = "#204656"
COLOR_BLUE_HOVER = "#27566a"
COLOR_ACCENT_HOVER = "#21393a"
COLOR_ON_ACCENT = "#0f2526"
COLOR_ERROR = "#ff66c4"
# Hover and second accent
COLOR_PURPLE = "#a5a3e6"
COLOR_PURPLE_HOVER = "#33446f"
COLOR_PURPLE_EDGE = "#56669a"
COLOR_SCROLLBAR = "#dfe5e4"
# Level colours per study mode
COLOR_LEARN = "#5ce1e6"
COLOR_FLASHCARDS = "#6fb4ff"
COLOR_TEST = "#a099f2"
COLOR_LOCKED = "#2c3a3e"
COLOR_TROPHY = "#ffd25e"

RADIUS_CARD = 22
RADIUS_FIELD = 18
RADIUS_BUTTON = 14
