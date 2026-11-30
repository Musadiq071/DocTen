import io
import os
import boto3
from functools import lru_cache


@lru_cache(maxsize=1)
def get_s3_client():
    return boto3.client(
        "s3",
        region_name=os.getenv("AWS_REGION", "eu-west-1")
    )


def get_content_type(object_key: str) -> str:
    return (
        "application/pdf"
        if object_key.endswith(".pdf")
        else "application/zip"
    )


def upload_file(file_bytes: bytes, object_key: str) -> str:
    """Upload a generated document from memory."""

    get_s3_client().upload_fileobj(
        io.BytesIO(file_bytes),
        os.environ["S3_BUCKET_NAME"],
        object_key,
        ExtraArgs={
            "ContentType": get_content_type(object_key)
        }
    )

    return object_key


def upload_file_from_path(file_path: str, object_key: str) -> str:
    """Upload a generated document directly from disk."""

    get_s3_client().upload_file(
        file_path,
        os.environ["S3_BUCKET_NAME"],
        object_key,
        ExtraArgs={
            "ContentType": get_content_type(object_key)
        }
    )

    return object_key