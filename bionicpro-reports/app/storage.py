import hashlib
import os
import re
from datetime import date
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

REPORT_PATH = re.compile(
    r"/(?P<key>v1/(?P<customer_id>[0-9]{1,10})/[0-9a-f]{64}/"
    r"prosthesis-[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4}-[0-9]{2}-[0-9]{2}\.pdf)"
)


def report_key(customer_id: int, versions: list[tuple[date, UUID]]) -> str:
    snapshot = "\n".join(f"{day}:{version}" for day, version in versions)
    digest = hashlib.sha256(snapshot.encode()).hexdigest()
    return (
        f"v1/{customer_id}/{digest}/prosthesis-{versions[0][0]}-{versions[-1][0]}.pdf"
    )


def s3_client():
    return boto3.client(
        "s3",
        endpoint_url=os.environ["REPORTS_S3_ENDPOINT"],
        region_name="us-east-1",
        aws_access_key_id=os.environ["REPORTS_S3_ACCESS_KEY"],
        aws_secret_access_key=os.environ["REPORTS_S3_SECRET_KEY"],
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=3,
            read_timeout=10,
            retries={"total_max_attempts": 2},
        ),
    )


def report_exists(s3, bucket: str, key: str) -> bool:
    try:
        s3.head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            return False
        raise
    return True


def store_report(s3, bucket: str, key: str, pdf: bytes) -> None:
    filename = key.rsplit("/", 1)[-1]
    try:
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=pdf,
            ContentType="application/pdf",
            ContentDisposition=f'attachment; filename="{filename}"',
            IfNoneMatch="*",
        )
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
