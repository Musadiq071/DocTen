import base64
import io
import logging
import os
import time
import zipfile

from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from sqlalchemy import update
from jinja2 import Environment, FileSystemLoader, select_autoescape
from werkzeug.utils import secure_filename
from xhtml2pdf import pisa

from app.database import SessionLocal
from app.models import Job
from app.services.s3_storage import (
    upload_file,
    upload_file_from_path,
)
from make_celery import celery_app


logger = logging.getLogger(__name__)

MAX_ROW_LIMIT = 10_000
MAX_INVOICE_LIMIT = int(os.getenv("MAX_INVOICE_LIMIT", "500"))
MAX_ZIP_BYTES = 100 * 1024 * 1024
BULK_TASK_TIMEOUT_SECONDS = 1_800
DOCUMENT_RETENTION_HOURS = 72

TEMPLATES_DIRECTORY = (
    Path(__file__).resolve().parent / "app" / "templates"
)

template_environment = Environment(
    loader=FileSystemLoader(TEMPLATES_DIRECTORY),
    autoescape=select_autoescape(["html", "xml"]),
)


def mark_job_started(job_id):
    """Persist the start of worker processing."""
    with SessionLocal.begin() as session:
        session.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(
                status="PROCESSING",
                started_at=datetime.now(timezone.utc),
            )
        )


def set_job_invoice_count(job_id, invoice_count):
    """Persist the number of grouped invoices."""
    with SessionLocal.begin() as session:
        session.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(invoice_count=invoice_count)
        )


def mark_job_failed(job_id):
    """Persist a failed job."""

    with SessionLocal.begin() as session:
        session.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(
                status="FAILURE",
                completed_at=datetime.now(timezone.utc),
            )
        )


def mark_job_success(job_id, object_key):
    """Persist a successfully completed job."""

    completed_at = datetime.now(timezone.utc)

    with SessionLocal.begin() as session:
        result = session.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(
                status="SUCCESS",
                object_key=object_key,
                completed_at=completed_at,
                expires_at=completed_at + timedelta(hours=DOCUMENT_RETENTION_HOURS),
            )
        )

        if result.rowcount != 1:
            raise RuntimeError(
                f"Expected one job, updated {result.rowcount}"
            )


def get_user_layout_theme(style_choice: str) -> dict:
    """Return the display settings for an invoice style."""

    themes = {
        "standard": {
            "primary_color": "#1e3a8a",
            "title_text": "INVOICE",
        },
        "vat_invoice": {
            "primary_color": "#111827",
            "title_text": "VAT INVOICE",
        },
        "boss_bill": {
            "primary_color": "#0f766e",
            "title_text": "MONTHLY BILL",
        },
    }

    return themes.get(style_choice, themes["standard"])


def generate_pdf(invoice_data: dict) -> bytes:
    """Render one invoice without external storage operations."""

    template = template_environment.get_template("invoice.html")

    style = invoice_data.get("template_style", "standard")
    theme = get_user_layout_theme(style)
    items = invoice_data.get("items", [])

    subtotal = sum(
        float(item.get("quantity", 1))
        * float(item.get("unit_price", 0.0))
        for item in items
    )

    vat_rate = (
        float(invoice_data.get("vat_rate", 0.0))
        if style == "vat_invoice"
        else 0.0
    )

    vat_amount = subtotal * (vat_rate / 100)
    total_amount = subtotal + vat_amount

    template_data = {
        key: value
        for key, value in invoice_data.items()
        if key not in {
            "subtotal",
            "vat_rate",
            "vat_amount",
            "total_amount",
        }
    }

    rendered_html = template.render(
        **template_data,
        **theme,
        subtotal=subtotal,
        vat_rate=vat_rate,
        vat_amount=vat_amount,
        total_amount=total_amount,
    )

    with io.BytesIO() as pdf_buffer:

        pdf_status = pisa.CreatePDF(
            io.BytesIO(rendered_html.encode("utf-8")),
            dest=pdf_buffer,
        )

        if pdf_status.err:
            raise RuntimeError(
                "The PDF rendering engine could not create the invoice."
            )

        return pdf_buffer.getvalue()


