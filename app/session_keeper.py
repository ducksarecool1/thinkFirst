# Renew Supabase sign-ins

import threading
import time

from app import config, saved_session
from app.services import supabase_client
from app.services.supabase_client import SupabaseError, refresh_session

CHECK_MS = 5 * 60 * 1000
# Renew this long before expiry
EARLY_SECONDS = 10 * 60


class SessionKeeper:

    def __init__(self, app) -> None:
        self.app = app
        self.lapsed = False
        self._lock = threading.Lock()
        supabase_client.token_renewer = self.renew
        self._after = app.after(CHECK_MS, self._check)

    def started(self, session: dict) -> None:
        self.lapsed = False
        # Supabase sends expires_in, keep an end time
        if session and not session.get("expires_at") and session.get("expires_in"):
            session["expires_at"] = time.time() + float(session["expires_in"])

    # Runs on worker threads
    def renew(self, stale: str) -> str | None:
        with self._lock:
            session = self.app.session
            if not session or session.get("offline") or not session.get("refresh_token"):
                return None
            current = session.get("access_token")
            if current and current != stale:
                return current  # Another thread renewed it
            try:
                fresh = refresh_session(config.SUPABASE_URL, config.SUPABASE_ANON_KEY,
                                        session["refresh_token"])
            except SupabaseError as exc:
                # no status means offline, so the token may still be fine
                if exc.status is not None:
                    self.lapsed = True
                return None
            if self.app.session is not session:
                return None  # Signed out meanwhile
            session.update(access_token=fresh["access_token"],
                           refresh_token=fresh.get("refresh_token", session["refresh_token"]))
            session.pop("expires_at", None)
            session["expires_in"] = fresh.get("expires_in", 3600)
            self.started(session)
            # Old refresh token stops working, so save the new one
            if saved_session.load() is not None:
                saved_session.save(session)
            return session["access_token"]

    def _check(self) -> None:
        self._after = self.app.after(CHECK_MS, self._check)
        session = self.app.session
        if not session or session.get("offline"):
            return
        if float(session.get("expires_at") or 0) - time.time() > EARLY_SECONDS:
            return
        token = session.get("access_token", "")
        self.app.run_in_background(lambda: self.renew(token), lambda _r, _e: None)
