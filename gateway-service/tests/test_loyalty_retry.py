import asyncio
from time import time
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock
from uuid import uuid4

from rsoi_auth import Principal
from app.resilience.loyalty_retry import LoyaltyCancellationQueue


class LoyaltyRetryTest(IsolatedAsyncioTestCase):
    async def test_expired_token_is_skipped_and_newest_token_wins(self):
        completed = asyncio.Event()

        async def cancel(principal, uid):
            completed.set()

        send = AsyncMock(side_effect=cancel)
        queue = LoyaltyCancellationQueue(send, retry_interval=0)
        now = int(time())
        expired = Principal("user", now - 1, "expired")
        fresh = Principal("user", now + 300, "fresh")
        uid = uuid4()
        queue.enqueue(expired, uuid4())
        queue.enqueue(expired, uid)
        queue.enqueue(fresh, uid)
        queue.enqueue(expired, uid)
        with self.assertLogs("app.resilience.loyalty_retry", level="WARNING") as logs:
            worker = asyncio.create_task(queue.run())
            try:
                await asyncio.wait_for(completed.wait(), timeout=1)
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
        send.assert_awaited_once_with(fresh, uid)
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn(fresh.token, repr(fresh))