def get_cell(row, column, default=None):
    """Return a spreadsheet value or its default."""

    value = row.get(column, default)

    return value if pd.notna(value) else default


def build_invoice_data(
    invoice_id,
    customer_name,
    customer_email,
    group_data,
) -> dict:
    """Convert grouped spreadsheet rows into invoice data."""

    first_row = group_data.iloc[0]

    items = []

    for row in group_data.to_dict(orient="records"):
        items.append(
            {
                "item_description": str(
                    get_cell(
                        row,
                        "item_description",
                        "Service Item",
                    )
                ),
                "quantity": int(
                    get_cell(row, "quantity", 1)
                ),
                "unit_price": float(
                    get_cell(row, "unit_price", 0.0)
                ),
            }
        )

    vat_number = get_cell(first_row, "vat_number")

    return {
        "invoice_id": str(invoice_id),
        "customer_name": str(customer_name),
        "customer_email": str(customer_email),
        "business_name": str(
            get_cell(first_row, "business_name", "")
        ),
        "business_address": str(
            get_cell(first_row, "business_address", "")
        ),
        "vat_number": (
            str(vat_number)
            if vat_number is not None
            else None
        ),
        "template_style": str(
            get_cell(first_row, "template_style", "standard")
        ),
        "vat_rate": float(
            get_cell(first_row, "vat_rate", 0.0)
        ),
        "items": items,
    }


@celery_app.task(
    bind=True,
    name="tasks.compile_pdf_task",
    queue="fast_lane",
    resultrepr_maxsize=128,
)
def compile_pdf_task(
    self,
    invoice_data: dict,
    standalone: bool = True,
) -> dict:
    """Generate and upload a single invoice."""

    invoice_id = invoice_data.get("invoice_id", "UNKNOWN")

    try:
        if standalone:
            mark_job_started(self.request.id)

        pdf_bytes = generate_pdf(invoice_data)

        object_key = f"invoices/{self.request.id}.pdf"

        upload_file(
            file_bytes=pdf_bytes,
            object_key=object_key,
        )

        if standalone:
            mark_job_success(
                self.request.id,
                object_key,
            )

        return {
            "status": "SUCCESS",
            "invoice_id": invoice_id,
            "object_key": object_key,
        }

    except Exception:
        logger.exception(
            "Failed to generate invoice %s",
            invoice_id,
        )

        if standalone:
            mark_job_failed(self.request.id)

        raise


