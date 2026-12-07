"""Cấu hình chỉ đọc trên máy chủ; không nhận khóa từ trình duyệt hoặc session_state."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

DEFAULT_QWEN_MODEL = "qwen/qwen3.8-27b"
QWEN_PRIORITY_CHAIN = (
    DEFAULT_QWEN_MODEL,
    "qwen/qwen3-32b",
)

DEFAULT_MODEL = "gemini-3.5-flash-lite"
MODEL_PRIORITY_CHAIN = (
    DEFAULT_MODEL,
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
)
# Chuyển các cấu hình cũ sang Flash-Lite để luôn khởi đầu từ model ưu tiên 1 của nhánh Gemini.
# Secrets hiện có không cần nhập lại khóa, kể cả khi còn lưu Gemini 3.8 Flash.
MODEL_MIGRATIONS = {
    "gemini-2.5-flash": DEFAULT_MODEL,
    "gemini-3.8-flash": DEFAULT_MODEL,
}


def resolve_qwen_model_name(value: str) -> str:
    name = value.strip()
    return name or DEFAULT_QWEN_MODEL


def resolve_model_name(value: str) -> str:
    name = value.strip()
    if name.lower().startswith("models/"):
        name = name[len("models/"):].strip()
    return MODEL_MIGRATIONS.get(name.lower(), name) or DEFAULT_MODEL


@dataclass(frozen=True)
class ServerSettings:
    api_key: str = field(default="", repr=False)
    model: str = DEFAULT_MODEL
    groq_api_key: str = field(default="", repr=False)
    groq_model: str = DEFAULT_QWEN_MODEL

    @property
    def has_api_key(self) -> bool:
        return bool(self.groq_api_key.strip() or self.api_key.strip())


def load_server_settings(env_file: Path, cloud_secrets: Mapping[str, Any] | None = None) -> ServerSettings:
    """Đọc lại cấu hình chủ ứng dụng sau mỗi rerun, giữ được qua phiên học/restart.

    .env được ưu tiên, sau đó là biến môi trường và Streamlit Secrets.
    Chỉ đọc tên cấu hình cần dùng; lỗi đọc Secrets không được lộ ra giao diện.
    """
    try:
        local_config = dotenv_values(env_file, encoding="utf-8-sig")
    except (OSError, UnicodeError):
        local_config = {}

    def clean(value: Any) -> str:
        return value.strip() if isinstance(value, str) else ""

    def from_cloud(name: str) -> str:
        if cloud_secrets is None:
            return ""
        try:
            return clean(cloud_secrets.get(name))
        except Exception:
            # st.secrets có thể chưa có file hoặc TOML chưa hợp lệ. Không trả lỗi
            # phân tích thô vì lỗi có thể chứa một phần giá trị bí mật.
            return ""

    def setting(*names: str) -> str:
        for getter in (local_config.get, os.getenv, from_cloud):
            for name in names:
                value = clean(getter(name))
                if value:
                    return value
        return ""

    return ServerSettings(
        api_key=setting("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        model=resolve_model_name(setting("GEMINI_MODEL")),
        groq_api_key=setting("GROQ_API_KEY"),
        groq_model=resolve_qwen_model_name(setting("GROQ_MODEL")),
    )
