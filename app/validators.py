import logging
import os
from typing import Any

import pandas as pd
from pydantic import ValidationError
from werkzeug.datastructures import FileStorage

from app.schemas import InvoiceRequest


logger = logging.getLogger(__name__)

MAX_ROW_LIMIT = 20_000
SUPPORTED_EXTENSIONS = {".csv", ".xlsx"}

ValidationResult = tuple[
    bool,
    str | None,
    int,
    list[dict[str, Any]] | None,
]


def validate_bulk_file(file_storage: FileStorage) -> ValidationResult:
    """
    Validate an uploaded CSV or XLSX file and normalize each row.

    Each spreadsheet row represents one invoice line item. Rows belonging
    to the same invoice are grouped later by the background worker.
    """
    if not file_storage or not file_storage.filename:
        return False, "No file attached in form payload.", 400, None

    extension = os.path.splitext(file_storage.filename)[1].lower()

    if extension not in SUPPORTED_EXTENSIONS:
        return (
            False,
            (
                f"Unsupported file format '{extension}'. "
                "Only .csv and .xlsx files are supported."
            ),
            415,
            None,
        )

    try:
        if extension == ".csv":
            dataframe = pd.read_csv(file_storage)
        else:
            dataframe = pd.read_excel(file_storage)
    except Exception:
        logger.exception("Failed to parse uploaded spreadsheet")
        return (
            False,
            "The uploaded file is corrupted or could not be read.",
            400,
            None,
        )

    if dataframe.empty:
        return False, "Uploaded file contains no data rows.", 400, None

    row_count = len(dataframe)

    if row_count > MAX_ROW_LIMIT:
        return (
            False,
            (
                f"File contains {row_count} rows, exceeding the maximum "
                f"batch limit of {MAX_ROW_LIMIT} rows."
            ),
            413,
            None,
        )

    validated_records: list[dict[str, Any]] = []

    for row_number, record in enumerate(
        dataframe.to_dict(orient="records"),
        start=1,
    ):
        # Remove pandas missing-value markers before schema validation.
        record = {
            key: value
            for key, value in record.items()
            if pd.notna(value)
        }

        # Convert flat spreadsheet columns into the nested invoice-item format.
        if "items" not in record:
            item_description = record.pop("item_description", None)
            quantity = record.pop("quantity", None)
            unit_price = record.pop("unit_price", None)

            record["items"] = [
                {
                    "item_description": item_description,
                    "quantity": quantity,
                    "unit_price": unit_price,
                }
            ]

        try:
            validated_invoice = InvoiceRequest.model_validate(record)
        except ValidationError as validation_error:
            first_error = validation_error.errors()[0]
            field_name = " -> ".join(
                str(location) for location in first_error["loc"]
            )
            error_message = first_error["msg"]

            return (
                False,
                (
                    f"Validation failed on row {row_number}. "
                    f"Field '{field_name}': {error_message}."
                ),
                422,
                None,
            )

        validated_records.append(validated_invoice.model_dump())

    return True, None, 200, validated_records