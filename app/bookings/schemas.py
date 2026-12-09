from datetime import date, datetime
from enum import Enum
from typing import Optional, Literal
from pydantic import BaseModel, Field, AliasChoices, ConfigDict


class BookingStatus(str, Enum):
    pending = "pending"
    approved = "approved"
    allocated = "allocated"
    cancelled = "cancelled"


class DeliveryStatus(str, Enum):
    pending = "pending"
    out_for_delivery = "out_for_delivery"
    delivered = "delivered"
    failed = "failed"


class BookingCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    consumer_id: Optional[int] = Field(None, gt=0)
    agency_id: Optional[int] = Field(None, gt=0)
    cylinders_requested: int = Field(1, strict=True, ge=1, le=10, validation_alias=AliasChoices("cylinders_requested", "quantity"))
    booking_date: date = Field(default_factory=date.today, validation_alias=AliasChoices("booking_date", "requested_date"))
    payment_method: Literal["wallet", "razorpay", "COD"] = "wallet"
    delivery_tier: Literal["standard", "express"] = "standard"
    cylinder_type: Optional[Literal["domestic", "essential", "commercial"]] = None
    address_id: Optional[int] = Field(None, gt=0)
    delivery_preference: Optional[str] = Field(None, max_length=500)
    idempotency_key: Optional[str] = Field(None, min_length=8, max_length=100)
    allow_waitlist: bool = False


class BookingCancel(BaseModel):
    cancellation_reason: Optional[str] = Field(None, max_length=255, validation_alias=AliasChoices("cancellation_reason", "reason"))


class BookingStatusUpdate(BaseModel):
    status: BookingStatus


class BookingResponse(BaseModel):
    booking_id: int
    consumer_id: int
    agency_id: int
    cylinders_requested: int
    booking_date: date
    status: BookingStatus
    created_at: datetime
    model_config = ConfigDict(from_attributes=True, extra="allow")


class BookingListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    results: list[BookingResponse]


class BookingRateAgent(BaseModel):
    rating: int = Field(ge=1, le=5)
    feedback: Optional[str] = Field(None, max_length=255)
