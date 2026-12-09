from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from app.bookings.schemas import BookingCreate, BookingCancel, BookingStatusUpdate, BookingStatus, BookingRateAgent
from app.bookings import service
from app.core.access import principal, admin, operator, scope, booking_access
from app.payments.routes import invoke, consumer

router = APIRouter(prefix="/bookings", tags=["Bookings"])


def bind_booking(body, user):
    if user["kind"] == "consumer":
        if body.consumer_id is not None and body.consumer_id != user["id"]:
            raise HTTPException(403, "Cannot book for another consumer.")
        if body.agency_id is not None and body.agency_id != user["agency_id"]:
            raise HTTPException(403, "Cannot book with another agency.")
        return body.model_copy(update={"consumer_id": user["id"], "agency_id": user["agency_id"]})
    if user["kind"] != "admin" or user.get("role") not in ("superadmin", "agency_admin"):
        raise HTTPException(403, "Booking creation is not allowed for this role.")
    if not body.consumer_id or not body.agency_id:
        raise HTTPException(400, "Consumer and agency are required for administrative booking.")
    scope(user, body.agency_id)
    return body


@router.post("/", status_code=201)
def create_booking(body: BookingCreate, user=Depends(principal)):
    return invoke(service.create_booking, bind_booking(body, user), user)


@router.get("/")
def list_bookings(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                  consumer_id: int | None = None, agency_id: int | None = None,
                  status: BookingStatus | None = None, consumer_type: str | None = None,
                  booking_date: date | None = None, user=Depends(principal)):
    if user["kind"] == "consumer":
        if consumer_id is not None and consumer_id != user["id"]:
            raise HTTPException(403, "Cannot list another account's bookings.")
        consumer_id = user["id"]
        agency_id = scope(user, agency_id)
    elif user["kind"] == "admin":
        agency_id = scope(user, agency_id)
    else:
        raise HTTPException(403, "Use the agent delivery assignments endpoint.")
    return service.list_bookings(page, page_size, consumer_id, agency_id, status.value if status else None, consumer_type, booking_date)


@router.get("/priority-queue")
def priority_queue(agency_id: int | None = None, user=Depends(admin)):
    return {"results": service.get_priority_queue(scope(user, agency_id))}


@router.get("/consumer/{consumer_id}/history")
def consumer_history(consumer_id: int, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), user=Depends(principal)):
    return list_bookings(page, page_size, consumer_id, None, None, None, None, user)


@router.get("/{booking_id}")
def get_booking(booking_id: int, user=Depends(principal)):
    if user["kind"] == "agent":
        raise HTTPException(403, "Use the privacy-filtered agent delivery endpoint.")
    return booking_access(user, service.get_booking_by_id(booking_id))


@router.get("/{booking_id}/timeline")
def timeline(booking_id: int, user=Depends(principal)):
    get_booking(booking_id, user)
    return service.timeline(booking_id)


@router.post("/{booking_id}/cancel")
def cancel_booking(booking_id: int, body: BookingCancel, user=Depends(principal)):
    if user["kind"] == "agent":
        raise HTTPException(403, "Agents cannot cancel consumer bookings.")
    booking_access(user, service.get_booking_by_id(booking_id), write=True)
    return invoke(service.cancel_booking, booking_id, body.cancellation_reason, user)


@router.patch("/{booking_id}/status")
def update_status(booking_id: int, body: BookingStatusUpdate, user=Depends(operator)):
    booking_access(user, service.get_booking_by_id(booking_id), write=True)
    return invoke(service.update_status, booking_id, body.status, user)


@router.post("/{booking_id}/rate-agent")
def rate_agent(booking_id: int, body: BookingRateAgent, user=Depends(consumer)):
    booking_access(user, service.get_booking_by_id(booking_id), write=True)
    return invoke(service.rate_agent, booking_id, body.rating, body.feedback)
