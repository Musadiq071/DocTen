"""Routes Module.

API endpoints for dispatching, status polling,
document history and authenticated file downloads.
"""

import base64
import os
import uuid

from datetime import datetime, timezone, timedelta

from flask import (
    Blueprint,
    jsonify,
    render_template,
    request,
    url_for,
    redirect,
    current_app,
    g,
    session,
)

from pydantic import ValidationError
from sqlalchemy import select

from app.security.rate_limit import limiter

from app.schemas import InvoiceRequest
from app.validators import validate_bulk_file
from app.database import SessionLocal
from app.models import User, Job, Client
from app.security.auth import require_auth
from app.security.csrf import generate_csrf_token
from app.services.s3_storage import get_s3_client

from make_celery import celery_app
from tasks import (
    compile_pdf_task,
    process_bulk_file_orchestrator,
)


pdf_bp = Blueprint("pdf", __name__)


DOCUMENT_RETENTION_HOURS = 72
DOCUMENT_HISTORY_LIMIT = 20
DOWNLOAD_URL_EXPIRY_SECONDS = 300
DAILY_BULK_LIMIT = 1
DAILY_SINGLE_LIMIT = 5

# Helper functions

def validate_document_name(value):
    if value is None:
        return None

    if not isinstance(value, str):
        raise ValueError("Document name must be a string.")

    value = value.strip()

    if len(value) > 150:
        raise ValueError(
            "Document name cannot exceed 150 characters."
        )

    return value or None


def get_job_expiry(job):
    if job.expires_at is not None:
        return job.expires_at

    if job.status == "SUCCESS" and job.completed_at is not None:
        return job.completed_at + timedelta(
            hours=DOCUMENT_RETENTION_HOURS
        )

    return None


def serialize_job(job):
    expires_at = get_job_expiry(job)

    state = job.status
    progress = 0
    step = None

    if state == "SUCCESS":
        progress = 100

        if expires_at and datetime.now(timezone.utc) >= expires_at:
            state = "EXPIRED"

    elif state in ("PENDING", "PROCESSING"):
        task = celery_app.AsyncResult(str(job.id))
        task_state = task.state

        if task_state in ("STARTED", "PROGRESS"):
            state = "PROCESSING"

        if task_state == "PROGRESS" and isinstance(task.info, dict):
            progress = task.info.get("percentage", 0)
            step = task.info.get("step")

    job_type = job.job_type

    # Support documents created before the history migration.
    if job_type is None and job.object_key:
        job_type = (
            "bulk"
            if job.object_key.endswith(".zip")
            else "single"
        )

    document_name = job.document_name or (
        "Bulk invoices"
        if job_type == "bulk"
        else "Invoice"
        if job_type == "single"
        else "Document"
    )

    return {
        "job_id": str(job.id),
        "document_name": document_name,
        "job_type": job_type,
        "invoice_count": job.invoice_count,
        "state": (
            "PENDING"
            if state == "PROCESSING"
            else state
        ),
        "display_state": state,
        "progress": progress,
        "step": step,
        "created_at": job.created_at.isoformat(),
        "started_at": (
            job.started_at.isoformat()
            if job.started_at
            else None
        ),
        "completed_at": (
            job.completed_at.isoformat()
            if job.completed_at
            else None
        ),
        "expires_at": (
            expires_at.isoformat()
            if expires_at
            else None
        ),
        "download_url": (
            url_for(
                "pdf.download_batch_result",
                job_id=str(job.id),
            )
            if state == "SUCCESS" and job.object_key
            else None
        ),
    }


# Workspace dashboard

@pdf_bp.route("/", methods=["GET"])
def index():
    """
    Returns the main workspace dashboard.
    ---
    responses:
      200:
        description: Renders the dashboard HTML
    """

    user_id = session.get("user_id")

    if not user_id:
        return redirect(url_for("auth.login"))

    with SessionLocal() as db:
        user = db.get(User, uuid.UUID(user_id))

        if user is None or not user.is_active:
            session.clear()
            return redirect(url_for("auth.login"))

    return render_template(
        "index.html",
        csrf_token=generate_csrf_token(),
    )


