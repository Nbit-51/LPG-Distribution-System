from fastapi import APIRouter, Depends, HTTPException, Query
from app.core.access import principal, admin, operator, scope
from app.core.events import audit
from app.consumers import service
from app.consumers.schemas import (ConsumerCreate, ConsumerUpdate, ConsumerType, KYCSubmit, WalletAddFunds,
                                   WalletVerifyPayment, AutoRefillToggle, ProfileUpdate, AddressCreate,
                                   AddressUpdate, PreferencesUpdate)
from app.payments.routes import consumer, invoke
from app.payments import service as payments
from app.bookings import service as bookings
from app.bookings.schemas import BookingCreate
from app.bookings.routes import bind_booking

router = APIRouter(prefix="/consumers", tags=["Consumers"])


@router.get("/portal/me")
def portal_me(user=Depends(consumer)):
    return invoke(service.portal, user["id"])


@router.get("/portal/profile")
def profile(user=Depends(consumer)):
    return service.get_consumer_by_id(user["id"])


@router.patch("/portal/profile")
def update_profile(body: ProfileUpdate, user=Depends(consumer)):
    return invoke(service.update_consumer, user["id"], body)


@router.get("/portal/preferences")
def preferences(user=Depends(consumer)):
    return service.get_preferences(user["id"])


@router.patch("/portal/preferences")
def update_preferences(body: PreferencesUpdate, user=Depends(consumer)):
    return service.update_preferences(user["id"], body)


@router.get("/portal/addresses")
def addresses(user=Depends(consumer)):
    return service.get_addresses(user["id"])


@router.post("/portal/addresses", status_code=201)
def add_address(body: AddressCreate, user=Depends(consumer)):
    return invoke(service.save_address, user["id"], body)


@router.patch("/portal/addresses/{address_id}")
def update_address(address_id: int, body: AddressUpdate, user=Depends(consumer)):
    return invoke(service.save_address, user["id"], body, address_id)


@router.delete("/portal/addresses/{address_id}")
def delete_address(address_id: int, user=Depends(consumer)):
    return invoke(service.delete_address, user["id"], address_id)


@router.get("/portal/quote")
def booking_quote(quantity: int = Query(1, ge=1, le=10), cylinder_type: str | None = None,
                  delivery_tier: str = "standard", user=Depends(consumer)):
    from app.invoices.service import quote
    cylinder_type = cylinder_type or user["consumer_type"]
    if cylinder_type != user["consumer_type"]:
        raise HTTPException(400, "Cylinder type must match your connection type.")
    return invoke(quote, quantity, cylinder_type, delivery_tier, bookings.is_crisis(user["agency_id"]))


@router.post("/portal/book", status_code=201)
def portal_book(body: BookingCreate, user=Depends(consumer)):
    return invoke(bookings.create_booking, bind_booking(body, user), user)


@router.get("/portal/bookings")
def portal_bookings(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), user=Depends(consumer)):
    return bookings.list_bookings(page=page, page_size=page_size, consumer_id=user["id"])


@router.get("/portal/wallet")
@router.get("/wallet/me")
def wallet(user=Depends(consumer)):
    return payments.get_wallet(user["id"])


@router.get("/portal/wallet/history")
def wallet_history(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100), user=Depends(consumer)):
    return payments.wallet_history(user["id"], page, page_size)


@router.post("/wallet/add-funds", status_code=201)
@router.post("/portal/wallet/topup", status_code=201)
def wallet_topup(body: WalletAddFunds, user=Depends(consumer)):
    amount = invoke(payments.paise_from_rupees, body.amount)
    return invoke(payments.create_order, user["id"], "wallet", body.idempotency_key, amount)


@router.post("/wallet/verify-payment")
def legacy_verify(body: WalletVerifyPayment, user=Depends(consumer)):
    # The legacy amount field is ignored; the persisted order defines its amount.
    result = invoke(payments.verify_callback, user["id"], body.razorpay_order_id, body.razorpay_payment_id, body.razorpay_signature)
    return {"status": "success", "payment": result, "wallet": payments.get_wallet(user["id"])}


@router.post("/kyc/submit")
def submit_kyc(body: KYCSubmit, user=Depends(consumer)):
    return invoke(service.submit_kyc, user["id"], body.doc_type, body.doc_num)


@router.get("/cylinder-status")
def cylinder_status(user=Depends(consumer)):
    return service.get_cylinder_status(user["id"])


@router.post("/auto-refill/toggle")
def auto_refill(body: AutoRefillToggle, user=Depends(consumer)):
    return service.toggle_auto_refill(user["id"], body.enabled, user["agency_id"])


@router.post("/", status_code=201)
def create_consumer(body: ConsumerCreate, user=Depends(operator)):
    scope(user, body.agency_id)
    result = invoke(service.create_consumer, body)
    audit(user, "consumer.created", "consumer", result["consumer_id"])
    return result


@router.get("/")
def list_consumers(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                   consumer_type: ConsumerType | None = None, agency_id: int | None = None,
                   is_active: bool | None = None, search: str | None = Query(None, max_length=100), user=Depends(admin)):
    return service.list_consumers(page, page_size, consumer_type, scope(user, agency_id), is_active, search)


def authorized_consumer(consumer_id, user):
    record = service.get_consumer_by_id(consumer_id)
    if not record:
        raise HTTPException(404, "Consumer not found.")
    if user["kind"] == "consumer" and consumer_id == user["id"]:
        return record
    if user["kind"] != "admin":
        raise HTTPException(403, "Access denied.")
    scope(user, record["agency_id"])
    return record


@router.get("/{consumer_id}")
def get_consumer(consumer_id: int, user=Depends(principal)):
    return authorized_consumer(consumer_id, user)


@router.patch("/{consumer_id}")
def update_consumer(consumer_id: int, body: ConsumerUpdate, user=Depends(operator)):
    authorized_consumer(consumer_id, user)
    result = invoke(service.update_consumer, consumer_id, body)
    audit(user, "consumer.admin_updated", "consumer", consumer_id)
    return result


@router.delete("/{consumer_id}")
def deactivate_consumer(consumer_id: int, user=Depends(operator)):
    authorized_consumer(consumer_id, user)
    service.deactivate_consumer(consumer_id)
    audit(user, "consumer.deactivated", "consumer", consumer_id)
    return {"message": "Consumer deactivated.", "consumer_id": consumer_id}
