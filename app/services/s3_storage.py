import io
import os
import boto3


def upload_file(file_bytes: bytes, object_key: str) -> str:
    """Upload generated document bytes to private S3 storage."""

    bucket_name = os.environ["S3_BUCKET_NAME"]

    s3_client = boto3.client(
        "s3",
        region_name=os.getenv("AWS_REGION", "eu-west-1")
    )

    s3_client.upload_fileobj(
        io.BytesIO(file_bytes),
        bucket_name,
        object_key,
        ExtraArgs={
            "ContentType": "application/pdf"
            if object_key.endswith(".pdf")
            else "application/zip"
        }
    )

    return object_key
