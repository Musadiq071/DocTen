"""Routes Module
API endpoints for dispatching, status polling, and file downloads.
"""

import base64
import os

from flask import (
    Blueprint,
    jsonify,
    render_template,
    request,
    url_for,
    redirect,
    current_app,
    g
)
from pydantic import ValidationError
from redis import Redis

from app.schemas import InvoiceRequest
from app.validators import validate_bulk_file
from make_celery import celery_app
from tasks import compile_pdf_task, process_bulk_file_orchestrator
import boto3
from app.security.auth import require_api_key

import uuid

from app.database import SessionLocal
from app.models import Job

pdf_bp = Blueprint("pdf", __name__)

redis_url = os.environ["REDIS_URL"]
redis_client = Redis.from_url(redis_url)


@pdf_bp.route("/", methods=["GET"])
def index():
    """
    Returns the main workspace dashboard.
    ---
    responses:
      200:
        description: Renders the dashboard HTML
    """
    return render_template("index.html")


@pdf_bp.route("/api/v1/generate-invoice", methods=["POST"])
@require_api_key
def generate_invoice():
    """
    Validates input and dispatches single PDF generation task.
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
            business_name: {type: string}
            business_address: {type: string}
            vat_number: {type: string}
            invoice_id: {type: string}
            customer_email: {type: string}
            template_style:
              type: string
              enum: [standard, vat_invoice, boss_bill]
            vat_rate: {type: number}
            items:
              type: array
              items:
                type: object
                properties:
                  item_description: {type: string}
                  quantity: {type: integer}
                  unit_price: {type: number}
    responses:
      202:
        description: Job dispatched successfully
      422:
        description: Validation error
    """
    payload = request.get_json(silent=True)

    if not isinstance(payload, dict):
        return jsonify({
            "error": "A valid JSON object is required"
        }), 400

    try:
        data = InvoiceRequest(**payload)
    except ValidationError as error:
        return jsonify({"error": error.errors()}), 422

    # Generate a UUID shared by PostgreSQL and Celery.
    job_id = uuid.uuid4()

    # Record which authenticated client owns this job.
    with SessionLocal.begin() as session:
        session.add(
            Job(
                id=job_id,
                client_id=g.client_id,
                status="PENDING",
            )
        )

    # Submit the invoice-processing task to Celery.
    try:
        compile_pdf_task.apply_async(
            args=[data.model_dump()],
            task_id=str(job_id),
        )

    except Exception:
        with SessionLocal.begin() as session:
            job = session.get(Job, job_id)

            if job is not None:
                job.status = "FAILURE"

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

