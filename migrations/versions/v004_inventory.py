"""Additive inventory reservations, append-only movements and scoped policy versions."""

from decimal import Decimal, InvalidOperation


def _widen_priority_score(execute_query):
    columns = execute_query("SHOW FULL COLUMNS FROM allocations LIKE 'priority_score'")
    if not columns:
        raise RuntimeError("allocations.priority_score is missing; apply the core migration first.")
    column = columns[0]
    data_type = column["Type"].lower().split("(", 1)[0].split()[0]
    if data_type not in {"tinyint", "smallint", "mediumint", "int", "integer", "bigint"}:
        return
    if column.get("Extra"):
        raise RuntimeError("Review the generated or special priority_score column before widening it.")
    # Twenty integer digits retain even unsigned BIGINT values; fractional ageing is exact.
    definition = "DECIMAL(28,8) " + ("NULL" if column["Null"] == "YES" else "NOT NULL")
    params = []
    if column.get("Default") is not None:
        try:
            default = Decimal(str(column["Default"]))
        except InvalidOperation as exc:
            raise RuntimeError("Review the non-numeric priority_score default before widening it.") from exc
        if not default.is_finite() or default != default.to_integral_value():
            raise RuntimeError("Review the priority_score default before widening it.")
        definition += " DEFAULT %s"
        params.append(default)
    elif column["Null"] == "YES":
        definition += " DEFAULT NULL"
    if column.get("Comment"):
        definition += " COMMENT %s"
        params.append(column["Comment"])
    execute_query("ALTER TABLE allocations MODIFY COLUMN priority_score " + definition, tuple(params), fetch=False)


def migrate(execute_query, add_column, add_index):
    _widen_priority_score(execute_query)
    add_column("bookings", "allocated_quantity", "INT NOT NULL DEFAULT 0")
    add_column("agencies", "reorder_threshold", "INT NOT NULL DEFAULT 50")
    add_column("agencies", "coverage_areas", "TEXT NULL")
    execute_query("""CREATE TABLE IF NOT EXISTS inventory_balances (
        agency_id INT PRIMARY KEY,
        reserved INT NOT NULL DEFAULT 0, dispatched INT NOT NULL DEFAULT 0,
        delivered INT NOT NULL DEFAULT 0, returned INT NOT NULL DEFAULT 0,
        damaged INT NOT NULL DEFAULT 0,
        FOREIGN KEY (agency_id) REFERENCES agencies(agency_id)
    )""", fetch=False)
    execute_query("""CREATE TABLE IF NOT EXISTS inventory_reservations (
        booking_id INT PRIMARY KEY, agency_id INT NOT NULL,
        reserved INT NOT NULL DEFAULT 0, dispatched INT NOT NULL DEFAULT 0,
        delivered INT NOT NULL DEFAULT 0, returned INT NOT NULL DEFAULT 0,
        damaged INT NOT NULL DEFAULT 0, empty_returned INT NOT NULL DEFAULT 0,
        FOREIGN KEY (booking_id) REFERENCES bookings(booking_id),
        FOREIGN KEY (agency_id) REFERENCES agencies(agency_id)
    )""", fetch=False)
    execute_query("""CREATE TABLE IF NOT EXISTS inventory_movements (
        movement_id BIGINT AUTO_INCREMENT PRIMARY KEY,
        agency_id INT NOT NULL, stock_id INT NULL, booking_id INT NULL,
        movement_type VARCHAR(32) NOT NULL, quantity INT NOT NULL,
        actor_type VARCHAR(20) NOT NULL, actor_id INT NULL,
        reference VARCHAR(100) NULL, idempotency_key VARCHAR(160) NULL UNIQUE,
        notes TEXT NULL, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (agency_id) REFERENCES agencies(agency_id),
        FOREIGN KEY (stock_id) REFERENCES supply_stock(stock_id),
        FOREIGN KEY (booking_id) REFERENCES bookings(booking_id)
    )""", fetch=False)
    execute_query("""CREATE TABLE IF NOT EXISTS agency_allocation_settings (
        agency_id INT PRIMARY KEY, ageing_rate DECIMAL(10,6) NOT NULL DEFAULT 0.02,
        version INT NOT NULL DEFAULT 1,
        FOREIGN KEY (agency_id) REFERENCES agencies(agency_id)
    )""", fetch=False)
    execute_query("""CREATE TABLE IF NOT EXISTS allocation_policy_versions (
        policy_version_id BIGINT AUTO_INCREMENT PRIMARY KEY,
        agency_id INT NOT NULL, version INT NOT NULL, ageing_rate DECIMAL(10,6) NOT NULL,
        changed_by INT NOT NULL, notes VARCHAR(1000) NOT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_agency_policy_version (agency_id, version),
        FOREIGN KEY (agency_id) REFERENCES agencies(agency_id)
    )""", fetch=False)
    add_index("supply_stock", "idx_stock_fifo", "agency_id, supply_date, stock_id")
    add_index("bookings", "idx_allocation_pending", "agency_id, status, booking_date")
    add_index("inventory_movements", "idx_movements_agency", "agency_id, created_at")
    # Existing allocations are opening balances, not fabricated historical movements.
    execute_query("""UPDATE bookings b JOIN (
        SELECT booking_id, SUM(cylinders_allocated) quantity FROM allocations GROUP BY booking_id
        ) x ON b.booking_id=x.booking_id
        SET b.allocated_quantity=LEAST(b.cylinders_requested,x.quantity)
        WHERE b.allocated_quantity=0 AND b.status='allocated'""", fetch=False)
    execute_query("""INSERT IGNORE INTO inventory_reservations
        (booking_id,agency_id,reserved,dispatched,delivered)
        SELECT booking_id,agency_id,
        CASE WHEN delivery_status NOT IN ('out_for_delivery','delivered') OR delivery_status IS NULL THEN allocated_quantity ELSE 0 END,
        CASE WHEN delivery_status='out_for_delivery' THEN allocated_quantity ELSE 0 END,
        CASE WHEN delivery_status='delivered' THEN allocated_quantity ELSE 0 END
        FROM bookings WHERE status='allocated' AND allocated_quantity>0""", fetch=False)
    execute_query("""INSERT IGNORE INTO inventory_balances (agency_id,reserved,dispatched,delivered)
        SELECT a.agency_id,COALESCE(SUM(r.reserved),0),COALESCE(SUM(r.dispatched),0),COALESCE(SUM(r.delivered),0)
        FROM agencies a LEFT JOIN inventory_reservations r ON r.agency_id=a.agency_id GROUP BY a.agency_id""", fetch=False)
