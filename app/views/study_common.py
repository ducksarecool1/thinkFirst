import queue
from collections.abc import Callable

from app import config
from app.services import (
    SupabaseError, publish_study_set, study_generate, unpublish_study_set,
)
from app.study_sets import StudySet

MISSING_TABLE = ("PGRST205", "42P01")
POLL_MS = 60

# Engine stages and labels
GENERATE_STAGES = [
    ("reading", "Reading your notes"),
    ("ideas", "Pulling out key ideas"),
    ("writing", "Writing questions"),
    ("checking", "Checking answers"),
    ("saving", "Saving your set"),
]
TEST_STAGES = [
    ("reading", "Reading the set"),
    ("ideas", "Choosing what to ask"),
    ("writing", "Writing questions"),
    ("checking", "Checking answers"),
]


def study_set_error_text(error: SupabaseError | None, action: str = "do that") -> str:
    if error is None:
        return f"Couldn't {action}. Try again."
    if error.code in MISSING_TABLE or error.code == "PGRST202":
        return ("Study sets need their tables first. Run supabase/create_study_sets.sql in the "
                "Supabase SQL editor.")
    if error.status == 404 and "function" in str(error).lower():
        return ("The study engine isn't set up on the server yet. Deploy "
                "supabase/functions/study-generate (see the README).")
    if error.status == 401:
        return "Your login has expired. Log out and sign in again."
    if error.status == 429:
        return str(error)
    if error.code == "42501" or error.status == 403:
        return str(error) if "only" in str(error).lower() else f"You can't {action} here."
    if error.status in (504, 546):
        return "The study engine took too long. Try again in a minute."
    return str(error)


# Require real login
def engine_ready(app) -> bool:
    session = app.session or {}
    return bool(session.get("access_token")) and not session.get("offline")


# Put a set in a course, or take it out
def share_set(app, study_set: StudySet, course_id: str, shared: bool,
              on_done: Callable[[SupabaseError | None], None]) -> None:
    if not engine_ready(app):
        return
    token = app.session["access_token"]
    call = publish_study_set if shared else unpublish_study_set

    def done(_r, error: SupabaseError | None) -> None:
        if error is None:
            # Course page and Study hold separate copies
            twins = [s for s in app.views["StudyView"].study_sets if s.id == study_set.id]
            for s in (study_set, *twins):
                ids = set(s.course_ids)
                (ids.add if shared else ids.discard)(course_id)
                s.course_ids = sorted(ids)
        on_done(error)

    app.run_in_background(
        lambda: call(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, study_set.id,
                     course_id), done)


def run_engine(
    app, request: dict, on_done: Callable[[dict | None, SupabaseError | None], None],
    on_event: Callable[[dict], None] | None = None,
) -> None:
    token = (app.session or {}).get("access_token", "")
    run_streamed(
        app, lambda emit: study_generate(
            config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, request, on_event=emit),
        on_done, on_event)


# Hand progress to the UI thread
def run_streamed(
    app, call: Callable[[Callable[[dict], None] | None], dict],
    on_done: Callable[[dict | None, SupabaseError | None], None],
    on_event: Callable[[dict], None] | None = None,
) -> None:
    events: "queue.Queue[dict]" = queue.Queue()
    finished = {"done": False}

    def work() -> dict:
        return call(events.put if on_event is not None else None)

    def drain() -> None:
        while True:
            try:
                event = events.get_nowait()
            except queue.Empty:
                break
            if on_event is not None:
                on_event(event)

    def poll() -> None:
        if finished["done"]:
            return
        drain()
        try:
            app.after(POLL_MS, poll)
        except Exception:  # Window already closed
            pass

    def done(result, error) -> None:
        finished["done"] = True
        drain()
        on_done(result if isinstance(result, dict) else None,
                error if error is not None else (
                    None if isinstance(result, dict) else
                    SupabaseError("The study engine sent back something unreadable. Try again.")))

    if on_event is not None:
        app.after(POLL_MS, poll)
    app.run_in_background(work, done)


def stage_detail(event: dict) -> tuple[str, str, float | None]:
    stage = event.get("stage", "")
    if stage == "writing" and event.get("total"):
        done, total = int(event.get("done") or 0), int(event["total"])
        return stage, f"{done} of {total}", done / total
    if stage == "retrying":
        return "writing", "Trying again for a better result", None
    return stage, "", None
