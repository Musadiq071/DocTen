from flask import Blueprint, request, render_template, send_file, jsonify
from pydantic import ValidationError
from app.schemas import InvoiceRequest
from xhtml2pdf import pisa
import io

pdf_bp = Blueprint('pdf', __name__)

@pdf_bp.route('/api/v1/health', methods=['GET'])
def health_check():
    return jsonify({
        "status": "healthy",
        "service": "docten-pdf-engine",
        "version": "1.0.0"
    }), 200

@pdf_bp.route('/api/v1/generate-invoice', methods=['POST'])
def generate_invoice():
    """
    Accepts JSON, validates it via Pydantic, renders it, and returns a binary PDF stream.
    """
    # 1. Ensure a JSON request body exists
    data = request.get_json()
    if not data:
        return jsonify({"error": "Request body must be valid JSON"}), 400

    # 2. Validate the JSON using our Pydantic schema
    try:
        validated_data = InvoiceRequest(**data)
    except ValidationError as e:
        # Return a structured 422 error telling the client exactly what failed
        return jsonify({
            "error": "Validation failed", 
            "details": e.errors(include_url=False)
        }), 422

    # 3. Calculate financial totals on the backend (Never trust client-provided totals)
    items_list = validated_data.items
    total_amount = sum(item.quantity * item.unit_price for item in items_list)

    # 4. Render the variables into our clean HTML layout
    rendered_html = render_template(
        'invoice.html',
        invoice_id=validated_data.invoice_id,
        customer_name=validated_data.customer_name,
        customer_email=validated_data.customer_email,
        items=items_list,
        total_amount=total_amount
    )

    # 5. Compile the HTML string to a PDF binary completely in-memory
    pdf_buffer = io.BytesIO()
    pisa_status = pisa.CreatePDF(
        io.BytesIO(rendered_html.encode("utf-8")), 
        dest=pdf_buffer
    )

    if pisa_status.err:
        return jsonify({"error": "Failed to compile PDF binary"}), 500

    # 6. Stream the file back to the browser for instant download
    pdf_buffer.seek(0)
    return send_file(
        pdf_buffer,
        mimetype='application/pdf',
        as_attachment=True,
        download_name=f"invoice_{validated_data.invoice_id}.pdf"
    )