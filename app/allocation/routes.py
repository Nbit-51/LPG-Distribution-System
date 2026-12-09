from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.access import admin, operator, scope
from app.allocation import service
from app.allocation.simulation import MockBooking, SimulationInput, simulate

router = APIRouter(prefix="/allocation", tags=["Allocation & Crisis"])


class CrisisActivate(BaseModel):
    threshold_cylinders: int = Field(ge=0, le=1000000000)
    notes: str | None = Field(None, max_length=2000)


class PolicyUpdate(BaseModel):
    ageing_rate: float = Field(ge=0, le=10, allow_inf_nan=False)
    notes: str = Field(min_length=5, max_length=1000)


@router.post("/simulate")
def simulate_allocation(body: SimulationInput):
    return simulate(body)


@router.post("/run/{agency_id}")
def run_allocation(agency_id: int, user=Depends(operator)):
    scope(user, agency_id)
    try:
        return service.run_allocation(agency_id, user)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.get("/history")
def allocation_history(agency_id: int | None = None, page: int = Query(1, ge=1),
                       page_size: int = Query(20, ge=1, le=100), user=Depends(admin)):
    return service.get_allocation_history(scope(user, agency_id), page, page_size)


@router.get("/policy/{agency_id}")
def policy(agency_id: int, user=Depends(admin)):
    scope(user, agency_id)
    return service.get_policy(agency_id)


@router.put("/policy/{agency_id}")
def update_policy(agency_id: int, body: PolicyUpdate, user=Depends(operator)):
    scope(user, agency_id)
    try:
        return service.update_policy(agency_id, body.ageing_rate, body.notes, user)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.post("/crisis/{agency_id}/activate")
def activate_crisis(agency_id: int, body: CrisisActivate, user=Depends(operator)):
    scope(user, agency_id)
    try:
        return service.activate_crisis(agency_id, body.threshold_cylinders, body.notes, user)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.post("/crisis/{agency_id}/resolve")
def resolve_crisis(agency_id: int, user=Depends(operator)):
    scope(user, agency_id)
    try:
        return service.resolve_crisis(agency_id, user)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.get("/crisis/{agency_id}/status")
def crisis_status(agency_id: int, user=Depends(admin)):
    scope(user, agency_id)
    return service.get_crisis_status(agency_id)


@router.get("/shortage/{agency_id}")
def detect_shortage(agency_id: int, user=Depends(admin)):
    scope(user, agency_id)
    return service.detect_shortage(agency_id)


@router.get("/shortages")
def all_shortages(agency_id: int | None = None, user=Depends(admin)):
    return service.get_all_shortages(scope(user, agency_id))


@router.get("/report/demand-supply")
def demand_supply_report(agency_id: int | None = None, user=Depends(admin)):
    return service.get_demand_supply_report(scope(user, agency_id))


@router.get("/live-snapshot/{agency_id}")
def live_snapshot(agency_id: int, user=Depends(admin)):
    scope(user, agency_id)
    return service.live_snapshot(agency_id)
