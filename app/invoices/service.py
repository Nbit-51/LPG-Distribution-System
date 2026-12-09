from datetime import date
from decimal import Decimal
from app.database import execute_query
from app.payments.service import money, reference


# Fixed sandbox tariff, not a claim about current retail LPG prices.
TARIFF = {"domestic": 85000, "essential": 85000, "commercial": 170000}


def quote(cylinders=1, cylinder_type="domestic", delivery_tier="standard", crisis=False):
    if type(cylinders) is not int or not 1 <= cylinders <= 10:
        raise ValueError("Quantity must be between 1 and 10.")
    if cylinder_type not in TARIFF or delivery_tier not in ("standard", "express"):
        raise ValueError("Unsupported cylinder type or delivery tier.")
    subtotal = TARIFF[cylinder_type] * cylinders
    tax = int((Decimal(subtotal) * Decimal("0.09")).quantize(Decimal("1")))
    delivery = 5000 + ((20000 if crisis else 10000) if delivery_tier == "express" else 0)
    return {"unit_price_paise": TARIFF[cylinder_type], "quantity": cylinders,
            "subtotal_paise": subtotal, "cgst_paise": tax, "sgst_paise": tax,
            "delivery_fee_paise": delivery, "total_paise": subtotal + tax * 2 + delivery,
            "currency": "INR", "sandbox": True, "tariff": "sandbox-v1"}


def create_invoice(booking_id, consumer_id, agency_id, cylinders, payment_method="COD", pricing=None):
    old = execute_query("SELECT invoice_id FROM invoices WHERE booking_id=%s", (booking_id,))
    if old:
        return old[0]["invoice_id"]
    pricing = pricing or quote(cylinders)
    number = "INV-" + str(date.today().year) + "-" + reference("S")[2:22]
    return execute_query("""INSERT INTO invoices
        (invoice_number,booking_id,consumer_id,agency_id,amount,cgst,sgst,delivery_fee,total_amount,payment_method,payment_status,
         unit_price_paise,subtotal_paise,cgst_paise,sgst_paise,delivery_fee_paise,total_paise,quantity)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending',%s,%s,%s,%s,%s,%s,%s)""",
        (number, booking_id, consumer_id, agency_id, money(pricing["subtotal_paise"]), money(pricing["cgst_paise"]),
         money(pricing["sgst_paise"]), money(pricing["delivery_fee_paise"]), money(pricing["total_paise"]), payment_method,
         pricing["unit_price_paise"], pricing["subtotal_paise"], pricing["cgst_paise"], pricing["sgst_paise"],
         pricing["delivery_fee_paise"], pricing["total_paise"], cylinders), fetch=False)


BASE = """SELECT i.*,c.full_name AS consumer_name,a.agency_name,b.cylinder_type
          FROM invoices i JOIN consumers c ON i.consumer_id=c.consumer_id
          JOIN agencies a ON i.agency_id=a.agency_id JOIN bookings b ON i.booking_id=b.booking_id"""


def get_invoice_by_id(invoice_id):
    rows = execute_query(BASE + " WHERE i.invoice_id=%s", (invoice_id,))
    return rows[0] if rows else None


def get_invoice_by_booking(booking_id):
    rows = execute_query(BASE + " WHERE i.booking_id=%s ORDER BY i.invoice_id LIMIT 1", (booking_id,))
    return rows[0] if rows else None


def get_invoices_by_consumer(consumer_id):
    return execute_query(BASE + " WHERE i.consumer_id=%s ORDER BY i.issued_at DESC", (consumer_id,))


def get_all_invoices(page=1, page_size=20, agency_id=None, payment_status=None, search=None):
    clauses, params = [], []
    if agency_id is not None:
        clauses.append("i.agency_id=%s")
        params.append(agency_id)
    if payment_status:
        clauses.append("i.payment_status=%s")
        params.append(payment_status)
    if search and search.strip():
        term = "%" + search.strip() + "%"
        clauses.append("(i.invoice_number LIKE %s OR c.full_name LIKE %s)")
        params.extend((term, term))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    count_join = " JOIN consumers c ON i.consumer_id=c.consumer_id" if search and search.strip() else ""
    total = execute_query("SELECT COUNT(*) AS t FROM invoices i" + count_join + where, tuple(params))[0]["t"]
    rows = execute_query(BASE + where + " ORDER BY i.issued_at DESC LIMIT %s OFFSET %s", tuple(params) + (page_size, (page - 1) * page_size))
    return {"total": total, "results": rows}
