"""Forgot password: a single-use link e-mailed to the address the person has already verified in Profile.

Safe by construction:
- the answer to "forgot" is always the same, so it never tells whether an account exists;
- the link is built from the server's own public address (never from the request's Host header, which a stranger controls);
- only a hash of the token is stored, the token works once for 30 minutes, and a new link cancels the older ones;
- only an address verified with a one-time code counts, so a stranger cannot point a reset at somebody else's mailbox;
- the administrator account is not reset this way (its password is not in the user table).
"""
import asyncio
import hashlib
import logging
import os
import secrets
import time
from collections import defaultdict, deque
from typing import Callable, Deque, Dict, Optional

from llm_agent import mail_templates
from llm_agent.auth import AuthError, AuthService
from llm_agent.db import Database
from llm_agent.mail import MailError, Mailer

log = logging.getLogger("llm_agent.recovery")
TTL = 30 * 60
PER_USER_PER_HOUR = 3
PER_IP_PER_HOUR = 10


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Recovery:
    def __init__(self, db: Database, auth: AuthService, mailer: Mailer, public_url: Callable[[], str], brand: Callable[[], str] = lambda: "Agent Workbench",
                 clock: Callable[[], float] = time.time):
        self.db, self.auth, self.mailer, self._public, self.brand, self.clock = db, auth, mailer, public_url, brand, clock
        self._ip: Dict[str, Deque[float]] = defaultdict(deque)
        self._tasks: set = set()

    def base(self) -> str:
        url = (self._public() or os.environ.get("RENDER_EXTERNAL_URL", "")).strip().rstrip("/")
        return url if url.startswith(("https://", "http://")) else ""

    @property
    def enabled(self) -> bool:
        return self.mailer.enabled and bool(self.base())

    def _limited(self, ip: str) -> bool:
        q, now = self._ip[ip], self.clock()
        while q and q[0] < now - 3600:
            q.popleft()
        if len(q) >= PER_IP_PER_HOUR:
            return True
        q.append(now)
        return False

    async def request(self, identifier: str, ip: str) -> bool:
        """Start a reset for a username or a verified e-mail address. Returns False only when this address asked too often. Nothing else is revealed."""
        who = " ".join((identifier or "").split()).lower()[:200]
        if not who or self._limited(ip):
            return not who
        if not self.enabled:
            return True
        rows = await self.db.fetchall(
            "SELECT user_id, email FROM users WHERE (user_id=? OR (email=? AND email_verified=1)) AND email_verified=1 AND email!='' AND disabled=0 LIMIT 5", (who, who))
        for r in rows:
            if r["user_id"] == self.auth.admin_name:
                continue
            recent = await self.db.fetchone("SELECT COUNT(*) AS n FROM password_resets WHERE user_id=? AND created_at>?", (r["user_id"], self.clock() - 3600))
            if recent["n"] >= PER_USER_PER_HOUR:
                continue
            token = secrets.token_urlsafe(32)
            await self.db.execute("UPDATE password_resets SET expires_at=0 WHERE user_id=?", (r["user_id"],))        # older links stop working; the rows stay so the hourly count is right
            await self.db.execute("DELETE FROM password_resets WHERE created_at<?", (self.clock() - 86400,))
            await self.db.execute("INSERT INTO password_resets (token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
                                  (_digest(token), r["user_id"], self.clock(), self.clock() + TTL))
            t = asyncio.create_task(self._send(r["user_id"], r["email"], token))           # in the background, so the answer takes the same time either way
            self._tasks.add(t)
            t.add_done_callback(self._tasks.discard)
        return True

    async def _send(self, user_id: str, email: str, token: str) -> None:
        subject, text, html = mail_templates.password_reset(self.brand(), user_id, f"{self.base()}/#/reset/{token}", TTL // 60)
        try:
            await self.mailer.send(email, subject, text, html)
        except MailError as e:
            log.warning("password reset mail for %s was not sent: %s", user_id, e)
        except Exception as e:                      # a mail provider that is down must never reach the caller
            log.warning("password reset mail for %s failed: %s", user_id, e)

    async def check(self, token: str) -> Optional[str]:
        """The username a still-valid link belongs to (so the page can say whose password it changes), or None."""
        row = await self.db.fetchone("SELECT user_id, expires_at FROM password_resets WHERE token_hash=?", (_digest(token or ""),))
        return row["user_id"] if row and row["expires_at"] > self.clock() else None

    async def reset(self, token: str, password: str, ip: str) -> str:
        if self._limited("r|" + ip):
            raise AuthError("Too many attempts. Try again later.", 429)
        uid = await self.check(token)
        if not uid:
            raise AuthError("This link has expired or was already used. Ask for a new one.", 400)
        await self.auth.set_password(uid, password)                    # checks the length first; the link survives a too-short password
        await self.db.execute("DELETE FROM password_resets WHERE user_id=?", (uid,))
        return uid
