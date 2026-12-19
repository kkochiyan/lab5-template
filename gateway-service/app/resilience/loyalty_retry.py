import asyncio
import logging
from collections.abc import Awaitable, Callable
from time import monotonic, time
from uuid import UUID

from rsoi_auth import Principal
from app.errors import ServiceUnavailable, UpstreamError

logger = logging.getLogger(__name__)


class LoyaltyCancellationQueue:
    """Retry idempotent Loyalty cancellations in one background worker."""

    def __init__(
        self, cancel: Callable[[Principal, UUID], Awaitable[None]], *,
        retry_interval: float = 10, capacity: int = 1000,
    ) -> None:
        self._cancel = cancel
        self._retry_interval = retry_interval
        self._capacity = capacity
        self._pending: dict[tuple[str, UUID], Principal] = {}
        self._queue: asyncio.Queue[tuple[float, tuple[str, UUID]]] = asyncio.Queue()

    def enqueue(self, principal: Principal, uid: UUID) -> None:
        job = (principal.subject, uid)
        current = self._pending.get(job)
        if current is not None:
            if principal.expires_at > current.expires_at:
                self._pending[job] = principal
            return
        if len(self._pending) >= self._capacity:
            raise ServiceUnavailable("Loyalty")
        self._pending[job] = principal
        self._retry(job)

    def _retry(self, job: tuple[str, UUID]) -> None:
        self._queue.put_nowait((monotonic() + self._retry_interval, job))

    async def run(self) -> None:
        while True:
            ready_at, job = await self._queue.get()
            await asyncio.sleep(max(0, ready_at - monotonic()))
            await self._attempt(job)

    async def _attempt(self, job: tuple[str, UUID]) -> None:
        principal = self._pending[job]
        uid = job[1]
        if principal.expires_at <= time():
            del self._pending[job]
            logger.warning("Skipping Loyalty cancellation for %s because the token expired", uid)
            return
        try:
            await self._cancel(principal, uid)
        except ServiceUnavailable:
            self._retry(job)
            return
        except UpstreamError as exc:
            # A newer token may have arrived while the request was in flight.
            if exc.upstream_status == 401 and self._pending[job] is not principal:
                self._retry(job)
                return
            logger.error("Loyalty cancellation failed for %s (status %s)", uid, exc.status_code)
        del self._pending[job]
