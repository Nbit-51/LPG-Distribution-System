from pydantic import BaseModel, Field, field_validator
from typing import Optional
from datetime import date, datetime


class SupplyCreate(BaseModel):
    agency_id:          int = Field(ge=1)
    cylinders_received: int = Field(ge=1, le=1000000)
    supply_date:        date
    supplier_name:      Optional[str] = Field(None, max_length=255)
    notes:              Optional[str] = Field(None, max_length=2000)

    @field_validator("cylinders_received")
    @classmethod
    def positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("cylinders_received must be at least 1.")
        return v


class SupplyResponse(BaseModel):
    stock_id:            int
    agency_id:           int
    agency_name:         Optional[str] = None
    cylinders_received:  int
    cylinders_available: int
    cylinders_allocated: int
    supply_date:         date
    supplier_name:       Optional[str]
    notes:               Optional[str]
    created_at:          datetime

    model_config = {"from_attributes": True}


class SupplyListResponse(BaseModel):
    total:     int
    page:      int
    page_size: int
    results:   list[SupplyResponse]


class TransferInput(BaseModel):
    source_agency_id: int = Field(ge=1)
    target_agency_id: int = Field(ge=1)
    quantity: int = Field(ge=1, le=1000000)
    notes: str = Field(min_length=5, max_length=1000)


class AdjustmentInput(BaseModel):
    agency_id: int = Field(ge=1)
    delta: int = Field(ge=-1000000, le=1000000)
    notes: str = Field(min_length=5, max_length=1000)
