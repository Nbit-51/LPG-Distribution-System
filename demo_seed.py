"""
LPG Distribution System — Allocation Engine Demo
Usage:
    python demo_seed.py          # dry run; no database connection
    python demo_seed.py --apply  # seed a disposable demo database
    python demo_seed.py --run --agency-id ID --apply

Writes require LPG_DEMO_DATABASE=1 and explicit DB_* environment variables.
Automatic cleanup is disabled to preserve bookings and delivery history.
"""

import argparse
import os
import sys
import mysql.connector
from datetime import date, timedelta

def database_options():
    required = ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD")
    if any(not os.environ.get(name) for name in required):
        raise ValueError("Set DB_HOST, DB_NAME, DB_USER and DB_PASSWORD for a disposable demo database.")
    return dict(host=os.environ["DB_HOST"], port=int(os.environ.get("DB_PORT", "3306")),
                database=os.environ["DB_NAME"], user=os.environ["DB_USER"],
                password=os.environ["DB_PASSWORD"], autocommit=False)

ALPHA = 0.02  # ageing coefficient: 1 tier per 50 days

def q(sql, params=(), fetch=True):
    c = mysql.connector.connect(**database_options())
    cur = None
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(sql, params)
        if fetch:
            return cur.fetchall()
        c.commit()
        return cur.lastrowid
    except Exception:
        c.rollback()
        raise
    finally:
        if cur is not None:
            cur.close()
        c.close()

def p_eff(p_base, days):
    return round(p_base - ALPHA * days, 4)

def separator(char="─", width=72):
    print(char * width)

# ── Clean ────────────────────────────────────────────────────────────────────

def clean():
    raise ValueError("Automatic demo deletion is disabled. Recreate only a disposable demo database; preserve delivery history.")

# ── Seed ─────────────────────────────────────────────────────────────────────

def seed():
    today = date.today()

    agency_id = q(
        """INSERT INTO agencies (agency_name, address, contact_number, region, is_active)
           VALUES (%s, %s, %s, %s, 1)""",
        ("Bengaluru Central LPG Agency", "12 MG Road, Bengaluru [DEMO]", "9876543210", "Bengaluru"),
        fetch=False
    )

    # (name, type, quota, days_ago)
    consumers = [
        ("Meena Devi",             "domestic",   2,  55),
        ("Spice Garden Restaurant","commercial",  6,  70),
        ("City Hospital",          "essential",   4,  10),
        ("Ravi Kumar",             "domestic",    2,   2),
        ("Green Hotel",            "commercial",  5,   5),
    ]

    booking_ids = []
    for name, ctype, quota, days_ago in consumers:
        cid = q(
            """INSERT INTO consumers
               (full_name, address, phone, consumer_type, cylinder_quota,
                agency_id, is_active, kyc_status, kyc_doc_type, kyc_doc_num)
               VALUES (%s,%s,%s,%s,%s,%s,1,'verified','Aadhaar','DEMO000000')""",
            (name, "DEMO", f"9800000000", ctype, quota, agency_id),
            fetch=False
        )
        bdate = today - timedelta(days=days_ago)
        bid = q(
            """INSERT INTO bookings
               (consumer_id, agency_id, cylinders_requested, booking_date,
                status, delivery_instructions)
               VALUES (%s,%s,%s,%s,'pending','DEMO')""",
            (cid, agency_id, quota, bdate),
            fetch=False
        )
        booking_ids.append(bid)

    q(
        """INSERT INTO supply_stock
           (agency_id, cylinders_received, cylinders_available,
            cylinders_allocated, supply_date, supplier_name, notes)
           VALUES (%s,10,10,0,%s,'IOCL Depot Bengaluru','DEMO')""",
        (agency_id, today),
        fetch=False
    )

    return agency_id

# ── Display queue ─────────────────────────────────────────────────────────────

def show_queue(agency_id):
    rows = q(
        """SELECT b.booking_id, c.full_name, c.consumer_type,
                  pp.priority_rank, b.cylinders_requested, b.booking_date,
                  DATEDIFF(CURDATE(), b.booking_date) AS days_waited
           FROM bookings b
           JOIN consumers c ON b.consumer_id = c.consumer_id
           JOIN priority_policies pp ON c.consumer_type = pp.consumer_type
           WHERE b.agency_id = %s AND b.status = 'pending'
             AND b.delivery_instructions = 'DEMO'""",
        (agency_id,)
    )

    # sort by p_eff ascending
    rows = sorted(rows, key=lambda r: p_eff(r["priority_rank"], r["days_waited"]))

    total_demand = sum(r["cylinders_requested"] for r in rows)

    print()
    separator()
    print(f"  PENDING BOOKINGS — Sorted by Effective Priority Score (P_eff ASC)")
    print(f"  Formula: P_eff = P_base - {ALPHA} x days_waiting")
    separator()
    print(f"  {'ID':<6} {'Consumer':<26} {'Type':<12} {'P_base':<8} "
          f"{'Days':<6} {'P_eff':<8} {'Cylinders'}")
    separator("─")
    for r in rows:
        score = p_eff(r["priority_rank"], r["days_waited"])
        print(f"  #{r['booking_id']:<5} {r['full_name']:<26} {r['consumer_type']:<12} "
              f"{r['priority_rank']:<8} {r['days_waited']:<6} {score:<8} {r['cylinders_requested']}")
    separator("─")
    print(f"  Total demand: {total_demand} cylinders    |    Stock available: 10 cylinders"
          f"    |    Shortage: {total_demand - 10} cylinders")
    separator()
    print()

