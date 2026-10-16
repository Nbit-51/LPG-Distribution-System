from pydantic import BaseModel, EmailStr, field_validator, Field, ConfigDict, AliasChoices
from decimal import Decimal
from typing import Optional, List
from datetime import datetime
from enum import Enum

class ConsumerType(str, Enum):
    domestic = "domestic"
    essential = "essential"
    commercial = "commercial"

class ConsumerCreate(BaseModel):
    name: str
    email: EmailStr
    phone: str
    address: str
    consumer_type: ConsumerType
    agency_id: int

class ConsumerUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    consumer_type: Optional[ConsumerType] = None
    is_active: Optional[bool] = None

class ConsumerResponse(BaseModel):
    id: int = Field(alias="consumer_id")
    name: str = Field(alias="full_name")
    email: Optional[str] = None
    phone: str
    address: str
    consumer_type: ConsumerType
    agency_id: int
    is_active: bool
    created_at: datetime
    kyc_status: Optional[str] = "unverified"
    kyc_doc_type: Optional[str] = None
    kyc_doc_num: Optional[str] = None
    kyc_submitted_at: Optional[datetime] = None

    model_config = {"from_attributes": True, "populate_by_name": True}

class ConsumerListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    results: List[ConsumerResponse]

class MessageResponse(BaseModel):
    message: str
    consumer_id: int

class KYCSubmit(BaseModel):
    doc_type: str = Field(min_length=2, max_length=50)
    doc_num: str = Field(min_length=4, max_length=50)

class KYCUpdate(BaseModel):
    status: str

class WalletAddFunds(BaseModel):
    amount: Decimal = Field(gt=0, le=100000, max_digits=8, decimal_places=2)
    idempotency_key: str = Field(min_length=8, max_length=100)

class AutoRefillToggle(BaseModel):
    enabled: bool

class WalletVerifyPayment(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str
    amount: Optional[Decimal] = None


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    full_name: Optional[str] = Field(None, min_length=2, max_length=100)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(None, pattern=r"^[+0-9][0-9 -]{6,19}$")
    address: Optional[str] = Field(None, min_length=5, max_length=500)


class AddressCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=60)
    address_line: str = Field(min_length=5, max_length=500, validation_alias=AliasChoices("address_line", "address"))
    city: str = Field(min_length=2, max_length=100)
    postal_code: str = Field(pattern=r"^[A-Za-z0-9 -]{3,12}$")
    is_default: bool = False


class AddressUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: Optional[str] = Field(None, min_length=1, max_length=60)
    address_line: Optional[str] = Field(None, min_length=5, max_length=500)
    city: Optional[str] = Field(None, min_length=2, max_length=100)
    postal_code: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9 -]{3,12}$")
    is_default: Optional[bool] = None


class PreferencesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    in_app: Optional[bool] = None
    email: Optional[bool] = None
    sms: Optional[bool] = None
    refill_reminders: Optional[bool] = None