# Single invoice generation

@pdf_bp.route(
    "/api/v1/generate-invoice",
    methods=["POST"],
)
@limiter.limit("10 per minute")
@require_auth
def generate_invoice():
    """
    Validates input and dispatches single PDF generation.
    ---
    tags:
      - Invoices
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          properties:
            document_name:
              type: string
              maxLength: 150
            business_name:
              type: string
            business_address:
              type: string
            vat_number:
              type: string
            invoice_id:
              type: string
            customer_name:
              type: string
            customer_email:
              type: string
            template_style:
              type: string
              enum: [standard, vat_invoice, boss_bill]
            vat_rate:
              type: number
            items:
              type: array
              items:
                type: object
                properties:
                  item_description:
                    type: string
                  quantity:
                    type: integer
                  unit_price:
                    type: number
    responses:
      202:
        description: Job dispatched successfully
      400:
        description: Invalid JSON payload
      422:
        description: Validation error
      429:
        description: Daily single invoice limit reached
      503:
        description: Unable to queue invoice job
    """

    payload = request.get_json(silent=True)

    if not isinstance(payload, dict):
        return jsonify({
            "error": "A valid JSON object is required"
        }), 400

    # Document metadata is separate from invoice content.
    try:
        document_name = validate_document_name(
            payload.pop("document_name", None)
        )

    except ValueError as error:
        return jsonify({
            "error": str(error)
        }), 422

    try:
        data = InvoiceRequest(**payload)

    except ValidationError as error:
        return jsonify({
            "error": error.errors()
        }), 422

    # Shared identifier between PostgreSQL and Celery.
    job_id = uuid.uuid4()

    # Reserve the daily allowance atomically before queueing.
    with SessionLocal.begin() as db:
        db.execute(
            select(Client.id)
            .where(Client.id == g.client_id)
            .with_for_update()
        ).scalar_one()

        now = datetime.now(timezone.utc)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        next_reset = day_start + timedelta(days=1)

        daily_jobs = db.scalars(
            select(Job.id)
            .where(
                Job.client_id == g.client_id,
                Job.job_type == "single",
                Job.created_at >= day_start,
                Job.created_at < next_reset,
            )
            .limit(DAILY_SINGLE_LIMIT)
        ).all()

        if len(daily_jobs) >= DAILY_SINGLE_LIMIT:
            return jsonify({
                "error": (
                    "Daily single invoice limit reached. "
                    "Please try again after midnight UTC."
                ),
                "daily_limit": DAILY_SINGLE_LIMIT,
                "reset_at": next_reset.isoformat(),
            }), 429, {
                "Retry-After": str(max(1, int((next_reset - now).total_seconds()) + 1))
            }

        db.add(
            Job(
                id=job_id,
                client_id=g.client_id,
                document_name=document_name,
                job_type="single",
                invoice_count=1,
                status="PENDING",
                created_at=now,
            )
        )

    try:
        compile_pdf_task.apply_async(
            args=[data.model_dump()],
            task_id=str(job_id),
        )

    except Exception:
        current_app.logger.exception(
            "Failed to queue single invoice job %s",
            job_id,
        )

        with SessionLocal.begin() as db:
            job = db.get(Job, job_id)

            if job is not None:
                job.status = "FAILURE"
                job.completed_at = datetime.now(timezone.utc)

        return jsonify({
            "error": "Unable to queue invoice job"
        }), 503

    return jsonify({
        "job_id": str(job_id),
        "state": "PENDING",
        "status_url": url_for(
            "pdf.get_task_status",
            job_id=str(job_id),
        ),
    }), 202


# Bulk invoice generation

