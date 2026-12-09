from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response

from app.core.access import admin, operator, principal, scope
from app.database import execute_query, execute_update
from app.delivery import service as delivery
from app.delivery_agents import schemas, service

router = APIRouter(tags=["Delivery"])


def approved_agent(user=Depends(principal)):
    return delivery.require_approved(user)


def consumer(user=Depends(principal)):
    if user["kind"] != "consumer":
        raise HTTPException(403, "Consumer access required.")
    return user


@router.get("/agent/bookings")
def agent_bookings(user=Depends(approved_agent)):
    return service.list_agent_bookings(user["id"])


@router.get("/agent/bookings/available")
def available_bookings(user=Depends(approved_agent)):
    return service.list_available_bookings(user["agency_id"])


@router.get("/agent/bookings/{booking_id}/details")
def agent_booking(booking_id: int, user=Depends(approved_agent)):
    booking = service.get_agent_booking_detail(booking_id, user["id"])
    if not booking:
        raise HTTPException(404, "Assigned booking not found.")
    return booking


@router.patch("/agent/bookings/{booking_id}/status")
def update_status(booking_id: int, body: schemas.DeliveryStatusUpdate, user=Depends(approved_agent)):
    if body.status == "delivered":
        raise HTTPException(409, "Use delivery verification to complete a booking.")
    if body.status in {"delayed", "customer_not_home"}:
        raise HTTPException(409, "Report a failed delivery with a reason, or open a support ticket.")
    return delivery.transition(booking_id, body.status, user, body.reason)


@router.post("/agent/bookings/{booking_id}/complete")
def complete(booking_id: int, body: schemas.VerificationComplete, user=Depends(approved_agent)):
    return delivery.complete(booking_id, user, body.code, body.method, body.assignment_id, body.empty_returned)


@router.post("/agent/bookings/{booking_id}/empty-return")
def agent_empty_return(booking_id: int, body: schemas.EmptyReturnCreate, user=Depends(approved_agent)):
    return delivery.record_empty_return(booking_id, body.quantity, user)


@router.post("/agent/bookings/{booking_id}/claim")
def claim(booking_id: int, user=Depends(approved_agent)):
    return delivery.assign(booking_id, user["id"], user, claim=True)


@router.patch("/agent/availability")
def availability(body: schemas.AvailabilityUpdate, user=Depends(approved_agent)):
    return service.set_availability(user, body.available)


@router.get("/agent/earnings")
def earnings(user=Depends(approved_agent)):
    history = [b for b in service.list_agent_bookings(user["id"]) if b["state"] == "delivered"]
    return {"agent_id": user["id"], "total_delivered": len(history), "total_earnings": None,
            "payout_status": "not_configured", "history": history}


@router.post("/agent/bookings/{booking_id}/expire-approval")
def expire(booking_id: int, user=Depends(approved_agent)):
    return delivery.expire_approval(booking_id, user)


@router.get("/consumer/bookings/{booking_id}/delivery")
def consumer_delivery(booking_id: int, user=Depends(consumer)):
    return delivery.consumer_delivery(booking_id, user)


@router.post("/consumer/bookings/{booking_id}/agent-approval")
def approve_agent(booking_id: int, body: schemas.ConsumerApproval, user=Depends(consumer)):
    return delivery.consumer_decision(booking_id, body.approved, user, body.reason)


@router.post("/consumer/bookings/{booking_id}/verification")
def verification(booking_id: int, response: Response, user=Depends(consumer)):
    response.headers["Cache-Control"] = "no-store"
    return delivery.issue_verification(booking_id, user)


@router.post("/consumer/bookings/{booking_id}/dispute")
def dispute(booking_id: int, body: schemas.Reason, user=Depends(consumer)):
    return delivery.dispute(booking_id, user, body.reason)


@router.patch("/consumer/bookings/{booking_id}/instructions")
def instructions(booking_id: int, body: schemas.DeliveryInstructionsUpdate, user=Depends(consumer)):
    with delivery.locked_booking(booking_id, user) as booking:
        if booking["status"] == "cancelled" or booking.get("delivery_status") in {"delivered", "disputed"}:
            raise HTTPException(409, "This delivery no longer accepts instructions.")
        execute_update("UPDATE bookings SET delivery_instructions=%s WHERE booking_id=%s", (body.delivery_instructions, booking_id))
        delivery.audit(user, "delivery.instructions_updated", "booking", booking_id)
    return {"message": "Delivery instructions saved."}


@router.get("/consumer/bookings/{booking_id}/tracking")
def tracking(booking_id: int, user=Depends(consumer)):
    delivery.consumer_delivery(booking_id, user)
    return {"booking_id": booking_id, "active": False, "tracking_available": False,
            "message": "Live location sharing is not enabled. Delivery status remains available."}


@router.get("/bookings/{booking_id}/chat")
def chat(booking_id: int, user=Depends(principal)):
    service.chat_access(booking_id, user)
    return service.get_chat_history(booking_id)


@router.post("/bookings/{booking_id}/chat")
def send_chat(booking_id: int, body: schemas.ChatMessageCreate, user=Depends(principal)):
    return service.post_chat_message(booking_id, user, body.message)


@router.post("/admin/delivery-agents", response_model=schemas.DeliveryAgentResponse, status_code=201)
def create_agent(body: schemas.DeliveryAgentCreate, user=Depends(operator)):
    try:
        return service.create_delivery_agent(body.full_name, body.phone, body.agency_id, body.password, user)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("/admin/delivery-agents")
def list_agents(agency_id: Optional[int] = None, user=Depends(admin)):
    return service.list_delivery_agents(scope(user, agency_id))


@router.get("/admin/delivery-agents/metrics")
def metrics(agency_id: Optional[int] = None, user=Depends(admin)):
    return service.get_delivery_agents_metrics(scope(user, agency_id))


@router.patch("/admin/delivery-agents/{agent_id}/approval")
def review(agent_id: int, body: schemas.AgentReview, user=Depends(operator)):
    return service.review_agent(agent_id, body.approval_status, body.reason, user)


@router.delete("/admin/delivery-agents/{agent_id}")
def deactivate(agent_id: int, user=Depends(operator)):
    return service.review_agent(agent_id, "suspended", "Account suspended by administrator.", user)


@router.post("/admin/bookings/{booking_id}/assign")
def assign(booking_id: int, body: Optional[schemas.AssignmentCreate] = None, agent_id: Optional[int] = None, user=Depends(operator)):
    selected = body.agent_id if body else agent_id
    if not selected:
        raise HTTPException(422, "Select an approved, available agent.")
    if body and agent_id is not None and agent_id != body.agent_id:
        raise HTTPException(422, "Conflicting agent identifiers.")
    return delivery.assign(booking_id, selected, user, body.reason if body else None)


@router.post("/admin/bookings/{booking_id}/expire-approval")
def admin_expire(booking_id: int, user=Depends(operator)):
    return delivery.expire_approval(booking_id, user)


@router.get("/admin/delivery-assignments")
def assignments(agency_id: Optional[int] = None, user=Depends(admin)):
    agency = scope(user, agency_id)
    return execute_query("SELECT * FROM delivery_assignments" + (" WHERE agency_id=%s" if agency is not None else "") + " ORDER BY assignment_id DESC LIMIT 500",
                         (agency,) if agency is not None else ())


@router.post("/admin/bookings/{booking_id}/confirm-return")
def confirm_return(booking_id: int, body: schemas.Reason, user=Depends(operator)):
    return delivery.confirm_return(booking_id, user, body.reason)