# ── Run allocation ────────────────────────────────────────────────────────────

def run_allocation(agency_id):
    sys.path.insert(0, ".")
    from app.allocation.service import run_allocation as engine
    result = engine(agency_id=agency_id)

    print()
    separator()
    print("  ALLOCATION RESULT")
    separator()
    print(f"  Bookings allocated : {result['bookings_allocated']}")
    print(f"  Bookings skipped   : {result['bookings_skipped']}")
    print(f"  Stock before       : {result['stock_before']} cylinders")
    print(f"  Stock remaining    : {result['stock_remaining']} cylinders")
    separator()

    # Allocation audit trail
    allocated = q(
        """SELECT al.booking_id, c.full_name, c.consumer_type,
                  al.cylinders_allocated, al.priority_score,
                  b.booking_date,
                  DATEDIFF(CURDATE(), b.booking_date) AS days_waited
           FROM allocations al
           JOIN bookings b  ON al.booking_id  = b.booking_id
           JOIN consumers c ON b.consumer_id  = c.consumer_id
           WHERE b.agency_id = %s AND b.delivery_instructions = 'DEMO'
           ORDER BY al.priority_score ASC""",
        (agency_id,)
    )

    print()
    print("  ALLOCATION AUDIT TRAIL  (priority_score = dynamic P_eff stored at time of allocation)")
    separator("─")
    print(f"  {'Consumer':<26} {'Type':<12} {'Days':<6} {'P_eff stored':<14} {'Cylinders given'}")
    separator("─")
    for r in allocated:
        print(f"  {r['full_name']:<26} {r['consumer_type']:<12} "
              f"{r['days_waited']:<6} {float(r['priority_score']):<14} {r['cylinders_allocated']}")
    separator("─")

    # Backorders
    pending = q(
        """SELECT b.booking_id, c.full_name, c.consumer_type,
                  b.cylinders_requested, b.booking_date,
                  DATEDIFF(CURDATE(), b.booking_date) AS days_waited
           FROM bookings b
           JOIN consumers c ON b.consumer_id = c.consumer_id
           WHERE b.agency_id = %s AND b.status = 'pending'
             AND b.delivery_instructions = 'DEMO'""",
        (agency_id,)
    )

    if pending:
        print()
        print("  BACKORDERS  (pending — will be served in next supply batch)")
        separator("─")
        print(f"  {'Consumer':<26} {'Type':<12} {'Days waited':<14} {'Cylinders needed'}")
        separator("─")
        for r in pending:
            print(f"  {r['full_name']:<26} {r['consumer_type']:<12} "
                  f"{r['days_waited']:<14} {r['cylinders_requested']}")
        separator("─")
        print()
        print("  Note: booking_date is preserved on backorders.")
        print("  Ageing continues from original booking date, not from today.")

    print()
    separator()
    print()

# ── Entry point ───────────────────────────────────────────────────────────────

def main(argv=None):
    parser = argparse.ArgumentParser(description="Seed only an explicitly configured disposable demo database.")
    parser.add_argument("--apply", action="store_true", help="Opt in to demo database writes.")
    parser.add_argument("--run", action="store_true", help="Allocate for an exact pre-existing demo agency.")
    parser.add_argument("--agency-id", type=int)
    parser.add_argument("--clean", action="store_true", help="Removed: automatic deletion is unsafe.")
    args = parser.parse_args(argv)
    if args.clean:
        parser.error("Automatic cleanup is disabled; never delete operational delivery history.")
    if args.run and (args.agency_id is None or args.agency_id <= 0):
        parser.error("--run requires an exact positive --agency-id.")
    if args.agency_id is not None and not args.run:
        parser.error("--agency-id is only used with --run.")
    if not args.apply:
        print("DRY RUN: no database connection or mutation. Use --apply only for a disposable database.")
        return
    if os.environ.get("ENVIRONMENT", "development").lower() == "production" or os.environ.get("LPG_DEMO_DATABASE") != "1":
        parser.error("Set LPG_DEMO_DATABASE=1 only for a disposable, non-production database.")
    database_options()
    if args.run:
        rows = q("SELECT agency_id FROM agencies WHERE agency_id=%s AND address=%s",
                 (args.agency_id, "12 MG Road, Bengaluru [DEMO]"))
        if not rows:
            parser.error("Exact demo agency not found; nothing changed.")
        show_queue(args.agency_id)
        run_allocation(args.agency_id)
    else:
        show_queue(seed())


if __name__ == "__main__":
    main()
