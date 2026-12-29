"""配置读取：环境变量优先，其次 .env 文件。

两份 ``.env`` 都读，都不覆盖已有的环境变量：

1. 项目根目录的 ``.env`` —— 仓库开发时用；
2. ``~/.config/chatsift/.env`` —— 全局安装后用的用户级配置，保证在任何目录
   运行 ``sift`` 都能找到 Obsidian 库。

两种布局：

- 新布局：``SIFT_HOME=<项目地址>``，知识库固定在 ``$SIFT_HOME/chatsift-knowledge``；
- 旧布局：``SIFT_VAULT=<Obsidian 库根>``，数据直接摊在库根下（兼容用）。
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# 本文件位于 src/chatsift/，上溯两级即项目根；全局安装后这里指向 site-packages 之外，没有 .env 也无妨
_PROJECT_ROOT = Path(__file__).resolve().parents[2]

# 项目地址下固定的知识库目录名（不单独配置）
KB_DIRNAME = "chatsift-knowledge"
SIFT_HOME_ENV = "SIFT_HOME"
SIFT_KB_ENV = "SIFT_KB_DIR"
SIFT_VAULT_ENV = "SIFT_VAULT"
SIFT_WIKI_ENV = "SIFT_WIKI_DIR"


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


def home_path() -> Path | None:
    """项目地址（``SIFT_HOME``），没设置返回 None。

    知识库固定在其下 ``chatsift-knowledge/``，所以配置里只需要这一项。
    """
    raw = os.getenv(SIFT_HOME_ENV)
    if not raw or not raw.strip():
        return None
    return Path(raw).expanduser()


def knowledge_mode() -> bool:
    """是否使用新布局（``SIFT_HOME`` / ``SIFT_KB_DIR`` 任一存在）。"""
    return bool(home_path() or os.getenv(SIFT_KB_ENV, "").strip())


def vault_path() -> Path:
    """数据根（知识库根）。

    - ``SIFT_KB_DIR`` 显式指定知识库目录（高级用法）；
    - ``SIFT_HOME/chatsift-knowledge``；
    - 旧配置回退到 ``SIFT_VAULT``，整库就是数据根。
    """
    kb = os.getenv(SIFT_KB_ENV)
    if kb and kb.strip():
        return Path(kb).expanduser()
    home = home_path()
    if home is not None:
        return home / KB_DIRNAME
    raw = os.getenv(SIFT_VAULT_ENV)
    if not raw:
        raise SystemExit(
            f"先设置 {SIFT_HOME_ENV}（项目地址，可写入 {user_config_path()}），"
            f"或运行 sift init --home <目录>"
        )
    return Path(raw).expanduser()


def _env_files() -> tuple[Path, ...]:
    """按优先级排列的 .env（先项目后用户，先到的不被覆盖）。"""
    return (_PROJECT_ROOT / ".env", user_config_path())


def _env_origin(key: str) -> str:
    """某个键是从哪儿来的：环境变量 / 某个 .env / 未设置。

    只能靠「文件里有没有这个键、值是否相同」来判断，因为 ``load_dotenv``
    会把文件内容也塞进 ``os.environ``。
    """
    raw = os.getenv(key)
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
            name, _, value = line.strip().partition("=")
            if name != key:
                continue
            value = value.strip().strip('"').strip("'")
            if value == raw:
                return str(path)
    return "环境变量"


def vault_origin() -> str:
    """当前数据根配置的来源（``SIFT_HOME`` 优先）。"""
    key = SIFT_HOME_ENV if home_path() else SIFT_VAULT_ENV
    return _env_origin(key)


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

    rendered = "\n".join(lines).rstrip("\n") + "\n"
    import os as _os
    import tempfile

    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{config_file.name}.", dir=config_file.parent
        )
        tmp_path = Path(tmp_name)
        with _os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(rendered)
        tmp_path.chmod(0o600)
        _os.replace(tmp_path, config_file)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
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


def set_home_path(path: str | Path) -> Path:
    """把 ``SIFT_HOME`` 写进用户级 .env，并移除旧的 ``SIFT_VAULT``。

    换成新布局后 ``SIFT_VAULT`` 只会误导（``SIFT_HOME`` 优先），所以一并清掉；
    旧数据由 ``sift init --migrate`` 搬进知识库。
    """
    target = Path(path).expanduser().resolve()
    return update_env({"SIFT_HOME": str(target)}, remove=("SIFT_VAULT",))


# 交互式图谱（sift wiki serve / 交互界面「打开 Wiki 图谱」）的默认端口
WEB_PORT_ENV = "SIFT_WEB_PORT"
WEB_PORT_DEFAULT = 8766

# 图谱服务只在本机用，端口被占用时 create_server 会往后找 PORT_SPAN 个
PORT_MIN = 1
PORT_MAX = 65535


def web_port() -> int:
    """图谱网页端口：读 ``SIFT_WEB_PORT``，没配或非法就回退 8766。"""
    raw = os.getenv(WEB_PORT_ENV, "").strip()
    if not raw:
        return WEB_PORT_DEFAULT
    try:
        port = int(raw)
    except ValueError:
        return WEB_PORT_DEFAULT
    return port if PORT_MIN <= port <= PORT_MAX else WEB_PORT_DEFAULT


def web_port_origin() -> str:
    """端口配置从哪儿来：环境变量 / 某个 .env / 未设置。"""
    return _env_origin(WEB_PORT_ENV)


def set_web_port(port: int) -> Path:
    """保存图谱网页端口到用户级 .env；非法端口直接拒绝。"""
    try:
        value = int(port)
    except (TypeError, ValueError) as exc:
        raise ValueError("端口必须是整数") from exc
    if not PORT_MIN <= value <= PORT_MAX:
        raise ValueError(f"端口要在 {PORT_MIN}–{PORT_MAX} 之间")
    return update_env({WEB_PORT_ENV: str(value)})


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


# MCP ``sift_search`` 可选的默认筛选偏好（scope / limit）。
MCP_SEARCH_SCOPE_ENV = "SIFT_MCP_SEARCH_SCOPE"
MCP_SEARCH_LIMIT_ENV = "SIFT_MCP_SEARCH_LIMIT"
MCP_SEARCH_DEFAULT_SCOPE = "all"
MCP_SEARCH_DEFAULT_LIMIT = 8
MCP_SEARCH_SCOPES = ("wiki", "daily", "all")
MCP_SEARCH_LIMIT_MIN = 1
MCP_SEARCH_LIMIT_MAX = 50


def mcp_search_default_scope() -> str:
    """MCP 搜索默认范围；未配置 / 非法值回退 ``all``。"""
    raw = os.getenv(MCP_SEARCH_SCOPE_ENV, "").strip().lower()
    return raw if raw in MCP_SEARCH_SCOPES else MCP_SEARCH_DEFAULT_SCOPE


def mcp_search_default_limit() -> int:
    """MCP 搜索默认条数；未配置 / 非法值回退 8，范围 1–50。"""
    raw = os.getenv(MCP_SEARCH_LIMIT_ENV, "").strip()
    if not raw:
        return MCP_SEARCH_DEFAULT_LIMIT
    try:
        value = int(raw)
    except ValueError:
        return MCP_SEARCH_DEFAULT_LIMIT
    if MCP_SEARCH_LIMIT_MIN <= value <= MCP_SEARCH_LIMIT_MAX:
        return value
    return MCP_SEARCH_DEFAULT_LIMIT


def mcp_search_defaults_origin() -> dict[str, str]:
    """默认 scope / limit 的来源（环境变量 / .env / 未设置），供 CLI 展示。"""
    return {
        MCP_SEARCH_SCOPE_ENV: _env_origin(MCP_SEARCH_SCOPE_ENV),
        MCP_SEARCH_LIMIT_ENV: _env_origin(MCP_SEARCH_LIMIT_ENV),
    }


def set_mcp_search_defaults(
    *,
    scope: str | None = None,
    limit: int | None = None,
    clear: bool = False,
) -> Path:
    """保存 MCP 搜索默认 scope / limit 到用户级 .env（写前备份）。

    ``clear=True`` 删除这两个键，回退内置默认（scope=all、limit=8）；
    未提供任何修改项时直接返回配置文件路径、不写盘。
    """
    if clear:
        return update_env(remove=(MCP_SEARCH_SCOPE_ENV, MCP_SEARCH_LIMIT_ENV))
    values: dict[str, str] = {}
    if scope is not None:
        normalized = str(scope).strip().lower()
        if normalized not in MCP_SEARCH_SCOPES:
            raise ValueError(
                f"MCP 搜索默认 scope 只能是 {' / '.join(MCP_SEARCH_SCOPES)}"
            )
        values[MCP_SEARCH_SCOPE_ENV] = normalized
    if limit is not None:
        try:
            number = int(limit)
        except (TypeError, ValueError) as exc:
            raise ValueError("MCP 搜索默认 limit 必须是整数") from exc
        if isinstance(limit, bool) or not (
            MCP_SEARCH_LIMIT_MIN <= number <= MCP_SEARCH_LIMIT_MAX
        ):
            raise ValueError(
                f"MCP 搜索默认 limit 需在 {MCP_SEARCH_LIMIT_MIN}–{MCP_SEARCH_LIMIT_MAX} 之间"
            )
        values[MCP_SEARCH_LIMIT_ENV] = str(number)
    if not values:
        return user_config_path()
    return update_env(values)


def schedule_config_path() -> Path:
    """定时任务配置文件的路径：与用户级 .env 同目录的 schedule.json。"""
    return user_config_path().parent / "schedule.json"


def exclusions_config_path() -> Path:
    """本地会话排除规则路径：与用户级 .env 同目录的 exclusions.json。"""
    return user_config_path().parent / "exclusions.json"


def exclusions_state_path() -> Path:
    """本地会话排除最近跳过统计：与用户级 .env 同目录的 exclusions-state.json。"""
    return user_config_path().parent / "exclusions-state.json"


def hook_status_path() -> Path:
    """hook 最近触发与跳过原因记录：与用户级 .env 同目录的 hook-status.json。"""
    return user_config_path().parent / "hook-status.json"


def schedule_log_path() -> Path:
    """定时任务运行日志：launchd / cron 都往这里追加。"""
    return user_config_path().parent / "logs" / "schedule.log"


def schedule_state_path() -> Path:
    """定时任务执行记录（按目标日期保存成功/失败原因/补偿时间）。"""
    return user_config_path().parent / "schedule-state.json"


def schedule_last_run_path() -> Path:
    """最近一次定时任务执行摘要（只保留最新一份，权限 0600）。"""
    return user_config_path().parent / "schedule-last-run.json"


def operation_lock_path() -> Path:
    """公共数据操作锁：同一配置下所有调模型 / 写盘入口共用一把锁。

    位于用户配置目录，不写知识库；锁文件只作 flock 载体，残留空文件无害。
    """
    return user_config_path().parent / "chatsift-operation.lock"


def schedule_lock_path() -> Path:
    """定时任务执行锁：兼容旧接口，统一指向公共操作锁。"""
    return operation_lock_path()
