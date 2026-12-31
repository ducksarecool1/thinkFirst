import json
import sys
from dataclasses import asdict, dataclass

from app import config


@dataclass
class Settings:
    animations: bool = True
    squiggles: bool = True
    walkthrough: bool = False
    focus_minutes: int = 25
    break_minutes: int = 5


def system_animations() -> bool:
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        enabled = ctypes.c_bool(True)
        spi_get_client_area_animation = 0x1042  # Windows animation setting
        ok = ctypes.windll.user32.SystemParametersInfoW(
            spi_get_client_area_animation, 0, ctypes.byref(enabled), 0
        )
        return bool(enabled.value) if ok else True
    except (AttributeError, OSError):
        return True


def load() -> Settings:
    defaults = Settings(animations=system_animations())
    try:
        data = json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaults
    if not isinstance(data, dict):
        return defaults
    for name, default in asdict(defaults).items():
        value = data.get(name)
        # bool is an int, so match exactly
        if type(value) is type(default) and (type(value) is bool or 0 < value <= 180):
            setattr(defaults, name, value)
    return defaults


def save(settings: Settings) -> None:
    try:
        config.SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.SETTINGS_FILE.write_text(json.dumps(asdict(settings)), encoding="utf-8")
    except OSError:
        pass


current = load()
