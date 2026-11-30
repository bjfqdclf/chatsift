"""写 Obsidian 笔记：把 agent 生成的当日总结写入 Daily/。唯一写笔记的地方。"""

from datetime import date
from pathlib import Path

from chatsift.config import vault_path

DAILY_DIR = "Daily"


def daily_dir() -> Path:
    """Obsidian 库里的 Daily/ 目录。"""
    return vault_path() / DAILY_DIR


def write_daily_summary(target: date, source: str, markdown: str) -> Path:
    """把某来源某天的总结写入 ``Daily/YYYY-MM-DD-<source>.md``。

    同一来源同一天重复总结时覆盖写入（后写的生效）。
    返回写入的文件路径。
    """
    daily = daily_dir()
    daily.mkdir(parents=True, exist_ok=True)
    path = daily / f"{target.isoformat()}-{source}.md"
    path.write_text(markdown.rstrip() + "\n", encoding="utf-8")
    return path
