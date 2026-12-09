from fastapi import APIRouter, Depends, HTTPException, Query
from app.core.access import admin, operator, scope
from app.agencies.schemas import AgencyCreate, AgencyUpdate, AgencyResponse, AgencyListResponse
from app.agencies import service

router = APIRouter(prefix="/agencies", tags=["Agencies"])


@router.get("/")
def list_agencies(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), region: str | None = None, is_active: bool | None = None):
    # Signup discovery is public, but never exposes inventory, internal thresholds or inactive agencies.
    return service.list_agencies(page, page_size, region, True, public=True)


@router.get("/manage", response_model=AgencyListResponse)
def manage(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), region: str | None = None,
           is_active: bool | None = None, agency_id: int | None = None,
           search: str | None = Query(None, max_length=100), user=Depends(admin)):
    return service.list_agencies(page, page_size, region, is_active, scope(user, agency_id), search=search)


@router.post("/", response_model=AgencyResponse, status_code=201)
def create_agency(body: AgencyCreate, user=Depends(operator)):
    if user.get("role") != "superadmin":
        raise HTTPException(403, "Only a global administrator can create agencies.")
    return service.create_agency(body, user)


@router.get("/stock")
def all_agency_stock(agency_id: int | None = None, user=Depends(admin)):
    return service.get_all_agency_stock(scope(user, agency_id))


@router.get("/{agency_id}", response_model=AgencyResponse)
def get_agency(agency_id: int, user=Depends(admin)):
    scope(user, agency_id)
    record = service.get_agency_by_id(agency_id)
    if not record:
        raise HTTPException(404, "Agency not found.")
    return record


@router.get("/{agency_id}/stock")
def agency_stock(agency_id: int, user=Depends(admin)):
    scope(user, agency_id)
    record = service.get_agency_stock_summary(agency_id)
    if not record:
        raise HTTPException(404, "Agency not found.")
    return record


@router.patch("/{agency_id}", response_model=AgencyResponse)
def update_agency(agency_id: int, body: AgencyUpdate, user=Depends(operator)):
    scope(user, agency_id)
    try:
        return service.update_agency(agency_id, body, user)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.delete("/{agency_id}")
def deactivate_agency(agency_id: int, user=Depends(operator)):
    scope(user, agency_id)
    try:
        service.deactivate_agency(agency_id, user)
        return {"message": "Agency suspended."}
    except ValueError as exc:
        raise HTTPException(404, str(exc))
