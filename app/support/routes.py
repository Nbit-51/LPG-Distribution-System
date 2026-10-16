from typing import Optional

from fastapi import APIRouter, Depends

from app.core.access import operator, principal
from app.support import schemas, service

router = APIRouter(prefix="/support", tags=["Support"])


@router.post("/tickets", response_model=schemas.TicketResponse, status_code=201)
def create_ticket(body: schemas.TicketCreate, user=Depends(principal)):
    return service.create_ticket(user, body)


@router.get("/tickets", response_model=list[schemas.TicketResponse])
def tickets(agency_id: Optional[int] = None, user=Depends(principal)):
    return service.list_tickets(user, agency_id)


@router.get("/tickets/{ticket_id}", response_model=schemas.TicketResponse)
def ticket(ticket_id: int, user=Depends(principal)):
    return service.ticket_access(user, service.get_ticket_by_id(ticket_id))


@router.get("/tickets/{ticket_id}/messages")
def messages(ticket_id: int, user=Depends(principal)):
    return service.messages(ticket_id, user)


@router.post("/tickets/{ticket_id}/messages", status_code=201)
def reply(ticket_id: int, body: schemas.TicketMessage, user=Depends(principal)):
    return service.add_message(ticket_id, user, body.message)


@router.patch("/tickets/{ticket_id}")
def manage(ticket_id: int, body: schemas.TicketUpdate, user=Depends(operator)):
    service.add_message(ticket_id, user, body.message, body.status)
    return service.get_ticket_by_id(ticket_id)
