#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Seed2.0 视频生成任务管理器 (PySide6)

功能：
- 支持 multimodal / edit / extend / first_frame / first_last_frame 五种模式
- 自动将图片 URL 上传到素材库并替换为 asset:// 引用
- 后台多并发提交与轮询任务
- 实时查看每个任务的进度与结果

使用前请设置环境变量 KK_API_KEY 和 KK_ASSET_TOKEN，或直接在界面填写。
"""

import json
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import requests

from PySide6.QtCore import (
    QObject,
    QSettings,
    QThread,
    QTimer,
    Signal,
    Slot,
    Qt,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from tos_upload import (
    DEFAULT_ACCESS_KEY_ID,
    DEFAULT_BUCKET,
    DEFAULT_ENDPOINT,
    DEFAULT_EXPIRES,
    DEFAULT_REGION,
    DEFAULT_SECRET_ACCESS_KEY,
    TosUploadConfig,
    format_tos_error,
    upload_file_to_tos,
)

# ---------- 常量 ----------
VIDEO_BASE_URL = "https://ai-api.kkidc.com"
ASSET_BASE_URL = "https://ai.kkidc.com"
CREATE_PATH = "/v1/video/generations"
QUERY_PATH_TEMPLATE = "/v1/video/generations/{task_id}"
ASSET_UPLOAD_PATH = "/api/assets/upload"
ASSET_DETAIL_PATH_TEMPLATE = "/api/assets/{asset_id}"

MODEL_CHOICES = ["seed-2", "seed-2-vision"]
RATIO_CHOICES = ["16:9", "4:3", "1:1", "3:4", "9:16", "21:9", "adaptive"]
RESOLUTION_CHOICES = ["480p", "720p"]
DEFAULT_DURATION = 5
MAX_CONCURRENT_TASKS = 3
ASSET_POLL_INTERVAL = 2
ASSET_POLL_ATTEMPTS = 30
TASK_POLL_INTERVAL = 5
TASK_POLL_ATTEMPTS = 120  # 最多轮询 10 分钟
REQUEST_TIMEOUT = 120

MODE_FIRST_FRAME = "first_frame"
MODE_FIRST_LAST_FRAME = "first_last_frame"
MODE_MULTIMODAL = "multimodal"
MODE_EDIT = "edit"
MODE_EXTEND = "extend"

# 各模式需要自动上传素材的字段
ASSET_FIELDS_BY_MODE = {
    MODE_FIRST_FRAME: ["image"],
    MODE_FIRST_LAST_FRAME: ["metadata.first_frame_image", "metadata.last_frame_image"],
    MODE_MULTIMODAL: ["metadata.reference_images"],
    MODE_EDIT: ["metadata.reference_images"],
    MODE_EXTEND: ["metadata.reference_images"],
}


# ---------- 网络工具 ----------
def parse_json_response(text: str) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text}


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def format_api_error(
    title: str,
    method: str,
    url: str,
    status_code: int,
    body: Any,
    payload: Optional[Dict] = None,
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


def format_requests_error(exc: requests.exceptions.RequestException, url: str) -> str:
    parts = [f"请求失败: GET {url}", f"错误: {exc}"]
    response = getattr(exc, "response", None)
    if response is not None:
        parts.append(f"HTTP 状态码: {response.status_code}")
        parts.append("响应内容:")
        parts.append(response.text)
    return "\n".join(parts)


def request_json(
    method: str,
    url: str,
    headers: Dict[str, str],
    payload: Optional[Dict] = None,
    timeout: int = REQUEST_TIMEOUT,
) -> Tuple[int, Any]:
    data = None
    req_headers = dict(headers)
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    request = Request(url=url, data=data, headers=req_headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, parse_json_response(body)
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return exc.code, parse_json_response(body)
    except URLError as exc:
        return 0, {"error": str(exc.reason), "request": {"method": method, "url": url}}


def find_first_value(obj: Any, keys: Tuple[str, ...]) -> Optional[str]:
    wanted = {k.lower() for k in keys}
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in wanted and v is not None:
                return str(v)
        for v in obj.values():
            found = find_first_value(v, keys)
            if found:
                return found
    if isinstance(obj, list):
        for item in obj:
            found = find_first_value(item, keys)
            if found:
                return found
    return None


def upload_image_to_asset(image_url: str, token: str) -> Dict[str, str]:
    """上传图片到素材库，轮询直到获得素材 URL。"""
    upload_url = f"{ASSET_BASE_URL}{ASSET_UPLOAD_PATH}"
    upload_payload = {"url": image_url, "asset_type": "Image"}
    upload_status, upload_body = request_json(
        "POST",
        upload_url,
        headers={
            "Accept": "application/json",
            "Authorization": token,
            "User-Agent": "kk-gui/1.0",
        },
        payload=upload_payload,
    )
    if not (200 <= upload_status < 300):
        raise RuntimeError(
            format_api_error(
                "素材上传失败",
                "POST",
                upload_url,
                upload_status,
                upload_body,
                upload_payload,
            )
        )

    asset_id = find_first_value(upload_body, ("id", "asset_id", "assetId"))
    if not asset_id:
        raise RuntimeError(
            "素材上传响应中未找到素材 ID\n"
            f"请求: POST {upload_url}\n"
            f"响应内容:\n{json_dumps(upload_body)}"
        )

    detail_path = ASSET_DETAIL_PATH_TEMPLATE.format(asset_id=asset_id)
    detail_url = f"{ASSET_BASE_URL}{detail_path}"
    last_detail_body: Any = None
    for attempt in range(1, ASSET_POLL_ATTEMPTS + 1):
        detail_status, detail_body = request_json(
            "GET",
            detail_url,
            headers={
                "Accept": "application/json",
                "Authorization": token,
                "User-Agent": "kk-gui/1.0",
            },
        )
        if not (200 <= detail_status < 300):
            raise RuntimeError(
                format_api_error(
                    "素材详情查询失败",
                    "GET",
                    detail_url,
                    detail_status,
                    detail_body,
                )
            )

        last_detail_body = detail_body
        asset_url = find_first_value(detail_body, ("url", "URL"))
        if asset_url:
            return {
                "asset_id": asset_id,
                "asset_uri": f"asset://{asset_id}",
                "asset_url": asset_url,
            }

        status = find_first_value(detail_body, ("status", "Status")) or "unknown"
        print(f"素材 {asset_id} 处理中 [{status}]，第 {attempt}/{ASSET_POLL_ATTEMPTS} 次查询")
        if attempt < ASSET_POLL_ATTEMPTS:
            time.sleep(ASSET_POLL_INTERVAL)

    raise RuntimeError(
        "素材处理超时，最后一次响应内容:\n"
        f"请求: GET {detail_url}\n"
        f"{json_dumps(last_detail_body)}"
    )


def set_nested_value(obj: dict, path: str, value: Any) -> None:
    """通过点号路径设置嵌套字典的值。"""
    parts = path.split(".")
    for part in parts[:-1]:
        obj = obj[part]
    obj[parts[-1]] = value


def get_nested_value(obj: dict, path: str) -> Any:
    parts = path.split(".")
    for part in parts:
        obj = obj[part]
    return obj


def replace_image_urls(
    payload: dict, mode: str, token: str, status_callback=None
) -> dict:
    """将 payload 中的图片 URL 替换为 asset:// 引用，返回新 payload。"""
    new_payload = json.loads(json.dumps(payload))  # 深拷贝
    cache: Dict[str, str] = {}  # URL -> asset_uri
    fields = ASSET_FIELDS_BY_MODE.get(mode, [])

    for field_path in fields:
        value = get_nested_value(new_payload, field_path)
        if value is None:
            continue

        # 如果是列表（reference_images）
        if isinstance(value, list):
            new_list = []
            for idx, url in enumerate(value):
                if not isinstance(url, str) or not url.startswith(("http://", "https://")):
                    new_list.append(url)
                    continue
                if url in cache:
                    new_list.append(cache[url])
                else:
                    if status_callback:
                        status_callback(f"上传素材 {idx+1}/{len(value)}: {url[:60]}...")
                    asset_info = upload_image_to_asset(url, token)
                    asset_uri = asset_info["asset_uri"]
                    cache[url] = asset_uri
                    new_list.append(asset_uri)
            set_nested_value(new_payload, field_path, new_list)
        else:
            # 单个 URL 字符串
            url = value
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                if url in cache:
                    asset_uri = cache[url]
                else:
                    if status_callback:
                        status_callback(f"上传素材: {url[:60]}...")
                    asset_info = upload_image_to_asset(url, token)
                    asset_uri = asset_info["asset_uri"]
                    cache[url] = asset_uri
                set_nested_value(new_payload, field_path, asset_uri)

    return new_payload


