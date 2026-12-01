"""配置读取：环境变量优先，其次 .env 文件。

两份 ``.env`` 都读，都不覆盖已有的环境变量：

1. 项目根目录的 ``.env`` —— 仓库开发时用；
2. ``~/.config/chatsift/.env`` —— 全局安装后用的用户级配置，保证在任何目录
   运行 ``sift`` 都能找到 Obsidian 库。
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# 本文件位于 src/chatsift/，上溯两级即项目根；全局安装后这里指向 site-packages 之外，没有 .env 也无妨
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def user_config_path() -> Path:
    """用户级配置文件路径，遵循 XDG 约定。"""
    base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "chatsift" / ".env"


def _load_config_files() -> list[Path]:
    """按优先级加载 .env，返回实际存在的文件（先项目后用户，先到的不被覆盖）。"""
    loaded: list[Path] = []
    for path in (_PROJECT_ROOT / ".env", user_config_path()):
        if path.is_file():
            load_dotenv(path)
            loaded.append(path)
    return loaded


_LOADED_FILES = _load_config_files()


def loaded_files() -> list[Path]:
    """实际被读取的配置文件，供 doctor / 排错使用。"""
    return list(_LOADED_FILES)


def vault_path() -> Path:
    """Obsidian 笔记输出库，由环境变量 SIFT_VAULT 指定。

    例如：export SIFT_VAULT="/Users/xxx/Library/Mobile Documents/iCloud~md~obsidian/Documents/chatsift"
    """
    raw = os.getenv("SIFT_VAULT")
    if not raw:
        raise SystemExit(
            f"先设置 SIFT_VAULT 指向你的 Obsidian 库路径（可写入 {user_config_path()}）"
        )
    return Path(raw).expanduser()
