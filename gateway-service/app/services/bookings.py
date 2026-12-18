import asyncio
import logging
from collections.abc import Awaitable
from uuid import UUID

from rsoi_auth import Principal
from app.clients.loyalty import LoyaltyClient
from app.clients.payments import PaymentClient
from app.clients.reservations import ReservationClient, ReservationRecord
from app.errors import GatewayError, InvalidBooking, ServiceUnavailable, UpstreamError
from app.resilience.loyalty_retry import LoyaltyCancellationQueue
from app.schemas.loyalty import LoyaltyInfoResponse
from app.schemas.reservations import (
    CreateReservationRequest,
    CreateReservationResponse,
    PaymentInfo,
    ReservationResponse,
    UnavailableDetails,
    UserInfoResponse,
)

logger = logging.getLogger(__name__)


class BookingService:
    def __init__(
        self, reservations: ReservationClient, payments: PaymentClient, loyalty: LoyaltyClient,
        loyalty_retries: LoyaltyCancellationQueue,
    ) -> None:
        self._reservations = reservations
        self._payments = payments
        self._loyalty = loyalty
        self._loyalty_retries = loyalty_retries
        self._payment_reads = asyncio.Semaphore(10)

    async def get_loyalty(self, principal: Principal) -> LoyaltyInfoResponse:
        return await self._loyalty.get_loyalty(principal)

    async def get_user_info(self, principal: Principal) -> UserInfoResponse:
        reservations, loyalty = await asyncio.gather(
            self.list_reservations(principal), self._get_optional_loyalty(principal),
        )
        return UserInfoResponse(reservations=reservations, loyalty=loyalty)

    async def _get_optional_loyalty(self, principal: Principal) -> LoyaltyInfoResponse | UnavailableDetails:
        try:
            return await self.get_loyalty(principal)
        except UpstreamError as exc:
            if exc.rejected:
                raise
            return UnavailableDetails()

    async def list_reservations(self, principal: Principal) -> list[ReservationResponse]:
        records = await self._reservations.list_reservations(principal)
        return await asyncio.gather(*(self._with_payment(principal, record) for record in records))

    async def get_reservation(self, principal: Principal, uid: UUID) -> ReservationResponse:
        record = await self._get_owned_reservation(principal, uid)
        return await self._with_payment(principal, record)

    async def _get_owned_reservation(self, principal: Principal, uid: UUID) -> ReservationRecord:
        try:
            return await self._reservations.get_reservation(principal, uid)
        except UpstreamError as exc:
            if exc.upstream_status == 404:
                raise GatewayError(404, "Бронирование не найдено") from exc
            raise

    async def _with_payment(self, principal: Principal, record: ReservationRecord) -> ReservationResponse:
        payment: PaymentInfo | UnavailableDetails
        try:
            async with self._payment_reads:
                details = await self._payments.get_payment(principal, record.payment_uid)
            payment = PaymentInfo(status=details.status, price=details.price)
        except UpstreamError as exc:
            if exc.rejected and exc.upstream_status != 404:
                raise
            payment = UnavailableDetails()
        return ReservationResponse(
            reservation_uid=record.reservation_uid,
            hotel=record.hotel,
            start_date=record.start_date,
            end_date=record.end_date,
            status=record.status,
            payment=payment,
        )

    async def create_reservation(
        self, principal: Principal, request: CreateReservationRequest
    ) -> CreateReservationResponse:
        try:
            hotel = await self._reservations.get_hotel(principal, request.hotel_uid)
        except UpstreamError as exc:
            if exc.upstream_status == 404:
                raise InvalidBooking("hotelUid", "Отель не найден") from exc
            raise

        loyalty = await self._loyalty.get_loyalty(principal)
        nights = (request.end_date - request.start_date).days
        # Payment stores integer prices. Round half up in the same monetary units.
        price = (hotel.price * nights * (100 - loyalty.discount) + 50) // 100
        if not 0 <= price <= 2_147_483_647:
            raise InvalidBooking("endDate", "Стоимость бронирования вне допустимого диапазона")

        payment = await self._payments.create_payment(principal, price)
        try:
            record = await self._reservations.create_reservation(
                principal, request, payment.payment_uid,
            )
        except UpstreamError as exc:
            if exc.rejected:
                await self._compensate(
                    "payment", payment.payment_uid, self._payments.cancel_payment(principal, payment.payment_uid),
                )
            else:
                logger.error("Unconfirmed reservation creation for payment %s", payment.payment_uid)
            if exc.upstream_status == 404:
                raise InvalidBooking("hotelUid", "Отель не найден") from exc
            raise

        try:
            await self._loyalty.register_reservation(principal, record.reservation_uid)
        except UpstreamError:
            await self._compensate_booking(principal, record)
            raise

        return CreateReservationResponse(
            reservation_uid=record.reservation_uid,
            hotel_uid=hotel.hotel_uid,
            start_date=request.start_date,
            end_date=request.end_date,
            discount=loyalty.discount,
            status=record.status,
            payment=PaymentInfo(status=payment.status, price=payment.price),
        )

    async def cancel_reservation(self, principal: Principal, uid: UUID) -> None:
        record = await self._get_owned_reservation(principal, uid)
        await self._payments.cancel_payment(principal, record.payment_uid)
        await self._reservations.cancel_reservation(principal, uid)
        await self._cancel_loyalty_or_queue(principal, uid)

    async def _cancel_loyalty_or_queue(self, principal: Principal, uid: UUID) -> None:
        try:
            await self._loyalty.cancel_reservation(principal, uid)
        except ServiceUnavailable:
            self._loyalty_retries.enqueue(principal, uid)

    async def _compensate_booking(self, principal: Principal, record: ReservationRecord) -> None:
        uid = record.reservation_uid
        # Keep the payment active if cancellation of the booking cannot be confirmed.
        if await self._compensate("reservation", uid, self._reservations.cancel_reservation(principal, uid)):
            await asyncio.gather(
                self._compensate(
                    "payment", record.payment_uid, self._payments.cancel_payment(principal, record.payment_uid),
                ),
                self._compensate("loyalty", uid, self._cancel_loyalty_or_queue(principal, uid)),
            )

    @staticmethod
    async def _compensate(operation: str, uid: UUID, request: Awaitable[None]) -> bool:
        try:
            await request
            return True
        except UpstreamError as exc:
            logger.error("Compensation failed for %s %s (status %s)", operation, uid, exc.status_code)
            return False
