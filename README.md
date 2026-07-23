# DocTen

[![API Tests](https://github.com/Musadiq071/DocTen/actions/workflows/tests.yml/badge.svg)](https://github.com/Musadiq071/DocTen/actions/workflows/tests.yml)

DocTen is an asynchronous invoice-generation service built with Flask, Celery, Redis, and Docker.

It accepts invoice data as JSON, CSV, or XLSX and converts it into downloadable PDF documents. Bulk uploads run in background workers, allowing the API to remain responsive while thousands of rows are processed.

DocTen includes both a browser interface and a REST API. It is also shared as a practical reference for developers learning how asynchronous document-processing systems work.

## Demo

![DocTen asynchronous invoice-generation demo](docs/images/docten-demo.gif)

## Features

- Generate individual invoices from JSON
- Generate bulk invoices from CSV or XLSX files
- Group multiple spreadsheet rows into one invoice
- Validate input with Pydantic
- Process PDFs asynchronously with Celery
- Track job status and progress
- Download individual PDFs or bulk ZIP archives
- Recover the latest browser job after a page refresh
- Prevent overlapping bulk jobs for the same client identifier
- Support standard, VAT invoice, and monthly bill styles
- Run the complete system with Docker Compose
- Test API behavior without requiring live workers or Redis

## How It Works

Large invoice batches can take several minutes, so DocTen does not generate them inside the original HTTP request.

```text
Submit job → receive job ID → poll progress → download result
```

The API returns `202 Accepted`, while Celery workers generate the documents in the background.

## Architecture

```text
┌────────────────────────────┐
│ Browser or API client      │
└─────────────┬──────────────┘
              │ HTTP
              ▼
┌────────────────────────────┐
│ Flask API                  │
│                            │
│ • Validates input          │
│ • Dispatches tasks         │
│ • Reports progress         │
│ • Serves downloads         │
└─────────────┬──────────────┘
              │
              ▼
┌────────────────────────────┐
│ Redis                      │
│                            │
│ • Celery message broker    │
│ • Temporary result backend │
│ • Active job references    │
└─────────┬───────────┬──────┘
          │           │
          ▼           ▼
┌───────────────┐  ┌────────────────────┐
│ Bulk worker   │  │ PDF workers        │
│               │  │                    │
│ Groups rows   │  │ Render invoices    │
│ Tracks jobs   │  │ Return PDF results │
│ Creates ZIP   │  │                    │
└───────┬───────┘  └─────────┬──────────┘
        │                      │
        └──────────┬───────────┘
                   ▼
          Downloadable PDF or ZIP
```

The request lifecycle is:

1. A client submits invoice data to Flask.
2. Pydantic validates the data.
3. Flask dispatches a Celery task through Redis.
4. The API returns a job ID.
5. Celery workers render invoices using Jinja2 and xhtml2pdf.
6. Bulk jobs group completed PDFs into a ZIP archive.
7. The client polls the status endpoint.
8. The completed result remains available temporarily for download.

## Technology Stack

| Technology | Purpose |
|---|---|
| Flask and Gunicorn | HTTP API and browser interface |
| Pydantic | Request and spreadsheet validation |
| Celery | Background task processing |
| Redis | Task broker and temporary result backend |
| Pandas and openpyxl | CSV and XLSX processing |
| Jinja2 | Invoice HTML rendering |
| xhtml2pdf | HTML-to-PDF conversion |
| Docker Compose | Multi-service environment |
| Pytest | Automated API testing |
| Flasgger | Interactive Swagger documentation |

## Quick Start

### Requirements

- Docker
- Docker Compose

### 1. Clone the repository


```bash
git clone https://github.com/Musadiq071/DocTen.git
cd DocTen
```

### 2. Build and start DocTen

```bash
docker compose up --build -d
```

### 3. Check the services

```bash
docker compose ps
```

The API and Redis should become healthy. Both Celery workers should show as running.

### 4. Open the application

Browser interface:

```text
http://localhost:5000
```

Swagger documentation:

```text
http://localhost:5000/apidocs/
```

### 5. Stop the application

```bash
docker compose down
```

## API Overview

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/` | Open the browser workspace |
| `POST` | `/api/v1/generate-invoice` | Start one invoice job |
| `POST` | `/api/v1/generate-from-file` | Start a bulk invoice job |
| `GET` | `/api/v1/invoices/status/{job_id}` | Check job status and progress |
| `GET` | `/api/v1/invoices/download/{job_id}` | Download a completed PDF or ZIP |

## Generate One Invoice

### Request

```http
POST /api/v1/generate-invoice
Content-Type: application/json
```

Example using curl:

```bash
curl -X POST http://localhost:5000/api/v1/generate-invoice \
  -H "Content-Type: application/json" \
  -d '{
    "invoice_id": "INV-2026-001",
    "business_name": "Example Business Ltd",
    "business_address": "Dublin, Ireland",
    "vat_number": "IE1234567FA",
    "customer_name": "Acme Corporation",
    "customer_email": "billing@acme.example",
    "template_style": "vat_invoice",
    "vat_rate": 23.0,
    "items": [
      {
        "item_description": "Consulting services",
        "quantity": 2,
        "unit_price": 150.0
      }
    ]
  }'
```

### Response

```json
{
  "job_id": "9fdd81de-1e00-4e06-88e0-5e31c6c8acc8",
  "state": "PENDING",
  "status_url": "/api/v1/invoices/status/9fdd81de-1e00-4e06-88e0-5e31c6c8acc8"
}
```

The client should save the returned `job_id` or `status_url`.

## Generate Invoices from a File

### Request

```http
POST /api/v1/generate-from-file
Content-Type: multipart/form-data
X-Client-ID: your-client-identifier
```

Example:

```bash
curl -X POST http://localhost:5000/api/v1/generate-from-file \
  -H "X-Client-ID: accounting-service" \
  -F "file=@invoices.csv"
```

Example response:

```json
{
  "job_id": "62c9cb85-eabd-4a4c-b72f-70e265bf7e86",
  "batch_job_id": "62c9cb85-eabd-4a4c-b72f-70e265bf7e86",
  "state": "PENDING",
  "status_url": "/api/v1/invoices/status/62c9cb85-eabd-4a4c-b72f-70e265bf7e86"
}
```

### About `X-Client-ID`

`X-Client-ID` prevents the same client identifier from starting two bulk jobs at the same time.

It is an operational identifier, not a password or authentication credential. API clients should provide a stable identifier for their application:

```text
X-Client-ID: accounting-service
```

## Spreadsheet Format

DocTen accepts `.csv` and `.xlsx` files.

Current limits:

- Maximum upload size: 5 MB
- Maximum spreadsheet size: 20,000 rows

### Expected columns

| Column | Required | Description |
|---|:---:|---|
| `invoice_id` | Yes | Invoice identifier |
| `customer_name` | Yes | Customer or organization name |
| `customer_email` | Yes | Valid customer email address |
| `business_name` | Yes | Business issuing the invoice |
| `business_address` | Yes | Address of the issuing business |
| `vat_number` | No | VAT registration number |
| `vat_rate` | No | VAT percentage from `0` to `100` |
| `item_description` | Yes | Invoice line description |
| `quantity` | Yes | Quantity greater than zero |
| `unit_price` | Yes | Price equal to or greater than zero |
| `template_style` | No | Invoice display style |

Supported styles:

```text
standard
vat_invoice
boss_bill
```

### Row grouping

Rows with the same `invoice_id`, `customer_name`, and `customer_email` are grouped into one PDF containing multiple line items.

Example:

```csv
invoice_id,customer_name,customer_email,business_name,business_address,vat_number,vat_rate,item_description,quantity,unit_price,template_style
INV-001,Acme Corp,billing@acme.example,Example Ltd,Dublin,,0,Consulting,2,150.00,standard
INV-001,Acme Corp,billing@acme.example,Example Ltd,Dublin,,0,Support,1,75.00,standard
INV-002,Northwind Ltd,accounts@northwind.example,Example Ltd,Dublin,IE1234567FA,23,Development,4,200.00,vat_invoice
```

This example produces two PDFs because the first two rows belong to the same invoice.

A ready-to-use example is available at [`examples/sample_invoices.csv`](examples/sample_invoices.csv).
## Check Job Progress

Use the job ID returned by the submission endpoint:

```bash
curl http://localhost:5000/api/v1/invoices/status/JOB_ID
```

### Processing response

```json
{
  "job_id": "JOB_ID",
  "state": "PROGRESS",
  "progress": 65,
  "download_url": null
}
```

### Completed single-invoice response

```json
{
  "job_id": "JOB_ID",
  "state": "SUCCESS",
  "progress": 100,
  "result_type": "pdf",
  "invoice_id": "INV-2026-001",
  "download_url": "/api/v1/invoices/download/JOB_ID"
}
```

### Completed bulk response

```json
{
  "job_id": "JOB_ID",
  "state": "SUCCESS",
  "progress": 100,
  "result_type": "zip",
  "total_records": 58,
  "successful_count": 58,
  "failed_count": 0,
  "download_url": "/api/v1/invoices/download/JOB_ID"
}
```

In the current API, `total_records` represents the number of grouped invoice jobs, not the original number of spreadsheet rows.

Possible job states:

| State | Meaning |
|---|---|
| `PENDING` | Waiting for an available worker |
| `STARTED` | A worker has started the task |
| `PROGRESS` | Documents are being generated |
| `SUCCESS` | The result is ready |
| `FAILURE` | Processing failed |

## Download a Result

Download a completed PDF:

```bash
curl -o invoice.pdf \
  http://localhost:5000/api/v1/invoices/download/JOB_ID
```

Download a completed bulk archive:

```bash
curl -o invoices.zip \
  http://localhost:5000/api/v1/invoices/download/JOB_ID
```

A single-invoice job returns a PDF. A bulk job returns a ZIP archive.

Results expire after one hour.

## Configuration

| Setting | Current value | Purpose |
|---|---:|---|
| Redis URL | `redis://docten-redis:6379/0` | Celery broker and result backend |
| Upload limit | 5 MB | Rejects oversized HTTP requests |
| Spreadsheet row limit | 20,000 | Rejects oversized bulk jobs |
| Bulk timeout | 1,800 seconds | Stops orchestration after 30 minutes |
| Result expiration | 3,600 seconds | Removes temporary results |
| Gunicorn workers | 3 | Handles API requests |
| Threads per API worker | 2 | Allows concurrent connections |
| PDF worker concurrency | 2 | Processes PDFs in parallel |
| Bulk worker concurrency | 1 | Runs one bulk orchestrator at a time |

Some values are currently code constants rather than environment variables. Environment-based configuration is planned for a later version.

## Worker Queues

DocTen uses three Celery queue names:

| Queue | Purpose |
|---|---|
| `fast_lane` | Single invoices and smaller PDF workloads |
| `medium_lane` | Larger groups of PDF tasks |
| `bulk_lane` | Bulk file orchestration |

Bulk orchestration and PDF compilation run on separate workers. This prevents the orchestrator from occupying the only worker needed to complete its child tasks.

## Verified Benchmark

DocTen was benchmarked with a 13,000-row CSV file using the local Docker configuration on July 22, 2026.

| Measurement | Result |
|---|---:|
| Input spreadsheet rows | 13,000 |
| Grouped invoice PDFs | 3,720 |
| Successful PDFs | 3,720 |
| Failed PDFs | 0 |
| Processing time | Approximately 12 minutes 56 seconds |
| PDF worker concurrency | 2 |
| Bulk worker concurrency | 1 |

Performance depends on available CPU, memory, worker concurrency, document complexity, Redis resources, and the Docker environment.

The application is configured to accept up to 20,000 rows, but this is a safety limit rather than a verified performance claim. The largest tested workload currently contains 13,000 rows.

## Development and Testing

### Create a virtual environment

```bash
python -m venv venv
```

Windows Git Bash:

```bash
source venv/Scripts/activate
```

Linux or macOS:

```bash
source venv/bin/activate
```

### Install development dependencies

```bash
pip install -r requirements-dev.txt
```

### Run the tests

```bash
pytest -q
```

The current API tests verify:

- Successful single-invoice task dispatch
- Pydantic validation failures
- Required bulk client identifiers
- Required bulk files
- Successful CSV validation and task dispatch
- Redis active-job tracking
- Exact response codes and JSON structures

Celery dispatch and Redis operations are mocked during API tests. This keeps the tests fast, repeatable, and independent of Docker.

### Verify the real services

Validate the Compose file:

```bash
docker compose config --quiet
```

Build and start the services:

```bash
docker compose up --build -d
docker compose ps
```

Inspect recent logs:

```bash
docker compose logs --since=2m
```

Unit-style API tests and Docker verification serve different purposes: the tests verify route behavior, while Docker confirms that the real services start and communicate.

## Repository Structure

```text
DocTen/
├── .github/
│   └── workflows/
│       └── tests.yml
├── app/
│   ├── templates/
│   │   ├── index.html
│   │   └── invoice.html
│   ├── __init__.py
│   ├── routes.py
│   ├── schemas.py
│   └── validators.py
├── docs/
│   └── images/
│       └── docten-demo.gif
├── examples/
│   └── sample_invoices.csv
├── tests/
│   ├── __init__.py
│   ├── conftest.py
│   └── test_api.py
├── .dockerignore
├── .gitignore
├── Dockerfile
├── README.md
├── docker-compose.yml
├── LICENSE
├── make_celery.py
├── requirements-dev.txt
├── requirements.txt
├── run.py
└── tasks.py
```
## Operational Behavior

### Browser job recovery

The browser stores the latest job ID so progress and download controls can be restored after a page refresh.

Browser storage belongs to an exact origin:

```text
protocol + hostname + port
```

For example, these addresses have separate browser storage:

```text
http://localhost:5000
http://127.0.0.1:5000
```

### Temporary result storage

DocTen stores generated PDFs and ZIP archives as Base64-encoded Celery results in Redis.

Redis is already required by Celery, so reusing it keeps local setup self-contained and avoids requiring a separate storage service, cloud account, or additional credentials. Results expire after one hour to prevent them from remaining in Redis indefinitely.

Base64 makes stored data approximately one third larger. This approach is suitable for temporary results and controlled workloads. For larger files, longer retention, or higher traffic, generated files should move to object storage while Redis retains only job state and progress.

## Security and Intended Use

DocTen is intended for learning, experimentation, personal use, and trusted development environments. It is shared as a practical reference for developers exploring asynchronous document-generation systems.

Current safeguards include:

- Request and schema validation
- Restricted CSV and XLSX file types
- Upload-size and spreadsheet-row limits
- Bulk-processing timeouts
- Temporary result expiration
- Safe ZIP filenames
- Non-root application containers
- Redis bound to the local host
- Reduced Celery result logging
- Structured API error responses

Authentication and job ownership authorization are not currently implemented. Possession of a valid, unexpired job ID allows access to its status and result.

`X-Client-ID` prevents overlapping bulk jobs but is not an authentication credential.

Do not process confidential, personal, or regulated data without adding authentication, authorization, HTTPS, rate limiting, and secure file storage.

## Engineering Decisions

### Asynchronous task processing

Celery keeps slow PDF generation outside Flask request handlers, preventing large jobs from blocking normal API requests.

### Separate workers

Bulk orchestration and PDF rendering have different responsibilities. Separate workers prevent the orchestrator from blocking the workers needed to complete its child tasks.

### Temporary Redis results

Redis already supports Celery task messaging and results. Reusing it keeps the current system simple, while one-hour expiration limits storage growth.

### Status polling

Polling works for browsers and API clients and allows a job to be recovered after the original request has finished.

### Isolated API tests

Route tests mock Celery and Redis because they verify HTTP behavior and dispatch logic. Real service integration is checked separately through Docker.

## Troubleshooting

### Workers repeatedly restart

Inspect the worker logs:

```bash
docker compose logs docten-worker-fast --tail=100
docker compose logs docten-worker-bulk --tail=100
```

### A job remains in `PENDING`

Confirm that the workers are running and listening to the correct queues:

```bash
docker compose ps
docker compose logs docten-worker-fast --tail=100
docker compose logs docten-worker-bulk --tail=100
```

### A previous download no longer works

Results expire after one hour. Submit the invoice or spreadsheet again to create a new job.

### The API does not start

Inspect the API logs:

```bash
docker compose logs docten-api --tail=100
```

Confirm that port `5000` is available.

## Roadmap

- Add Docker-based integration testing to CI
- Expand job status, download, and failure-path tests
- Add authenticated job ownership
- Add API rate limiting
- Move generated files to object storage
- Add signed, short-lived download URLs
- Add persistent job metadata
- Use decimal arithmetic for financial calculations
- Add configurable currencies and invoice dates
- Replace polling orchestration with a Celery workflow primitive
- Add repeatable performance benchmarks

## Contributing

Issues and focused pull requests are welcome.

Before submitting a change:

1. Keep the change focused.
2. Add or update tests when behavior changes.
3. Run the test suite:

   ```bash
   pytest -q
   ```

4. Validate Docker Compose:

   ```bash
   docker compose config --quiet
   ```

5. Explain what changed and why.

## License

DocTen is available under the [MIT License](LICENSE).