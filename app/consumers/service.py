from datetime import date, datetime, timezone
from app.database import execute_query, execute_update, transaction
from app.core.events import audit
from app.payments.service import get_wallet


PUBLIC_FIELDS = "consumer_id,full_name,email,phone,address,consumer_type,agency_id,is_active,cylinder_quota,registered_at AS created_at,kyc_status,kyc_doc_type,kyc_doc_num,kyc_submitted_at"


def _public(record):
    if record and record.get("kyc_doc_num"):
        record["kyc_doc_num"] = "***" + str(record["kyc_doc_num"])[-4:]
    return record


def _get_consumer(consumer_id):
    rows = execute_query("SELECT " + PUBLIC_FIELDS + " FROM consumers WHERE consumer_id=%s AND is_active=TRUE", (consumer_id,))
    return _public(rows[0]) if rows else None


def get_consumer_by_id(consumer_id):
    rows = execute_query("SELECT " + PUBLIC_FIELDS + " FROM consumers WHERE consumer_id=%s", (consumer_id,))
    return _public(rows[0]) if rows else None


def _get_agency(agency_id):
    rows = execute_query("SELECT agency_id,agency_name,address,contact_number,email,region,is_active FROM agencies WHERE agency_id=%s", (agency_id,))
    return rows[0] if rows else None


def list_consumers(page=1, page_size=20, consumer_type=None, agency_id=None, is_active=None, search=None):
    clauses, params = [], []
    for key, value in (("consumer_type", consumer_type.value if hasattr(consumer_type, "value") else consumer_type), ("agency_id", agency_id), ("is_active", is_active)):
        if value is not None:
            clauses.append(key + "=%s")
            params.append(value)
    if search:
        clauses.append("(full_name LIKE %s OR phone LIKE %s)")
        params.extend(("%" + search + "%", "%" + search + "%"))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    count = execute_query("SELECT COUNT(*) AS t FROM consumers" + where, tuple(params))[0]["t"]
    rows = execute_query("SELECT " + PUBLIC_FIELDS + " FROM consumers" + where + " ORDER BY registered_at DESC LIMIT %s OFFSET %s", tuple(params) + (page_size, (page - 1) * page_size))
    return {"results": [_public(row) for row in rows], "total": count, "page": page, "page_size": page_size}


