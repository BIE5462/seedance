#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Seed2.0 / KK video API smoke-test examples.

Docs:
  https://ai.kkidc.com/kk-api.html

This file covers every endpoint listed on that page:
  1. POST /v1/video/generations - multimodal reference-to-video
  2. POST /v1/video/generations - video editing
  3. POST /v1/video/generations - video extension
  4. POST /v1/video/generations - first-frame image-to-video
  5. POST /v1/video/generations - first-and-last-frame image-to-video
  6. GET  /v1/video/generations/{task_id}

Security:
  Do not hard-code the API key in this file. Set KK_API_KEY in your shell
  before using --execute.

Safety:
  Running with no flags only prints requests. Real generation calls require
  both --execute and --allow-paid-generation.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = "https://ai-api.kkidc.com"
DEFAULT_ASSET_BASE_URL = "https://ai.kkidc.com"
API_KEY_ENV = "KK_API_KEY"
ASSET_TOKEN_ENV = "KK_ASSET_TOKEN"

CREATE_PATH = "/v1/video/generations"
QUERY_PATH_TEMPLATE = "/v1/video/generations/{task_id}"
ASSET_UPLOAD_PATH = "/api/assets/upload"
ASSET_DETAIL_PATH_TEMPLATE = "/api/assets/{asset_id}"

IMAGE_URL_FIELD_NAMES = {"image", "first_frame_image", "last_frame_image"}
IMAGE_URL_LIST_FIELD_NAMES = {"reference_images"}
ASSET_POLL_INTERVAL_SECONDS = 2
ASSET_POLL_ATTEMPTS = 30

TERMINAL_STATUSES = {
    "completed",
    "complete",
    "success",
    "succeeded",
    "failed",
    "error",
    "cancelled",
    "canceled",
}


Payload = Dict[str, Any]
AssetInfo = Dict[str, str]


@dataclass(frozen=True)
class GenerationCase:
    key: str
    title: str
    description: str
    payload: Payload


@dataclass(frozen=True)
class ApiResponse:
    method: str
    url: str
    status_code: int
    body: Any


