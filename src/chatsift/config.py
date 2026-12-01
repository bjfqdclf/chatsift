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


def _env_files() -> tuple[Path, ...]:
    """按优先级排列的 .env（先项目后用户，先到的不被覆盖）。"""
    return (_PROJECT_ROOT / ".env", user_config_path())


def vault_origin() -> str:
    """``SIFT_VAULT`` 是从哪儿来的：环境变量 / 某个 .env / 未设置。

    只能靠「文件里有没有这个键、值是否相同」来判断，因为 ``load_dotenv``
    会把文件内容也塞进 ``os.environ``。
    """
    raw = os.getenv("SIFT_VAULT")
    if not raw:
        return "未设置"

    for path in _env_files():
        if not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            key, _, value = line.strip().partition("=")
            if key != "SIFT_VAULT":
                continue
            value = value.strip().strip('"').strip("'")
            if value == raw:
                return str(path)
    return "环境变量"


def _backup_config(path: Path, keep: int = 20) -> Path | None:
    """改配置前先备份到同目录的 .codex-backups/，只留最近 keep 份。"""
    if not path.is_file():
        return None
    import shutil
    from datetime import datetime as _dt

    folder = path.parent / ".codex-backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{path.name}.{_dt.now():%Y%m%d-%H%M%S}"
    shutil.copy2(path, target)
    for old in sorted(folder.glob(f"{path.name}.*"))[:-keep]:
        try:
            old.unlink()
        except OSError:
            pass
    return target


def set_vault_path(path: str | Path) -> Path:
    """把 ``SIFT_VAULT`` 写进用户级 .env，返回配置文件路径。

    保留文件里的其他行，只替换/追加这一条；写之前备份。写完顺手更新当前
    进程的 ``os.environ``，于是同一进程里后续操作立即生效。
    """
    target = Path(path).expanduser().resolve()
    config_file = user_config_path()
    config_file.parent.mkdir(parents=True, exist_ok=True)
    _backup_config(config_file)

    lines = config_file.read_text(encoding="utf-8").splitlines() if config_file.is_file() else []
    rendered = f'SIFT_VAULT="{target}"'
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if stripped.partition("=")[0].strip() == "SIFT_VAULT":
            lines[index] = rendered
            break
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(rendered)

    config_file.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
    try:
        config_file.chmod(0o600)
    except OSError:
        pass
    os.environ["SIFT_VAULT"] = str(target)
    return config_file
