from fastapi import APIRouter, Depends, HTTPException, Query
from app.core.access import admin, operator, scope
from app.delivery import service as delivery_svc
from app.delivery_agents.schemas import EmptyReturnCreate
from app.supply.schemas import SupplyCreate, SupplyResponse, SupplyListResponse, TransferInput, AdjustmentInput
from app.supply import service

router = APIRouter(prefix="/supply", tags=["Supply"])


@router.post("/", response_model=SupplyResponse, status_code=201)
def add_stock(body: SupplyCreate, user=Depends(operator)):
    scope(user, body.agency_id)
    try:
        return service.add_stock(body, user)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.get("/", response_model=SupplyListResponse)
def list_stock(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), agency_id: int | None = None, user=Depends(admin)):
    return service.list_stock(page, page_size, scope(user, agency_id))


@router.get("/summary")
def stock_summary(agency_id: int | None = None, user=Depends(admin)):
    return service.get_agency_summary(scope(user, agency_id))


@router.get("/low-stock")
def low_stock(threshold: int | None = Query(None, ge=0, le=1000000000), agency_id: int | None = None, user=Depends(admin)):
    return service.get_low_stock_agencies(threshold, scope(user, agency_id))


@router.get("/movements")
def movements(agency_id: int | None = None, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100), user=Depends(admin)):
    return service.list_movements(scope(user, agency_id), page, page_size)


@router.post("/transfers")
def transfer(body: TransferInput, user=Depends(operator)):
    scope(user, body.source_agency_id)
    scope(user, body.target_agency_id)
    try:
        return service.transfer_stock(body.source_agency_id, body.target_agency_id, body.quantity, user, body.notes)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.post("/adjustments")
def adjustment(body: AdjustmentInput, user=Depends(operator)):
    scope(user, body.agency_id)
    try:
        return service.adjust_stock(body.agency_id, body.delta, user, body.notes)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.post("/bookings/{booking_id}/empty-return")
def operator_empty_return(booking_id: int, body: EmptyReturnCreate, user=Depends(operator)):
    return delivery_svc.record_empty_return(booking_id, body.quantity, user)


@router.get("/{stock_id}", response_model=SupplyResponse)
def get_stock(stock_id: int, user=Depends(admin)):
    record = service.get_stock_by_id(stock_id)
    if not record:
        raise HTTPException(404, "Stock not found.")
    scope(user, record["agency_id"])
    return record