# ---------- 工作线程 ----------
class WorkerSignals(QObject):
    status_update = Signal(str, str, object)  # internal_id, status_text, extra_data(dict)
    task_id_obtained = Signal(str, str)  # internal_id, real_task_id
    finished = Signal(str)  # internal_id
    error = Signal(str, str)  # internal_id, error_msg


class TaskWorker(QThread):
    def __init__(
        self,
        internal_id: str,
        payload: dict,
        mode: str,
        api_key: str,
        asset_token: Optional[str],
    ):
        super().__init__()
        self.internal_id = internal_id
        self.original_payload = payload
        self.mode = mode
        self.api_key = api_key
        self.asset_token = asset_token
        self.signals = WorkerSignals()

    def run(self) -> None:
        try:
            # 1. 素材处理
            need_assets = any(
                field in ASSET_FIELDS_BY_MODE.get(self.mode, [])
                for field in ASSET_FIELDS_BY_MODE.get(self.mode, [])
            )

            processed_payload = self.original_payload
            if need_assets and self.asset_token:
                def asset_status(msg):
                    self.signals.status_update.emit(
                        self.internal_id, "处理素材", {"detail": msg}
                    )

                self.signals.status_update.emit(
                    self.internal_id, "正在上传素材...", {}
                )
                processed_payload = replace_image_urls(
                    self.original_payload,
                    self.mode,
                    self.asset_token,
                    status_callback=asset_status,
                )
            elif need_assets and not self.asset_token:
                raise RuntimeError("需要素材库 Token 但未提供")

            # 2. 提交视频生成任务
            self.signals.status_update.emit(
                self.internal_id, "正在提交任务...", {}
            )
            create_url = f"{VIDEO_BASE_URL}{CREATE_PATH}"
            status, body = request_json(
                "POST",
                create_url,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                    "User-Agent": "kk-gui/1.0",
                },
                payload=processed_payload,
            )

            if not (200 <= status < 300):
                raise RuntimeError(
                    format_api_error(
                        "视频生成请求失败",
                        "POST",
                        create_url,
                        status,
                        body,
                        processed_payload,
                    )
                )

            task_id = find_first_value(body, ("id", "task_id", "taskId"))
            if not task_id:
                raise RuntimeError(
                    "视频生成响应中未获取到任务 ID\n"
                    f"请求: POST {create_url}\n"
                    f"响应内容:\n{json_dumps(body)}"
                )

            self.signals.task_id_obtained.emit(self.internal_id, task_id)
            self._poll_task(task_id)

        except Exception as exc:
            self.signals.error.emit(self.internal_id, str(exc))
            self.signals.finished.emit(self.internal_id)

    def _poll_task(self, task_id: str) -> None:
        query_path = QUERY_PATH_TEMPLATE.format(task_id=task_id)
        query_url = f"{VIDEO_BASE_URL}{query_path}"
        for attempt in range(1, TASK_POLL_ATTEMPTS + 1):
            status, body = request_json(
                "GET",
                query_url,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                    "User-Agent": "kk-gui/1.0",
                },
            )
            if not (200 <= status < 300):
                raise RuntimeError(
                    format_api_error(
                        "任务查询失败",
                        "GET",
                        query_url,
                        status,
                        body,
                    )
                )
            task_status = (
                find_first_value(body, ("status", "state", "task_status", "taskStatus"))
                or "unknown"
            ).lower()
            progress = find_first_value(body, ("progress", "Progress")) or ""
            result_url = find_first_value(
                body, ("result_url", "data.result_url", "data.data.content.video_url")
            )

            extra = {
                "progress": progress,
                "result_url": result_url,
            }

            if task_status in ("completed", "complete", "success", "succeeded"):
                self.signals.status_update.emit(self.internal_id, "完成", extra)
                self.signals.finished.emit(self.internal_id)
                return
            elif task_status in ("failed", "fail", "error", "cancelled", "canceled"):
                error_detail = find_first_value(
                    body,
                    (
                        "error",
                        "message",
                        "err_msg",
                        "error_message",
                        "data.error",
                        "data.message",
                    ),
                )
                if error_detail:
                    extra["detail"] = f"任务失败响应: {error_detail}\n完整响应:\n{json_dumps(body)}"
                else:
                    extra["detail"] = f"任务失败完整响应:\n{json_dumps(body)}"
                self.signals.status_update.emit(self.internal_id, "失败", extra)
                self.signals.finished.emit(self.internal_id)
                return
            else:
                self.signals.status_update.emit(
                    self.internal_id, task_status.capitalize(), extra
                )

            time.sleep(TASK_POLL_INTERVAL)

        self.signals.status_update.emit(self.internal_id, "轮询超时", {})
        self.signals.finished.emit(self.internal_id)


