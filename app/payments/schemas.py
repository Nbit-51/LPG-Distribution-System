from typing import Literal, Optional
from pydantic import BaseModel, Field, AliasChoices, ConfigDict


class OrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: Literal["wallet", "booking"]
    amount_paise: Optional[int] = Field(None, strict=True, ge=1, le=10_000_000)
    booking_id: Optional[int] = Field(None, gt=0)
    idempotency_key: str = Field(min_length=8, max_length=100)


class PaymentVerify(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    order_id: str = Field(min_length=8, max_length=100, validation_alias=AliasChoices("order_id", "razorpay_order_id"))
    razorpay_payment_id: str = Field(pattern=r"^[A-Za-z0-9_]{8,100}$")
    razorpay_signature: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
