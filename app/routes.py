from flask import Blueprint, request, render_template, send_file, jsonify
from pydantic import ValidationError
from app.schemas import InvoiceRequest
from xhtml2pdf import pisa
import io

pdf_bp = Blueprint('pdf', __name__)

@pdf_bp.route('/api/v1/health', methods=['GET'])
def health_check():
    """
    Service Health Check
    ---
    tags:
      - System Monitoring
    responses:
      200:
        description: Service is healthy and operational
        schema:
          type: object
          properties:
            status:
              type: string
              example: "healthy"
            service:
              type: string
              example: "docten-pdf-engine"
            version:
              type: string
              example: "1.0.0"
    """
    return jsonify({
        "status": "healthy",
        "service": "docten-pdf-engine",
        "version": "1.0.0"
    }), 200

@pdf_bp.route('/api/v1/generate-invoice', methods=['POST'])
def generate_invoice():
    """
    Generate a styled PDF Invoice from JSON input
    ---
    tags:
      - Document Generation
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - invoice_id
            - customer_name
            - customer_email
            - items
          properties:
            invoice_id:
              type: string
              example: "INV-2026-904"
            customer_name:
              type: string
              example: "Dublin Logistics Ltd"
            customer_email:
              type: string
              example: "billing@dublin-logistics.ie"
            items:
              type: array
              items:
                type: object
                required:
                  - description:
                  - quantity:
                  - unit_price:
                properties:
                  description:
                    type: string
                    example: "Regional Road Transport"
                  quantity:
                    type: integer
                    example: 1
                  unit_price:
                    type: number
                    example: 320.00
    responses:
      200:
        description: PDF generated successfully as a binary stream
        content:
          application/pdf:
            schema:
              type: string
              format: binary
      400:
        description: Missing JSON request body
      422:
        description: Input payload validation failed
      500:
        description: Internal PDF compiler error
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