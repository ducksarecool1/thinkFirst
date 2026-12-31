import sys

from app import config, dev_reload
from app.application import Application

LOG_LIMIT = 512 * 1024


# Windowed exe has no stderr
def _log_errors() -> None:
    if sys.stderr is not None and sys.stdout is not None:
        return
    log = config.DATA_DIR / "errors.log"
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        # Start over once it grows
        mode = "w" if log.exists() and log.stat().st_size > LOG_LIMIT else "a"
        stream = open(log, mode, encoding="utf-8", buffering=1)  # noqa: SIM115
    except OSError:
        import io
        stream = io.StringIO()
    if sys.stderr is None:
        sys.stderr = stream
    if sys.stdout is None:
        sys.stdout = stream


def main() -> None:
    _log_errors()
    app = Application()
    dev_reload.install(app)
    app.mainloop()


if __name__ == "__main__":
    main()
