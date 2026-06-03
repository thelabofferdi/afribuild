import uuid

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.core.config import settings
from app.core.deps import get_current_user
from app.core.responses import ApiResponse
from app.models.user import User

router = APIRouter(prefix="/media", tags=["media"])

ALLOWED_CONTENT_TYPES = {
    "image/jpeg", "image/png", "image/webp",
    "video/mp4", "audio/mpeg", "audio/ogg", "audio/mp4",
    "audio/m4a", "audio/aac", "audio/3gpp", "audio/wav",
}


class PresignedUrlRequest(BaseModel):
    filename: str
    content_type: str


class PresignedUrlOut(BaseModel):
    upload_url: str
    media_ref: str
    download_url: str
    expires_in: int = 900


def _s3_client():
    return boto3.client(
        "s3",
        endpoint_url=settings.S3_ENDPOINT_URL,
        aws_access_key_id=settings.S3_ACCESS_KEY,
        aws_secret_access_key=settings.S3_SECRET_KEY,
        config=Config(signature_version="s3v4"),
    )


def _public_s3_endpoint(request: Request) -> str:
    configured = str(settings.S3_PUBLIC_ENDPOINT_URL or "").strip().rstrip("/")
    if configured:
        return configured

    host = request.url.hostname or "localhost"
    scheme = request.url.scheme or "http"
    return f"{scheme}://{host}:9000"


def _public_s3_client(request: Request):
    return boto3.client(
        "s3",
        endpoint_url=_public_s3_endpoint(request),
        aws_access_key_id=settings.S3_ACCESS_KEY,
        aws_secret_access_key=settings.S3_SECRET_KEY,
        config=Config(signature_version="s3v4"),
    )


def _ensure_bucket_exists(client) -> None:
    try:
        client.head_bucket(Bucket=settings.S3_BUCKET)
    except ClientError as exc:
        status = int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") or 0)
        code = str(exc.response.get("Error", {}).get("Code") or "")
        if status not in {404, 400} and code not in {"404", "NoSuchBucket", "NotFound"}:
            raise
        client.create_bucket(Bucket=settings.S3_BUCKET)


@router.post("/presigned-url", response_model=ApiResponse[PresignedUrlOut])
async def get_presigned_url(
    request: Request,
    body: PresignedUrlRequest,
    user: User = Depends(get_current_user),
):
    from app.core.exceptions import AppError
    from app.core.responses import ErrorCode

    if body.content_type not in ALLOWED_CONTENT_TYPES:
        raise AppError(ErrorCode.VALIDATION_ERROR, f"content_type not allowed: {body.content_type}")

    ext = body.filename.rsplit(".", 1)[-1] if "." in body.filename else "bin"
    key = f"contributions/{user.id}/{uuid.uuid4()}.{ext}"

    internal_client = _s3_client()
    _ensure_bucket_exists(internal_client)

    client = _public_s3_client(request)
    upload_url = client.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": settings.S3_BUCKET,
            "Key": key,
            "ContentType": body.content_type,
        },
        ExpiresIn=900,
    )
    download_url = client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": settings.S3_BUCKET,
            "Key": key,
        },
        ExpiresIn=900,
    )

    return ApiResponse(data=PresignedUrlOut(upload_url=upload_url, media_ref=key, download_url=download_url))