# ---------- 主窗口 ----------
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Seed2.0 视频生成管理器")
        self.resize(1100, 750)

        # 初始化设置
        self.settings = QSettings("SeedDance", "VideoGenerator")

        # 状态
        self._task_counter = 0
        self._running_workers: Dict[str, TaskWorker] = {}
        self._wait_queue: List[Tuple[str, dict, str]] = []  # (internal_id, payload, mode)
        self._task_data: Dict[str, dict] = {}  # internal_id -> row data
        self._max_concurrent = MAX_CONCURRENT_TASKS
        self._api_key = ""
        self._asset_token = ""
        self._tos_bucket = DEFAULT_BUCKET
        self._tos_access_key_id = DEFAULT_ACCESS_KEY_ID
        self._tos_secret_access_key = DEFAULT_SECRET_ACCESS_KEY

        # 构建 UI
        self._setup_ui()
        self._connect_signals()

        # 加载上次保存的配置
        self._load_settings()

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)

        # ---- 认证区域 ----
        auth_group = QGroupBox("鉴权信息")
        auth_layout = QHBoxLayout(auth_group)
        self.auth_status_label = QLabel()
        auth_layout.addWidget(self.auth_status_label)
        auth_layout.addStretch()
        self.edit_credentials_btn = QPushButton("修改密钥")
        self.edit_credentials_btn.setToolTip("打开鉴权信息窗口，修改 API、素材库和 TOS 密钥")
        auth_layout.addWidget(self.edit_credentials_btn)

        main_layout.addWidget(auth_group)

        # ---- 模式与模型 ----
        mode_layout = QHBoxLayout()
        mode_layout.addWidget(QLabel("生成模式:"))
        self.mode_combo = QComboBox()
        # 使用 addItem(显示文本, 内部值) 的方式，显示中文名称但保持内部值为英文
        self.mode_combo.addItem("首帧图生视频", MODE_FIRST_FRAME)
        self.mode_combo.addItem("首尾帧图生视频", MODE_FIRST_LAST_FRAME)
        self.mode_combo.addItem("多模态参考生视频", MODE_MULTIMODAL)
        self.mode_combo.addItem("多模态编辑视频", MODE_EDIT)
        self.mode_combo.addItem("多模态延长视频", MODE_EXTEND)
        mode_layout.addWidget(self.mode_combo)

        mode_layout.addWidget(QLabel("模型:"))
        self.model_combo = QComboBox()
        self.model_combo.addItems(MODEL_CHOICES)
        mode_layout.addWidget(self.model_combo)
        main_layout.addLayout(mode_layout)

        # ---- 动态输入面板 ----
        self.input_stack = QStackedWidget()
        self.input_stack.setMaximumHeight(150)

        # 面板 0: first_frame
        ff_widget = QWidget()
        ff_layout = QVBoxLayout(ff_widget)

        # 首帧图片输入行
        ff_image_layout = QHBoxLayout()
        ff_image_layout.addWidget(QLabel("首帧图片 URL:"))
        self.ff_image_edit = QLineEdit()
        self.ff_image_edit.setPlaceholderText("https://example.com/first_frame.jpg 或点击右侧按钮选择本地文件")
        ff_image_layout.addWidget(self.ff_image_edit)
        self.ff_image_btn = QPushButton("选择图片")
        self.ff_image_btn.setToolTip("选择本地图片文件并上传到 TOS")
        ff_image_layout.addWidget(self.ff_image_btn)
        ff_layout.addLayout(ff_image_layout)

        ff_layout.addStretch()
        self.input_stack.addWidget(ff_widget)

        # 面板 1: first_last_frame
        flf_widget = QWidget()
        flf_layout = QVBoxLayout(flf_widget)

        # 首帧图片输入行
        flf_first_layout = QHBoxLayout()
        flf_first_layout.addWidget(QLabel("首帧图片 URL:"))
        self.flf_first_edit = QLineEdit()
        self.flf_first_edit.setPlaceholderText("https://example.com/first.jpg 或点击右侧按钮选择本地文件")
        flf_first_layout.addWidget(self.flf_first_edit)
        self.flf_first_btn = QPushButton("选择图片")
        self.flf_first_btn.setToolTip("选择本地首帧图片并上传到 TOS")
        flf_first_layout.addWidget(self.flf_first_btn)
        flf_layout.addLayout(flf_first_layout)

        # 尾帧图片输入行
        flf_last_layout = QHBoxLayout()
        flf_last_layout.addWidget(QLabel("尾帧图片 URL:"))
        self.flf_last_edit = QLineEdit()
        self.flf_last_edit.setPlaceholderText("https://example.com/last.jpg 或点击右侧按钮选择本地文件")
        flf_last_layout.addWidget(self.flf_last_edit)
        self.flf_last_btn = QPushButton("选择图片")
        self.flf_last_btn.setToolTip("选择本地尾帧图片并上传到 TOS")
        flf_last_layout.addWidget(self.flf_last_btn)
        flf_layout.addLayout(flf_last_layout)

        flf_layout.addStretch()
        self.input_stack.addWidget(flf_widget)

        # 面板 2: multimodal / edit / extend
        multi_widget = QWidget()
        multi_layout = QVBoxLayout(multi_widget)

        # 参考图片 - 标签、输入框、按钮在同一行
        ref_images_row = QHBoxLayout()
        ref_images_row.addWidget(QLabel("参考图片:"))
        self.ref_images_edit = QLineEdit()
        self.ref_images_edit.setPlaceholderText("URL 或选择本地文件，多个用逗号分隔")
        ref_images_row.addWidget(self.ref_images_edit)
        self.ref_images_btn = QPushButton("选择图片")
        self.ref_images_btn.setToolTip("选择本地图片文件，支持多选")
        ref_images_row.addWidget(self.ref_images_btn)
        multi_layout.addLayout(ref_images_row)

        # 参考视频 - 标签、输入框、按钮在同一行
        ref_videos_row = QHBoxLayout()
        ref_videos_row.addWidget(QLabel("参考视频:"))
        self.ref_videos_edit = QLineEdit()
        self.ref_videos_edit.setPlaceholderText("URL 或选择本地文件，多个用逗号分隔")
        ref_videos_row.addWidget(self.ref_videos_edit)
        self.ref_videos_btn = QPushButton("选择视频")
        self.ref_videos_btn.setToolTip("选择本地视频文件，支持多选")
        ref_videos_row.addWidget(self.ref_videos_btn)
        multi_layout.addLayout(ref_videos_row)

        # 参考音频 - 标签、输入框、按钮在同一行
        ref_audios_row = QHBoxLayout()
        ref_audios_row.addWidget(QLabel("参考音频:"))
        self.ref_audios_edit = QLineEdit()
        self.ref_audios_edit.setPlaceholderText("URL 或选择本地文件，多个用逗号分隔")
        ref_audios_row.addWidget(self.ref_audios_edit)
        self.ref_audios_btn = QPushButton("选择音频")
        self.ref_audios_btn.setToolTip("选择本地音频文件，支持多选")
        ref_audios_row.addWidget(self.ref_audios_btn)
        multi_layout.addLayout(ref_audios_row)

        self.input_stack.addWidget(multi_widget)

        main_layout.addWidget(QLabel("媒体输入:"))
        main_layout.addWidget(self.input_stack)

        # ---- Prompt ----
        main_layout.addWidget(QLabel("提示词 (Prompt):"))
        self.prompt_edit = QTextEdit()
        self.prompt_edit.setPlaceholderText("描述视频内容，例如：女孩对着镜头说“茄子”，360度环绕运镜")
        self.prompt_edit.setMaximumHeight(80)
        main_layout.addWidget(self.prompt_edit)

        # ---- 通用选项 ----
        options_group = QGroupBox("视频参数")
        options_layout = QHBoxLayout(options_group)

        self.generate_audio_check = QCheckBox("生成音频")
        self.generate_audio_check.setChecked(True)
        options_layout.addWidget(self.generate_audio_check)

        options_layout.addWidget(QLabel("画幅比例:"))
        self.ratio_combo = QComboBox()
        self.ratio_combo.addItems(RATIO_CHOICES)
        self.ratio_combo.setCurrentText("adaptive")
        options_layout.addWidget(self.ratio_combo)

        options_layout.addWidget(QLabel("时长(秒):"))
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(1, 60)
        self.duration_spin.setValue(DEFAULT_DURATION)
        options_layout.addWidget(self.duration_spin)

        options_layout.addWidget(QLabel("分辨率:"))
        self.resolution_combo = QComboBox()
        self.resolution_combo.addItems(RESOLUTION_CHOICES)
        self.resolution_combo.setCurrentText("720p")
        options_layout.addWidget(self.resolution_combo)

        self.watermark_check = QCheckBox("水印")
        self.watermark_check.setChecked(False)
        options_layout.addWidget(self.watermark_check)

        main_layout.addWidget(options_group)

        # ---- 提交按钮与并发控制 ----
        submit_layout = QHBoxLayout()
        self.submit_btn = QPushButton("提交任务")
        self.submit_btn.setStyleSheet(
            "QPushButton { background-color: #4CAF50; color: white; font-weight: bold; padding: 6px 20px; }"
            "QPushButton:hover { background-color: #45a049; }"
        )
        submit_layout.addWidget(self.submit_btn)
        submit_layout.addStretch()
        submit_layout.addWidget(QLabel("最大并发数:"))
        self.concurrency_spin = QSpinBox()
        self.concurrency_spin.setRange(1, 10)
        self.concurrency_spin.setValue(MAX_CONCURRENT_TASKS)
        submit_layout.addWidget(self.concurrency_spin)
        self.clear_done_btn = QPushButton("清除已完成任务")
        submit_layout.addWidget(self.clear_done_btn)
        main_layout.addLayout(submit_layout)

        # ---- 任务表格 ----
        self.task_table = QTableWidget()
        self.task_table.setColumnCount(6)
        self.task_table.setHorizontalHeaderLabels(
            ["任务 ID", "模式", "状态", "进度", "结果", "创建时间"]
        )
        self.task_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.task_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.task_table.setColumnWidth(0, 120)
        self.task_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Interactive)
        self.task_table.setColumnWidth(4, 200)
        self.task_table.verticalHeader().setVisible(False)
        self.task_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.task_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.task_table.setMinimumHeight(300)
        main_layout.addWidget(self.task_table)

        # ---- 任务操作按钮 ----
        task_action_layout = QHBoxLayout()
        self.save_video_btn = QPushButton("保存视频到本地")
        self.save_video_btn.setToolTip("选择已完成的任务，将视频下载到本地")
        self.save_video_btn.setStyleSheet(
            "QPushButton { background-color: #2196F3; color: white; padding: 5px 15px; }"
            "QPushButton:hover { background-color: #1976D2; }"
            "QPushButton:disabled { background-color: #BDBDBD; }"
        )
        task_action_layout.addWidget(self.save_video_btn)
        task_action_layout.addStretch()
        main_layout.addLayout(task_action_layout)

        # 状态栏
        self.status_bar = self.statusBar()
        self.status_bar.showMessage("就绪")

    def _connect_signals(self):
        self.edit_credentials_btn.clicked.connect(self._open_credentials_dialog)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_index_changed)
        self.submit_btn.clicked.connect(self._on_submit)
        self.clear_done_btn.clicked.connect(self._clear_done_tasks)
        self.save_video_btn.clicked.connect(self._on_save_video)
        self.task_table.cellDoubleClicked.connect(self._on_row_double_clicked)
        self.concurrency_spin.valueChanged.connect(
            lambda val: setattr(self, "_max_concurrent", val)
        )

        # 文件选择按钮连接（只选择文件，不上传，提交时再上传）
        self.ff_image_btn.clicked.connect(lambda: self._select_local_file(
            self.ff_image_edit, "图片", "Images (*.png *.jpg *.jpeg *.gif *.webp)"
        ))
        self.flf_first_btn.clicked.connect(lambda: self._select_local_file(
            self.flf_first_edit, "图片", "Images (*.png *.jpg *.jpeg *.gif *.webp)"
        ))
        self.flf_last_btn.clicked.connect(lambda: self._select_local_file(
            self.flf_last_edit, "图片", "Images (*.png *.jpg *.jpeg *.gif *.webp)"
        ))
        self.ref_images_btn.clicked.connect(lambda: self._select_local_files(
            self.ref_images_edit, "图片", "Images (*.png *.jpg *.jpeg *.gif *.webp)"
        ))
        self.ref_videos_btn.clicked.connect(lambda: self._select_local_files(
            self.ref_videos_edit, "视频", "Videos (*.mp4 *.mov *.avi *.mkv)"
        ))
        self.ref_audios_btn.clicked.connect(lambda: self._select_local_files(
            self.ref_audios_edit, "音频", "Audio (*.mp3 *.wav *.m4a *.aac *.ogg)"
        ))

        self._on_mode_changed(self.mode_combo.currentData())

    def _on_mode_index_changed(self, index: int):
        """当下拉框索引改变时调用，获取当前数据的模式值。"""
        mode = self.mode_combo.currentData()
        self._on_mode_changed(mode)

    def _on_mode_changed(self, mode: str):
        """切换输入面板和默认模型。"""
        if mode in (MODE_FIRST_FRAME,):
            self.input_stack.setCurrentIndex(0)
            self.model_combo.setCurrentText("seed-2")
        elif mode in (MODE_FIRST_LAST_FRAME,):
            self.input_stack.setCurrentIndex(1)
            self.model_combo.setCurrentText("seed-2")
        else:
            self.input_stack.setCurrentIndex(2)
            self.model_combo.setCurrentText("seed-2-vision")

    def _mask_value(self, value: str, visible_tail: int = 4) -> str:
        value = value.strip()
        if not value:
            return "未设置"
        if len(value) <= visible_tail:
            return "*" * len(value)
        return f"{'*' * 6}{value[-visible_tail:]}"

    def _update_auth_status(self) -> None:
        api_status = "已设置" if self._api_key or os.environ.get("KK_API_KEY") else "未设置"
        asset_status = "已设置" if self._asset_token or os.environ.get("KK_ASSET_TOKEN") else "未设置"
        self.auth_status_label.setText(
            "API Key: {api} | Asset Token: {asset} | TOS Bucket: {bucket} | "
            "TOS AK: {ak} | TOS Endpoint/Region: {endpoint}/{region}".format(
                api=api_status,
                asset=asset_status,
                bucket=self._tos_bucket or DEFAULT_BUCKET,
                ak=self._mask_value(self._tos_access_key_id),
                endpoint=DEFAULT_ENDPOINT,
                region=DEFAULT_REGION,
            )
        )

    def _add_secret_row(
        self,
        layout: QGridLayout,
        row: int,
        label: str,
        value: str,
        placeholder: str,
    ) -> QLineEdit:
        edit = QLineEdit()
        edit.setEchoMode(QLineEdit.Password)
        edit.setPlaceholderText(placeholder)
        edit.setText(value)
        show_btn = QPushButton("显示")
        show_btn.setCheckable(True)
        show_btn.toggled.connect(
            lambda checked, target=edit: target.setEchoMode(
                QLineEdit.Normal if checked else QLineEdit.Password
            )
        )
        layout.addWidget(QLabel(label), row, 0)
        layout.addWidget(edit, row, 1)
        layout.addWidget(show_btn, row, 2)
        return edit

    def _open_credentials_dialog(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("修改鉴权信息")
        layout = QVBoxLayout(dialog)

        form_layout = QGridLayout()
        api_key_edit = self._add_secret_row(
            form_layout,
            0,
            "API Key:",
            self._api_key,
            "sk-... 或环境变量 KK_API_KEY",
        )
        asset_token_edit = self._add_secret_row(
            form_layout,
            1,
            "Asset Token:",
            self._asset_token,
            "素材库 Token 或环境变量 KK_ASSET_TOKEN",
        )

        form_layout.addWidget(QLabel("TOS Bucket:"), 2, 0)
        tos_bucket_edit = QLineEdit()
        tos_bucket_edit.setPlaceholderText("例如 fjzs001")
        tos_bucket_edit.setText(self._tos_bucket)
        form_layout.addWidget(tos_bucket_edit, 2, 1)

        tos_ak_edit = self._add_secret_row(
            form_layout,
            3,
            "TOS AccessKeyID:",
            self._tos_access_key_id,
            "TOS AccessKeyID",
        )
        tos_sk_edit = self._add_secret_row(
            form_layout,
            4,
            "TOS SecretAccessKey:",
            self._tos_secret_access_key,
            "TOS SecretAccessKey",
        )
        form_layout.setColumnStretch(1, 1)
        layout.addLayout(form_layout)

        hint = QLabel(f"TOS Endpoint/Region 使用默认值：{DEFAULT_ENDPOINT} / {DEFAULT_REGION}")
        layout.addWidget(hint)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() != QDialog.Accepted:
            return

        self._api_key = api_key_edit.text().strip()
        self._asset_token = asset_token_edit.text().strip()
        self._tos_bucket = tos_bucket_edit.text().strip() or DEFAULT_BUCKET
        self._tos_access_key_id = tos_ak_edit.text().strip()
        self._tos_secret_access_key = tos_sk_edit.text().strip()
        self._update_auth_status()
        self._save_settings()

    def _get_tos_config(self) -> TosUploadConfig:
        """获取 TOS 上传配置。"""
        return TosUploadConfig(
            bucket=self._tos_bucket.strip(),
            access_key_id=self._tos_access_key_id.strip(),
            secret_access_key=self._tos_secret_access_key.strip(),
            endpoint=DEFAULT_ENDPOINT,
            region=DEFAULT_REGION,
            expires=DEFAULT_EXPIRES,
        )

    def _is_local_file_path(self, path: str) -> bool:
        """判断是否是本地文件路径（非 URL）。"""
        if not path:
            return False
        path = path.strip()
        # 如果是 http/https 开头，不是本地文件
        if path.startswith(('http://', 'https://')):
            return False
        # 如果是 file:// 开头或者是存在的文件路径，是本地文件
        if path.startswith('file://'):
            return True
        # 检查是否是存在的本地文件
        return os.path.isfile(path)

    def _select_local_file(self, target_edit: QLineEdit, file_type_name: str, file_filter: str):
        """选择单个本地文件，将路径填入目标输入框（使用 file:// 前缀标记）。"""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            f"选择{file_type_name}文件",
            "",
            f"{file_type_name} ({file_filter});;All Files (*)"
        )
        if not file_path:
            return

        # 使用 file:// 前缀标记为本地文件路径
        target_edit.setText(f"file://{file_path}")
        self.status_bar.showMessage(f"已选择文件: {os.path.basename(file_path)}，将在提交时上传")

    def _select_local_files(self, target_edit: QLineEdit, file_type_name: str, file_filter: str):
        """选择多个本地文件，将路径追加到目标输入框（使用 file:// 前缀标记，逗号分隔）。"""
        file_paths, _ = QFileDialog.getOpenFileNames(
            self,
            f"选择{file_type_name}文件",
            "",
            f"{file_type_name} ({file_filter});;All Files (*)"
        )
        if not file_paths:
            return

        # 获取现有内容
        existing_text = target_edit.text().strip()
        entries = []
        if existing_text:
            entries = [item.strip() for item in existing_text.split(',') if item.strip()]

        # 添加新选择的本地文件路径（使用 file:// 前缀）
        for file_path in file_paths:
            entries.append(f"file://{file_path}")

        # 更新输入框（逗号分隔）
        target_edit.setText(', '.join(entries))
        self.status_bar.showMessage(f"已选择 {len(file_paths)} 个文件，将在提交时上传")

    def _upload_local_files_and_replace(self, entries: List[str]) -> Tuple[List[str], List[str]]:
        """上传本地文件并替换为 URL，返回 (成功后的 URL 列表, 错误信息列表)。"""
        config = self._get_tos_config()
        try:
            config.validate()
        except ValueError as e:
            return [], [str(e)]

        result_urls = []
        errors = []

        for entry in entries:
            entry = entry.strip()
            if not entry:
                continue

            # 如果不是本地文件标记，直接保留
            if not entry.startswith('file://'):
                result_urls.append(entry)
                continue

            # 提取本地文件路径
            file_path = entry[7:]  # 去掉 'file://' 前缀
            if not os.path.isfile(file_path):
                errors.append(f"文件不存在: {file_path}")
                continue

            self.status_bar.showMessage(f"正在上传到 TOS: {os.path.basename(file_path)}...")
            QApplication.processEvents()

            try:
                upload_result = upload_file_to_tos(file_path, config)
                result_urls.append(upload_result.signed_url)
            except Exception as e:
                errors.append(f"{os.path.basename(file_path)}: {format_tos_error(e)}")

        return result_urls, errors

    def _build_payload(self) -> Tuple[dict, str]:
        """根据当前界面内容构造 payload 和模式字符串，上传本地文件到 TOS。"""
        mode = self.mode_combo.currentData()
        prompt = self.prompt_edit.toPlainText().strip()
        if not prompt:
            raise ValueError("提示词不能为空")

        payload: dict = {
            "model": self.model_combo.currentText(),
            "prompt": prompt,
            "metadata": {
                "generate_audio": self.generate_audio_check.isChecked(),
                "ratio": self.ratio_combo.currentText(),
                "duration": self.duration_spin.value(),
                "resolution": self.resolution_combo.currentText(),
                "watermark": self.watermark_check.isChecked(),
            },
        }

        if mode == MODE_FIRST_FRAME:
            image_entry = self.ff_image_edit.text().strip()
            if not image_entry:
                raise ValueError("请填写首帧图片 URL 或选择本地文件")
            # 如果是本地文件，先上传
            if image_entry.startswith('file://'):
                urls, errors = self._upload_local_files_and_replace([image_entry])
                if errors:
                    raise ValueError(f"上传首帧图片失败: {errors[0]}")
                if not urls:
                    raise ValueError("上传首帧图片失败，未获取到 URL")
                image_entry = urls[0]
            payload["image"] = image_entry

        elif mode == MODE_FIRST_LAST_FRAME:
            first_entry = self.flf_first_edit.text().strip()
            last_entry = self.flf_last_edit.text().strip()
            if not first_entry or not last_entry:
                raise ValueError("首帧和尾帧都必须填写 URL 或选择本地文件")

            # 上传首帧（如果是本地文件）
            if first_entry.startswith('file://'):
                urls, errors = self._upload_local_files_and_replace([first_entry])
                if errors:
                    raise ValueError(f"上传首帧图片失败: {errors[0]}")
                if not urls:
                    raise ValueError("上传首帧图片失败，未获取到 URL")
                first_entry = urls[0]

            # 上传尾帧（如果是本地文件）
            if last_entry.startswith('file://'):
                urls, errors = self._upload_local_files_and_replace([last_entry])
                if errors:
                    raise ValueError(f"上传尾帧图片失败: {errors[0]}")
                if not urls:
                    raise ValueError("上传尾帧图片失败，未获取到 URL")
                last_entry = urls[0]

            payload["metadata"]["first_frame_image"] = first_entry
            payload["metadata"]["last_frame_image"] = last_entry

        else:  # multimodal / edit / extend
            # 从 QLineEdit 获取内容，按逗号分隔
            ref_image_entries = [
                item.strip()
                for item in self.ref_images_edit.text().split(',')
                if item.strip()
            ]
            ref_video_entries = [
                item.strip()
                for item in self.ref_videos_edit.text().split(',')
                if item.strip()
            ]
            ref_audio_entries = [
                item.strip()
                for item in self.ref_audios_edit.text().split(',')
                if item.strip()
            ]

            # 上传参考图片（如果有本地文件）
            if ref_image_entries:
                has_local = any(e.startswith('file://') for e in ref_image_entries)
                if has_local:
                    self.status_bar.showMessage("正在上传参考图片...")
                urls, errors = self._upload_local_files_and_replace(ref_image_entries)
                if errors:
                    raise ValueError(f"上传参考图片失败:\n" + "\n".join(errors))
                if urls:
                    payload["metadata"]["reference_images"] = urls

            # 上传参考视频（如果有本地文件）
            if ref_video_entries:
                has_local = any(e.startswith('file://') for e in ref_video_entries)
                if has_local:
                    self.status_bar.showMessage("正在上传参考视频...")
                urls, errors = self._upload_local_files_and_replace(ref_video_entries)
                if errors:
                    raise ValueError(f"上传参考视频失败:\n" + "\n".join(errors))
                if urls:
                    payload["metadata"]["reference_videos"] = urls

            # 上传参考音频（如果有本地文件）
            if ref_audio_entries:
                has_local = any(e.startswith('file://') for e in ref_audio_entries)
                if has_local:
                    self.status_bar.showMessage("正在上传参考音频...")
                urls, errors = self._upload_local_files_and_replace(ref_audio_entries)
                if errors:
                    raise ValueError(f"上传参考音频失败:\n" + "\n".join(errors))
                if urls:
                    payload["metadata"]["reference_audios"] = urls

        return payload, mode

    def _get_credentials(self) -> Tuple[str, str]:
        """获取 API Key 和 Asset Token，配置优先，其次环境变量。"""
        api_key = self._api_key.strip() or os.environ.get("KK_API_KEY", "")
        asset_token = self._asset_token.strip() or os.environ.get(
            "KK_ASSET_TOKEN", ""
        )
        if not api_key:
            raise ValueError("缺少 API Key（设置环境变量 KK_API_KEY 或在界面填写）")
        return api_key, asset_token

    @Slot()
    def _on_submit(self):
        try:
            payload, mode = self._build_payload()
            api_key, asset_token = self._get_credentials()
        except ValueError as e:
            QMessageBox.warning(self, "参数错误", str(e))
            return

        internal_id = f"task-{self._task_counter}"
        self._task_counter += 1
        now_str = time.strftime("%H:%M:%S")

        # 添加到任务表格
        row = self.task_table.rowCount()
        self.task_table.insertRow(row)
        self.task_table.setItem(row, 0, QTableWidgetItem(internal_id))  # 临时 ID
        self.task_table.setItem(row, 1, QTableWidgetItem(mode))
        self.task_table.setItem(row, 2, QTableWidgetItem("等待中"))
        self.task_table.setItem(row, 3, QTableWidgetItem(""))
        self.task_table.setItem(row, 4, QTableWidgetItem(""))
        self.task_table.setItem(row, 5, QTableWidgetItem(now_str))

        self._task_data[internal_id] = {
            "row": row,
            "real_task_id": None,
            "mode": mode,
        }

        # 加入等待队列
        self._wait_queue.append((internal_id, payload, mode))
        self._try_start_next()

    def _try_start_next(self):
        while (
            len(self._running_workers) < self._max_concurrent
            and self._wait_queue
        ):
            internal_id, payload, mode = self._wait_queue.pop(0)
            api_key, asset_token = self._get_credentials_silent()
            if not api_key:
                self._update_task_status(internal_id, "错误", {"detail": "缺少 API Key"})
                continue

            worker = TaskWorker(internal_id, payload, mode, api_key, asset_token)
            worker.signals.status_update.connect(self._on_status_update)
            worker.signals.task_id_obtained.connect(self._on_task_id_obtained)
            worker.signals.error.connect(self._on_task_error)
            worker.signals.finished.connect(self._on_worker_finished)
            self._running_workers[internal_id] = worker
            worker.start()
            self._update_status_bar()

    def _get_credentials_silent(self) -> Tuple[str, str]:
        try:
            return self._get_credentials()
        except ValueError:
            return "", ""

    @Slot(str, str, object)
    def _on_status_update(self, internal_id: str, status: str, extra: dict):
        """更新任务状态与进度。"""
        self._update_task_status(internal_id, status, extra)

    def _update_task_status(self, internal_id: str, status: str, extra: dict):
        if internal_id not in self._task_data:
            return
        row = self._task_data[internal_id]["row"]
        self.task_table.item(row, 2).setText(status)
        progress = extra.get("progress", "")
        if progress:
            self.task_table.item(row, 3).setText(str(progress))
        result_url = extra.get("result_url", "")
        if result_url:
            self.task_table.item(row, 4).setText(result_url)
        detail = extra.get("detail", "")
        if detail and status in ("错误", "失败"):
            # 保存完整错误详情供双击查看
            self._task_data[internal_id]["error_detail"] = str(detail)
            # 表格中只显示摘要（第一行或截断到 200 字符）
            summary = str(detail).split("\n")[0].strip()
            if len(summary) > 200:
                summary = summary[:200] + "…"
            item = self.task_table.item(row, 4)
            item.setText(summary)
            item.setToolTip("双击此行查看完整 API 调用响应详情")

    @Slot(str, str)
    def _on_task_id_obtained(self, internal_id: str, real_task_id: str):
        if internal_id in self._task_data:
            self._task_data[internal_id]["real_task_id"] = real_task_id
            row = self._task_data[internal_id]["row"]
            self.task_table.item(row, 0).setText(real_task_id)

    @Slot(str, str)
    def _on_task_error(self, internal_id: str, error_msg: str):
        self._update_task_status(internal_id, "错误", {"detail": error_msg})

    @Slot(int, int)
    def _on_row_double_clicked(self, row: int, col: int):
        # 通过任务 ID 列找到对应的 internal_id
        task_id_item = self.task_table.item(row, 0)
        if not task_id_item:
            return
        cell_text = task_id_item.text()
        # 反向查找 internal_id：可能是真实 task_id，也可能是 internal_id
        internal_id = None
        for iid, data in self._task_data.items():
            if data.get("real_task_id") == cell_text or iid == cell_text:
                internal_id = iid
                break
        if not internal_id or internal_id not in self._task_data:
            return
        error_detail = self._task_data[internal_id].get("error_detail", "")
        if not error_detail:
            return
        msg = QMessageBox(self)
        msg.setWindowTitle("API 调用响应详情")
        msg.setIcon(QMessageBox.Warning)
        msg.setText("任务运行失败，以下是详细的 API 调用响应：")
        msg.setDetailedText(error_detail)
        msg.setMinimumWidth(600)
        msg.exec()

    @Slot(str)
    def _on_worker_finished(self, internal_id: str):
        if internal_id in self._running_workers:
            del self._running_workers[internal_id]
        self._update_status_bar()
        self._try_start_next()

    def _clear_done_tasks(self):
        # 移除状态为“完成”或“失败”的行
        rows_to_remove = []
        for row in range(self.task_table.rowCount()):
            status_item = self.task_table.item(row, 2)
            if status_item and status_item.text() in ("完成", "失败", "错误", "轮询超时"):
                rows_to_remove.append(row)

        for row in reversed(rows_to_remove):
            # 清理 task_data
            internal_id = None
            for iid, data in self._task_data.items():
                if data["row"] == row:
                    internal_id = iid
                    break
            if internal_id:
                del self._task_data[internal_id]
            self.task_table.removeRow(row)

        # 行号变动，需要更新 task_data 中的 row 引用
        for i, (iid, data) in enumerate(self._task_data.items()):
            data["row"] = i

    def _on_save_video(self):
        """保存选中的任务视频到本地。"""
        # 获取选中的行
        selected_rows = self.task_table.selectionModel().selectedRows()
        if not selected_rows:
            QMessageBox.information(self, "提示", "请先选择要保存的任务")
            return

        # 只处理第一行选中的任务
        row = selected_rows[0].row()

        # 获取结果 URL
        result_item = self.task_table.item(row, 4)
        if not result_item or not result_item.text():
            QMessageBox.warning(self, "无法保存", "该任务没有可下载的视频链接")
            return

        video_url = result_item.text().strip()
        if not video_url.startswith(('http://', 'https://')):
            QMessageBox.warning(self, "无法保存", "视频链接无效")
            return

        # 获取任务信息用于默认文件名
        task_id = self.task_table.item(row, 0).text() if self.task_table.item(row, 0) else "video"
        mode = self.task_table.item(row, 1).text() if self.task_table.item(row, 1) else "unknown"

        # 生成默认文件名
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        default_filename = f"{mode}_{timestamp}.mp4"

        # 选择保存位置
        save_path, _ = QFileDialog.getSaveFileName(
            self,
            "保存视频",
            default_filename,
            "Video Files (*.mp4 *.mov *.avi);;All Files (*)"
        )
        if not save_path:
            return

        # 开始下载
        self.status_bar.showMessage(f"正在下载视频: {os.path.basename(save_path)}...")
        self.setEnabled(False)

        try:
            # 下载视频
            response = requests.get(video_url, stream=True, timeout=120)
            response.raise_for_status()

            # 获取文件大小
            total_size = int(response.headers.get('content-length', 0))
            downloaded = 0

            with open(save_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total_size > 0:
                            progress = int(downloaded / total_size * 100)
                            self.status_bar.showMessage(f"下载进度: {progress}%")
                            QApplication.processEvents()

            self.status_bar.showMessage(f"视频已保存: {save_path}")
            QMessageBox.information(self, "下载完成", f"视频已保存到:\n{save_path}")

        except requests.exceptions.RequestException as e:
            QMessageBox.critical(self, "下载失败", f"下载视频时出错:\n{format_requests_error(e, video_url)}")
            self.status_bar.showMessage("下载失败")
        except Exception as e:
            QMessageBox.critical(self, "保存失败", f"保存视频时出错:\n{str(e)}")
            self.status_bar.showMessage("保存失败")
        finally:
            self.setEnabled(True)

    def _update_status_bar(self):
        running = len(self._running_workers)
        waiting = len(self._wait_queue)
        self.status_bar.showMessage(
            f"运行中: {running} | 等待中: {waiting} | 最大并发: {self._max_concurrent}"
        )

    def closeEvent(self, event):
        # 保存设置
        self._save_settings()
        # 等待所有工作线程结束（可选）
        for worker in list(self._running_workers.values()):
            worker.quit()
            worker.wait(2000)
        super().closeEvent(event)

    def _save_settings(self):
        """保存界面配置到注册表/配置文件。"""
        # 保存认证信息
        self.settings.setValue("api_key", self._api_key)
        self.settings.setValue("asset_token", self._asset_token)
        self.settings.setValue("tos_bucket", self._tos_bucket)
        self.settings.setValue("tos_access_key_id", self._tos_access_key_id)
        self.settings.setValue("tos_secret_access_key", self._tos_secret_access_key)

        # 保存模式选择
        self.settings.setValue("mode_index", self.mode_combo.currentIndex())

        # 保存模型选择
        self.settings.setValue("model", self.model_combo.currentText())

        # 保存 first_frame 输入
        self.settings.setValue("ff_image", self.ff_image_edit.text())

        # 保存 first_last_frame 输入
        self.settings.setValue("flf_first", self.flf_first_edit.text())
        self.settings.setValue("flf_last", self.flf_last_edit.text())

        # 保存 multimodal 输入
        self.settings.setValue("ref_images", self.ref_images_edit.text())
        self.settings.setValue("ref_videos", self.ref_videos_edit.text())
        self.settings.setValue("ref_audios", self.ref_audios_edit.text())

        # 保存提示词
        self.settings.setValue("prompt", self.prompt_edit.toPlainText())

        # 保存视频参数
        self.settings.setValue("generate_audio", self.generate_audio_check.isChecked())
        self.settings.setValue("ratio", self.ratio_combo.currentText())
        self.settings.setValue("duration", self.duration_spin.value())
        self.settings.setValue("resolution", self.resolution_combo.currentText())
        self.settings.setValue("watermark", self.watermark_check.isChecked())
        self.settings.setValue("concurrency", self.concurrency_spin.value())

    def _load_settings(self):
        """从注册表/配置文件加载界面配置。"""
        # 加载认证信息
        self._api_key = self.settings.value("api_key", "")
        self._asset_token = self.settings.value("asset_token", "")
        self._tos_bucket = self.settings.value("tos_bucket", DEFAULT_BUCKET)
        self._tos_access_key_id = self.settings.value("tos_access_key_id", DEFAULT_ACCESS_KEY_ID)
        self._tos_secret_access_key = self.settings.value("tos_secret_access_key", DEFAULT_SECRET_ACCESS_KEY)
        self._update_auth_status()

        # 加载模式选择
        mode_index = int(self.settings.value("mode_index", 0))
        self.mode_combo.setCurrentIndex(mode_index)

        # 加载模型选择
        saved_model = self.settings.value("model", "seed-2")
        if saved_model in MODEL_CHOICES:
            self.model_combo.setCurrentText(saved_model)

        # 加载 first_frame 输入
        self.ff_image_edit.setText(self.settings.value("ff_image", ""))

        # 加载 first_last_frame 输入
        self.flf_first_edit.setText(self.settings.value("flf_first", ""))
        self.flf_last_edit.setText(self.settings.value("flf_last", ""))

        # 加载 multimodal 输入
        self.ref_images_edit.setText(self.settings.value("ref_images", ""))
        self.ref_videos_edit.setText(self.settings.value("ref_videos", ""))
        self.ref_audios_edit.setText(self.settings.value("ref_audios", ""))

        # 加载提示词
        self.prompt_edit.setPlainText(self.settings.value("prompt", ""))

        # 加载视频参数
        self.generate_audio_check.setChecked(
            self.settings.value("generate_audio", True) in (True, "true", "True", "1")
        )
        saved_ratio = self.settings.value("ratio", "adaptive")
        if saved_ratio in RATIO_CHOICES:
            self.ratio_combo.setCurrentText(saved_ratio)
        self.duration_spin.setValue(int(self.settings.value("duration", DEFAULT_DURATION)))
        saved_resolution = self.settings.value("resolution", "720p")
        if saved_resolution in RESOLUTION_CHOICES:
            self.resolution_combo.setCurrentText(saved_resolution)
        self.watermark_check.setChecked(
            self.settings.value("watermark", False) in (True, "true", "True", "1")
        )
        self.concurrency_spin.setValue(int(self.settings.value("concurrency", MAX_CONCURRENT_TASKS)))


# ---------- 入口 ----------
if __name__ == "__main__":
    import os

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
