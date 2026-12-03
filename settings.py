"""Cấu hình chỉ đọc trên máy chủ; không nhận khóa từ trình duyệt hoặc session_state."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

DEFAULT_MODEL = "gemini-2.5-flash"


@dataclass(frozen=True)
class ServerSettings:
    api_key: str = field(default="", repr=False)
    model: str = DEFAULT_MODEL


def load_server_settings(env_file: Path, cloud_secrets: Mapping[str, Any] | None = None) -> ServerSettings:
    """Đọc lại cấu hình chủ ứng dụng sau mỗi rerun, giữ được qua phiên học/restart.

    .env được ưu tiên, sau đó là biến môi trường và Streamlit Secrets.
    Chỉ đọc tên cấu hình cần dùng; lỗi đọc Secrets không được lộ ra giao diện.
    """
    try:
        local_config = dotenv_values(env_file)
    except (OSError, UnicodeError):
        local_config = {}

    def clean(value: Any) -> str:
        return value.strip() if isinstance(value, str) else ""

    def setting(name: str) -> str:
        value = clean(local_config.get(name)) or clean(os.getenv(name))
        if value or cloud_secrets is None:
            return value
        try:
            return clean(cloud_secrets.get(name))
        except Exception:
            # st.secrets có thể chưa có file hoặc TOML chưa hợp lệ. Không trả lỗi
            # phân tích thô vì lỗi có thể chứa một phần giá trị bí mật.
            return ""

    return ServerSettings(
        api_key=setting("GEMINI_API_KEY") or setting("GOOGLE_API_KEY"),
        model=setting("GEMINI_MODEL") or DEFAULT_MODEL,
    )
