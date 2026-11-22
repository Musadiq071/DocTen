
"""API endpoint tests."""

import io
import uuid
from unittest.mock import patch

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Job


def valid_invoice_payload():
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


def test_generate_invoice_requires_authentication(client):
    response = client.post(
        "/api/v1/generate-invoice",
        json=valid_invoice_payload(),
    )

    assert response.status_code == 401


@patch("app.routes.compile_pdf_task.apply_async")
def test_generate_invoice_success(
    mock_apply_async, client, auth_headers
):
    response = client.post(
        "/api/v1/generate-invoice",
        headers=auth_headers,
        json=valid_invoice_payload(),
    )

    assert response.status_code == 202

    data = response.get_json()
    job_id = uuid.UUID(data["job_id"])

    assert data["state"] == "PENDING"
    assert data["status_url"] == (
        f"/api/v1/invoices/status/{job_id}"
    )

    mock_apply_async.assert_called_once()

    assert mock_apply_async.call_args.kwargs["task_id"] == str(
        job_id
    )

    with SessionLocal() as session:
        job = session.scalar(
            select(Job).where(Job.id == job_id)
        )

        assert job is not None
        assert job.status == "PENDING"
        assert job.object_key is None


def test_generate_invoice_validation_failure(
    client, auth_headers
):
    payload = valid_invoice_payload()
    payload["customer_email"] = "invalid-email-format"
    payload["items"][0]["unit_price"] = -10.00

    response = client.post(
        "/api/v1/generate-invoice",
        headers=auth_headers,
        json=payload,
    )

    assert response.status_code == 422
    assert "error" in response.get_json()


def test_generate_from_file_requires_authentication(client):
    response = client.post(
        "/api/v1/generate-from-file",
        data={},
    )

    assert response.status_code == 401


def test_generate_from_file_requires_file(
    client, auth_headers
):
    response = client.post(
        "/api/v1/generate-from-file",
        headers=auth_headers,
        data={},
    )

    assert response.status_code == 400
    assert response.get_json() == {
        "error": "Missing file in request form payload"
    }


@patch("app.routes.process_bulk_file_orchestrator.apply_async")
def test_generate_from_file_valid_csv(
    mock_apply_async, client, auth_headers
):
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
        headers=auth_headers,
        data={
            "file": (
                io.BytesIO(csv_content.encode("utf-8")),
                "test_batch.csv",
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 202

    data = response.get_json()
    job_id = uuid.UUID(data["job_id"])

    assert data["batch_job_id"] == str(job_id)
    assert data["state"] == "PENDING"

    mock_apply_async.assert_called_once()

    assert mock_apply_async.call_args.kwargs["task_id"] == str(
        job_id
    )

    with SessionLocal() as session:
        job = session.get(Job, job_id)

        assert job is not None
        assert job.status == "PENDING"

def test_client_cannot_access_other_clients_job(client, auth_headers):
    """A client must not access another clients job"""
    
    from app.models import Client, APIKey
    from app.security.api_keys import hash_api_key
    
    #create client B with seperate client API key
    
    token_b = "dt_test_client_b_" + uuid.uuid4().hex
    
    with SessionLocal.begin() as session:
        client_b = Client(name="Security Test Client B")
        session.add(client_b)
        session.flush()

        client_b_id = client_b.id

        session.add(
            APIKey(
                client_id=client_b_id,
                name="Security Test Key B",
                key_hash=hash_api_key(token_b),
            )
        )

    try:
        # Client A creates an invoice.
        with patch("app.routes.compile_pdf_task.apply_async"):
            response = client.post(
                "/api/v1/generate-invoice",
                headers=auth_headers,
                json=valid_invoice_payload(),
            )

        assert response.status_code == 202
        job_id = response.get_json()["job_id"]

        # Client B attempts to access Client A's job.
        headers_b = {
            "Authorization": f"Bearer {token_b}"
        }

        status_response = client.get(
            f"/api/v1/invoices/status/{job_id}",
            headers=headers_b,
        )

        download_response = client.get(
            f"/api/v1/invoices/download/{job_id}",
            headers=headers_b,
        )

        assert status_response.status_code == 404
        assert download_response.status_code == 404

    finally:
        # Remove Client B's test records.
        with SessionLocal.begin() as session:
            session.query(APIKey).filter(
                APIKey.client_id == client_b_id
            ).delete()

            session.query(Client).filter(
                Client.id == client_b_id
            ).delete()