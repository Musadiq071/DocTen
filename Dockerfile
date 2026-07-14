# Stage 1: Build & Gather Dependencies
FROM python:3.11-slim AS builder
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

# Stage 2: Final Slim Runner Image (Production-Hardened)
FROM python:3.11-slim AS runner
WORKDIR /app

# Run as a non-root user for security hardening
RUN groupadd -g 999 appuser && useradd -r -u 999 -g appuser appuser

COPY --from=builder /root/.local /home/appuser/.local
COPY --from=builder /app /app
COPY ./app ./app
COPY ./run.py .

ENV PATH=/home/appuser/.local/bin:$PATH
ENV PYTHONUNBUFFERED=1
RUN chown -R appuser:appuser /app /home/appuser
USER appuser

EXPOSE 5000
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "run:app", "--workers", "3", "--threads", "2"]