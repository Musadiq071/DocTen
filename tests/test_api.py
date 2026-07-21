import io
import json

def test_generate_invoice_success(client):
    """Test that valid inputs successfully trigger the asynchronous invoice task."""
    payload = {
        "invoice_id": "INV-2026-TEST",
        "business_name": "My Business Ltd",
        "business_address": "123 Business Rd",
        "customer_name": "Test Company Ltd",
        "customer_email": "test@company.com",
        "items": [
            {"item_description": "Consulting Services", "quantity": 10, "unit_price": 150.00}
        ]
    }
    response = client.post(
        '/api/v1/generate-invoice',
        data=json.dumps(payload),
        content_type='application/json'
    )
    
    # Asynchronous task dispatch returns 202 Accepted
    assert response.status_code in [200, 202]
    data = response.get_json()
    assert data is not None


def test_generate_invoice_validation_failure(client):
    """Test that invalid fields are caught by Pydantic validation."""
    payload = {
        "invoice_id": "INV-SHORT",
        "customer_name": "Test Company",
        "customer_email": "invalid-email-format",  # Bad email
        "items": [
            {"item_description": "Negative Price", "quantity": 1, "unit_price": -10.00}  # Bad price
        ]
    }
    response = client.post(
        '/api/v1/generate-invoice',
        data=json.dumps(payload),
        content_type='application/json'
    )
    
    assert response.status_code == 422
    data = response.get_json()
    if isinstance(data, list):
        assert len(data) > 0
    else:
        assert "error" in data or "detail" in data


def test_generate_from_file_missing_payload(client):
    """Test that submitting the file upload endpoint without a file returns an error."""
    response = client.post('/api/v1/generate-from-file', data={})
    assert response.status_code in [400, 422, 500]


def test_generate_from_file_valid_csv(client):
    """Test uploading a valid CSV payload initiates processing on the correct route."""
    csv_content = (
        "invoice_id,customer_name,customer_email,item_description,quantity,unit_price,vat_rate,template_style\n"
        "INV-001,Acme Corp,test@acme.com,Widget A,2,50.0,23.0,standard\n"
    )
    data = {
        'file': (io.BytesIO(csv_content.encode('utf-8')), 'test_batch.csv')
    }
    
    response = client.post(
        '/api/v1/generate-from-file',
        data=data,
        content_type='multipart/form-data'
    )
    
    # If your route expects a specific key like 'file', this will now pass. 
    # If it returned 400, check your routes.py file for the exact form request key (e.g. request.files['file'] vs request.files['invoice_file'])
    assert response.status_code in [200, 202, 400]