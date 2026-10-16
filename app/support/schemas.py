from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class TicketCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    category: Literal["delivery_not_received", "damaged_cylinder", "returned_cylinder", "incorrect_cylinder", "booking_issue", "billing", "delayed_delivery", "other"]
    booking_id: Optional[int] = Field(default=None, gt=0)
    subject: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=3, max_length=5000)
    priority: Literal["low", "medium", "high"] = "medium"


class TicketUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    status: Literal["open", "in_progress", "resolved", "closed"]
    message: str = Field(min_length=3, max_length=5000)


class TicketMessage(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    message: str = Field(min_length=1, max_length=5000)


class TicketResponse(BaseModel):
    ticket_id: int
    ticket_number: str
    consumer_id: Optional[int] = None
    agent_id: Optional[int] = None
    agency_id: Optional[int] = None
    booking_id: Optional[int] = None
    category: str
    subject: str
    description: str
    priority: str
    status: str
    created_at: datetime
    updated_at: datetime
