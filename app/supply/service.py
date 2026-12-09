"""Inventory mutations lock agencies before stock/bookings in a shared transaction."""

from app.database import execute_query, execute_update, transaction
from app.core.events import audit
from app.supply.schemas import SupplyCreate


def lock_agency(agency_id, *, active=True):
    rows = execute_query("SELECT * FROM agencies WHERE agency_id=%s FOR UPDATE", (agency_id,))
    if not rows or (active and not rows[0]["is_active"]):
        raise ValueError("Agency not found or inactive.")
    execute_query("INSERT IGNORE INTO inventory_balances (agency_id) VALUES (%s)", (agency_id,), fetch=False)
    return rows[0]


def append_movement(agency_id, movement_type, quantity, actor, *, booking_id=None,
                    stock_id=None, reference=None, idempotency_key=None, notes=None):
    if quantity <= 0:
        raise ValueError("Movement quantity must be positive.")
    return execute_query("""INSERT INTO inventory_movements
        (agency_id,stock_id,booking_id,movement_type,quantity,actor_type,actor_id,reference,idempotency_key,notes)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (agency_id, stock_id, booking_id, movement_type, quantity, actor.get("kind", "system"),
         actor.get("id"), reference, idempotency_key, notes), fetch=False)


def add_stock(data: SupplyCreate, actor=None) -> dict:
    actor = actor or {"kind": "system", "id": None}
    with transaction():
        lock_agency(data.agency_id)
        stock_id = execute_query("""INSERT INTO supply_stock
            (agency_id,cylinders_received,cylinders_available,cylinders_allocated,supply_date,supplier_name,notes)
            VALUES (%s,%s,%s,0,%s,%s,%s)""",
            (data.agency_id, data.cylinders_received, data.cylinders_received,
             data.supply_date, data.supplier_name, data.notes), fetch=False)
        append_movement(data.agency_id, "received", data.cylinders_received, actor, stock_id=stock_id, notes=data.notes)
        audit(actor, "inventory.received", "stock", stock_id, {"quantity": data.cylinders_received})
        return get_stock_by_id(stock_id)


def get_stock_by_id(stock_id):
    rows = execute_query("""SELECT s.*,a.agency_name FROM supply_stock s
        JOIN agencies a ON s.agency_id=a.agency_id WHERE s.stock_id=%s""", (stock_id,))
    return rows[0] if rows else None


def list_stock(page=1, page_size=20, agency_id=None):
    where = "WHERE s.agency_id=%s" if agency_id is not None else ""
    params = (agency_id,) if agency_id is not None else ()
    total = execute_query(f"SELECT COUNT(*) t FROM supply_stock s {where}", params)[0]["t"]
    rows = execute_query(f"""SELECT s.*,a.agency_name FROM supply_stock s
        JOIN agencies a ON s.agency_id=a.agency_id {where}
        ORDER BY s.supply_date DESC,s.stock_id DESC LIMIT %s OFFSET %s""",
        params + (page_size, (page - 1) * page_size))
    return {"total": total, "page": page, "page_size": page_size, "results": rows}


def get_agency_summary(agency_id=None):
    where = "WHERE a.agency_id=%s" if agency_id is not None else ""
    params = (agency_id,) if agency_id is not None else ()
    return execute_query(f"""SELECT a.agency_id,a.agency_name,a.region,a.reorder_threshold,
        COALESCE(s.total_received,0) total_received, COALESCE(s.total_available,0) total_available,
        COALESCE(s.total_allocated,0) total_allocated,
        COALESCE(i.reserved,0) reserved,COALESCE(i.dispatched,0) dispatched,
        COALESCE(i.delivered,0) delivered,COALESCE(i.returned,0) returned,COALESCE(i.damaged,0) damaged
        FROM agencies a LEFT JOIN (
        SELECT agency_id,SUM(cylinders_received) total_received,SUM(cylinders_available) total_available,
        SUM(cylinders_allocated) total_allocated FROM supply_stock GROUP BY agency_id
        ) s ON s.agency_id=a.agency_id LEFT JOIN inventory_balances i ON i.agency_id=a.agency_id
        {where} ORDER BY a.agency_id""", params)


def get_low_stock_agencies(threshold=None, agency_id=None):
    return [row for row in get_agency_summary(agency_id)
            if row["total_available"] <= (threshold if threshold is not None else row["reorder_threshold"])]


def reserve_stock(booking, batches, quantity, score, actor):
    """Caller owns the agency, booking and FIFO batch locks and transaction."""
    if quantity <= 0 or quantity + booking.get("allocated_quantity", 0) > booking["cylinders_requested"]:
        raise ValueError("Invalid reservation quantity.")
    remaining = quantity
    for batch in batches:
        take = min(remaining, batch["cylinders_available"])
        if not take:
            continue
        if execute_update("""UPDATE supply_stock SET cylinders_available=cylinders_available-%s,
            cylinders_allocated=cylinders_allocated+%s
            WHERE stock_id=%s AND agency_id=%s AND cylinders_available>=%s""",
            (take, take, batch["stock_id"], booking["agency_id"], take)) != 1:
            raise ValueError("Stock changed while reserving; retry allocation.")
        execute_query("""INSERT INTO allocations
            (booking_id,stock_id,cylinders_allocated,priority_score,allocated_by_admin)
            VALUES (%s,%s,%s,%s,%s)""",
            (booking["booking_id"], batch["stock_id"], take, score, actor["id"]), fetch=False)
        append_movement(booking["agency_id"], "reserved", take, actor,
                        booking_id=booking["booking_id"], stock_id=batch["stock_id"])
        batch["cylinders_available"] -= take
        remaining -= take
        if remaining == 0:
            break
    if remaining:
        raise ValueError("Insufficient stock to reserve.")
    execute_query("""INSERT INTO inventory_reservations (booking_id,agency_id,reserved)
        VALUES (%s,%s,%s) ON DUPLICATE KEY UPDATE reserved=reserved+VALUES(reserved)""",
        (booking["booking_id"], booking["agency_id"], quantity), fetch=False)
    execute_update("UPDATE inventory_balances SET reserved=reserved+%s WHERE agency_id=%s",
                   (quantity, booking["agency_id"]))
    updated = booking.get("allocated_quantity", 0) + quantity
    if execute_update("""UPDATE bookings SET allocated_quantity=%s,status=%s
        WHERE booking_id=%s AND status IN ('pending','approved')""",
        (updated, "allocated" if updated == booking["cylinders_requested"] else "pending", booking["booking_id"])) != 1:
        raise ValueError("Booking changed while reserving.")
    return updated


def record_booking_movement(booking, movement_type, actor, quantity=None):
    """Transaction-aware delivery hook. Returns are reserved for retry, not sale."""
    quantity = booking["cylinders_requested"] if quantity is None else quantity
    if not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("Movement quantity must be positive.")
    transitions = {"dispatched": ("reserved", "dispatched"),
                   "delivered": ("dispatched", "delivered"), "returned": ("dispatched", "reserved")}
    if movement_type not in (*transitions, "damaged", "empty_returned"):
        raise ValueError("Unsupported booking movement.")
    with transaction():
        lock_agency(booking["agency_id"], active=False)
        reservation = execute_query("SELECT * FROM inventory_reservations WHERE booking_id=%s FOR UPDATE", (booking["booking_id"],))
        if not reservation:
            raise ValueError("No inventory reservation; reconcile legacy allocation before delivery.")
        row = reservation[0]
        key = f"booking:{booking['booking_id']}:assignment:{booking.get('current_assignment_id') or booking.get('assignment_id') or 0}:{movement_type}"
        prior = execute_query("SELECT movement_id,quantity FROM inventory_movements WHERE idempotency_key=%s", (key,))
        if prior:
            if prior[0]["quantity"] != quantity:
                raise ValueError("Repeated movement quantity differs from original.")
            return {"movement_id": prior[0]["movement_id"], "duplicate": True}
        if movement_type == "empty_returned":
            if row["delivered"] - row.get("empty_returned", 0) < quantity:
                raise ValueError("Empty returns exceed delivered cylinders.")
            execute_update("UPDATE inventory_reservations SET empty_returned=empty_returned+%s WHERE booking_id=%s", (quantity, booking["booking_id"]))
            execute_update("UPDATE inventory_balances SET returned=returned+%s WHERE agency_id=%s", (quantity, booking["agency_id"]))
        else:
            source, target = (("dispatched" if row["dispatched"] >= quantity else "reserved"), "damaged") if movement_type == "damaged" else transitions[movement_type]
            if row[source] < quantity:
                raise ValueError(f"Insufficient {source} inventory for this transition.")
            for table, column, identifier in (("inventory_reservations", "booking_id", booking["booking_id"]),
                                               ("inventory_balances", "agency_id", booking["agency_id"])):
                if execute_update(f"""UPDATE {table} SET {source}={source}-%s,{target}={target}+%s
                    WHERE {column}=%s AND {source}>=%s""", (quantity, quantity, identifier, quantity)) != 1:
                    raise ValueError("Inventory balance mismatch; reconciliation required.")
            if movement_type == "returned":
                execute_update("UPDATE inventory_balances SET returned=returned+%s WHERE agency_id=%s", (quantity, booking["agency_id"]))
            if movement_type == "damaged":
                execute_update("UPDATE bookings SET allocated_quantity=allocated_quantity-%s,status='pending' WHERE booking_id=%s AND allocated_quantity>=%s", (quantity, booking["booking_id"], quantity))
        movement_id = append_movement(booking["agency_id"], movement_type, quantity, actor,
                                      booking_id=booking["booking_id"], idempotency_key=key)
        audit(actor, "inventory." + movement_type, "booking", booking["booking_id"], {"quantity": quantity})
        return {"movement_id": movement_id, "duplicate": False}


def release_booking_inventory(booking, actor):
    """Release an undispatched reservation on cancellation; retain allocation history."""
    with transaction():
        lock_agency(booking["agency_id"], active=False)
        records = execute_query("SELECT * FROM inventory_reservations WHERE booking_id=%s FOR UPDATE", (booking["booking_id"],))
        if not records:
            if booking.get("allocated_quantity", 0):
                raise ValueError("Missing inventory reservation; reconciliation required.")
            return {"released": 0}
        reservation = records[0]
        if reservation["dispatched"] or reservation["delivered"]:
            raise ValueError("Dispatched or delivered stock cannot be cancelled as available inventory.")
        quantity = reservation["reserved"]
        if not quantity:
            return {"released": 0}
        batches = execute_query("""SELECT m.stock_id,SUM(CASE WHEN m.movement_type='reserved' THEN m.quantity ELSE -m.quantity END) quantity
            FROM inventory_movements m WHERE m.booking_id=%s AND m.stock_id IS NOT NULL
            AND m.movement_type IN ('reserved','released') GROUP BY m.stock_id ORDER BY m.stock_id""", (booking["booking_id"],))
        if sum(int(batch["quantity"]) for batch in batches) != quantity:
            raise ValueError("Legacy reservation lacks batch provenance; reconcile before cancellation.")
        for batch in batches:
            take = int(batch["quantity"])
            if take <= 0:
                continue
            if execute_update("""UPDATE supply_stock SET cylinders_available=cylinders_available+%s,
                cylinders_allocated=cylinders_allocated-%s WHERE stock_id=%s AND cylinders_allocated>=%s""",
                (take, take, batch["stock_id"], take)) != 1:
                raise ValueError("Stock allocation balance mismatch.")
            append_movement(booking["agency_id"], "released", take, actor, booking_id=booking["booking_id"], stock_id=batch["stock_id"])
        execute_update("UPDATE inventory_reservations SET reserved=0 WHERE booking_id=%s", (booking["booking_id"],))
        if execute_update("UPDATE inventory_balances SET reserved=reserved-%s WHERE agency_id=%s AND reserved>=%s", (quantity, booking["agency_id"], quantity)) != 1:
            raise ValueError("Reserved balance mismatch.")
        execute_update("UPDATE bookings SET allocated_quantity=0 WHERE booking_id=%s", (booking["booking_id"],))
        audit(actor, "inventory.released", "booking", booking["booking_id"], {"quantity": quantity})
        return {"released": quantity}


def transfer_stock(source_id, target_id, quantity, actor, notes):
    if source_id == target_id or quantity <= 0:
        raise ValueError("Transfer requires different agencies and positive quantity.")
    with transaction():
        for agency_id in sorted((source_id, target_id)):
            lock_agency(agency_id)
        batches = execute_query("SELECT * FROM supply_stock WHERE agency_id=%s AND cylinders_available>0 ORDER BY supply_date,stock_id FOR UPDATE", (source_id,))
        if sum(b["cylinders_available"] for b in batches) < quantity:
            raise ValueError("Insufficient available stock for transfer.")
        from uuid import uuid4
        reference = "transfer:" + uuid4().hex
        remaining = quantity
        for batch in batches:
            take = min(remaining, batch["cylinders_available"])
            if take <= 0:
                continue
            if execute_update("UPDATE supply_stock SET cylinders_available=cylinders_available-%s WHERE stock_id=%s AND cylinders_available>=%s", (take, batch["stock_id"], take)) != 1:
                raise ValueError("Concurrent inventory change; retry transfer.")
            append_movement(source_id, "transfer_out", take, actor, stock_id=batch["stock_id"], reference=reference, notes=notes)
            remaining -= take
        new_id = execute_query("""INSERT INTO supply_stock
            (agency_id,cylinders_received,cylinders_available,cylinders_allocated,supply_date,supplier_name,notes)
            VALUES (%s,%s,%s,0,CURDATE(),%s,%s)""", (target_id, quantity, quantity, f"Agency {source_id}", notes), fetch=False)
        append_movement(target_id, "transfer_in", quantity, actor, stock_id=new_id, reference=reference, notes=notes)
        audit(actor, "inventory.transfer", "agency", source_id, {"target_agency_id": target_id, "quantity": quantity, "reference": reference})
        return {"reference": reference, "quantity": quantity, "source_agency_id": source_id, "target_agency_id": target_id}


def adjust_stock(agency_id, delta, actor, notes):
    if not delta:
        raise ValueError("Adjustment cannot be zero.")
    with transaction():
        lock_agency(agency_id)
        if delta > 0:
            stock_id = execute_query("""INSERT INTO supply_stock
                (agency_id,cylinders_received,cylinders_available,cylinders_allocated,supply_date,notes)
                VALUES (%s,%s,%s,0,CURDATE(),%s)""", (agency_id, delta, delta, notes), fetch=False)
            append_movement(agency_id, "adjustment_in", delta, actor, stock_id=stock_id, notes=notes)
        else:
            batches = execute_query("SELECT * FROM supply_stock WHERE agency_id=%s AND cylinders_available>0 ORDER BY supply_date,stock_id FOR UPDATE", (agency_id,))
            remaining = -delta
            if sum(b["cylinders_available"] for b in batches) < remaining:
                raise ValueError("Adjustment cannot remove reserved stock or make stock negative.")
            for batch in batches:
                take = min(remaining, batch["cylinders_available"])
                if not take:
                    continue
                if execute_update("UPDATE supply_stock SET cylinders_available=cylinders_available-%s WHERE stock_id=%s AND cylinders_available>=%s", (take, batch["stock_id"], take)) != 1:
                    raise ValueError("Concurrent stock change.")
                append_movement(agency_id, "adjustment_out", take, actor, stock_id=batch["stock_id"], notes=notes)
                remaining -= take
        audit(actor, "inventory.adjustment", "agency", agency_id, {"delta": delta, "notes": notes})
        return {"agency_id": agency_id, "delta": delta}


def list_movements(agency_id=None, page=1, page_size=50):
    where = "WHERE agency_id=%s" if agency_id is not None else ""
    params = (agency_id,) if agency_id is not None else ()
    total = execute_query(f"SELECT COUNT(*) total FROM inventory_movements {where}", params)[0]["total"]
    rows = execute_query(f"SELECT * FROM inventory_movements {where} ORDER BY movement_id DESC LIMIT %s OFFSET %s", params + (page_size, (page - 1) * page_size))
    return {"results": rows, "total": total, "page": page, "page_size": page_size}
