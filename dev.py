# Run with live reload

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


# Rerun child on reload exits
def supervise(command: list[str], env: dict[str, str], state_file: Path) -> None:
    env = {**env, STATE_ENV_VAR: str(state_file)}
    state_file.unlink(missing_ok=True)
    print("[dev] Live reload on. Save a file to restart the app, Ctrl+C to stop.")
    try:
        while True:
            code = subprocess.call(command, cwd=ROOT, env=env)
            if code == RELOAD_EXIT_CODE:  # Restart on request
                continue
            if code == 0:
                print("[dev] Window closed, stopping.")
                return
            print(f"[dev] App exited with code {code}. Fix the error and save to restart.")
            wait_for_change()
    except KeyboardInterrupt:
        pass
    finally:
        state_file.unlink(missing_ok=True)


def main() -> None:
    # Debug login, no Supabase
    env = {**os.environ, "THINKFIRST_DEBUG_LOGIN": "1"}
    supervise([sys.executable, str(ROOT / "main.py")], env, STATE_FILE)


if __name__ == "__main__":
    main()