def build_generation_cases() -> Dict[str, GenerationCase]:
    """Payloads are copied from the public API document examples."""
    cases = [
        GenerationCase(
            key="multimodal",
            title="创建视频 - 多模态参考生视频",
            description="参考图片、视频、音频结合提示词生成新视频。",
            payload={
                "model": "seed-2-vision",
                "prompt": (
                    "全程使用视频1的第一视角构图，全程使用音频1作为背景音乐。第一人称视角"
                    "果茶宣传广告，seedance牌「苹苹安安」苹果果茶限定款；首帧为图片1，"
                    "你的手摘下一颗带晨露的阿克苏红苹果，轻脆的苹果碰撞声；2-4 秒："
                    "快速切镜，你的手将苹果块投入雪克杯，加入冰块与茶底，用力摇晃，"
                    "冰块碰撞声与摇晃声卡点轻快鼓点，背景音：「鲜切现摇」；4-6 秒："
                    "第一人称成品特写，分层果茶倒入透明杯，你的手轻挤奶盖在顶部铺展，"
                    "在杯身贴上粉红包标，镜头拉近看奶盖与果茶的分层纹理；6-8 秒："
                    "第一人称手持举杯，你将图片2中的果茶举到镜头前（模拟递到观众面前"
                    "的视角），杯身标签清晰可见，背景音「来一口鲜爽」，尾帧定格为图片2。"
                    "背景声音统一为女生音色。"
                ),
                "metadata": {
                    "reference_images": [
                        "https://ark-project.tos-cn-beijing.volces.com/doc_image/r2v_tea_pic1.jpg",
                        "https://ark-project.tos-cn-beijing.volces.com/doc_image/r2v_tea_pic2.jpg",
                    ],
                    "reference_videos": [
                        "https://ark-project.tos-cn-beijing.volces.com/doc_video/r2v_tea_video1.mp4",
                    ],
                    "reference_audios": [
                        "https://ark-project.tos-cn-beijing.volces.com/doc_audio/r2v_tea_audio1.mp3",
                    ],
                    "generate_audio": True,
                    "ratio": "16:9",
                    "duration": 11,
                    "watermark": False,
                },
            },
        ),
        GenerationCase(
            key="edit",
            title="编辑视频 - 多模态",
            description="基于已有视频和参考图片编辑替换视频内容。",
            payload={
                "model": "seed-2-vision",
                "prompt": "将视频1礼盒中的香水替换成图片1中的面霜，运镜不变",
                "metadata": {
                    "reference_images": [
                        "https://ark-project.tos-cn-beijing.volces.com/doc_image/r2v_edit_pic1.jpg",
                    ],
                    "reference_videos": [
                        "https://ark-project.tos-cn-beijing.volces.com/doc_video/r2v_edit_video1.mp4",
                    ],
                    "generate_audio": True,
                    "ratio": "16:9",
                    "duration": 5,
                    "watermark": False,
                },
            },
        ),
        GenerationCase(
            key="extend",
            title="延长视频 - 多模态",
            description="将多段参考视频按提示词拼接延长。",
            payload={
                "model": "seed-2-vision",
                "prompt": "视频1中的拱形窗户打开，进入美术馆室内，接视频2，之后镜头进入画内，接视频3",
                "metadata": {
                    "reference_videos": [
                        (
                            "https://ark-common-storage-prod-cn-beijing.tos-cn-beijing.volces.com/"
                            "presets/experience/gen_video/model-promotion/seedance-2-0/demo/"
                            "part3/tab3/group1/reference1.mp4"
                        ),
                        (
                            "https://ark-common-storage-prod-cn-beijing.tos-cn-beijing.volces.com/"
                            "presets/experience/gen_video/model-promotion/seedance-2-0/demo/"
                            "part3/tab3/group1/reference2.mp4"
                        ),
                        (
                            "https://ark-common-storage-prod-cn-beijing.tos-cn-beijing.volces.com/"
                            "presets/experience/gen_video/model-promotion/seedance-2-0/demo/"
                            "part3/tab3/group1/reference3.mp4"
                        ),
                    ],
                    "generate_audio": True,
                    "ratio": "16:9",
                    "duration": 9,
                    "watermark": False,
                },
            },
        ),
        GenerationCase(
            key="first_frame",
            title="图生视频 - 首帧",
            description="使用顶层 image 字段传入首帧图。",
            payload={
                "model": "seed-2",
                "prompt": "女孩抱着狐狸，女孩睁开眼，温柔地看向镜头，狐狸友善地抱着，镜头缓缓拉出，女孩的头发被风吹动，可以听到风声",
                "image": "https://ark-project.tos-cn-beijing.volces.com/doc_image/i2v_foxrgirl.png",
                "metadata": {
                    "generate_audio": True,
                    "ratio": "adaptive",
                    "duration": 5,
                    "watermark": False,
                },
            },
        ),
        GenerationCase(
            key="first_last_frame",
            title="图生视频 - 首尾帧",
            description="使用 metadata.first_frame_image 和 metadata.last_frame_image。",
            payload={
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
            },
        ),
    ]
    return {case.key: case for case in cases}


GENERATION_CASES = build_generation_cases()


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False)


def format_api_error(
    title: str,
    response: ApiResponse,
    payload: Optional[Payload] = None,
) -> str:
    parts = [
        title,
        f"请求: {response.method.upper()} {response.url}",
        f"HTTP 状态码: {response.status_code}",
        "响应内容:",
        json_dumps(response.body),
    ]
    if payload is not None:
        parts.extend(["请求体:", json_dumps(payload)])
    return "\n".join(parts)


def parse_json_response(text: str) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text}


def join_url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


def request_asset_json(
    method: str,
    base_url: str,
    asset_token: str,
    path: str,
    payload: Optional[Payload] = None,
    timeout: int = 120,
) -> ApiResponse:
    return request_json(
        method=method,
        url=join_url(base_url, path),
        api_key=asset_token,
        payload=payload,
        timeout=timeout,
        auth_prefix=None,
    )