def create_consumer(data):
    if not _get_agency(data.agency_id) or not _get_agency(data.agency_id)["is_active"]:
        raise ValueError("Agency unavailable.")
    if execute_query("SELECT consumer_id FROM consumers WHERE phone=%s", (data.phone,)):
        raise ValueError("Phone is already registered.")
    kind = data.consumer_type.value if hasattr(data.consumer_type, "value") else data.consumer_type
    consumer_id = execute_query("INSERT INTO consumers (full_name,email,phone,address,consumer_type,cylinder_quota,agency_id) VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (data.name, str(data.email), data.phone, data.address, kind, {"domestic": 2, "essential": 5, "commercial": 10}[kind], data.agency_id), fetch=False)
    return get_consumer_by_id(consumer_id)


def update_consumer(consumer_id, data):
    fields = data.model_dump(exclude_none=True)
    fields = {({"name": "full_name"}.get(k, k)): (v.value if hasattr(v, "value") else str(v) if k == "email" else v) for k, v in fields.items()}
    permitted = {"full_name", "email", "phone", "address", "consumer_type", "is_active"}
    if fields.keys() - permitted:
        raise ValueError("Unsupported profile field.")
    with transaction():
        execute_query("SELECT consumer_id FROM consumers WHERE consumer_id=%s FOR UPDATE", (consumer_id,))
        for key in ("phone", "email"):
            if fields.get(key) and execute_query(f"SELECT consumer_id FROM consumers WHERE {key}=%s AND consumer_id!=%s", (fields[key], consumer_id)):
                raise ValueError(key.title() + " is already registered.")
        if fields:
            execute_update("UPDATE consumers SET " + ",".join(k + "=%s" for k in fields) + " WHERE consumer_id=%s", tuple(fields.values()) + (consumer_id,))
        audit({"kind": "consumer", "id": consumer_id}, "consumer.profile_updated", "consumer", consumer_id, {"fields": list(fields)})
        return get_consumer_by_id(consumer_id)


def deactivate_consumer(consumer_id):
    execute_update("UPDATE consumers SET is_active=FALSE WHERE consumer_id=%s", (consumer_id,))


def submit_kyc(consumer_id, doc_type, doc_num):
    doc_type, doc_num = doc_type.strip(), doc_num.strip()
    if not doc_type or len(doc_num) < 4:
        raise ValueError("Document type and a valid document reference are required.")
    with transaction():
        rows = execute_query("SELECT kyc_status FROM consumers WHERE consumer_id=%s FOR UPDATE", (consumer_id,))
        if not rows or rows[0]["kyc_status"] == "verified":
            raise ValueError("Verified documents cannot be replaced through self-service.")
        # Only a masked reference is retained; real document verification remains a separate admin process.
        execute_update("UPDATE consumers SET kyc_status='pending',kyc_doc_type=%s,kyc_doc_num=%s,kyc_submitted_at=NOW() WHERE consumer_id=%s", (doc_type, "***" + doc_num[-4:], consumer_id))
        audit({"kind": "consumer", "id": consumer_id}, "consumer.kyc_submitted", "consumer", consumer_id)
    return get_consumer_by_id(consumer_id)


def update_kyc_status(consumer_id, status):
    if status not in ("unverified", "pending", "verified", "rejected"):
        raise ValueError("Invalid KYC status.")
    execute_update("UPDATE consumers SET kyc_status=%s WHERE consumer_id=%s", (status, consumer_id))
    return get_consumer_by_id(consumer_id)


def add_wallet_funds(*args, **kwargs):
    raise ValueError("Direct wallet credits are disabled. Create and verify a server payment order.")


def deduct_wallet_funds(*args, **kwargs):
    raise ValueError("Use debit_wallet with integer paise and an idempotency key.")


def get_preferences(consumer_id):
    rows = execute_query("SELECT in_app,email,sms,refill_reminders FROM consumer_preferences WHERE consumer_id=%s", (consumer_id,))
    return {k: bool(v) for k, v in rows[0].items()} if rows else {"in_app": True, "email": False, "sms": False, "refill_reminders": False}


def update_preferences(consumer_id, data):
    fields = data.model_dump(exclude_none=True)
    with transaction():
        execute_query("SELECT consumer_id FROM consumers WHERE consumer_id=%s FOR UPDATE", (consumer_id,))
        execute_query("INSERT INTO consumer_preferences (consumer_id) VALUES (%s) ON DUPLICATE KEY UPDATE consumer_id=VALUES(consumer_id)", (consumer_id,), fetch=False)
        if fields:
            execute_update("UPDATE consumer_preferences SET " + ",".join(k + "=%s" for k in fields) + " WHERE consumer_id=%s", tuple(fields.values()) + (consumer_id,))
        audit({"kind": "consumer", "id": consumer_id}, "consumer.preferences_updated", "consumer", consumer_id)
    return get_preferences(consumer_id)


def get_addresses(consumer_id):
    return {"results": execute_query("SELECT * FROM consumer_addresses WHERE consumer_id=%s AND is_active=TRUE ORDER BY is_default DESC,address_id", (consumer_id,))}


def save_address(consumer_id, data, address_id=None):
    fields = data.model_dump(exclude_none=True)
    with transaction():
        execute_query("SELECT consumer_id FROM consumers WHERE consumer_id=%s FOR UPDATE", (consumer_id,))
        if address_id and not execute_query("SELECT address_id FROM consumer_addresses WHERE address_id=%s AND consumer_id=%s AND is_active=TRUE FOR UPDATE", (address_id, consumer_id)):
            raise ValueError("Address not found.")
        if fields.get("is_default"):
            execute_update("UPDATE consumer_addresses SET is_default=FALSE WHERE consumer_id=%s", (consumer_id,))
        if address_id:
            if fields:
                execute_update("UPDATE consumer_addresses SET " + ",".join(k + "=%s" for k in fields) + " WHERE address_id=%s AND consumer_id=%s", tuple(fields.values()) + (address_id, consumer_id))
        else:
            existing = get_addresses(consumer_id)["results"]
            if len(existing) >= 20:
                raise ValueError("At most 20 active saved addresses are allowed.")
            fields["is_default"] = fields["is_default"] or not existing
            address_id = execute_query("INSERT INTO consumer_addresses (consumer_id,label,address_line,city,postal_code,is_default) VALUES (%s,%s,%s,%s,%s,%s)",
                (consumer_id, fields["label"], fields["address_line"], fields["city"], fields["postal_code"], fields["is_default"]), fetch=False)
        return execute_query("SELECT * FROM consumer_addresses WHERE address_id=%s AND consumer_id=%s", (address_id, consumer_id))[0]


def delete_address(consumer_id, address_id):
    with transaction():
        execute_query("SELECT consumer_id FROM consumers WHERE consumer_id=%s FOR UPDATE", (consumer_id,))
        changed = execute_update("UPDATE consumer_addresses SET is_active=FALSE,is_default=FALSE WHERE address_id=%s AND consumer_id=%s AND is_active=TRUE", (address_id, consumer_id))
        if not changed:
            raise ValueError("Address not found.")
        remaining = get_addresses(consumer_id)["results"]
        if remaining and not any(row["is_default"] for row in remaining):
            execute_update("UPDATE consumer_addresses SET is_default=TRUE WHERE address_id=%s", (remaining[0]["address_id"],))
    return {"deleted": True, "address_id": address_id}


def portal(consumer_id):
    from app.bookings.service import eligibility
    record = _get_consumer(consumer_id)
    if not record:
        raise ValueError("Consumer not found.")
    stock = execute_query("SELECT COALESCE(SUM(cylinders_available),0) AS available FROM supply_stock WHERE agency_id=%s", (record["agency_id"],))[0]
    return {"consumer": record, "agency": _get_agency(record["agency_id"]), "eligibility": eligibility(record),
            "stock": {**stock, "allocation_required": True}, "wallet": get_wallet(consumer_id), "preferences": get_preferences(consumer_id)}


def get_cylinder_status(consumer_id):
    record = _get_consumer(consumer_id)
    if not record:
        return None
    rows = execute_query(
        """SELECT delivered_at, cylinders_requested
           FROM bookings
           WHERE consumer_id=%s AND delivery_status='delivered' AND delivered_at IS NOT NULL
           ORDER BY delivered_at DESC LIMIT 6""",
        (consumer_id,),
    )
    prefs = get_preferences(consumer_id)
    last = rows[0]["delivered_at"] if rows else None
    avg_cycle = None
    days_remaining = None
    gas_pct = None
    note = "Statistical estimate requires at least two completed deliveries; no cylinder sensor is attached."
    if len(rows) >= 2:
        timestamps = []
        for item in rows:
            dt = item["delivered_at"]
            if isinstance(dt, str):
                dt = datetime.fromisoformat(dt.rstrip("Z"))
            timestamps.append(dt.replace(tzinfo=None))
        intervals = [
            max(1.0, (timestamps[i] - timestamps[i + 1]).total_seconds() / 86400.0)
            for i in range(len(timestamps) - 1)
        ]
        avg_cycle = round(sum(intervals) / len(intervals), 1)
        elapsed = max(0.0, (datetime.now(timezone.utc).replace(tzinfo=None) - timestamps[0]).total_seconds() / 86400.0)
        days_remaining = max(0, round(avg_cycle - elapsed))
        gas_pct = max(0, min(100, round(100.0 * max(0.0, avg_cycle - elapsed) / avg_cycle)))
        note = f"Statistical cadence estimate from {len(rows)} completed deliveries (avg {avg_cycle} days). Not live telemetry."
    return {
        "last_delivery_date": last,
        "gas_percentage": gas_pct,
        "days_remaining": days_remaining,
        "avg_cycle_days": avg_cycle,
        "sample_deliveries": len(rows),
        "estimate_only": True,
        "auto_refill_enabled": False,
        "refill_reminders": prefs["refill_reminders"],
        "consumer_type": record["consumer_type"],
        "note": note,
    }


def toggle_auto_refill(consumer_id, enabled, agency_id):
    # Consent is stored as a reminder preference; never bypass booking/payment eligibility.
    from app.consumers.schemas import PreferencesUpdate
    update_preferences(consumer_id, PreferencesUpdate(refill_reminders=enabled))
    return {"auto_refill_enabled": False, "refill_reminders": enabled, "auto_booked": False,
            "message": "Refill reminder preference saved. Bookings always require confirmation."}
