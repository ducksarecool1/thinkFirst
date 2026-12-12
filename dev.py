"""Run ThinkFirst with live reload: saving a file under app/ or assets/ swaps the change into
the open window, or restarts it when the edit touches the window shell itself.

    python dev.py

The app restores its screen, login, and window position after each reload (see
app/dev_reload.py). If an edit makes the app crash, fix the file and save again; the runner
waits for the next change instead of exiting. Close the window or press Ctrl+C to stop.
"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from app.dev_reload import RELOAD_EXIT_CODE, STATE_ENV_VAR, watched_files

ROOT = Path(__file__).resolve().parent
STATE_FILE = Path(tempfile.gettempdir()) / "thinkfirst-dev-state.json"


def wait_for_change() -> None:
    baseline = watched_files()
    while watched_files() == baseline:
        time.sleep(0.5)


def main() -> None:
    # debug login lets testteach/testteach in without Supabase, see home_view
    env = {**os.environ, STATE_ENV_VAR: str(STATE_FILE), "THINKFIRST_DEBUG_LOGIN": "1"}
    STATE_FILE.unlink(missing_ok=True)
    print("[dev] Live reload on. Save a file to restart the app, Ctrl+C to stop.")
    try:
        while True:
            code = subprocess.call([sys.executable, str(ROOT / "main.py")], cwd=ROOT, env=env)
            if code == RELOAD_EXIT_CODE:  # dev_reload asked for a fresh process
                continue
            if code == 0:
                print("[dev] Window closed, stopping.")
                return
            print(f"[dev] App exited with code {code}. Fix the error and save to restart.")
            wait_for_change()
    except KeyboardInterrupt:
        pass
    finally:
        STATE_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
