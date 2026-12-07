import os
from pathlib import Path

APP_NAME = "ThinkFirst"
# CustomTkinter multiplies these by the display scale, so they are smaller than the ttk sizes
WINDOW_SIZE = "900x600"
MIN_SIZE = (640, 420)

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"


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

# CustomTkinter reads font sizes as pixels, not points, so these run larger than ttk sizes
FONT_TITLE = ("Segoe UI", 24, "bold")
FONT_BODY = ("Segoe UI", 14)
FONT_SMALL = ("Segoe UI", 12)
PADDING = 16

COLOR_BG = "#f8fafc"
COLOR_SURFACE = "#ffffff"
COLOR_SURFACE_ALT = "#f1f5f9"
COLOR_TEXT = "#0f172a"
COLOR_TEXT_MUTED = "#64748b"
COLOR_BORDER = "#cbd5e1"
COLOR_ACCENT = "#2563eb"
COLOR_ACCENT_HOVER = "#1d4ed8"