def upload_image_url_to_asset_library(
    image_url: str,
    base_url: str,
    asset_token: str,
    timeout: int,
) -> AssetInfo:
    upload_payload = {"url": image_url, "asset_type": "Image"}
    upload_response = request_asset_json(
        method="POST",
        base_url=base_url,
        asset_token=asset_token,
        path=ASSET_UPLOAD_PATH,
        payload=upload_payload,
        timeout=timeout,
    )
    if upload_response.status_code < 200 or upload_response.status_code >= 300:
        raise RuntimeError(
            format_api_error("素材库上传失败", upload_response, upload_payload)
        )

    asset_id = find_first_value(upload_response.body, ("id", "Id", "asset_id", "assetId"))
    if not asset_id:
        raise RuntimeError(
            "素材库上传响应中没有素材 ID\n"
            f"请求: {upload_response.method.upper()} {upload_response.url}\n"
            f"响应内容:\n{json_dumps(upload_response.body)}"
        )

    detail_path = ASSET_DETAIL_PATH_TEMPLATE.format(asset_id=asset_id)
    last_detail_body: Any = None
    for attempt in range(1, ASSET_POLL_ATTEMPTS + 1):
        detail_response = request_asset_json(
            method="GET",
            base_url=base_url,
            asset_token=asset_token,
            path=detail_path,
            timeout=timeout,
        )
        if detail_response.status_code < 200 or detail_response.status_code >= 300:
            raise RuntimeError(
                format_api_error("素材详情查询失败", detail_response)
            )

        last_detail_body = detail_response.body
        processed_url = find_first_value(detail_response.body, ("url", "URL"))
        if processed_url:
            return {
                "asset_id": asset_id,
                "asset_uri": f"asset://{asset_id}",
                "asset_url": processed_url,
            }

        status = find_first_value(detail_response.body, ("status", "Status")) or "unknown"
        print(f"素材 {asset_id} 正在处理，状态: {status}，第 {attempt}/{ASSET_POLL_ATTEMPTS} 次查询")
        if attempt < ASSET_POLL_ATTEMPTS:
            time.sleep(ASSET_POLL_INTERVAL_SECONDS)

    raise RuntimeError(f"素材详情响应中没有 URL，最后一次响应内容:\n{json_dumps(last_detail_body)}")


def has_image_urls(value: Any, parent_key: Optional[str] = None) -> bool:
    if isinstance(value, dict):
        return any(has_image_urls(child, parent_key=key) for key, child in value.items())

    if isinstance(value, list):
        return any(has_image_urls(item, parent_key=parent_key) for item in value)

    is_image_url = isinstance(value, str) and value.startswith(("http://", "https://"))
    return is_image_url and (parent_key in IMAGE_URL_FIELD_NAMES or parent_key in IMAGE_URL_LIST_FIELD_NAMES)


def replace_image_urls_with_asset_urls(
    value: Any,
    base_url: str,
    asset_token: str,
    timeout: int,
    cache: Dict[str, AssetInfo],
    parent_key: Optional[str] = None,
) -> Any:
    if isinstance(value, dict):
        return {
            key: replace_image_urls_with_asset_urls(
                child,
                base_url,
                asset_token,
                timeout,
                cache,
                parent_key=key,
            )
            for key, child in value.items()
        }

    if isinstance(value, list):
        return [
            replace_image_urls_with_asset_urls(
                item,
                base_url,
                asset_token,
                timeout,
                cache,
                parent_key=parent_key,
            )
            for item in value
        ]

    should_process_single_url = parent_key in IMAGE_URL_FIELD_NAMES and isinstance(value, str)
    should_process_url_list_item = parent_key in IMAGE_URL_LIST_FIELD_NAMES and isinstance(value, str)
    if should_process_single_url or should_process_url_list_item:
        if value not in cache:
            cache[value] = upload_image_url_to_asset_library(value, base_url, asset_token, timeout)
            print(f"素材库处理图片 URL: {value}")
            print(f"素材 ID: {cache[value]['asset_id']}")
            print(f"生成接口引用: {cache[value]['asset_uri']}")
            print(f"素材库返回 URL: {cache[value]['asset_url']}")
        return cache[value]["asset_uri"]

    return value


