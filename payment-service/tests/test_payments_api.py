from contextlib import asynccontextmanager
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4

import httpx
from rsoi_auth.testing import auth_headers, setup_auth
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.base import Base
from app.database import get_session
from app.main import app
from app.models import Payment


class SQLiteSessionAdapter:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, instance):
        self.session.add(instance)

    async def execute(self, statement):
        return self.session.execute(statement)

    @asynccontextmanager
    async def begin(self):
        with self.session.begin():
            yield


class PaymentsApiTest(IsolatedAsyncioTestCase):
    payments = "/internal/v1/payments"

    async def asyncSetUp(self):
        setup_auth(self, app)
        self.owner = auth_headers("user-1")
        self.engine = create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)

        async def session_override():
            with Session(self.engine, expire_on_commit=False) as session:
                yield SQLiteSessionAdapter(session)

        overrides = patch.dict(app.dependency_overrides, {get_session: session_override})
        overrides.start()
        self.addCleanup(overrides.stop)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        )
        self.addAsyncCleanup(self.client.aclose)

    async def test_health_is_public(self):
        self.assertEqual((await self.client.get("/manage/health")).status_code, 200)

    async def test_every_operation_requires_a_valid_access_token(self):
        url = f"{self.payments}/{uuid4()}"
        credentials = {
            "missing": {},
            "malformed": {"Authorization": "Bearer invalid"},
            "expired": auth_headers("user-1", exp=0),
            "wrong audience": auth_headers("user-1", aud="other-application"),
        }
        for case, headers in credentials.items():
            for method, path, body in (
                ("POST", self.payments, {"price": 100}),
                ("GET", url, None),
                ("DELETE", url, None),
            ):
                with self.subTest(case=case, method=method):
                    response = await self.client.request(method, path, headers=headers, json=body)
                    self.assertEqual(response.status_code, 401)
        with Session(self.engine) as session:
            self.assertIsNone(session.scalar(select(Payment.id)))

    async def test_create_read_and_cancel(self):
        response = await self.client.post(self.payments, headers=self.owner, json={"price": 27000})
        self.assertEqual(response.status_code, 201, response.text)
        data = response.json()
        self.assertEqual(set(data), {"paymentUid", "price", "status"})
        self.assertEqual(data["price"], 27000)
        self.assertEqual(data["status"], "PAID")
        url = f"{self.payments}/{data['paymentUid']}"

        response = await self.client.get(url, headers=self.owner)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), data)
        for _ in range(2):
            response = await self.client.delete(url, headers=self.owner)
            self.assertEqual((response.status_code, response.content), (204, b""))
        response = await self.client.get(url, headers=self.owner)
        self.assertEqual(response.json(), data | {"status": "CANCELED"})

    async def test_only_the_token_subject_can_read_or_cancel_its_payment(self):
        response = await self.client.post(
            self.payments, headers=self.owner, json={"price": 100, "owner_sub": "user-2"},
        )
        self.assertEqual(response.status_code, 201)
        url = f"{self.payments}/{response.json()['paymentUid']}"
        other = auth_headers("user-2")
        for method in ("GET", "DELETE"):
            response = await self.client.request(method, url, headers=other)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {"message": "Оплата не найдена"})
        response = await self.client.get(url, headers=self.owner)
        self.assertEqual(response.json()["status"], "PAID")
        self.assertEqual((await self.client.delete(url, headers=self.owner)).status_code, 204)
        self.assertEqual((await self.client.delete(url, headers=other)).status_code, 404)

    async def test_unassigned_payment_stays_inaccessible_and_unchanged(self):
        uid = uuid4()
        with Session(self.engine) as session:
            session.add(Payment(payment_uid=uid, status="PAID", price=100))
            session.commit()
        for method in ("GET", "DELETE"):
            response = await self.client.request(method, f"{self.payments}/{uid}", headers=self.owner)
            self.assertEqual(response.status_code, 404)
        with Session(self.engine) as session:
            payment = session.scalar(select(Payment).where(Payment.payment_uid == uid))
            self.assertIsNone(payment.owner_sub)
            self.assertEqual(payment.status, "PAID")

    async def test_unknown_and_invalid_payment_uid(self):
        for method in ("GET", "DELETE"):
            response = await self.client.request(method, f"{self.payments}/{uuid4()}", headers=self.owner)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {"message": "Оплата не найдена"})
            response = await self.client.request(method, f"{self.payments}/not-a-uuid", headers=self.owner)
            self.assertEqual(response.status_code, 422)

    async def test_invalid_price_does_not_create_payment(self):
        for payload in ({}, {"price": -1}, {"price": 8.5}, {"price": True}, {"price": 2**31}):
            with self.subTest(payload=payload):
                response = await self.client.post(self.payments, headers=self.owner, json=payload)
                self.assertEqual(response.status_code, 422)
        with Session(self.engine) as session:
            self.assertIsNone(session.scalar(select(Payment.id)))
