"""
Routes Module
API endpoints for dispatching, status polling, and file downloads.
"""

import base64
import io

from flask import (
    Blueprint,
    jsonify,
    render_template,
    request,
    send_file,
    url_for,
)
from pydantic import ValidationError
from redis import Redis

from app.schemas import InvoiceRequest
from app.validators import validate_bulk_file
from make_celery import celery_app
from tasks import compile_pdf_task, process_bulk_file_orchestrator


pdf_bp = Blueprint("pdf", __name__)

redis_client = Redis(host="docten-redis", port=6379, db=1)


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
    try:
        data = InvoiceRequest(**request.get_json())
        task = compile_pdf_task.delay(data.model_dump())

        return jsonify({
            "job_id": task.id,
            "state": "PENDING",
            "status_url": url_for(
                "pdf.get_task_status",
                job_id=task.id,
            ),
        }), 202

    except ValidationError as error:
        return jsonify({"error": error.errors()}), 422


@pdf_bp.route("/api/v1/generate-from-file", methods=["POST"])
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
    client_id = request.headers.get("X-Client-ID")

    if not client_id:
        return jsonify({
            "error": "Missing X-Client-ID header",
        }), 400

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

    task = process_bulk_file_orchestrator.delay(
        file_b64,
        file_type,
    )

    # Keep the active job reference for one hour.
    redis_client.setex(
        f"job:{client_id}",
        3600,
        task.id,
    )

    return jsonify({
        "job_id": task.id,
        "batch_job_id": task.id,
        "state": "PENDING",
        "status_url": url_for(
            "pdf.get_task_status",
            job_id=task.id,
        ),
    }), 202


@pdf_bp.route(
    "/api/v1/invoices/status/<job_id>",
    methods=["GET"],
)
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
    result = celery_app.AsyncResult(job_id)

    progress = 0

    if (
        result.state == "PROGRESS"
        and isinstance(result.info, dict)
    ):
        progress = result.info.get("percentage", 0)
    elif result.ready():
        progress = 100

    response = {
        "job_id": job_id,
        "state": result.state,
        "progress": progress,
        "download_url": (
            url_for(
                "pdf.download_batch_result",
                job_id=job_id,
            )
            if result.state == "SUCCESS"
            else None
        ),
    }

    if (
        result.state == "SUCCESS"
        and isinstance(result.result, dict)
    ):
        if "zip_data" in result.result:
            response.update({
                "result_type": "zip",
                "successful_count": result.result.get(
                    "successful_count",
                    0,
                ),
                "failed_count": result.result.get(
                    "failed_count",
                    0,
                ),
                "total_records": result.result.get(
                    "total_records",
                    0,
                ),
            })

        elif "pdf_data" in result.result:
            response.update({
                "result_type": "pdf",
                "invoice_id": result.result.get(
                    "invoice_id"
                ),
            })

    if result.state == "FAILURE":
        response["message"] = (
            "The invoice job failed during processing."
        )

    return jsonify(response)


@pdf_bp.route(
    "/api/v1/invoices/download/<job_id>",
    methods=["GET"],
)
def download_batch_result(job_id):
    """
    Downloads the completed PDF or ZIP file.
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
        description: PDF or ZIP file stream
      404:
        description: Job not ready or failed
    """
    result = celery_app.AsyncResult(job_id)

    if not result.ready() or not result.successful():
        return jsonify({
            "error": "Job not found, failed, or still processing",
        }), 404

    result_data = result.result

    if not result_data:
        return jsonify({
            "error": "No data found for this job",
        }), 404

    if "pdf_data" in result_data:
        pdf_bytes = base64.b64decode(
            result_data["pdf_data"]
        )
        invoice_id = result_data.get(
            "invoice_id",
            job_id,
        )

        return send_file(
            io.BytesIO(pdf_bytes),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"invoice_{invoice_id}.pdf",
        )

    if "zip_data" in result_data:
        zip_bytes = base64.b64decode(
            result_data["zip_data"]
        )

        return send_file(
            io.BytesIO(zip_bytes),
            mimetype="application/zip",
            as_attachment=True,
            download_name=f"invoices_{job_id}.zip",
        )

    return jsonify({
        "error": "Unsupported task output structure",
    }), 400