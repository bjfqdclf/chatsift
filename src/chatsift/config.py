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


def _render_env(key: str, value: str) -> str:
    """渲染一行 ``KEY="值"``，转义引号与反斜杠，避免值里的符号破坏 .env。"""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'{key}="{escaped}"'


def update_env(values: dict[str, str] | None = None, *, remove: tuple[str, ...] = ()) -> Path:
    """按需增删改用户级 .env 里的键，返回配置文件路径。

    保留文件里的其他行与注释，已有键原地替换（顺序不变），缺的键追加到末尾；
    ``remove`` 里的键整行删掉。写之前备份、写完权限 0600，并同步 ``os.environ``，
    于是同一进程里后续读取立即生效。
    """
    config_file = user_config_path()
    if not (values or remove) or (not config_file.is_file() and not values):
        # 没有要写的值（例如对空配置执行 clear）：不必凭空造一个空文件
        return config_file
    config_file.parent.mkdir(parents=True, exist_ok=True)
    _backup_config(config_file)

    pending = dict(values or {})
    dropped = set(remove)
    lines: list[str] = []
    if config_file.is_file():
        for line in config_file.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                lines.append(line)
                continue
            key = stripped.partition("=")[0].strip()
            if key in dropped:
                continue
            if key in pending:
                lines.append(_render_env(key, pending.pop(key)))
                continue
            lines.append(line)

    if pending:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend(_render_env(key, value) for key, value in pending.items())

    config_file.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
    try:
        config_file.chmod(0o600)
    except OSError:
        pass

    for key in dropped:
        os.environ.pop(key, None)
    for key, value in (values or {}).items():
        os.environ[key] = value
    return config_file


def set_vault_path(path: str | Path) -> Path:
    """把 ``SIFT_VAULT`` 写进用户级 .env，返回配置文件路径。

    保留文件里的其他行，只替换/追加这一条；写之前备份。写完顺手更新当前
    进程的 ``os.environ``，于是同一进程里后续操作立即生效。
    """
    target = Path(path).expanduser().resolve()
    return update_env({"SIFT_VAULT": str(target)})


# OpenAI 兼容接口的三项配置：地址 / Key / 模型。
API_BASE_URL_ENV = "SIFT_API_BASE_URL"
API_KEY_ENV = "SIFT_API_KEY"
API_MODEL_ENV = "SIFT_API_MODEL"


def set_api_config(base_url: str, api_key: str, model: str) -> Path:
    """保存 OpenAI 兼容接口配置（写进用户级 .env，Key 只有本人可读）。"""
    return update_env(
        {
            API_BASE_URL_ENV: base_url.strip(),
            API_KEY_ENV: api_key.strip(),
            API_MODEL_ENV: model.strip(),
        }
    )


def clear_api_config() -> Path:
    """删掉三项接口配置（其他键与注释都保留）。"""
    return update_env(remove=(API_BASE_URL_ENV, API_KEY_ENV, API_MODEL_ENV))
