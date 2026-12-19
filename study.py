# Study sandbox launcher
#
#   python study.py                  sign in as the teacher, msrivera
#   python study.py --student maya   sign in as a student
#   python study.py --login          start on the login screen
#   python study.py --tours          turn the guided tours on
#   python study.py --check          run the automated sandbox checks
#
# Offline, fake data, temporary app folder
from __future__ import annotations

import argparse
import sys
import tempfile
import urllib.request
from pathlib import Path

from app import config

# Temporary app data
TEMP = tempfile.TemporaryDirectory(prefix="thinkfirst-sandbox-")
DATA = Path(TEMP.name)
config.DATA_DIR = DATA
config.SESSION_FILE = DATA / "session.json"
config.SETTINGS_FILE = DATA / "settings.json"
config.NOTES_FILE = DATA / "notes.json"
config.STUDY_NOTES_FILE = DATA / "study_notes.json"
config.SUPABASE_URL = "https://sandbox.invalid"
config.SUPABASE_ANON_KEY = "sandbox"


# Block real network calls
def _no_network(*_args, **_kwargs):
    raise RuntimeError("The Study sandbox is offline: a call tried to reach the network")


urllib.request.urlopen = _no_network

import app.services as services  # noqa: E402
from app import settings  # noqa: E402
from app.application import Application  # noqa: E402
from study_sandbox import backend, engine, seed  # noqa: E402

ACCOUNTS = [("msrivera", "teacher, Biology 101, World History, Algebra II"),
            ("mrokafor", "teacher, Chemistry"),
            *[(name, "student") for name in seed.STUDENTS.values()]]


# Swap services for fakes
def install_fakes() -> None:
    fakes = {}
    for name in services.__all__:
        fake = getattr(engine, name, None) or getattr(backend, name, None)
        if callable(fake) and name != "SupabaseError":
            fakes[name] = fake
    missing = [n for n in services.__all__ if n not in fakes and n != "SupabaseError"]
    if missing:
        print("Sandbox has no fake for:", ", ".join(missing))
    for module in list(sys.modules.values()):
        name = getattr(module, "__name__", "")
        if not name.startswith("app."):
            continue
        for attr, fake in fakes.items():
            if hasattr(module, attr):
                setattr(module, attr, fake)


def user_named(name: str) -> str:
    for user, profile in backend.DB["profiles"].items():
        if profile["username"].lower() == name.lower():
            return user
    raise SystemExit(f"No sandbox account called {name!r}. Try: "
                     + ", ".join(n for n, _ in ACCOUNTS))


def sign_in_as(app: Application, user: str) -> None:
    profile = backend.fetch_profile("", "", "", user)
    app.views["HomeView"]._enter(backend.session_for(user), profile)


def build(tours: bool) -> Application:
    seed.seed()
    settings.current.walkthrough = tours
    install_fakes()
    app = Application()
    install_fakes()
    app.title(f"{config.APP_NAME}, Study sandbox")
    return app


def print_accounts() -> None:
    print("ThinkFirst Study sandbox, offline with mock data")
    print(f"Every password is {backend.PASSWORD!r}. Log out to switch accounts:")
    for name, what in ACCOUNTS:
        print(f"  {name:<10} {what}")
    print("Engine tips: notes need lines like 'Term: definition'. Put #fail in notes to "
          "see the error screen. Topics with banks: photosynthesis, cells, World War 2, "
          "algebra, chemistry, Spanish")


def main() -> None:
    parser = argparse.ArgumentParser(description="ThinkFirst Study sandbox")
    parser.add_argument("--student", metavar="NAME", help="sign in as this student")
    parser.add_argument("--teacher", metavar="NAME", default="msrivera", help="teacher to sign in as")
    parser.add_argument("--login", action="store_true", help="start on the login screen")
    parser.add_argument("--tours", action="store_true", help="turn the guided tours on")
    parser.add_argument("--fast", action="store_true", help="no pauses in the fake engine")
    parser.add_argument("--check", action="store_true", help="run the sandbox checks and exit")
    args = parser.parse_args()

    if args.check:
        from study_sandbox import check
        sys.exit(check.run())

    if args.fast:
        engine.STAGE_DELAY = 0
    app = build(tours=args.tours)
    print_accounts()
    if not args.login:
        user = user_named(args.student or args.teacher)
        app.after(150, lambda: sign_in_as(app, user))
    try:
        app.mainloop()
    finally:
        TEMP.cleanup()


if __name__ == "__main__":
    main()
