# DocTen

**Turn invoice data into downloadable PDFs — one invoice at a time or hundreds in a batch.**

[![API Tests](https://github.com/Musadiq071/DocTen/actions/workflows/tests.yml/badge.svg)](https://github.com/Musadiq071/DocTen/actions/workflows/tests.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[Live demo](https://docten.duckdns.org/) · [Getting started](#getting-started) · [Docker setup](#run-your-own-instance-with-docker) · [API](#api-quick-start) · [Benchmark](#production-benchmark)

DocTen is a browser-based invoice generation application and REST API for businesses, freelancers and developers who want to turn structured data into PDF invoices without manually creating each document. Upload a spreadsheet of transactions or enter a single invoice in the browser. DocTen generates the documents in the background and makes them available to download.

## Getting started

### Try the hosted demo

Open the [live application](https://18.202.249.255.sslip.io) and sign in with a provisioned account. A public demo account has been created; its password is not published in this repository yet. Contact the maintainer through GitHub for demo access.

> **Demo privacy:** The demo account is a shared workspace. Other demo users may see its document history and downloads. Use fictional data only, never real customer or financial information. Usage quotas are shared. The hosted demo may be temporarily offline.

### Generate a single invoice

1. Sign in and open the invoice workspace.
2. Enter your business details, customer details and invoice reference.
3. Add products or services with quantities and unit prices. Select a template and enter a VAT rate if applicable.
4. Submit the invoice and watch its status in Recent Documents.
5. Download the PDF when it is ready.

### Generate multiple invoices

1. Download the [sample CSV](examples/sample_invoices.csv) or create a spreadsheet using the format below.
2. Open it in Excel, LibreOffice or another spreadsheet editor and replace the sample data.
3. Save as CSV or XLSX, then upload it in the bulk generation section.
4. Submit the batch and monitor its progress in Recent Documents. You can leave the page and return after signing in again.
5. Download and extract the ZIP archive when complete. It contains one PDF per grouped invoice.

DocTen supports standard invoices, VAT invoices and monthly bill layouts. It generates documents; it does not send invoices to customers, collect payments or guarantee compliance with local invoicing or tax laws.

### Spreadsheet format

Each row represents one line item. Rows sharing the same invoice ID, customer name and customer email are combined into a single invoice. Keep business details and template settings consistent across rows of the same invoice.

| Column | Description | Required for reliable bulk processing |
| --- | --- | --- |
| `invoice_id` | Invoice reference, e.g. INV-001 | Yes |
| `customer_name` | Customer name | Yes |
| `customer_email` | Valid email address | Yes |
| `business_name` | Issuing business | Yes |
| `business_address` | Business address | Yes |
| `item_description` | Product or service | Yes |
| `quantity` | Positive whole number | Yes |
| `unit_price` | Non-negative unit price | Yes |
| `vat_number` | VAT registration number | No |
| `vat_rate` | Percentage from 0 to 100 | No |
| `template_style` | `standard`, `vat_invoice` or `boss_bill` | No |

Example (fictional data):

```csv
invoice_id,customer_name,customer_email,business_name,business_address,item_description,quantity,unit_price,template_style,vat_rate
INV-001,Example Customer,billing@example.com,Example Ltd,Dublin,Consulting,2,150,standard,0
INV-001,Example Customer,billing@example.com,Example Ltd,Dublin,Support,1,75,standard,0
INV-002,Another Customer,accounts@example.com,Example Ltd,Dublin,Design,1,200,vat_invoice,23
```

This produces two invoices, not three. The first invoice contains two line items. The VAT template applies the supplied VAT rate; review the output before using it commercially.

### Usage limits

| Limit | Current default |
| --- | --- |
| Single invoices | 5 submissions per client per UTC day |
| Bulk batches | 1 submission per client per UTC day |
| Invoices per bulk batch | 500 |
| Simultaneous bulk jobs | 1 per client |
| HTTP request size | 5 MiB (includes upload overhead) |
| Recommended maximum spreadsheet rows | 10,000 |
| Download availability | 72 hours after completion |
| Recent Documents | Latest 20 jobs |

The API also applies per-IP rate limits. A failed submission that already created a job can consume quota. Download your documents before expiry.

## Run your own instance with Docker

The hosted demo is the easiest way to try DocTen. To run your own private workspace, Docker handles the application services, but you must also configure an AWS S3 bucket for document storage and create an initial account. Python, PostgreSQL and Redis do not need to be installed separately on your computer.

### 1. Prerequisites

- [Docker Desktop](https://docs.docker.com/get-started/get-docker/) (Windows/macOS), or Docker Engine with Compose v2 on Linux.
- [Git](https://git-scm.com/downloads), or download the repository using GitHub's Code > Download ZIP option and extract it.
- An AWS account, [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) and credentials authorised to access your own private S3 bucket. AWS usage may incur charges.

Commands below use Bash (Git Bash on Windows). Start Docker Desktop before continuing.

```bash
git clone https://github.com/Musadiq071/DocTen.git
cd DocTen
```

### 2. Configure storage

In the [S3 console](https://console.aws.amazon.com/s3/), create a general-purpose bucket with a globally unique name. Keep Block Public Access enabled and configure an expiration lifecycle rule for generated objects after 3 days. S3 lifecycle deletion is asynchronous; application download expiry is enforced separately.

Use a dedicated least-privilege AWS identity, not root credentials. The application needs object-level `s3:PutObject` and `s3:GetObject` on its bucket (and applicable permissions for multipart uploads or customer-managed encryption if used). Configure a named AWS CLI profile `docten` using credentials supplied by your administrator or your chosen supported AWS authentication method. For an IAM access-key based development profile:

```bash
aws configure --profile docten
aws sts get-caller-identity --profile docten
```

Enter your own credentials and bucket region when configuring the profile. Never paste secrets into source files or GitHub issues. The supplied Compose file mounts your home AWS configuration directory read-only into the application containers and selects this profile. See [AWS named profiles](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html).

### 3. Create local configuration

Create a file named `.env` next to `docker-compose.yml`. Generate three independent random values with the following command (run three times):

```bash
docker run --rm python:3.11-slim python -c "import secrets; print(secrets.token_hex(32))"
```

Replace every placeholder in the following example. Use the same database password in both database settings; hex values avoid URL escaping issues.

```dotenv
POSTGRES_PASSWORD=REPLACE_WITH_RANDOM_HEX_1
DATABASE_URL=postgresql+psycopg://docten:REPLACE_WITH_RANDOM_HEX_1@docten-postgres:5432/docten
SECRET_KEY=REPLACE_WITH_RANDOM_HEX_2
API_KEY_PEPPER=REPLACE_WITH_RANDOM_HEX_3
S3_BUCKET_NAME=REPLACE_WITH_YOUR_BUCKET_NAME
AWS_REGION=REPLACE_WITH_YOUR_BUCKET_REGION
SESSION_COOKIE_SECURE=false
TRUST_PROXY=false
```

These cookie and proxy settings are for local HTTP only. Keep `.env` private and preserve its secrets across restarts. Changing the API key pepper invalidates existing keys.

### 4. Build and initialise the application

```bash
docker compose build docten-api
docker compose up -d docten-postgres docten-redis
docker compose ps
```

Wait until PostgreSQL and Redis are healthy. Then create the database schema and start the services:

```bash
docker compose run --rm --no-deps docten-api alembic upgrade head
docker compose up -d
docker compose ps
```

### 5. Create your account

```bash
docker compose exec docten-api python create_client.py "My Workspace"
```

Save the displayed client ID and store the API key securely if you intend to use the API. The raw key is displayed only once.

```bash
docker compose exec docten-api python create_user.py
```

Enter the client ID, your email address and a password of at least 12 characters. Password input is hidden. There is no public self-registration endpoint.

### 6. Open DocTen

Visit [http://localhost:5000](http://localhost:5000) and sign in. The interactive API reference is available at [http://localhost:5000/apidocs/](http://localhost:5000/apidocs/).

Stop the containers when finished:

```bash
docker compose down
```

The PostgreSQL named volume survives normal shutdown. Do not use `docker compose down -v` unless you intend to delete local database data. S3 objects are stored separately and may remain billable after shutdown.

## API quick start

API clients authenticate using a provisioned Bearer key. Browser users authenticate using server-side sessions. The API derives client identity from authentication, not a caller-supplied client ID.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/v1/generate-invoice` | Submit a single invoice (JSON) |
| POST | `/api/v1/generate-from-file` | Upload a CSV/XLSX batch (multipart) |
| GET | `/api/v1/invoices/status/{job_id}` | Get status and progress |
| GET | `/api/v1/invoices/history` | Retrieve recent jobs |
| GET | `/api/v1/invoices/download/{job_id}` | Request the completed document |

In Bash, enter the key without putting it into shell history:

```bash
read -rs -p 'DocTen API key: ' DOCTEN_API_KEY; echo
BASE_URL=http://localhost:5000
```

Submit a single invoice:

```bash
curl -sS -X POST "$BASE_URL/api/v1/generate-invoice" \
  -H "Authorization: Bearer $DOCTEN_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"invoice_id":"INV-001","business_name":"Example Ltd","business_address":"Dublin","customer_name":"Example Customer","customer_email":"billing@example.com","items":[{"item_description":"Consulting","quantity":2,"unit_price":150}]}'
```

Or submit a spreadsheet:

```bash
curl -sS -X POST "$BASE_URL/api/v1/generate-from-file" \
  -H "Authorization: Bearer $DOCTEN_API_KEY" \
  -F "file=@examples/sample_invoices.csv"
```

An accepted submission returns HTTP `202` with a job ID. Replace the placeholder below with that ID:

```bash
JOB_ID=YOUR_JOB_ID
curl -sS -H "Authorization: Bearer $DOCTEN_API_KEY" \
  "$BASE_URL/api/v1/invoices/status/$JOB_ID"
```

Poll at a reasonable interval (e.g. 15 seconds). Check `display_state` for the user-facing status and `progress` for the estimated percentage. When `state` is `SUCCESS`, request the download. The application checks ownership and expiry, then responds with a redirect to a short-lived signed S3 URL.

```bash
curl --fail --silent --show-error --location \
  -H "Authorization: Bearer $DOCTEN_API_KEY" \
  -o invoices.zip "$BASE_URL/api/v1/invoices/download/$JOB_ID"
unset DOCTEN_API_KEY
```

Use `invoice.pdf` instead of `invoices.zip` for a single invoice. Do not use `--location-trusted`; API credentials must not be forwarded to S3. Treat presigned URLs as temporary secrets.

Common responses: `401` unauthenticated, `404` missing or inaccessible job, `409` overlapping bulk job, `413` oversized request, `415` unsupported file, `422` invalid input, `429` rate limit or quota reached, `410` expired download. Do not blindly retry submission requests after a network failure: check history first.

## Architecture

```mermaid
flowchart TD
    U[Browser / API client] -->|HTTPS in production| C[Caddy reverse proxy]
    C --> A[Gunicorn / Flask API]
    A --> P[(PostgreSQL: clients, users, jobs)]
    A --> R[(Redis: task broker, progress, sessions, rate limits)]
    R --> F[Fast worker: single PDFs]
    R --> B[Bulk worker: batch PDFs and ZIP]
    F --> S[(Private AWS S3)]
    B --> S
    F --> P
    B --> P
    A -->|Authorise download and issue signed URL| U
    U -->|Temporary signed URL| S
```

The local Compose stack has five services; the hosted deployment adds Caddy for HTTPS. The API validates requests, persists job metadata and dispatches background work. Redis transports tasks and tracks transient progress. PostgreSQL retains ownership and job history. Dedicated worker queues separate single-document processing from bulk jobs.

Bulk processing groups spreadsheet rows, renders PDFs sequentially into a temporary ZIP archive and uploads the final archive to S3. It avoids keeping an entire batch of generated PDFs in memory or uploading each intermediate PDF. The API remains independent of the long-running rendering operation.

**Technology stack:** Python, Flask, Gunicorn, Celery, Redis, PostgreSQL, SQLAlchemy, Alembic, Pydantic, Pandas, openpyxl, Jinja2, xhtml2pdf, boto3, Docker Compose, Caddy, AWS EC2/ECR/S3/IAM, pytest and GitHub Actions.

### Security and operational design

- Password hashing, server-side sessions, CSRF protection and login rate limits.
- HMAC-hashed API credentials, expiry and client-scoped job access.
- PostgreSQL row locking when enforcing per-client quotas and active bulk job restrictions.
- Private S3 storage; authorised downloads use presigned URLs valid for up to five minutes, bounded by document expiry.
- Production HTTPS through Caddy, Secure/HttpOnly session cookies and proxy-aware request handling.
- Versioned container images in ECR, EC2 IAM role for AWS access and database migrations during deployment.

## Production benchmark

Measured on 30 November 2026 using release `97bd118` on one AWS EC2 instance (2 vCPUs, nominal 2 GiB RAM, 2 GiB swap configured).

| Metric | Observed result |
| --- | ---: |
| Client workloads | 10 × 500 invoices |
| Successfully downloaded invoices | 5,000 |
| Completed jobs | 10/10 |
| Failed benchmark jobs | 0 |
| End-to-end elapsed time | 228.45 s (3m 48s) |
| End-to-end throughput | 21.89 invoices/s |
| Mean sampled status request latency | ~11.8 ms |
| Maximum sampled status request latency | 26.02 ms |
| Status requests sampled | 30 |

The benchmark client ran on the same EC2 host, using the public HTTPS endpoint. Submissions were staggered every 22 seconds with 15-second polling to respect existing production limits. Total elapsed time includes submission delays, processing, S3 downloads and ZIP integrity checks. Each ZIP contained 500 uniquely named PDF entries and passed CRC checks; individual PDF contents were not exhaustively validated. Status latency is a same-host observation, not internet-wide latency. This is a measured workload result, not a maximum capacity or availability guarantee. Peak memory and restart counts were not captured in the supplied report.

Reproduction tools: `generate_test_data.py`, `benchmark_clients.py`, `benchmark_load.py`. Use a controlled environment and temporary clients. Adapt the loader's URL, submission cadence and polling interval to your deployment's limits; do not run load tests against shared services without permission. The production procedure used staggered submissions rather than the original simultaneous local workload. Remove temporary credentials after testing.

## Development and testing

The supplied [GitHub Actions workflow](.github/workflows/tests.yml) runs pytest using Python 3.11, PostgreSQL and Redis on pushes and pull requests. Tests require an isolated database named `docten_test`; never point tests at a production database. See the workflow for test environment variables and service configuration.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q -p no:cacheprovider
```

Run the commands only after configuring the isolated test dependencies as described in the workflow.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| Application does not open | Docker is running; inspect `docker compose ps` and `docker compose logs docten-api`. |
| Database errors | Verify `.env`, database readiness and `alembic upgrade head`. |
| Login fails locally | Account exists; local HTTP uses `SESSION_COOKIE_SECURE=false`. |
| Upload rejected | File format, required columns, request size, quotas and row limits. |
| Job fails during processing | Inspect `docker compose logs docten-worker-bulk` or `docker compose logs docten-worker-fast`. |
| S3 access errors | Check bucket name, region, profile, credentials and IAM permissions. |
| Download expired | Generate a new document when quota permits. |

## Scope and limitations

DocTen is a single-instance deployed engineering project, not a managed high-availability billing service. It does not currently provide self-registration, automatic failover, guaranteed exactly-once processing or payment integration. Worker interruption can require manual job recovery. The worker enforces a 10,000-row limit while the upload validator accepts up to 20,000 rows; use the lower limit until these are aligned. Invoice amounts use the current rendering implementation; verify financial calculations and legal requirements before business use.

## Contributing and support

Open an [issue](https://github.com/Musadiq071/DocTen/issues) with reproduction steps, expected behaviour and sanitised logs. Do not include customer data, passwords, API keys or signed URLs. For contributions, fork the repository, make a focused change, run tests and submit a pull request.

Maintained by [Musadiq Hussain](https://github.com/Musadiq071).

## License

Released under the [MIT License](LICENSE).
