"""ChatSift 包入口与版本号。"""

from __future__ import annotations

import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def package_version() -> str:
    """返回项目版本号；未安装时回退到源码目录的 pyproject.toml。"""
    try:
        return version("chatsift")
    except PackageNotFoundError:
        pass
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    try:
        with pyproject.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return "0.0.0+dev"
    return str(data.get("project", {}).get("version") or "0.0.0+dev")
