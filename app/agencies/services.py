"""Compatibility imports; the implementation lives in service.py."""
from app.agencies.service import (
    create_agency, get_agency_by_id, list_agencies, update_agency,
    deactivate_agency, get_agency_stock_summary, get_all_agency_stock,
)
