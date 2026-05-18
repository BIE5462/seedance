#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
独立示例：图片 URL 先上传素材库，再用 asset://素材ID 替换后提交首尾帧图生视频。

流程：
  1. 递归扫描 payload 中的所有图片 URL。
  2. POST /api/assets/upload 上传原始图片 URL。
  3. GET /api/assets/{id} 轮询素材详情，直到拿到 data.URL。
  4. 打印输入 URL、素材 ID、生成接口引用 asset://素材ID、素材库返回 URL。
  5. 用 asset://素材ID 替换 payload 后调用 POST /v1/video/generations。

素材库接口文档：
  https://ai.kkidc.com/api/docs
"""

from __future__ import annotations

import copy
import json
import sys
import time
from typing import Any, Dict, Iterable, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


DEFAULT_VIDEO_BASE_URL = "https://ai-api.kkidc.com"
DEFAULT_ASSET_BASE_URL = "https://ai.kkidc.com"
DEFAULT_VIDEO_API_KEY = ""
DEFAULT_ASSET_TOKEN = ""

ASSET_UPLOAD_PATH = "/api/assets/upload"
ASSET_DETAIL_PATH_TEMPLATE = "/api/assets/{asset_id}"
VIDEO_GENERATION_PATH = "/v1/video/generations"

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}

POLL_INTERVAL_SECONDS = 2
POLL_ATTEMPTS = 30
REQUEST_TIMEOUT_SECONDS = 120


Payload = Dict[str, Any]
AssetInfo = Dict[str, str]


FIRST_LAST_FRAME_PAYLOAD: Payload = {
    "model": "seed-2",
    "prompt": "图中女孩对着镜头说“茄子”，360度环绕运镜",
    "metadata": {
        "first_frame_image": "https://ark-project.tos-cn-beijing.volces.com/doc_image/seepro_first_frame.jpeg",
        "last_frame_image": "https://ark-project.tos-cn-beijing.volces.com/doc_image/seepro_last_frame.jpeg",
        "generate_audio": True,
        "ratio": "adaptive",
        "duration": 5,
        "watermark": False,
    },
}


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def format_api_error(
    title: str,
    method: str,
    url: str,
    status_code: int,
    body: Any,
    payload: Optional[Payload] = None,
) -> str:
    parts = [
        title,
        f"请求: {method.upper()} {url}",
        f"HTTP 状态码: {status_code}",
        "响应内容:",
        json_dumps(body),
    ]
    if payload is not None:
        parts.extend(["请求体:", json_dumps(payload)])
    return "\n".join(parts)


def join_url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


def parse_json_response(text: str) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text}


def request_json(
    method: str,
    url: str,
    headers: Dict[str, str],
    payload: Optional[Payload] = None,
    timeout: int = 120,
) -> Tuple[int, Any]:
    data = None
    request_headers = dict(headers)

    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request_headers["Content-Type"] = "application/json"

    request = Request(url=url, data=data, headers=request_headers, method=method)

    try:
        with urlopen(request, timeout=timeout) as response:
            body_text = response.read().decode("utf-8", errors="replace")
            return int(response.status), parse_json_response(body_text)
    except HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace")
        return int(exc.code), parse_json_response(body_text)
    except URLError as exc:
        return 0, {"error": str(exc.reason), "request": {"method": method, "url": url}}


def find_first_value(obj: Any, candidate_keys: Iterable[str]) -> Optional[str]:
    wanted = {key.lower() for key in candidate_keys}

    if isinstance(obj, dict):
        for key, value in obj.items():
            if key.lower() in wanted and value:
                return str(value)
        for value in obj.values():
            found = find_first_value(value, wanted)
            if found:
                return found

    if isinstance(obj, list):
        for item in obj:
            found = find_first_value(item, wanted)
            if found:
                return found

    return None


def is_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def is_image_url(value: str, parent_key: Optional[str]) -> bool:
    if not is_http_url(value):
        return False

    if parent_key and "image" in parent_key.lower():
        return True

    path = urlparse(value).path.lower()
    return any(path.endswith(extension) for extension in IMAGE_EXTENSIONS)


def upload_image_url_to_asset_library(
    image_url: str,
    asset_base_url: str,
    asset_token: str,
    timeout: int,
) -> AssetInfo:
    upload_url = join_url(asset_base_url, ASSET_UPLOAD_PATH)
    upload_payload = {"url": image_url, "asset_type": "Image"}
    upload_status, upload_body = request_json(
        method="POST",
        url=upload_url,
        headers={
            "Accept": "application/json",
            "Authorization": asset_token,
            "User-Agent": "asset-first-last-frame-demo/1.0",
        },
        payload=upload_payload,
        timeout=timeout,
    )
    if upload_status < 200 or upload_status >= 300:
        raise RuntimeError(
            format_api_error("素材库上传失败", "POST", upload_url, upload_status, upload_body, upload_payload)
        )

    asset_id = find_first_value(upload_body, ("id", "Id", "asset_id", "assetId"))
    if not asset_id:
        raise RuntimeError(
            "素材库上传响应中没有素材 ID\n"
            f"请求: POST {upload_url}\n"
            f"响应内容:\n{json_dumps(upload_body)}"
        )

    detail_path = ASSET_DETAIL_PATH_TEMPLATE.format(asset_id=asset_id)
    detail_url = join_url(asset_base_url, detail_path)
    last_detail_body: Any = None

    for attempt in range(1, POLL_ATTEMPTS + 1):
        detail_status, detail_body = request_json(
            method="GET",
            url=detail_url,
            headers={
                "Accept": "application/json",
                "Authorization": asset_token,
                "User-Agent": "asset-first-last-frame-demo/1.0",
            },
            timeout=timeout,
        )
        if detail_status < 200 or detail_status >= 300:
            raise RuntimeError(
                format_api_error("素材详情查询失败", "GET", detail_url, detail_status, detail_body)
            )

        last_detail_body = detail_body
        processed_url = find_first_value(detail_body, ("url", "URL"))
        if processed_url:
            return {
                "asset_id": asset_id,
                "asset_uri": f"asset://{asset_id}",
                "asset_url": processed_url,
            }

        status = find_first_value(detail_body, ("status", "Status")) or "unknown"
        print(f"素材 {asset_id} 正在处理，状态: {status}，第 {attempt}/{POLL_ATTEMPTS} 次查询")
        if attempt < POLL_ATTEMPTS:
            time.sleep(POLL_INTERVAL_SECONDS)

    raise RuntimeError(f"素材详情响应中一直没有 URL，最后一次响应内容:\n{json_dumps(last_detail_body)}")


def replace_image_urls(
    value: Any,
    asset_base_url: str,
    asset_token: str,
    timeout: int,
    url_map: Dict[str, AssetInfo],
    parent_key: Optional[str] = None,
) -> Any:
    if isinstance(value, dict):
        return {
            key: replace_image_urls(
                child,
                asset_base_url,
                asset_token,
                timeout,
                url_map,
                parent_key=key,
            )
            for key, child in value.items()
        }

    if isinstance(value, list):
        return [
            replace_image_urls(
                item,
                asset_base_url,
                asset_token,
                timeout,
                url_map,
                parent_key=parent_key,
            )
            for item in value
        ]

    if isinstance(value, str) and is_image_url(value, parent_key):
        if value not in url_map:
            print(f"\n开始处理图片 URL:\n输入 URL: {value}")
            url_map[value] = upload_image_url_to_asset_library(value, asset_base_url, asset_token, timeout)
            print(f"素材 ID: {url_map[value]['asset_id']}")
            print(f"生成接口引用: {url_map[value]['asset_uri']}")
            print(f"素材库返回 URL: {url_map[value]['asset_url']}")
        return url_map[value]["asset_uri"]

    return value


def submit_video_generation(
    payload: Payload,
    video_base_url: str,
    api_key: str,
    timeout: int,
) -> Tuple[int, Any]:
    return request_json(
        method="POST",
        url=join_url(video_base_url, VIDEO_GENERATION_PATH),
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "asset-first-last-frame-demo/1.0",
        },
        payload=payload,
        timeout=timeout,
    )


def main() -> int:
    payload = copy.deepcopy(FIRST_LAST_FRAME_PAYLOAD)
    url_map: Dict[str, AssetInfo] = {}

    print("原始 payload:")
    print(json_dumps(payload))

    try:
        processed_payload = replace_image_urls(
            value=payload,
            asset_base_url=DEFAULT_ASSET_BASE_URL,
            asset_token=DEFAULT_ASSET_TOKEN,
            timeout=REQUEST_TIMEOUT_SECONDS,
            url_map=url_map,
        )
    except RuntimeError as exc:
        print(f"\n素材库处理失败:\n{exc}", file=sys.stderr)
        return 1

    print("\n图片 URL 替换映射:")
    for original_url, asset_info in url_map.items():
        print(f"- 输入 URL: {original_url}")
        print(f"  素材 ID: {asset_info['asset_id']}")
        print(f"  生成接口引用: {asset_info['asset_uri']}")
        print(f"  素材库返回 URL: {asset_info['asset_url']}")

    print("\n替换后的 payload:")
    print(json_dumps(processed_payload))

    if not DEFAULT_VIDEO_API_KEY:
        print(
            "\n缺少视频生成 API Key。请在脚本顶部设置 DEFAULT_VIDEO_API_KEY。",
            file=sys.stderr,
        )
        return 2

    status_code, body = submit_video_generation(
        payload=processed_payload,
        video_base_url=DEFAULT_VIDEO_BASE_URL,
        api_key=DEFAULT_VIDEO_API_KEY,
        timeout=REQUEST_TIMEOUT_SECONDS,
    )

    print(f"\n视频生成接口响应 HTTP {status_code}:")
    print(json_dumps(body))
    return 0 if 200 <= status_code < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
