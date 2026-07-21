from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class InvoiceItem(BaseModel):
    """Represents one product or service listed on an invoice."""

    model_config = ConfigDict(str_strip_whitespace=True)

    item_description: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Product or service description",
    )
    quantity: int = Field(
        ...,
        gt=0,
        description="Quantity must be greater than zero",
    )
    unit_price: float = Field(
        ...,
        ge=0.0,
        description="Price per unit",
    )


class InvoiceRequest(BaseModel):
    """Validated data required to generate an invoice."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
                "business_name": "Acme Ireland Ltd",
                "business_address": "42 Innovation Way, Dublin 2",
                "vat_number": "IE1234567FA",
                "invoice_id": "INV-2026-001",
                "customer_name": "Valued Customer",
                "customer_email": "client@domain.com",
                "template_style": "vat_invoice",
                "vat_rate": 23.0,
                "items": [
                    {
                        "item_description": "Consulting Services",
                        "quantity": 1,
                        "unit_price": 150.00,
                    }
                ],
            }
        },
    )

    business_name: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Legal business name",
    )
    business_address: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Business address",
    )
    vat_number: str | None = Field(
        default=None,
        max_length=50,
        description="Optional Irish or EU VAT registration number",
    )

    invoice_id: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Unique invoice reference",
    )
    customer_name: str = Field(
        default="Valued Customer",
        min_length=1,
        max_length=200,
        description="Customer name",
    )
    customer_email: EmailStr = Field(
        ...,
        description="Customer email address",
    )

    template_style: Literal[
        "standard",
        "vat_invoice",
        "boss_bill",
    ] = Field(
        default="standard",
        description="Invoice template style",
    )
    vat_rate: float = Field(
        default=0.0,
        ge=0.0,
        le=100.0,
        description="VAT percentage rate",
    )

    items: list[InvoiceItem] = Field(
        ...,
        min_length=1,
        description="Invoice line items",
    )