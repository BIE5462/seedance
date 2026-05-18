#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Volcano Engine TOS upload helpers."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

import tos


DEFAULT_BUCKET = ""
DEFAULT_ACCESS_KEY_ID = ""
DEFAULT_SECRET_ACCESS_KEY = ""
DEFAULT_ENDPOINT = "tos-cn-beijing.volces.com"
DEFAULT_REGION = "cn-beijing"
DEFAULT_EXPIRES = 604800


@dataclass(frozen=True)
class TosUploadConfig:
    bucket: str = DEFAULT_BUCKET
    access_key_id: str = DEFAULT_ACCESS_KEY_ID
    secret_access_key: str = DEFAULT_SECRET_ACCESS_KEY
    endpoint: str = DEFAULT_ENDPOINT
    region: str = DEFAULT_REGION
    expires: int = DEFAULT_EXPIRES

    @classmethod
    def from_env(cls) -> "TosUploadConfig":
        return cls(
            bucket=os.getenv("TOS_BUCKET", DEFAULT_BUCKET),
            access_key_id=os.getenv("TOS_ACCESS_KEY", DEFAULT_ACCESS_KEY_ID),
            secret_access_key=os.getenv("TOS_SECRET_KEY", DEFAULT_SECRET_ACCESS_KEY),
            endpoint=os.getenv("TOS_ENDPOINT", DEFAULT_ENDPOINT),
            region=os.getenv("TOS_REGION", DEFAULT_REGION),
            expires=int(os.getenv("TOS_URL_EXPIRES", str(DEFAULT_EXPIRES))),
        )

    def normalized_endpoint(self) -> str:
        return self.endpoint.removeprefix("https://").removeprefix("http://").rstrip("/")

    def validate(self) -> None:
        fields = {
            "Bucket": self.bucket,
            "AccessKeyID": self.access_key_id,
            "SecretAccessKey": self.secret_access_key,
            "Endpoint": self.endpoint,
            "Region": self.region,
        }
        missing = [name for name, value in fields.items() if not value.strip()]
        if missing:
            raise ValueError("缺少 TOS 配置：" + "、".join(missing))


@dataclass(frozen=True)
class TosUploadResult:
    bucket: str
    key: str
    local_file: str
    endpoint: str
    region: str
    request_id: Optional[str]
    status_code: Optional[int]
    public_url: str
    signed_url: str
    signed_url_expires_seconds: int

    def to_dict(self) -> dict:
        return {
            "bucket": self.bucket,
            "key": self.key,
            "local_file": self.local_file,
            "endpoint": self.endpoint,
            "region": self.region,
            "request_id": self.request_id,
            "status_code": self.status_code,
            "public_url": self.public_url,
            "signed_url": self.signed_url,
            "signed_url_expires_seconds": self.signed_url_expires_seconds,
        }


def sanitize_filename(filename: str) -> str:
    name = Path(filename).name.strip()
    path = Path(name)
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", path.stem).strip("_-") or "upload"
    suffix = "".join(path.suffixes)
    suffix = re.sub(r"[^A-Za-z0-9.]+", "_", suffix).strip(".")
    return f"{stem}.{suffix}" if suffix else stem


def guess_content_type(file_path: str) -> str:
    content_type, _ = mimetypes.guess_type(file_path)
    return content_type or "application/octet-stream"


def build_tos_object_key(file_path: str) -> str:
    date_part = datetime.now().strftime("%Y%m%d")
    filename = sanitize_filename(Path(file_path).name)
    return f"uploads/{date_part}/{uuid.uuid4().hex}-{filename}"


def build_public_url(bucket: str, endpoint: str, key: str) -> str:
    endpoint = endpoint.removeprefix("https://").removeprefix("http://").rstrip("/")
    return f"https://{bucket}.{endpoint}/{key}"


def upload_file_to_tos(
    file_path: str,
    config: TosUploadConfig,
    key: Optional[str] = None,
) -> TosUploadResult:
    config.validate()
    path = Path(file_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在: {path}")

    endpoint = config.normalized_endpoint()
    object_key = key or build_tos_object_key(str(path))
    client = tos.TosClientV2(
        config.access_key_id,
        config.secret_access_key,
        endpoint,
        config.region,
    )

    try:
        resp = client.put_object_from_file(
            config.bucket,
            object_key,
            str(path),
            content_type=guess_content_type(str(path)),
        )
        signed = client.pre_signed_url(
            http_method=tos.HttpMethodType.Http_Method_Get,
            bucket=config.bucket,
            key=object_key,
            expires=config.expires,
        )
        return TosUploadResult(
            bucket=config.bucket,
            key=object_key,
            local_file=str(path),
            endpoint=endpoint,
            region=config.region,
            request_id=getattr(resp, "request_id", None),
            status_code=getattr(resp, "status_code", None),
            public_url=build_public_url(config.bucket, endpoint, object_key),
            signed_url=signed.signed_url,
            signed_url_expires_seconds=config.expires,
        )
    finally:
        client.close()


def format_tos_error(exc: Exception) -> str:
    if isinstance(exc, tos.exceptions.TosClientError):
        return f"TOS 客户端错误: {exc.message}; cause: {exc.cause}"
    if isinstance(exc, tos.exceptions.TosServerError):
        parts = [
            f"TOS 服务端错误: {exc.code}",
            f"message: {exc.message}",
            f"status: {exc.status_code}",
            f"request_id: {exc.request_id}",
        ]
        if exc.request_url:
            parts.append(f"request_url: {exc.request_url}")
        return "; ".join(parts)
    return str(exc)


def parse_args(default_file: Optional[str] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Upload a local file to Volcano Engine TOS and print URLs."
    )
    parser.add_argument("--file", default=os.getenv("TOS_LOCAL_FILE", default_file))
    parser.add_argument("--key", default=os.getenv("TOS_OBJECT_KEY"))
    parser.add_argument("--bucket", default=os.getenv("TOS_BUCKET", DEFAULT_BUCKET))
    parser.add_argument("--ak", default=os.getenv("TOS_ACCESS_KEY", DEFAULT_ACCESS_KEY_ID))
    parser.add_argument("--sk", default=os.getenv("TOS_SECRET_KEY", DEFAULT_SECRET_ACCESS_KEY))
    parser.add_argument("--endpoint", default=os.getenv("TOS_ENDPOINT", DEFAULT_ENDPOINT))
    parser.add_argument("--region", default=os.getenv("TOS_REGION", DEFAULT_REGION))
    parser.add_argument("--expires", type=int, default=int(os.getenv("TOS_URL_EXPIRES", str(DEFAULT_EXPIRES))))
    return parser.parse_args()


def config_from_args(args: argparse.Namespace) -> TosUploadConfig:
    return TosUploadConfig(
        bucket=args.bucket,
        access_key_id=args.ak,
        secret_access_key=args.sk,
        endpoint=args.endpoint,
        region=args.region,
        expires=args.expires,
    )


def upload_from_args(args: argparse.Namespace) -> dict:
    if not args.file:
        raise ValueError("请通过 --file 或 TOS_LOCAL_FILE 指定要上传的文件")
    result = upload_file_to_tos(args.file, config_from_args(args), key=args.key)
    data = result.to_dict()
    data["success"] = True
    return data


def main(default_file: Optional[str] = None) -> int:
    try:
        data = upload_from_args(parse_args(default_file))
    except Exception as exc:
        print(
            json.dumps(
                {
                    "success": False,
                    "type": exc.__class__.__name__,
                    "message": format_tos_error(exc),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
