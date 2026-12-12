"""Display preferences that stay between runs: motion, squiggly lines and the guided walkthrough

Animations start out following Windows' own "Animation effects" setting, so people who turned
motion off for the whole system get a still interface here too.
"""

import json
import sys
from dataclasses import asdict, dataclass

from app import config


@dataclass
class Settings:
    animations: bool = True
    squiggles: bool = True
    walkthrough: bool = False


def system_animations() -> bool:
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        enabled = ctypes.c_bool(True)
        spi_get_client_area_animation = 0x1042  # "Animation effects" in Windows settings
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
    for name in asdict(defaults):
        if isinstance(data.get(name), bool):
            setattr(defaults, name, data[name])
    return defaults


def save(settings: Settings) -> None:
    try:
        config.SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.SETTINGS_FILE.write_text(json.dumps(asdict(settings)), encoding="utf-8")
    except OSError:
        pass


current = load()