def prepare_generation_payload(case: GenerationCase, args: argparse.Namespace) -> Payload:
    payload = copy.deepcopy(case.payload)
    asset_token = args.asset_token or os.environ.get(ASSET_TOKEN_ENV)

    if not asset_token:
        if has_image_urls(payload):
            raise RuntimeError(
                f"用例 {case.key} 包含图片 URL，必须先通过素材库处理。"
                f"请传入 --asset-token 或设置环境变量 {ASSET_TOKEN_ENV}。"
            )
        return payload

    return replace_image_urls_with_asset_urls(
        value=payload,
        base_url=args.asset_base_url,
        asset_token=asset_token,
        timeout=args.timeout,
        cache={},
    )


def request_json(
    method: str,
    url: str,
    api_key: str,
    payload: Optional[Payload] = None,
    timeout: int = 120,
    auth_prefix: Optional[str] = "Bearer",
) -> ApiResponse:
    data = None
    headers = {
        "Accept": "application/json",
        "Authorization": f"{auth_prefix} {api_key}" if auth_prefix else api_key,
        "User-Agent": "kk-seedance-api-demo/1.0",
    }

    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(url=url, data=data, headers=headers, method=method)

    try:
        with urlopen(request, timeout=timeout) as response:
            body_text = response.read().decode("utf-8", errors="replace")
            return ApiResponse(method, url, int(response.status), parse_json_response(body_text))
    except HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace")
        return ApiResponse(method, url, int(exc.code), parse_json_response(body_text))
    except URLError as exc:
        return ApiResponse(method, url, 0, {"error": str(exc.reason), "request": {"method": method, "url": url}})


def find_first_value(obj: Any, candidate_keys: Iterable[str]) -> Optional[str]:
    wanted = {key.lower() for key in candidate_keys}

    if isinstance(obj, dict):
        for key, value in obj.items():
            if key.lower() in wanted and value is not None:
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


def extract_task_id(body: Any) -> Optional[str]:
    return find_first_value(body, ("id", "task_id", "taskId"))


def extract_task_status(body: Any) -> Optional[str]:
    status = find_first_value(body, ("status", "state", "task_status", "taskStatus"))
    return status.lower() if status else None


def print_response(response: ApiResponse) -> None:
    print(f"\n{response.method} {response.url}")
    print(f"HTTP {response.status_code}")
    print(json_dumps(response.body))


def selected_generation_cases(case_args: Sequence[str]) -> List[GenerationCase]:
    if not case_args or "all" in case_args:
        return list(GENERATION_CASES.values())

    return [GENERATION_CASES[key] for key in case_args if key in GENERATION_CASES]


def wants_query(case_args: Sequence[str]) -> bool:
    return not case_args or "all" in case_args or "query" in case_args


def dry_run(base_url: str, case_args: Sequence[str], task_id: Optional[str]) -> None:
    print("DRY RUN: 未发送任何 HTTP 请求。加入 --execute 才会真实调用接口。")

    for case in selected_generation_cases(case_args):
        print(f"\n[{case.key}] {case.title}")
        print(case.description)
        print(f"POST {join_url(base_url, CREATE_PATH)}")
        print(json_dumps(case.payload))

    if wants_query(case_args):
        sample_task_id = task_id or "<task_id>"
        query_path = QUERY_PATH_TEMPLATE.format(task_id=sample_task_id)
        print("\n[query] 获取视频任务")
        print(f"GET {join_url(base_url, query_path)}")


def poll_task(
    base_url: str,
    api_key: str,
    task_id: str,
    interval_seconds: int,
    max_attempts: int,
    timeout: int,
) -> ApiResponse:
    last_response: Optional[ApiResponse] = None

    for attempt in range(1, max_attempts + 1):
        path = QUERY_PATH_TEMPLATE.format(task_id=task_id)
        response = request_json("GET", join_url(base_url, path), api_key, timeout=timeout)
        last_response = response
        print_response(response)

        status = extract_task_status(response.body)
        if status:
            print(f"任务 {task_id} 当前状态: {status}")
            if status in TERMINAL_STATUSES:
                return response
        else:
            print(f"任务 {task_id} 未在响应中识别到状态字段。")

        if attempt < max_attempts:
            time.sleep(interval_seconds)

    return last_response or ApiResponse("GET", join_url(base_url, QUERY_PATH_TEMPLATE.format(task_id=task_id)), 0, None)


