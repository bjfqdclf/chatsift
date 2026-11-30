import os
from pathlib import Path

from dotenv import load_dotenv

# 加载项目根目录的 .env（若存在）。本文件位于 src/chatsift/，上溯两级即项目根。
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_PROJECT_ROOT / ".env")


def vault_path() -> Path:
    """Obsidian 笔记输出库，由环境变量 SIFT_VAULT 指定。

    例如：export SIFT_VAULT="/Users/xxx/Library/Mobile Documents/iCloud~md~obsidian/Documents/chatsift"
    """
    raw = os.getenv("SIFT_VAULT")
    if not raw:
        raise SystemExit("先设置 SIFT_VAULT 指向你的 Obsidian 库路径")
    return Path(raw).expanduser()
