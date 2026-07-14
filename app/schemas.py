from pydantic import BaseModel, Field, EmailStr
from typing import List

class InvoiceItem(BaseModel):
    description: str = Field(..., min_length=1, max_length=100, description="Item name or service rendered")
    quantity: int = Field(..., gt=0, description="Must be 1 or more")
    unit_price: float = Field(..., gt=0.0, description="Rate per item must be a positive number")

class InvoiceRequest(BaseModel):
    invoice_id: str = Field(..., min_length=3, max_length=50, description="Alphanumeric invoice reference")
    customer_name: str = Field(..., min_length=1, max_length=100)
    customer_email: EmailStr = Field(..., description="Valid customer billing email")
    items: List[InvoiceItem] = Field(..., min_items=1, description="Requires at least one item")