@pdf_bp.route(
    "/api/v1/generate-from-file",
    methods=["POST"],
)
@limiter.limit("3 per minute")
@require_auth
def generate_from_file():
    """
    Ingests bulk files and dispatches the orchestrator.
    ---
    tags:
      - Bulk Processing
    consumes:
      - multipart/form-data
    parameters:
      - name: file
        in: formData
        type: file
        required: true
        description: CSV or XLSX file
      - name: document_name
        in: formData
        type: string
        required: false
        description: Optional document name
    responses:
      202:
        description: Batch job dispatched
      400:
        description: Missing file or unreadable content
      409:
        description: Task already in progress
      413:
        description: Payload exceeds allowed limits
      415:
        description: Unsupported file format
      422:
        description: Validation error
      429:
        description: Daily bulk submission limit reached
      503:
        description: Unable to queue bulk job
    """

    file = request.files.get("file")

    if not file:
        return jsonify({
            "error": "Missing file in request form payload",
        }), 400

    try:
        document_name = validate_document_name(
            request.form.get("document_name")
        )

    except ValueError as error:
        return jsonify({
            "error": str(error)
        }), 422

    is_valid, error_message, status_code, _ = (
        validate_bulk_file(file)
    )

    if not is_valid:
        return jsonify({
            "status": "error",
            "error_code": "VALIDATION_FAILED",
            "message": error_message,
        }), status_code

    # Validation reads the file stream.
    # Rewind before reading the payload for Celery.
    file.seek(0)

    file_b64 = base64.b64encode(
        file.read()
    ).decode("utf-8")

    file_type = (
        "csv"
        if file.filename.lower().endswith(".csv")
        else "xlsx"
    )

    job_id = uuid.uuid4()

    with SessionLocal.begin() as db:

        # Serialize bulk submissions for the same client.
        db.execute(
            select(Client.id)
            .where(Client.id == g.client_id)
            .with_for_update()
        ).scalar_one()

        now = datetime.now(timezone.utc)

        day_start = now.replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        )

        next_reset = day_start + timedelta(days=1)

        # Prevent overlapping bulk jobs, including jobs
        # submitted before midnight.
        active_job = db.scalars(
            select(Job)
            .where(
                Job.client_id == g.client_id,
                Job.job_type == "bulk",
                Job.status.in_(["PENDING", "PROCESSING"]),
            )
            .limit(1)
        ).first()

        if active_job is not None:
            return jsonify({
                "error": "A bulk job is already in progress.",
                "job_id": str(active_job.id),
                "batch_job_id": str(active_job.id),
                "state": active_job.status,
                "status_url": url_for("pdf.get_task_status", job_id=str(active_job.id)),
            }), 409

        # Count today's accepted bulk submissions.
        daily_jobs = db.scalars(
            select(Job.id)
            .where(
                Job.client_id == g.client_id,
                Job.job_type == "bulk",
                Job.created_at >= day_start,
                Job.created_at < next_reset,
            )
            .limit(DAILY_BULK_LIMIT)
        ).all()

        if len(daily_jobs) >= DAILY_BULK_LIMIT:
            retry_after = max(
                1,
                int((next_reset - now).total_seconds()) + 1,
            )

            return jsonify({
                "error": (
                    "Daily bulk submission limit reached. "
                    "You can submit another batch after midnight UTC."
                ),
                "daily_limit": DAILY_BULK_LIMIT,
                "reset_at": next_reset.isoformat(),
            }), 429, {
                "Retry-After": str(retry_after)
            }

        db.add(
            Job(
                id=job_id,
                client_id=g.client_id,
                document_name=document_name,
                job_type="bulk",
                status="PENDING",
                created_at=now,
            )
        )


    try:
        process_bulk_file_orchestrator.apply_async(
            args=[file_b64, file_type],
            task_id=str(job_id),
        )

    except Exception:
        current_app.logger.exception(
            "Failed to queue bulk invoice job %s",
            job_id,
        )

        with SessionLocal.begin() as db:
            job = db.get(Job, job_id)

            if job is not None:
                job.status = "FAILURE"
                job.completed_at = datetime.now(timezone.utc)

        return jsonify({
            "error": "Unable to queue bulk job"
        }), 503

    return jsonify({
        "job_id": str(job_id),
        "batch_job_id": str(job_id),
        "state": "PENDING",
        "status_url": url_for(
            "pdf.get_task_status",
            job_id=str(job_id),
        ),
    }), 202


