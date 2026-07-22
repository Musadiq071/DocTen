"""API endpoint tests."""

import io
from unittest.mock import Mock, patch


def valid_invoice_payload() -> dict:
    """Return a valid invoice request for reuse in tests."""

    return {
        "invoice_id": "INV-2026-TEST",
        "business_name": "My Business Ltd",
        "business_address": "123 Business Road",
        "customer_name": "Test Company Ltd",
        "customer_email": "test@company.com",
        "template_style": "standard",
        "vat_rate": 0.0,
        "items": [
            {
                "item_description": "Consulting Services",
                "quantity": 10,
                "unit_price": 150.00,
            }
        ],
    }


@patch("app.routes.compile_pdf_task.delay")
def test_generate_invoice_success(mock_delay, client):
    """A valid invoice should dispatch a Celery task."""

    mock_delay.return_value = Mock(id="single-job-123")

    response = client.post(
        "/api/v1/generate-invoice",
        json=valid_invoice_payload(),
    )

    assert response.status_code == 202
    assert response.get_json() == {
        "job_id": "single-job-123",
        "state": "PENDING",
        "status_url": (
            "/api/v1/invoices/status/single-job-123"
        ),
    }

    expected_task_payload = valid_invoice_payload()
    expected_task_payload["vat_number"] = None

    mock_delay.assert_called_once_with(
        expected_task_payload
    )


def test_generate_invoice_validation_failure(client):
    """Invalid invoice data should return validation details."""

    payload = valid_invoice_payload()
    payload["customer_email"] = "invalid-email-format"
    payload["items"][0]["unit_price"] = -10.00

    response = client.post(
        "/api/v1/generate-invoice",
        json=payload,
    )

    assert response.status_code == 422

    response_data = response.get_json()

    assert "error" in response_data
    assert len(response_data["error"]) > 0


def test_generate_from_file_requires_client_id(client):
    """Bulk uploads should require a client identifier."""

    response = client.post(
        "/api/v1/generate-from-file",
        data={},
    )

    assert response.status_code == 400
    assert response.get_json() == {
        "error": "Missing X-Client-ID header",
    }


def test_generate_from_file_requires_file(client):
    """Bulk uploads should require a spreadsheet file."""

    response = client.post(
        "/api/v1/generate-from-file",
        headers={"X-Client-ID": "test-client"},
        data={},
    )

    assert response.status_code == 400
    assert response.get_json() == {
        "error": "Missing file in request form payload",
    }


@patch("app.routes.process_bulk_file_orchestrator.delay")
@patch("app.routes.redis_client.setex")
@patch("app.routes.redis_client.get")
def test_generate_from_file_valid_csv(
    mock_redis_get,
    mock_redis_setex,
    mock_delay,
    client,
):
    """A valid CSV should dispatch a bulk Celery task."""

    mock_redis_get.return_value = None
    mock_delay.return_value = Mock(id="bulk-job-123")

    csv_content = (
        "invoice_id,customer_name,customer_email,"
        "business_name,business_address,vat_number,"
        "vat_rate,item_description,quantity,unit_price,"
        "template_style\n"
        "INV-001,Acme Corp,test@acme.com,"
        "My Business Ltd,123 Business Road,,"
        "0.0,Widget A,2,50.0,standard\n"
    )

    response = client.post(
        "/api/v1/generate-from-file",
        headers={"X-Client-ID": "test-client"},
        data={
            "file": (
                io.BytesIO(csv_content.encode("utf-8")),
                "test_batch.csv",
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 202
    assert response.get_json() == {
        "job_id": "bulk-job-123",
        "batch_job_id": "bulk-job-123",
        "state": "PENDING",
        "status_url": (
            "/api/v1/invoices/status/bulk-job-123"
        ),
    }

    mock_redis_get.assert_called_once_with(
        "job:test-client"
    )
    mock_redis_setex.assert_called_once_with(
        "job:test-client",
        3600,
        "bulk-job-123",
    )
    mock_delay.assert_called_once()