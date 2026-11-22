import base64
import io
import logging
from datetime import datetime, timezone
import time
from sqlalchemy import update
from app.database import SessionLocal
from app.models import Job
import zipfile
from pathlib import Path

import pandas as pd
from celery import group
from jinja2 import Environment, FileSystemLoader, select_autoescape
from werkzeug.utils import secure_filename
from xhtml2pdf import pisa
from make_celery import celery_app

from app.services.s3_storage import upload_file
import boto3
import os
logger = logging.getLogger(__name__)

MAX_ROW_LIMIT = 20_000
TEMPLATES_DIRECTORY = Path(__file__).resolve().parent / "app" / "templates"
BULK_TASK_TIMEOUT_SECONDS = 1_800

def mark_job_failed(job_id):
    with SessionLocal.begin() as session:
        session.execute(update(Job).where(Job.id == job_id).values(
                status="FAILURE",
                completed_at=datetime.now(timezone.utc),
            )
        )

template_environment = Environment(
    loader=FileSystemLoader(TEMPLATES_DIRECTORY),
    autoescape=select_autoescape(["html", "xml"]),
)


def get_user_layout_theme(style_choice: str) -> dict[str, str]:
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


@celery_app.task(
    bind=True,
    name="tasks.compile_pdf_task",
    queue="fast_lane",
    resultrepr_maxsize=128,
)
def compile_pdf_task(self, invoice_data: dict,
                     standalone:bool = True,) -> dict:
    """Generate one invoice,upload it to S3, and return its object key."""
    invoice_id = invoice_data.get("invoice_id", "UNKNOWN")

    try:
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
        vat_amount = (
            subtotal * (vat_rate / 100)
            if style == "vat_invoice"
            else 0.0
        )
        total_amount = subtotal + vat_amount

        # Prevent calculated values from being passed to the template twice.
        template_data = {
            key: value
            for key, value in invoice_data.items()
            if key
            not in {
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

        pdf_buffer = io.BytesIO()
        pdf_status = pisa.CreatePDF(
            io.BytesIO(rendered_html.encode("utf-8")),
            dest=pdf_buffer,
        )

        if pdf_status.err:
            raise RuntimeError("The PDF rendering engine could not create the invoice.")

        object_key = f"invoices/{self.request.id}.pdf"

        upload_file(
            file_bytes=pdf_buffer.getvalue(),
            object_key=object_key,
        )
        if standalone:
            with SessionLocal.begin() as session:
                session.execute(
                    update(Job)
                    .where(Job.id == self.request.id)
                    .values(
                        status="SUCCESS",
                        object_key=object_key,
                        completed_at=datetime.now(timezone.utc),
                    )
                )

        return {
            "status": "SUCCESS",
            "invoice_id": invoice_id,
            "object_key": object_key,
        }

    except Exception:
        logger.exception("Failed to generate invoice %s", invoice_id)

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
    file_type: str, ) -> dict:
    """Generate invoices from a spreadsheet and package them as a ZIP."""

    try:
        raw_bytes = base64.b64decode(file_b64, validate=True)


        file_buffer = io.BytesIO(raw_bytes)

        if file_type == "csv":
            dataframe = pd.read_csv(file_buffer)
        elif file_type == "xlsx":
            dataframe = pd.read_excel(file_buffer)
        else:
            raise ValueError(f"Unsupported bulk file type: {file_type}")

        row_count = len(dataframe)

        if row_count > MAX_ROW_LIMIT:
            raise ValueError(
                f"File exceeds the maximum limit of {MAX_ROW_LIMIT} rows."
            )

        target_queue = "fast_lane" if row_count <= 800 else "medium_lane"

        grouped_invoices = dataframe.groupby(
            ["invoice_id", "customer_name", "customer_email"]
        )
        task_signatures = []

        for (
            invoice_id,
            customer_name,
            customer_email,
        ), group_data in grouped_invoices:
            first_row = group_data.iloc[0]

            vat_number = (
                first_row["vat_number"]
                if "vat_number" in group_data.columns
                and pd.notna(first_row["vat_number"])
                else None
            )
            template_style = (
                str(first_row["template_style"])
                if "template_style" in group_data.columns
                and pd.notna(first_row["template_style"])
                else "standard"
            )
            vat_rate = (
                float(first_row["vat_rate"])
                if "vat_rate" in group_data.columns
                and pd.notna(first_row["vat_rate"])
                else 0.0
            )

            items = []

            for _, row in group_data.iterrows():
                items.append(
                    {
                        "item_description": (
                            str(row["item_description"])
                            if "item_description" in row
                            and pd.notna(row["item_description"])
                            else "Service Item"
                        ),
                        "quantity": (
                            int(row["quantity"])
                            if "quantity" in row
                            and pd.notna(row["quantity"])
                            else 1
                        ),
                        "unit_price": (
                            float(row["unit_price"])
                            if "unit_price" in row
                            and pd.notna(row["unit_price"])
                            else 0.0
                        ),
                    }
                )

            invoice_data = {
                "invoice_id": str(invoice_id),
                "customer_name": str(customer_name),
                "customer_email": str(customer_email),
                "business_name": str(first_row.get("business_name", "")),
                "business_address": str(
                    first_row.get("business_address", "")
                ),
                "vat_number": vat_number,
                "template_style": template_style,
                "vat_rate": vat_rate,
                "items": items,
            }

            task_signatures.append(
                compile_pdf_task.s(invoice_data, standalone=False).set(queue=target_queue)
            )

        if not task_signatures:
            raise ValueError("The uploaded file contains no invoice records.")

        job_group = group(task_signatures).apply_async()
        total_tasks = len(task_signatures)
        polling_started_at = time.monotonic()

        while not job_group.ready():
            if (
                time.monotonic() - polling_started_at
                > BULK_TASK_TIMEOUT_SECONDS
            ):
                raise TimeoutError(
                    "Bulk invoice generation exceeded the 30-minute limit."
                )

            completed_tasks = job_group.completed_count()
            progress = int(
                30 + ((completed_tasks / total_tasks) * 60)
            )

            self.update_state(
                state="PROGRESS",
                meta={
                    "step": "Compiling documents",
                    "percentage": progress,
                },
            )
            time.sleep(1)

        zip_buffer = io.BytesIO()
        successful_count = 0
        failed_count = 0
        used_filenames: set[str] = set()

        with zipfile.ZipFile(
            zip_buffer,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
        ) as zip_file:
            for task_result in job_group.results:
                result = task_result.result

                if (
                    isinstance(result, dict)
                    and result.get("status") == "SUCCESS"
                ):
                    s3_client = boto3.client(
                        "s3",
                        region_name=os.environ["AWS_REGION"],
                    )
                    response = s3_client.get_object(
                        Bucket=os.environ["S3_BUCKET_NAME"],
                        Key=result["object_key"],
                    )
                    pdf_bytes = response["Body"].read()

                    safe_invoice_id = (
                        secure_filename(str(result["invoice_id"]))
                        or "UNKNOWN"
                    )
                    filename = f"invoice_{safe_invoice_id}.pdf"

                    suffix = 2
                    while filename in used_filenames:
                        filename = (
                            f"invoice_{safe_invoice_id}_{suffix}.pdf"
                        )
                        suffix += 1

                    used_filenames.add(filename)
                    zip_file.writestr(filename, pdf_bytes)
                    successful_count += 1
                else:
                    failed_count += 1

        object_key = f"batches/{self.request.id}.zip"

        upload_file(
            file_bytes=zip_buffer.getvalue(),
            object_key=object_key,
        )

        # Persist the completed job in PostgreSQL
        with SessionLocal.begin() as session:
            result = session.execute(
                update(Job)
                .where(Job.id == self.request.id)
                .values(
                    status="SUCCESS",
                    object_key=object_key,
                    completed_at=datetime.now(timezone.utc),
                )
            )

            if result.rowcount != 1:
                raise RuntimeError(
                    f"Expected to update one job, updated {result.rowcount}"
                )

        return {
            "status": "BATCH_COMPLETE",
            "total_records": total_tasks,
            "successful_count": successful_count,
            "failed_count": failed_count,
            "object_key": object_key,
        }
    except Exception:
        logger.exception("Bulk invoice job failed: %s", self.request.id)
        mark_job_failed(self.request.id)
        raise