def execute_cases(args: argparse.Namespace) -> int:
    api_key = args.api_key or os.environ.get(API_KEY_ENV)
    if not api_key:
        print(f"缺少 API Key。请设置环境变量 {API_KEY_ENV}，或临时传入 --api-key。", file=sys.stderr)
        return 2

    generation_cases = selected_generation_cases(args.case)
    if generation_cases and not args.allow_paid_generation:
        print(
            "已阻止真实创建视频任务：这些 POST 请求可能产生费用。"
            "如果确认要执行，请追加 --allow-paid-generation。",
            file=sys.stderr,
        )
        return 2

    created_task_ids: List[str] = []
    had_error = False

    for case in generation_cases:
        print(f"\n=== 执行 {case.key}: {case.title} ===")
        try:
            payload = prepare_generation_payload(case, args)
        except RuntimeError as exc:
            print(f"准备请求失败: {exc}", file=sys.stderr)
            had_error = True
            continue

        response = request_json(
            method="POST",
            url=join_url(args.base_url, CREATE_PATH),
            api_key=api_key,
            payload=payload,
            timeout=args.timeout,
        )
        print_response(response)

        if response.status_code < 200 or response.status_code >= 300:
            had_error = True
            continue

        task_id = extract_task_id(response.body)
        if task_id:
            created_task_ids.append(task_id)
            print(f"识别到任务 ID: {task_id}")
        else:
            print("未能从响应中自动识别任务 ID，请查看上方响应。")

    query_ids = list(args.task_id or [])
    if args.query_created and wants_query(args.case):
        query_ids.extend(created_task_ids)

    for task_id in dict.fromkeys(query_ids):
        print(f"\n=== 查询任务: {task_id} ===")
        if args.poll:
            response = poll_task(
                base_url=args.base_url,
                api_key=api_key,
                task_id=task_id,
                interval_seconds=args.poll_interval,
                max_attempts=args.poll_attempts,
                timeout=args.timeout,
            )
        else:
            path = QUERY_PATH_TEMPLATE.format(task_id=task_id)
            response = request_json("GET", join_url(args.base_url, path), api_key, timeout=args.timeout)
            print_response(response)

        if response.status_code < 200 or response.status_code >= 300:
            had_error = True

    if wants_query(args.case) and not query_ids:
        print("\n跳过 GET 任务查询：未提供 --task-id，也没有创建请求返回可识别的任务 ID。")

    return 1 if had_error else 0


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="KK Seed2.0 视频生成 API 全接口示例。",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="API 域名")
    parser.add_argument("--asset-base-url", default=DEFAULT_ASSET_BASE_URL, help="素材库 API 域名")
    parser.add_argument(
        "--case",
        action="append",
        choices=["all", "query", *GENERATION_CASES.keys()],
        default=[],
        help="要运行的用例；可重复传入。默认 all。",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="真实发送 HTTP 请求；不加时只打印请求。",
    )
    parser.add_argument(
        "--allow-paid-generation",
        action="store_true",
        help="允许真实创建视频生成任务，可能产生费用。",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help=f"API Key。不推荐长期使用，优先设置环境变量 {API_KEY_ENV}。",
    )
    parser.add_argument(
        "--asset-token",
        default=None,
        help=f"素材库 Token。不推荐长期使用，优先设置环境变量 {ASSET_TOKEN_ENV}。",
    )
    parser.add_argument(
        "--task-id",
        action="append",
        default=[],
        help="要查询的任务 ID；可重复传入。",
    )
    parser.add_argument(
        "--no-query-created",
        dest="query_created",
        action="store_false",
        help="创建任务后不自动查询返回的任务 ID。",
    )
    parser.add_argument("--poll", action="store_true", help="轮询任务直到终态或达到最大次数。")
    parser.add_argument("--poll-interval", type=int, default=10, help="轮询间隔秒数。")
    parser.add_argument("--poll-attempts", type=int, default=30, help="最大轮询次数。")
    parser.add_argument("--timeout", type=int, default=120, help="单次 HTTP 请求超时时间，单位秒。")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)

    if not args.execute:
        dry_run(args.base_url, args.case, args.task_id[0] if args.task_id else None)
        return 0

    return execute_cases(args)


if __name__ == "__main__":
    raise SystemExit(main())
