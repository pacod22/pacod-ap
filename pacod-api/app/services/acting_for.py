"""The person a turn is for, as the gateway's tool servers may learn of them.

A tool server that keeps things for people (their own notes, say) has to know whom a call is
made for. pacod-gw tells it, when the call carries that person's pacod-id access token
(``x-gw-user-token``; pacod-gw's runbook, section 21.5): it checks the token, keeps it, and gives
the server a statement of its own instead. So, with ``GATEWAY_USER_TOKENS`` on, the turn of
somebody signed in with pacod-id sends their token with its gateway tools' calls, and with
nothing else: no list of tools, no model call, nothing that runs without a person (the release
check, the improvement loop, a service account's or a development sign-in's turn).

A token lasts five minutes and a turn may take longer. Half a minute before it ends, while the
turn still runs, it is exchanged for a delegated grant, which is good until the turn is over, and
no longer than the person stays signed in.

The token is in a context variable, so it never is part of what a turn logs, keeps or audits.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Iterator
from contextvars import ContextVar

import jwt
from pacod_id.client import ApiError, IdClient
from pacod_id.grant import DelegatedGrant, SignedOut

from app.core.config import get_settings
from app.core.logging import get_logger
from app.guards.auth import AuthenticatedUser
from app.services.identity import get_identity

log = get_logger(__name__)

# Exchange the token this long before it ends (as long as the grant takes for its own).
RENEW_BEFORE_SECONDS = 30.0


class NoToken(Exception):  # noqa: N818 - says what is so
    """The person's token is over and there is no other: they signed out, or pacod-id does not
    answer."""


class ActingFor:
    """A person's access token, kept good while a turn of theirs runs."""

    def __init__(self, client: IdClient, token: str) -> None:
        self._client, self._own = client, token
        # Verified when they came in (guards/auth.py).
        self._ends = float(jwt.decode(token, options={"verify_signature": False})["exp"])
        self._grant: DelegatedGrant | None = None
        self._lock = asyncio.Lock()
        self._over = asyncio.Event()
        self._keeping = asyncio.create_task(self._keep())

    async def _keep(self) -> None:
        """Exchange the token in time, if the turn runs that long: one that has ended cannot be."""
        left = self._ends - time.time() - RENEW_BEFORE_SECONDS
        try:
            await asyncio.wait_for(self._over.wait(), max(0.0, left))
        except TimeoutError:
            # Without it the tool's call says so.
            with contextlib.suppress(NoToken):
                await self.token()

    async def token(self, *, anew: bool = False) -> str | None:
        """Their token; None once the turn is over. *anew*: the one given before was refused as
        expired."""
        async with self._lock:
            if self._over.is_set():
                return None
            try:
                if self._grant is not None:
                    return await self._grant.access_token()
                if not anew and time.time() < self._ends - RENEW_BEFORE_SECONDS:
                    return self._own
                self._grant = await DelegatedGrant.start(self._client, self._own)
                return await self._grant.access_token()
            except (SignedOut, ApiError) as e:
                log.info("user_token_not_renewed", error=str(e))
                if not anew and time.time() < self._ends:
                    return self._own
                raise NoToken(str(e)) from e

    def end(self) -> None:
        """The turn is over."""
        self._over.set()
        if self._grant is not None or self._lock.locked():
            task = asyncio.create_task(self._close())
            _closing.add(task)
            task.add_done_callback(_closing.discard)

    async def _close(self) -> None:
        # Behind an exchange that is under way: what comes of it is revoked too.
        async with self._lock:
            if self._grant is not None:
                await self._grant.close()


_closing: set[asyncio.Task] = set()
_current: ContextVar[ActingFor | None] = ContextVar("acting_for", default=None)


def current() -> ActingFor | None:
    """Whom the running turn is for, if tool servers may learn of it."""
    return _current.get()


def _of(user: AuthenticatedUser) -> ActingFor | None:
    if not get_settings().gateway_user_tokens or not user.access_token or not user.session_id:
        return None
    identity = get_identity()
    return ActingFor(identity.client, user.access_token) if identity is not None else None


@contextlib.contextmanager
def acting_for(user: AuthenticatedUser) -> Iterator[None]:
    """The turn inside is for *user*."""
    behalf = _of(user)
    before = _current.set(behalf)
    try:
        yield
    finally:
        if behalf is not None:
            behalf.end()
        # A stream whose reader went away may be closed from another context.
        with contextlib.suppress(ValueError):
            _current.reset(before)
