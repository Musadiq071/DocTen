"""
Routes Module
API endpoints for dispatching, status polling, and file downloads.
"""
import io
import base64
from flask import Blueprint, request, jsonify, render_template, send_file
from pydantic import ValidationError
from make_celery import celery_app
from app.schemas import InvoiceRequest
from app.validators import validate_bulk_file
from tasks import compile_pdf_task, process_bulk_file_orchestrator
from redis import Redis



pdf_bp = Blueprint('pdf', __name__)

redis_client = Redis(host='docten-redis', port=6379, db=1)


@pdf_bp.route('/', methods=['GET'])
def index(): 
    """
    Returns the main workspace dashboard.
    ---
    responses:
      200:
        description: Renders the dashboard HTML
    """
    return render_template('index.html')

@pdf_bp.route('/api/v1/generate-invoice', methods=['POST'])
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
            template_style: {type: string, enum: [standard, vat_invoice]}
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
        return jsonify({"job_id": task.id}), 202
    except ValidationError as e:
        return jsonify({"error": e.errors()}), 422

@pdf_bp.route('/api/v1/generate-from-file', methods=['POST'])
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
    client_id = request.headers.get('X-Client-ID')
    if not client_id:
        return jsonify({"error": "Missing X-Client-ID header"}), 400

    file = request.files.get('file')
    if not file: 
        return jsonify({"error": "Missing file in request form payload"}), 400
    
    # 1. Check for existing active job in Redis
    active_job_id = redis_client.get(f"job:{client_id}")
    if active_job_id:
        task = celery_app.AsyncResult(active_job_id.decode())
        if not task.ready():
            return jsonify({
                "error": "A task is already in progress.",
                "batch_job_id": active_job_id.decode()
            }), 409
    
    # 2. Run validation check across file type, size, and Pydantic schema
    is_valid, error_msg, status_code, _ = validate_bulk_file(file)
    
    if not is_valid:
        return jsonify({
            "status": "error",
            "error_code": "VALIDATION_FAILED",
            "message": error_msg
        }), status_code

    # 3. Reset file pointer to beginning after reading it inside validator
    file.seek(0)

    # 4. Proceed with existing Base64 encoding and task dispatch
    file_b64 = base64.b64encode(file.read()).decode('utf-8')
    file_type = 'csv' if file.filename.endswith('.csv') else 'xlsx'
    task = process_bulk_file_orchestrator.delay(file_b64, file_type)
    
    # 5. Save new job_id to Redis with 1 hour TTL
    redis_client.setex(f"job:{client_id}", 3600, task.id)
    
    return jsonify({"batch_job_id": task.id}), 202
@pdf_bp.route('/api/v1/invoices/status/<job_id>', methods=['GET'])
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
    res = celery_app.AsyncResult(job_id)
    
    # Safely handle progress metadata
    progress = 0
    if res.state == 'PROGRESS' and isinstance(res.info, dict):
        progress = res.info.get('percentage', 0)
    elif res.ready():
        progress = 100

    return jsonify({
        "state": res.state,
        "progress": progress,
        "download_url": f"/api/v1/invoices/download/{job_id}" if res.state == 'SUCCESS' else None
    })

@pdf_bp.route('/api/v1/invoices/download/<job_id>', methods=['GET'])
def download_batch_result(job_id):
    """
    Downloads the final ZIP file for a completed batch job.
    ---
    tags:
      - Bulk Processing
    parameters:
      - name: job_id
        in: path
        type: string
        required: true
    responses:
      200:
        description: ZIP file stream
      404:
        description: Job not ready or failed
    """
    res = celery_app.AsyncResult(job_id)
    if not res.ready() or not res.successful():
        return jsonify({"error": "Job not found, failed, or still processing"}), 404

    result_data = res.result
    if not result_data:
        return jsonify({"error": "No data found for this job"}), 404

    # Dynamically serve single PDF or bulk ZIP depending on what the task returned
    if 'pdf_data' in result_data:
        pdf_bytes = base64.b64decode(result_data['pdf_data'])
        invoice_id = result_data.get('invoice_id', job_id)
        return send_file(
            io.BytesIO(pdf_bytes),
            mimetype='application/pdf',
            as_attachment=True,
            download_name=f'invoice_{invoice_id}.pdf'
        )

    if 'zip_data' in result_data:
        zip_bytes = base64.b64decode(result_data['zip_data'])
        return send_file(
            io.BytesIO(zip_bytes),
            mimetype='application/zip',
            as_attachment=True,
            download_name=f'invoices_{job_id}.zip'
        )

    return jsonify({"error": "Unsupported task output structure"}), 400