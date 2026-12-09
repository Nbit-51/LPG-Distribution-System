"""Additive composite indexes for high-frequency operational and reporting queries."""


def migrate(execute_query, add_column, add_index):
    add_index("bookings", "idx_bookings_agency_created", ["agency_id", "created_at"])
    add_index("bookings", "idx_bookings_agency_delivery", ["agency_id", "delivery_status"])
    add_index("invoices", "idx_invoices_agency_payment", ["agency_id", "payment_status"])
    add_index("invoices", "idx_invoices_booking", ["booking_id"])
    add_index("consumers", "idx_consumers_agency_kyc", ["agency_id", "kyc_status"])
    add_index("allocations", "idx_allocations_time", ["allocated_at", "allocation_id"])