@celery_app.task(
    bind=True,
    name="tasks.process_bulk_file_orchestrator",
    queue="bulk_lane",
    resultrepr_maxsize=128,
)
def process_bulk_file_orchestrator(
    self,
    file_b64: str,
    file_type: str,
) -> dict:
    """Generate invoices incrementally into a temporary ZIP."""

    started_at = time.monotonic()

    try:
        mark_job_started(self.request.id)

        self.update_state(
            state="PROGRESS",
            meta={
                "step": "Validating spreadsheet",
                "percentage": 0,
            },
        )

        with io.BytesIO(
            base64.b64decode(file_b64, validate=True)
        ) as file_buffer:

            if file_type == "csv":
                dataframe = pd.read_csv(file_buffer)

            elif file_type == "xlsx":
                dataframe = pd.read_excel(file_buffer)

            else:
                raise ValueError(
                    f"Unsupported bulk file type: {file_type}"
                )

        row_count = len(dataframe)

        if row_count == 0:
            raise ValueError(
                "The uploaded file contains no invoice records."
            )

        if row_count > MAX_ROW_LIMIT:
            raise ValueError(
                f"File exceeds the maximum limit of "
                f"{MAX_ROW_LIMIT} rows."
            )

        required_columns = [
            "invoice_id",
            "customer_name",
            "customer_email",
        ]

        missing_columns = [
            column
            for column in required_columns
            if column not in dataframe.columns
        ]

        if missing_columns:
            raise ValueError(
                f"Missing required columns: {missing_columns}"
            )

        if dataframe[required_columns].isna().any().any():
            raise ValueError(
                "Required invoice fields cannot be empty."
            )

        grouped_invoices = dataframe.groupby(
            required_columns,
            sort=False,
        )

        total_invoices = grouped_invoices.ngroups

        if total_invoices == 0:
            raise ValueError(
                "No valid invoice records found."
            )

        if total_invoices > MAX_INVOICE_LIMIT:
            raise ValueError(
                f"File exceeds the maximum limit of "
                f"{MAX_INVOICE_LIMIT} invoices."
            )

        set_job_invoice_count(self.request.id, total_invoices)

        completed_count = 0
        last_progress_update = 0.0

        object_key = f"batches/{self.request.id}.zip"

        with TemporaryDirectory(
            prefix="docten-"
        ) as temp_directory:

            zip_path = Path(temp_directory) / "invoices.zip"

            with zipfile.ZipFile(
                zip_path,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
                compresslevel=1,
            ) as archive:

                for index, (group_key, group_data) in enumerate(
                    grouped_invoices,
                    start=1,
                ):

                    if (
                        time.monotonic() - started_at
                        > BULK_TASK_TIMEOUT_SECONDS
                    ):
                        raise TimeoutError(
                            "Bulk processing exceeded the time limit."
                        )

                    (
                        invoice_id,
                        customer_name,
                        customer_email,
                    ) = group_key

                    invoice_data = build_invoice_data(
                        invoice_id,
                        customer_name,
                        customer_email,
                        group_data,
                    )

                    pdf_bytes = generate_pdf(invoice_data)

                    safe_invoice_id = (
                        secure_filename(str(invoice_id))
                        or "UNKNOWN"
                    )

                    filename = (
                        f"invoice_{index}_{safe_invoice_id}.pdf"
                    )

                    archive.writestr(
                        filename,
                        pdf_bytes,
                    )

                    del pdf_bytes

                    completed_count += 1

                    if zip_path.stat().st_size > MAX_ZIP_BYTES:
                        raise ValueError(
                            "Generated ZIP exceeds the storage limit."
                        )

                    now = time.monotonic()

                    if (
                        now - last_progress_update >= 1
                        or completed_count == total_invoices
                    ):

                        percentage = min(
                            99,
                            int(
                                completed_count
                                / total_invoices
                                * 100
                            ),
                        )

                        self.update_state(
                            state="PROGRESS",
                            meta={
                                "step": (
                                    f"Generated {completed_count}"
                                    f" of {total_invoices} invoices"
                                ),
                                "percentage": percentage,
                                "completed_count": completed_count,
                                "total_invoices": total_invoices,
                            },
                        )

                        last_progress_update = now

            if zip_path.stat().st_size > MAX_ZIP_BYTES:
                raise ValueError(
                    "Final ZIP exceeds the storage limit."
                )

            self.update_state(
                state="PROGRESS",
                meta={
                    "step": "Uploading completed ZIP",
                    "percentage": 99,
                    "completed_count": completed_count,
                    "total_invoices": total_invoices,
                },
            )

            upload_file_from_path(
                file_path=str(zip_path),
                object_key=object_key,
            )

        mark_job_success(
            self.request.id,
            object_key,
        )

        logger.info(
            "Bulk job %s completed: %s invoices in %.2f seconds",
            self.request.id,
            completed_count,
            time.monotonic() - started_at,
        )

        return {
            "status": "BATCH_COMPLETE",
            "total_records": total_invoices,
            "successful_count": completed_count,
            "failed_count": 0,
            "object_key": object_key,
        }

    except Exception:
        logger.exception(
            "Bulk invoice job failed: %s",
            self.request.id,
        )

        mark_job_failed(self.request.id)

        raise
