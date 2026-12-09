from app.database import execute_query, execute_update, transaction
from app.core.events import audit
from app.supply.service import get_agency_summary


def create_agency(data, actor):
    fields = data.model_dump()
    with transaction():
        agency_id = execute_query(
            f"INSERT INTO agencies ({','.join(fields)}) VALUES ({','.join(['%s'] * len(fields))})",
            tuple(fields.values()), fetch=False)
        audit(actor, "agency.created", "agency", agency_id, fields)
        return get_agency_by_id(agency_id)


def get_agency_by_id(agency_id):
    rows = execute_query("SELECT * FROM agencies WHERE agency_id=%s", (agency_id,))
    return rows[0] if rows else None


def list_agencies(page=1, page_size=20, region=None, is_active=None, agency_id=None, public=False, search=None):
    conditions, params = [], []
    if region:
        conditions.append("region=%s")
        params.append(region)
    if is_active is not None:
        conditions.append("is_active=%s")
        params.append(is_active)
    if agency_id is not None:
        conditions.append("agency_id=%s")
        params.append(agency_id)
    if search and search.strip():
        term = "%" + search.strip() + "%"
        conditions.append("(agency_name LIKE %s OR address LIKE %s OR COALESCE(coverage_areas,'') LIKE %s OR COALESCE(region,'') LIKE %s)")
        params.extend((term, term, term, term))
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    total = execute_query(f"SELECT COUNT(*) t FROM agencies {where}", tuple(params))[0]["t"]
    columns = "agency_id,agency_name,address,region,contact_number,latitude,longitude,is_active,coverage_areas" if public else "*"
    rows = execute_query(f"SELECT {columns} FROM agencies {where} ORDER BY agency_name,agency_id LIMIT %s OFFSET %s", tuple(params) + (page_size, (page - 1) * page_size))
    return {"total": total, "page": page, "page_size": page_size, "results": rows}


def update_agency(agency_id, data, actor):
    with transaction():
        rows = execute_query("SELECT * FROM agencies WHERE agency_id=%s FOR UPDATE", (agency_id,))
        if not rows:
            raise ValueError("Agency not found.")
        fields = {key: value for key, value in data.model_dump(exclude_unset=True).items() if value is not None}
        if fields:
            execute_update(f"UPDATE agencies SET {','.join(key + '=%s' for key in fields)} WHERE agency_id=%s", tuple(fields.values()) + (agency_id,))
            audit(actor, "agency.updated", "agency", agency_id, fields)
        return get_agency_by_id(agency_id)


def deactivate_agency(agency_id, actor):
    from app.agencies.schemas import AgencyUpdate
    return update_agency(agency_id, AgencyUpdate(is_active=False), actor)


def get_agency_stock_summary(agency_id):
    rows = get_agency_summary(agency_id)
    return rows[0] if rows else None


def get_all_agency_stock(agency_id=None):
    return get_agency_summary(agency_id)
