from datetime import datetime
from pydantic import BaseModel, Field, field_validator


class AgencyCreate(BaseModel):
    agency_name: str = Field(min_length=1, max_length=100)
    address: str = Field(min_length=1, max_length=2000)
    contact_number: str | None = Field(None, max_length=15)
    email: str | None = Field(None, max_length=100)
    region: str | None = Field(None, max_length=100)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    coverage_areas: str | None = Field(None, max_length=2000)
    reorder_threshold: int = Field(50, ge=0, le=1000000)

    @field_validator("agency_name", "address")
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError("This field cannot be blank.")
        return value.strip()


class AgencyUpdate(BaseModel):
    agency_name: str | None = Field(None, min_length=1, max_length=100)
    address: str | None = Field(None, min_length=1, max_length=2000)
    contact_number: str | None = Field(None, max_length=15)
    email: str | None = Field(None, max_length=100)
    region: str | None = Field(None, max_length=100)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    coverage_areas: str | None = Field(None, max_length=2000)
    reorder_threshold: int | None = Field(None, ge=0, le=1000000)
    is_active: bool | None = None

    @field_validator("agency_name", "address")
    @classmethod
    def not_blank(cls, value):
        if value is not None and not value.strip():
            raise ValueError("This field cannot be blank.")
        return value.strip() if value else value


class AgencyResponse(AgencyCreate):
    agency_id: int
    is_active: bool
    created_at: datetime
    model_config = {"from_attributes": True}


class AgencyListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    results: list[AgencyResponse]
