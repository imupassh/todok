"""Environment-backed application settings."""

import os

from dotenv import load_dotenv

load_dotenv()


def get_setting(name: str, default: str | None = None) -> str | None:
    return os.getenv(name, default)


def get_required_setting(name: str) -> str:
    value = get_setting(name)
    if not value:
        raise RuntimeError(f"{name} 환경변수가 설정되지 않았습니다.")
    return value


def is_development() -> bool:
    return get_setting("APP_ENV", "development") == "development"