# Job status

@pdf_bp.route(
    "/api/v1/invoices/status/<job_id>",
    methods=["GET"],
)
@limiter.limit("60 per minute")
@require_auth
def get_task_status(job_id):
    """
    Returns job status and document metadata.
    ---
    tags:
      - Invoices
    parameters:
      - name: job_id
        in: path
        type: string
        required: true
    responses:
      200:
        description: Returns task status and document metadata
      400:
        description: Invalid job ID
      404:
        description: Job not found
    """

    try:
        parsed_job_id = uuid.UUID(job_id)

    except ValueError:
        return jsonify({
            "error": "Invalid job ID"
        }), 400

    with SessionLocal() as db:
        job = db.get(Job, parsed_job_id)

        # Prevent access to another client's documents.
        if job is None or job.client_id != g.client_id:
            return jsonify({
                "error": "Job not found"
            }), 404

        response = serialize_job(job)

        if job.status == "FAILURE":
            response["message"] = (
                "Invoice generation failed."
            )

    return jsonify(response)


# Persistent document history

@pdf_bp.route(
    "/api/v1/invoices/history",
    methods=["GET"],
)
@limiter.limit("30 per minute")
@require_auth
def get_document_history():
    """
    Returns recent documents owned by the authenticated client.
    ---
    tags:
      - Invoices
    responses:
      200:
        description: Returns recent document history
    """

    with SessionLocal() as db:
        statement = (
            select(Job)
            .where(
                Job.client_id == g.client_id
            )
            .order_by(
                Job.created_at.desc(),
                Job.id.desc(),
            )
            .limit(DOCUMENT_HISTORY_LIMIT)
        )

        jobs = db.scalars(statement).all()

        documents = [
            serialize_job(job)
            for job in jobs
        ]

    return jsonify({
        "documents": documents,
    })


# Authenticated document downloads

@pdf_bp.route(
    "/api/v1/invoices/download/<job_id>",
    methods=["GET"],
)
@limiter.limit("20 per minute")
@require_auth
def download_batch_result(job_id):
    """
    Redirects to a temporary S3 download URL.
    ---
    tags:
      - Invoices
    parameters:
      - name: job_id
        in: path
        type: string
        required: true
    responses:
      302:
        description: Redirect to temporary S3 download URL
      202:
        description: Document is still processing
      400:
        description: Invalid job ID
      404:
        description: Document not found
      410:
        description: Document has expired
      500:
        description: Document generation failed
    """

    try:
        parsed_job_id = uuid.UUID(job_id)

    except ValueError:
        return jsonify({
            "error": "Invalid job ID"
        }), 400

    with SessionLocal() as db:
        job = db.get(Job, parsed_job_id)

        # Verify ownership before generating an S3 URL.
        if job is None or job.client_id != g.client_id:
            return jsonify({
                "error": "Job not found"
            }), 404

        job_status = job.status
        object_key = job.object_key
        expires_at = get_job_expiry(job)

    if job_status == "FAILURE":
        return jsonify({
            "error": "Document generation failed"
        }), 500

    if job_status != "SUCCESS":
        return jsonify({
            "error": "Document is not ready"
        }), 202

    if not object_key:
        return jsonify({
            "error": "Document not found"
        }), 404

    url_lifetime = DOWNLOAD_URL_EXPIRY_SECONDS

    # Prevent a presigned URL from extending the
    # document's authorised retention period.
    if expires_at is not None:
        remaining_seconds = int(
            (
                expires_at - datetime.now(timezone.utc)
            ).total_seconds()
        )

        if remaining_seconds <= 0:
            return jsonify({
                "error": "Document has expired"
            }), 410

        url_lifetime = min(
            DOWNLOAD_URL_EXPIRY_SECONDS,
            remaining_seconds,
        )

    download_url = get_s3_client().generate_presigned_url(
        "get_object",
        Params={
            "Bucket": os.environ["S3_BUCKET_NAME"],
            "Key": object_key,
        },
        ExpiresIn=url_lifetime,
    )

    return redirect(download_url)