@pdf_bp.route("/api/v1/generate-from-file", methods=["POST"])
@require_api_key
def generate_from_file():
    """
    Ingests bulk files and dispatches the master orchestrator.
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
    responses:
      202:
        description: Batch job dispatched
      400:
        description: Missing file or unreadable content
      409:
        description: Task already in progress for this client
      413:
        description: Payload exceeds maximum allowed row limit
      415:
        description: Unsupported file format
      422:
        description: Schema or Pydantic validation error in row data
    """

    client_id = str(g.client_id)

    file = request.files.get("file")

    if not file:
        return jsonify({
            "error": "Missing file in request form payload",
        }), 400

    # Prevent the same client from starting overlapping bulk jobs.
    active_job_id = redis_client.get(f"job:{client_id}")

    if active_job_id:
        job_id = active_job_id.decode()
        task = celery_app.AsyncResult(job_id)

        if not task.ready():
            return jsonify({
                "error": "A task is already in progress.",
                "job_id": job_id,
                "batch_job_id": job_id,
                "state": task.state,
                "status_url": url_for(
                    "pdf.get_task_status",
                    job_id=job_id,
                ),
            }), 409

    is_valid, error_message, status_code, _ = validate_bulk_file(
        file
    )

    if not is_valid:
        return jsonify({
            "status": "error",
            "error_code": "VALIDATION_FAILED",
            "message": error_message,
        }), status_code

    # Validation reads the stream, so rewind it before dispatching.
    file.seek(0)

    file_b64 = base64.b64encode(
        file.read()
    ).decode("utf-8")
    file_type = (
        "csv"
        if file.filename.lower().endswith(".csv")
        else "xlsx"
    )

    job_id =uuid.uuid4()

    with SessionLocal.begin() as session:
        session.add(
            Job(
                id = job_id,
                client_id = g.client_id,
                status = "PENDING",
            )
        )
    try:
        process_bulk_file_orchestrator.apply_async(
            args=[file_b64, file_type],
            task_id = str(job_id),
        )
    except Exception:
        current_app.logger.exception("failed to queue bulk invoice job")
        with SessionLocal.begin() as session:
            job = session.get(Job, job_id)
            if job is not None:
                job.status="FAILURE"

        return jsonify({
            "error":"Unable to queue bulk job"
        }),503

    redis_client.setex(f"job:{client_id}", 3600, str(job_id))

    return jsonify({
        "job_id": str(job_id),
        "batch_job_id": str(job_id),
        "state": "PENDING",
        "status_url": url_for(
            "pdf.get_task_status",
            job_id=str(job_id),
        ),
    }), 202


@pdf_bp.route(
    "/api/v1/invoices/status/<job_id>",methods=["GET"],)
@require_api_key
def get_task_status(job_id):
    """
    Returns polling status for front-end progress bars.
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
        description: Returns task status and progress
    """
    try:
        parsed_job_id = uuid.UUID(job_id)
    except ValueError:
        return jsonify({"error": "Invalid job ID"}), 400

    with SessionLocal() as session:
        job = session.get(Job, parsed_job_id)

        if job is None or job.client_id != g.client_id:
            return jsonify({"error": "Job not found"}), 404

        job_status = job.status
        object_key = job.object_key

    progress = 0

    if job_status == "SUCCESS":
        progress = 100
    elif job_status == "PENDING":
        task = celery_app.AsyncResult(job_id)

        if task.state == "PROGRESS" and isinstance(task.info, dict):
            progress = task.info.get("percentage", 0)

    response = {
        "job_id": job_id,
        "state": job_status,
        "progress": progress,
        "download_url": (
            url_for("pdf.download_batch_result", job_id=job_id)
            if job_status == "SUCCESS" and object_key
            else None
        ),
    }

    if job_status == "FAILURE":
        response["message"] = "Invoice generation failed."

    return jsonify(response)

@pdf_bp.route(
    "/api/v1/invoices/download/<job_id>",methods=["GET"],)
@require_api_key
def download_batch_result(job_id):
    """
    Redirect to a temporary S3 download URL for a completed PDF or ZIP.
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
        description: Redirect to a temporary S3 download URL
      202:
        description: Document is still processing
      404:
        description: Document not found
      500:
        description: Document generation failed
    """

    try:
        parsed_job_id = uuid.UUID(job_id)
    except ValueError:
        return jsonify({"error": "Invalid job ID"}), 400

    with SessionLocal() as session:
        job = session.get(Job, parsed_job_id)

        if job is None or job.client_id != g.client_id:
            return jsonify({"error": "Job not found"}), 404

        job_status = job.status
        object_key = job.object_key

    if job_status == "FAILURE":
        return jsonify({"error": "Document generation failed"}), 500

    if job_status != "SUCCESS":
        return jsonify({"error": "Document is not ready"}), 202

    if not object_key:
        return jsonify({"error": "Document not found"}), 404

    s3_client = boto3.client(
        "s3",
        region_name=os.environ["AWS_REGION"],
    )

    download_url = s3_client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": os.environ["S3_BUCKET_NAME"],
            "Key": object_key,
        },
        ExpiresIn=300,
    )

    return redirect(download_url)