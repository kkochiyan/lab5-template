from contextlib import asynccontextmanager
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4

import httpx
from rsoi_auth.testing import auth_headers, setup_auth
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.base import Base
from app.database import get_session
from app.main import app
from app.models import Hotel, Reservation


class SQLiteSessionAdapter:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, instance):
        self.session.add(instance)

    async def execute(self, statement):
        return self.session.execute(statement)

    async def scalars(self, statement):
        return self.session.scalars(statement)

    @asynccontextmanager
    async def begin(self):
        with self.session.begin():
            yield


class ReservationApiTest(IsolatedAsyncioTestCase):
    hotels = "/internal/v1/hotels"
    reservations = "/internal/v1/reservations"

    async def asyncSetUp(self):
        setup_auth(self, app)
        self.owner = auth_headers("user-1")
        self.other_user = auth_headers("user-2")
        self.engine = create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.hotel_uid = uuid4()
        with Session(self.engine) as session:
            for uid, name in [(self.hotel_uid, "First"), (uuid4(), "Second")]:
                session.add(Hotel(
                    hotel_uid=uid, name=name, country="Россия", city="Москва",
                    address="Улица 1", stars=5, price=10000,
                ))
            session.commit()

        async def session_override():
            with Session(self.engine) as session:
                yield SQLiteSessionAdapter(session)

        overrides = patch.dict(app.dependency_overrides, {get_session: session_override})
        overrides.start()
        self.addCleanup(overrides.stop)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        )
        self.addAsyncCleanup(self.client.aclose)
        self.payload = {
            "hotelUid": str(self.hotel_uid),
            "paymentUid": str(uuid4()),
            "startDate": "2021-10-08",
            "endDate": "2021-10-11",
        }

    async def test_internal_routes_require_valid_tokens(self):
        item = f"{self.reservations}/{uuid4()}"
        for case, headers in (
            ("missing", {}), ("malformed", {"Authorization": "Bearer invalid"}),
            ("expired", auth_headers("user-1", exp=0)),
        ):
            for method, path in (
                ("GET", self.hotels), ("GET", f"{self.hotels}/{self.hotel_uid}"),
                ("GET", self.reservations), ("POST", self.reservations),
                ("GET", item), ("DELETE", item),
            ):
                with self.subTest(case=case, method=method, path=path):
                    response = await self.client.request(
                        method, path, headers=headers, json=self.payload if method == "POST" else None,
                    )
                    self.assertEqual(response.status_code, 401, response.text)
                    self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
                    self.assertTrue(response.json()["message"])
        with Session(self.engine) as session:
            self.assertIsNone(session.scalar(select(Reservation.id)))

    async def test_health_and_hotel_lookup(self):
        self.assertEqual((await self.client.get("/manage/health")).status_code, 200)
        first_pages = []
        for page in (0, 1, 2, 3):
            response = await self.client.get(
                self.hotels, params={"page": page, "size": 1}, headers=self.owner,
            )
            self.assertEqual(response.status_code, 200, response.text)
            body = response.json()
            self.assertEqual(body["page"], page)
            self.assertEqual(body["totalElements"], 2)
            self.assertEqual(body["pageSize"], len(body["items"]))
            first_pages.append([hotel["name"] for hotel in body["items"]])
        self.assertEqual(first_pages, [["First"], ["First"], ["Second"], []])
        invalid = await self.client.get(self.hotels, params={"size": 101}, headers=self.owner)
        self.assertEqual(invalid.status_code, 422)
        hotel = await self.client.get(f"{self.hotels}/{self.hotel_uid}", headers=self.owner)
        self.assertEqual(hotel.status_code, 200, hotel.text)
        self.assertEqual(hotel.json()["price"], 10000)
        for uid, expected in ((uuid4(), 404), ("bad", 422)):
            response = await self.client.get(f"{self.hotels}/{uid}", headers=self.owner)
            self.assertEqual(response.status_code, expected)

    async def test_create_read_and_cancel_as_owner(self):
        response = await self.client.post(self.reservations, json=self.payload, headers=self.owner)
        self.assertEqual(response.status_code, 201, response.text)
        booking = response.json()
        self.assertEqual(booking["status"], "PAID")
        self.assertEqual(booking["paymentUid"], self.payload["paymentUid"])
        self.assertEqual(booking["startDate"], self.payload["startDate"])
        self.assertEqual(booking["endDate"], self.payload["endDate"])
        self.assertEqual(booking["hotel"]["fullAddress"], "Россия, Москва, Улица 1")
        item = f"{self.reservations}/{booking['reservationUid']}"
        self.assertEqual((await self.client.get(item, headers=self.owner)).json(), booking)
        self.assertEqual((await self.client.get(self.reservations, headers=self.owner)).json(), [booking])
        self.assertEqual((await self.client.get(self.reservations, headers=self.other_user)).json(), [])
        for method in ("GET", "DELETE"):
            response = await self.client.request(method, item, headers=self.other_user)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {"message": "Бронирование не найдено"})
        self.assertEqual((await self.client.get(item, headers=self.owner)).json()["status"], "PAID")
        for _ in range(2):
            response = await self.client.delete(item, headers=self.owner)
            self.assertEqual((response.status_code, response.content), (204, b""))
        with Session(self.engine) as session:
            self.assertEqual(session.scalar(select(Reservation.username)), "user-1")
            self.assertEqual(session.scalar(select(Reservation.status)), "CANCELED")

    async def test_invalid_creation_leaves_database_empty(self):
        cases = [
            ({"startDate": "2021-02-30"}, self.owner, 422),
            ({"startDate": "2021-10-08T00:00:00Z"}, self.owner, 422),
            ({"startDate": 0}, self.owner, 422),
            ({"endDate": "2021-10-08"}, self.owner, 422),
            ({"endDate": "2021-10-07"}, self.owner, 422),
            ({"paymentUid": "bad"}, self.owner, 422),
            ({"hotelUid": str(uuid4())}, self.owner, 404),
            ({}, auth_headers("  "), 401),
            ({}, auth_headers("x" * 81), 401),
        ]
        for fields, headers, expected in cases:
            with self.subTest(fields=fields, expected=expected):
                response = await self.client.post(
                    self.reservations, json=self.payload | fields, headers=headers,
                )
                self.assertEqual(response.status_code, expected, response.text)
        with Session(self.engine) as session:
            self.assertIsNone(session.scalar(select(Reservation.id)))

    async def test_create_rolls_back_after_database_write(self):
        def fail_before_commit(session):
            session.flush()
            raise RuntimeError("forced failure after insert")

        event.listen(Session, "before_commit", fail_before_commit)
        try:
            with self.assertRaisesRegex(RuntimeError, "forced failure after insert"):
                await self.client.post(self.reservations, json=self.payload, headers=self.owner)
        finally:
            event.remove(Session, "before_commit", fail_before_commit)

        with Session(self.engine) as session:
            self.assertIsNone(session.scalar(select(Reservation.id)))
