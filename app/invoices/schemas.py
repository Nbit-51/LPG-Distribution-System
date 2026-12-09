from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime
from typing import List, Optional
from decimal import Decimal

class InvoiceResponse(BaseModel):
    invoice_id: int
    invoice_number: str
    booking_id: int
    consumer_id: int
    agency_id: int
    amount: Decimal
    cgst: Decimal
    sgst: Decimal
    delivery_fee: Decimal
    total_amount: Decimal
    total_paise: Optional[int] = None
    unit_price_paise: Optional[int] = None
    quantity: Optional[int] = None
    payment_method: str
    payment_status: str
    issued_at: datetime
    consumer_name: Optional[str] = None
    agency_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

class InvoiceListResponse(BaseModel):
    total: int
    results: List[InvoiceResponse]
