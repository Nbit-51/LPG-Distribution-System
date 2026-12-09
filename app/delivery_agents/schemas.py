from datetime import datetime
from typing import Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


class InputModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class DeliveryAgentCreate(InputModel):
    full_name: str = Field(min_length=2, max_length=100)
    phone: str = Field(pattern=r"^\+?[0-9]{8,15}$")
    agency_id: int = Field(gt=0)
    password: str = Field(min_length=8, max_length=72)

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value):
        if any(ord(c) < 32 for c in value):
            raise ValueError("Name cannot contain control characters.")
        return " ".join(value.split())


class DeliveryAgentResponse(BaseModel):
    agent_id: int
    full_name: str
    phone: str
    agency_id: int
    is_active: bool
    approval_status: str
    availability: bool
    created_at: datetime
    reviewed_at: Optional[datetime] = None
    review_reason: Optional[str] = None


class AgentReview(InputModel):
    approval_status: Literal["approved", "rejected", "suspended", "pending"] = Field(validation_alias=AliasChoices("status", "approval_status"))
    reason: str = Field(default="Reviewed by administrator.", min_length=3, max_length=1000)


class AvailabilityUpdate(InputModel):
    available: bool


class DeliveryStatusUpdate(InputModel):
    status: Literal["agent_accepted", "agent_rejected", "reassignment_required", "out_for_delivery", "failed", "delivered", "delayed", "customer_not_home"]
    reason: Optional[str] = Field(default=None, max_length=1000)


class DeliveryInstructionsUpdate(InputModel):
    delivery_instructions: str = Field(max_length=1000)


class ConsumerApproval(InputModel):
    approved: bool
    reason: Optional[str] = Field(default=None, max_length=1000)


class Reason(InputModel):
    reason: str = Field(min_length=3, max_length=1000)


class AssignmentCreate(InputModel):
    agent_id: int = Field(gt=0)
    reason: Optional[str] = Field(default=None, max_length=1000)


class VerificationComplete(InputModel):
    method: Literal["otp", "qr"] = "otp"
    code: str = Field(min_length=6, max_length=250)
    assignment_id: int = Field(gt=0)
    empty_returned: int = Field(default=0, ge=0, le=10)


class EmptyReturnCreate(InputModel):
    quantity: int = Field(ge=1, le=10)


class ChatMessageCreate(InputModel):
    message: str = Field(min_length=1, max_length=2000)


class ChatMessageResponse(BaseModel):
    chat_id: int
    booking_id: int
    sender_type: str
    sender_name: str
    message: str
    created_at: datetime
