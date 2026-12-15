"""定时任务：按设定时间自动跑总结流水线（总结来源 → 汇总 → 编译 Wiki）。

配置存在用户级 ``schedule.json``（与 ``~/.config/chatsift/.env`` 同目录），
真正触发交给操作系统的调度器：

* macOS：``~/Library/LaunchAgents/ai.flkj.chatsift.schedule.plist``（launchd）
* Linux：当前用户 crontab 里的一段托管块（``# >>> chatsift-schedule >>>``）

到点后系统调用 ``sift schedule run``；该命令按配置重新计算目标日期：
``today`` 取当天，``yesterday`` 取前一天（均为 Asia/Shanghai）。

这个模块里只放纯逻辑与少量文件 / 子进程操作，命令行、交互界面和桌面端
都复用它，避免把时间解析和调度器细节散落到各处。
"""

from __future__ import annotations

import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from chatsift import compile as wiki_compile, digest, summarize
from chatsift.config import (
    _backup_config,
    schedule_config_path,
    schedule_log_path,
)
from chatsift.vault import day_dir

TZ_NAME = "Asia/Shanghai"
TZ = ZoneInfo(TZ_NAME)

# launchd 的 Label，同时用作 plist 文件名；与 app bundle id 保持同一前缀
LABEL = "ai.flkj.chatsift.schedule"

# crontab 托管块标记：只改自己这一段，不碰用户其他定时任务
CRON_BEGIN = "# >>> chatsift-schedule >>>"
CRON_END = "# <<< chatsift-schedule <<<"

TARGET_TODAY = "today"
TARGET_YESTERDAY = "yesterday"
TARGETS = (TARGET_TODAY, TARGET_YESTERDAY)
TARGET_LABELS = {
    TARGET_TODAY: "当天执行（总结今天）",
    TARGET_YESTERDAY: "当天时间执行前一天的总结（总结昨天）",
}
TARGET_SHORT = {TARGET_TODAY: "今天", TARGET_YESTERDAY: "昨天"}

DEFAULT_TIME = "23:30"
DEFAULT_SOURCE_ORDER = ("claude", "codex", "opencode", "gemini")

# 写进 launchd / cron 环境里的 SIFT_* 键：shell 里显式导出的覆盖值要带上，
# 否则定时任务读不到（例如用户没写进 .env，只 export 了 SIFT_HOME）
_ENV_PASSTHROUGH = (
    "SIFT_HOME",
    "SIFT_KB_DIR",
    "SIFT_VAULT",
    "SIFT_WIKI_DIR",
    "XDG_CONFIG_HOME",
)


class ScheduleError(RuntimeError):
    """定时任务配置、安装或执行失败。"""


# ---------------------------------------------------------------- 基础校验


def parse_time(value: str) -> tuple[int, int]:
    """把 ``HH:MM`` 解析成 ``(hour, minute)``；格式不对抛 ``ValueError``。"""
    raw = str(value).strip()
    parts = raw.split(":")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        raise ValueError(f"时间格式应为 HH:MM（24 小时制），收到：{value}")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"时间超出范围：{value}（00:00–23:59）")
    return hour, minute


def normalize_time(value: str) -> str:
    """规范成两位的 ``HH:MM``。"""
    hour, minute = parse_time(value)
    return f"{hour:02d}:{minute:02d}"


def normalize_sources(value: str | Iterable[str]) -> tuple[str, ...]:
    """把 ``claude,codex`` 或列表规范化成固定顺序、去重后的来源元组。"""
    if isinstance(value, str):
        raw = value.split(",")
    else:
        raw = list(value)
    picked = {str(chunk).strip().lower() for chunk in raw if str(chunk).strip()}
    if not picked:
        raise ValueError("至少选择一个总结来源")
    unknown = sorted(picked - set(summarize.AGENTS))
    if unknown:
        valid = " / ".join(DEFAULT_SOURCE_ORDER)
        raise ValueError(f"不认识的来源：{', '.join(unknown)}（可选：{valid}）")
    return tuple(key for key in DEFAULT_SOURCE_ORDER if key in picked)


def default_sources() -> tuple[str, ...]:
    """本机检测到的 agent；一个都没有时退回 claude，和 ``sift summarize`` 一致。"""
    ready = summarize.available_agents()
    return tuple(ready) if ready else ("claude",)


@dataclass(frozen=True)
class Schedule:
    """一份定时任务配置。"""

    time: str
    target: str = TARGET_TODAY
    sources: tuple[str, ...] = ()
    model: str = ""
    pipeline: bool = True
    enabled: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "time", normalize_time(self.time))
        if self.target not in TARGETS:
            raise ValueError(f"target 只能是 {' / '.join(TARGETS)}，收到：{self.target}")
        chosen = self.sources if self.sources else default_sources()
        object.__setattr__(self, "sources", normalize_sources(chosen))
        object.__setattr__(self, "model", (self.model or "").strip())

    def to_dict(self) -> dict:
        return {
            "version": 1,
            "time": self.time,
            "target": self.target,
            "sources": list(self.sources),
            "model": self.model,
            "pipeline": self.pipeline,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Schedule:
        if not isinstance(data, dict):
            raise ValueError("配置应为 JSON 对象")
        raw_time = data.get("time")
        if not isinstance(raw_time, str) or not raw_time.strip():
            raise ValueError("配置缺少 time")
        target = data.get("target", TARGET_TODAY)
        if target not in TARGETS:
            raise ValueError(f"target 只能是 {' / '.join(TARGETS)}，收到：{target}")
        raw_sources = data.get("sources")
        if isinstance(raw_sources, str):
            sources = normalize_sources(raw_sources)
        elif isinstance(raw_sources, list) and raw_sources:
            sources = normalize_sources(raw_sources)
        else:
            sources = ()
        model = data.get("model") if isinstance(data.get("model"), str) else ""
        pipeline = data.get("pipeline", True)
        enabled = data.get("enabled", True)
        return cls(
            time=normalize_time(raw_time),
            target=target,
            sources=sources,
            model=model or "",
            pipeline=bool(pipeline),
            enabled=bool(enabled),
        )


# ---------------------------------------------------------------- 配置读写


def load_schedule(path: Path | None = None) -> Schedule | None:
    """读取定时任务配置；没配过返回 ``None``，文件损坏抛 ``ScheduleError``。"""
    target = Path(path) if path is not None else schedule_config_path()
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ScheduleError(f"读取定时任务配置失败：{target}（{exc}）") from exc
    try:
        return Schedule.from_dict(data)
    except ValueError as exc:
        raise ScheduleError(f"定时任务配置无效：{target}（{exc}）") from exc


def save_schedule(schedule: Schedule, path: Path | None = None) -> Path:
    """写入定时任务配置；改前备份到同目录 ``.codex-backups/``。"""
    target = Path(path) if path is not None else schedule_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    _backup_config(target)
    target.write_text(
        json.dumps(schedule.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return target


def delete_schedule_config(path: Path | None = None) -> bool:
    """删除配置文件（先备份）；本来不存在返回 False。"""
    target = Path(path) if path is not None else schedule_config_path()
    if not target.is_file():
        return False
    _backup_config(target)
    target.unlink()
    return True


# ---------------------------------------------------------------- 日期与下一次执行


def _shanghai(now: datetime | None = None) -> datetime:
    """统一到 Asia/Shanghai；naive 时间按上海时区理解。"""
    if now is None:
        return datetime.now(TZ)
    if now.tzinfo is None:
        return now.replace(tzinfo=TZ)
    return now.astimezone(TZ)


def resolve_target(target: str, now: datetime | None = None) -> date:
    """按 target 规则算出这次要总结哪一天。"""
    moment = _shanghai(now)
    if target == TARGET_TODAY:
        return moment.date()
    if target == TARGET_YESTERDAY:
        return moment.date() - timedelta(days=1)
    raise ValueError(f"未知的 target：{target}")


def next_run(schedule: Schedule, now: datetime | None = None) -> datetime:
    """下一次触发的上海本地时间（严格晚于 ``now``）。"""
    moment = _shanghai(now)
    hour, minute = parse_time(schedule.time)
    candidate = moment.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= moment:
        candidate += timedelta(days=1)
    return candidate


def next_target(schedule: Schedule, now: datetime | None = None) -> date:
    """下一次触发时会总结哪一天。"""
    return resolve_target(schedule.target, now=next_run(schedule, now))


# ---------------------------------------------------------------- 调度器落点与命令


def platform_name() -> str:
    if sys.platform == "darwin":
        return "launchd"
    if sys.platform.startswith("linux"):
        return "cron"
    return sys.platform


def launch_agents_dir() -> Path:
    return Path.home() / "Library" / "LaunchAgents"


def plist_path() -> Path:
    return launch_agents_dir() / f"{LABEL}.plist"


def scheduler_path() -> str:
    if sys.platform == "darwin":
        return str(plist_path())
    if sys.platform.startswith("linux"):
        return "crontab"
    return ""


def sift_command() -> list[str]:
    """解析出启动 ``sift`` 的命令前缀（launchd / cron 都按它写）。"""
    exe = shutil.which("sift")
    if exe:
        return [exe]
    root = Path(__file__).resolve().parents[2]
    venv_sift = root / ".venv" / "bin" / "sift"
    if venv_sift.is_file():
        return [str(venv_sift)]
    return [sys.executable, "-m", "chatsift"]


def job_path_env(raw_path: str | None = None) -> str:
    """定时任务子进程的 PATH：保留当前 PATH，再补常见的本机安装目录。"""
    source = os.getenv("PATH", "") if raw_path is None else raw_path
    parts: list[str] = []
    for item in source.split(":"):
        if item and item not in parts:
            parts.append(item)
    extras = (
        str(Path.home() / ".local" / "bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    )
    for item in extras:
        if item not in parts:
            parts.append(item)
    return ":".join(parts)


def _job_environment(env_path: str | None = None) -> dict[str, str]:
    env = {"PATH": job_path_env(env_path)}
    for key in _ENV_PASSTHROUGH:
        value = os.getenv(key)
        if value:
            env[key] = value
    return env


def launchd_payload(
    schedule: Schedule,
    *,
    program_arguments: Sequence[str] | None = None,
    log_path: Path | str | None = None,
    env_path: str | None = None,
) -> dict:
    """生成 launchd plist 的数据结构（纯函数，方便测试）。"""
    hour, minute = parse_time(schedule.time)
    args = list(program_arguments or [*sift_command(), "schedule", "run"])
    log = str(log_path if log_path is not None else schedule_log_path())
    return {
        "Label": LABEL,
        "ProgramArguments": args,
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
        "RunAtLoad": False,
        "WorkingDirectory": str(Path.home()),
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "EnvironmentVariables": _job_environment(env_path),
    }


def render_launchd_plist(
    schedule: Schedule,
    *,
    program_arguments: Sequence[str] | None = None,
    log_path: Path | str | None = None,
    env_path: str | None = None,
) -> str:
    payload = launchd_payload(
        schedule,
        program_arguments=program_arguments,
        log_path=log_path,
        env_path=env_path,
    )
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=False).decode("utf-8")


def cron_line(
    schedule: Schedule,
    *,
    program_arguments: Sequence[str] | None = None,
    log_path: Path | str | None = None,
    env_path: str | None = None,
) -> str:
    """生成 crontab 里的一行命令。"""
    hour, minute = parse_time(schedule.time)
    args = list(program_arguments or [*sift_command(), "schedule", "run"])
    command = " ".join(shlex.quote(part) for part in args)
    log = shlex.quote(str(log_path if log_path is not None else schedule_log_path()))
    path = shlex.quote(job_path_env(env_path))
    return f"{minute} {hour} * * * PATH={path} {command} >> {log} 2>&1"


def merge_crontab(existing: str, entry: str | None) -> str:
    """在现有 crontab 文本里替换（或移除）chatsift 托管块，其他行原样保留。"""
    kept: list[str] = []
    inside = False
    for raw in existing.splitlines():
        stripped = raw.strip()
        if stripped == CRON_BEGIN:
            inside = True
            continue
        if inside:
            if stripped == CRON_END:
                inside = False
            continue
        kept.append(raw)
    while kept and not kept[-1].strip():
        kept.pop()
    if entry:
        if kept:
            kept.append("")
        kept.extend([CRON_BEGIN, entry, CRON_END])
    return "\n".join(kept) + ("\n" if kept else "")


# ---------------------------------------------------------------- 安装 / 移除


@dataclass
class InstallResult:
    """一次安装 / 移除的结果。"""

    backend: str
    path: str
    changed: bool
    content: str = ""
    dry_run: bool = False
    messages: list[str] = field(default_factory=list)


def _run_command(runner, args: Sequence[str], **kwargs):
    try:
        return runner(list(args), **kwargs)
    except OSError as exc:
        raise ScheduleError(f"无法运行 {args[0]}：{exc}") from exc


def _install_launchd(
    schedule: Schedule, *, dry_run: bool, runner
) -> InstallResult:
    path = plist_path()
    content = render_launchd_plist(schedule)
    old = path.read_text(encoding="utf-8") if path.is_file() else None
    changed = old != content
    if dry_run:
        return InstallResult("launchd", str(path), changed, content, True)

    log = schedule_log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        _backup_config(path)
        path.write_text(content, encoding="utf-8")

    uid = os.getuid()
    # 先卸载旧定义（没装过会返回非 0，忽略），再按新 plist 注册
    _run_command(
        runner,
        ["launchctl", "bootout", f"gui/{uid}/{LABEL}"],
        capture_output=True,
        text=True,
    )
    result = _run_command(
        runner,
        ["launchctl", "bootstrap", f"gui/{uid}", str(path)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        fallback = _run_command(
            runner, ["launchctl", "load", "-w", str(path)], capture_output=True, text=True
        )
        if fallback.returncode != 0:
            detail = (result.stderr or fallback.stderr or "").strip()
            raise ScheduleError(f"注册 launchd 定时任务失败：{detail or 'launchctl 返回非零'}")
    return InstallResult(
        "launchd",
        str(path),
        changed,
        content,
        False,
        [f"launchd 已加载：{path}"],
    )


def _read_crontab(runner) -> str:
    result = _run_command(runner, ["crontab", "-l"], capture_output=True, text=True)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").lower()
        if "no crontab" in detail:
            return ""
        raise ScheduleError(f"读取 crontab 失败：{(result.stderr or '').strip()}")
    return result.stdout or ""


def _install_cron(schedule: Schedule, *, dry_run: bool, runner) -> InstallResult:
    entry = cron_line(schedule)
    existing = _read_crontab(runner) if not dry_run else ""
    content = merge_crontab(existing, entry)
    if dry_run:
        return InstallResult("cron", "crontab", True, entry, True)
    log = schedule_log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    if content != existing:
        result = _run_command(
            runner, ["crontab", "-"], input=content, capture_output=True, text=True
        )
        if result.returncode != 0:
            raise ScheduleError(f"写入 crontab 失败：{(result.stderr or '').strip()}")
    return InstallResult(
        "cron", "crontab", content != existing, entry, False, ["crontab 已更新"]
    )


def install(
    schedule: Schedule,
    *,
    dry_run: bool = False,
    runner=None,
) -> InstallResult:
    """把定时任务注册到系统调度器（覆盖旧定义）。"""
    runner = runner or subprocess.run
    if sys.platform == "darwin":
        return _install_launchd(schedule, dry_run=dry_run, runner=runner)
    if sys.platform.startswith("linux"):
        return _install_cron(schedule, dry_run=dry_run, runner=runner)
    raise ScheduleError(
        f"当前系统（{sys.platform}）暂不支持定时任务：只支持 macOS（launchd）与 Linux（cron）"
    )


def _uninstall_launchd(*, dry_run: bool, runner) -> bool:
    path = plist_path()
    existed = path.is_file()
    if dry_run:
        return existed
    uid = os.getuid()
    _run_command(
        runner,
        ["launchctl", "bootout", f"gui/{uid}/{LABEL}"],
        capture_output=True,
        text=True,
    )
    if existed:
        _backup_config(path)
        path.unlink()
    return existed


def _uninstall_cron(*, dry_run: bool, runner) -> bool:
    existing = _read_crontab(runner)
    content = merge_crontab(existing, None)
    changed = content != existing
    if dry_run or not changed:
        return changed
    result = _run_command(
        runner, ["crontab", "-"], input=content, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise ScheduleError(f"写入 crontab 失败：{(result.stderr or '').strip()}")
    return True


def uninstall(*, dry_run: bool = False, runner=None) -> bool:
    """从系统调度器移除定时任务（保留 schedule.json）。返回是否真的有改动。"""
    runner = runner or subprocess.run
    if sys.platform == "darwin":
        return _uninstall_launchd(dry_run=dry_run, runner=runner)
    if sys.platform.startswith("linux"):
        return _uninstall_cron(dry_run=dry_run, runner=runner)
    raise ScheduleError(
        f"当前系统（{sys.platform}）暂不支持定时任务：只支持 macOS（launchd）与 Linux（cron）"
    )


def is_installed() -> bool:
    """系统调度器里是否已有 chatsift 定时任务（只读，不执行写操作）。"""
    if sys.platform == "darwin":
        return plist_path().is_file()
    if sys.platform.startswith("linux"):
        try:
            result = subprocess.run(
                ["crontab", "-l"], capture_output=True, text=True, check=False
            )
        except OSError:
            return False
        return CRON_BEGIN in (result.stdout or "")
    return False


# ---------------------------------------------------------------- 状态与计划


def format_schedule(schedule: Schedule) -> list[str]:
    """把一份配置压成几行中文说明（CLI / TUI / 体检共用）。"""
    steps = "总结 → 汇总 → 编译 Wiki" if schedule.pipeline else "仅总结，不汇总 / 编译"
    return [
        f"执行时间：每天 {schedule.time}（{TZ_NAME}）",
        f"总结日期：{TARGET_LABELS[schedule.target]}",
        f"总结来源：{'、'.join(schedule.sources)}",
        f"运行步骤：{steps}",
    ]


def status_payload(now: datetime | None = None) -> dict:
    """给 CLI ``--json`` 与桌面端用的完整状态。"""
    payload: dict = {
        "configured": False,
        "enabled": False,
        "installed": False,
        "platform": platform_name(),
        "scheduler_path": scheduler_path(),
        "log_path": str(schedule_log_path()),
        "config_path": str(schedule_config_path()),
        "timezone": TZ_NAME,
    }
    try:
        schedule = load_schedule()
    except ScheduleError as exc:
        payload["error"] = str(exc)
        return payload
    try:
        installed = is_installed()
    except Exception:  # noqa: BLE001 - 状态查询失败不该把整个命令打挂
        installed = False
    payload["installed"] = installed
    if schedule is None:
        return payload

    next_at = next_run(schedule, now)
    payload.update(
        {
            "configured": True,
            "enabled": schedule.enabled,
            "time": schedule.time,
            "target": schedule.target,
            "target_label": TARGET_LABELS[schedule.target],
            "sources": list(schedule.sources),
            "model": schedule.model,
            "pipeline": schedule.pipeline,
            "next_run": next_at.isoformat(timespec="minutes"),
            "next_target": resolve_target(schedule.target, next_at).isoformat(),
        }
    )
    return payload


def plan_commands(schedule: Schedule, day: date) -> list[list[str]]:
    """这次定时任务会依次执行的等价 sift 命令（展示 / dry-run 用）。"""
    iso = day.isoformat()
    commands: list[list[str]] = []
    for source in schedule.sources:
        cmd = ["sift", "summarize", "--source", source, "--date", iso]
        if schedule.model:
            cmd += ["--model", schedule.model]
        commands.append(cmd)
    if schedule.pipeline:
        commands.append(["sift", "digest", "--date", iso])
        commands.append(["sift", "compile", "--date", iso])
    return commands


# ---------------------------------------------------------------- 执行一次


@dataclass
class RunResult:
    """定时任务一次执行的结果。"""

    day: date
    target: str
    sources: dict[str, str] = field(default_factory=dict)
    digest_status: str = "skipped"
    compile_status: str = "skipped"
    errors: list[str] = field(default_factory=list)
    planned: list[list[str]] = field(default_factory=list)
    exit_code: int = 0
    dry_run: bool = False


def _has_notes(day: date) -> bool:
    try:
        folder = day_dir(day)
    except SystemExit:
        return False
    return folder.is_dir() and any(folder.glob("*.md"))


def _error_text(exc: BaseException) -> str:
    if isinstance(exc, SystemExit):
        return str(exc.code) if exc.code is not None else "退出"
    return str(exc)


def run_scheduled(
    schedule: Schedule,
    *,
    day: date | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
    emit: Callable[[str], None] | None = None,
) -> RunResult:
    """按配置执行一次：逐个来源总结，再（可选）汇总、编译。

    ``day`` 显式给定时忽略 ``now`` / ``target`` 规则（调试或手动补跑用）。
    单个来源为空或失败不会中断其他来源；汇总或编译失败则以非零退出码结束。
    """
    out = emit or print
    target = day if day is not None else resolve_target(schedule.target, now)
    moment = _shanghai(now)
    result = RunResult(
        day=target,
        target=schedule.target,
        planned=plan_commands(schedule, target),
        dry_run=dry_run,
    )
    out(
        f"[{moment:%Y-%m-%d %H:%M:%S}] 定时总结 {target.isoformat()}"
        f"（{TARGET_LABELS[schedule.target]}）"
    )
    if dry_run:
        for command in result.planned:
            out("  " + shlex.join(command))
        return result

    for source in schedule.sources:
        out(f"→ 总结 {source} · {target.isoformat()}")
        try:
            summary = summarize.summarize(
                source,
                target,
                model=schedule.model or None,
                on_stage=lambda message: out(f"  {message}"),
            )
        except summarize.EmptySourceError as exc:
            result.sources[source] = "empty"
            out(f"  跳过：{exc}")
        except (summarize.SummarizeError, SystemExit) as exc:
            result.sources[source] = "failed"
            detail = _error_text(exc)
            result.errors.append(f"{source}: {detail}")
            out(f"  失败：{detail}")
        except Exception as exc:  # noqa: BLE001 - 单个来源异常不拖垮整次定时任务
            result.sources[source] = "failed"
            detail = f"{type(exc).__name__}: {exc}"
            result.errors.append(f"{source}: {detail}")
            out(f"  失败：{detail}")
        else:
            result.sources[source] = "ok"
            out(f"  已写入：{summary.path}")

    if not schedule.pipeline:
        result.exit_code = 1 if any(v == "failed" for v in result.sources.values()) else 0
        out("完成（仅总结）" if result.exit_code == 0 else "结束：有来源失败")
        return result

    usable = any(v == "ok" for v in result.sources.values()) or _has_notes(target)
    if not usable:
        out("跳过汇总与编译：没有可用的来源总结。")
        result.exit_code = (
            1
            if result.sources and all(v == "failed" for v in result.sources.values())
            else 0
        )
        out("完成" if result.exit_code == 0 else "结束：所有来源都失败")
        return result

    out("→ 汇总当日总结")
    try:
        digest_result = digest.digest(target, on_stage=lambda message: out(f"  {message}"))
    except (digest.DigestError, SystemExit) as exc:
        result.digest_status = "failed"
        detail = _error_text(exc)
        result.errors.append(f"digest: {detail}")
        out(f"  失败：{detail}")
    except Exception as exc:  # noqa: BLE001
        result.digest_status = "failed"
        detail = f"{type(exc).__name__}: {exc}"
        result.errors.append(f"digest: {detail}")
        out(f"  失败：{detail}")
    else:
        if digest_result.skipped:
            result.digest_status = "skipped"
            out("  没有变化，跳过（沿用已有汇总）")
        else:
            result.digest_status = "ok"
            out(f"  汇总：{digest_result.wiki_path}")

    if result.digest_status == "failed":
        result.exit_code = 1
        out("结束：汇总失败，编译未执行")
        return result

    out("→ 编译 Wiki")
    try:
        compiled = wiki_compile.compile_wiki(
            target, on_stage=lambda message: out(f"  {message}")
        )
    except (wiki_compile.CompileError, SystemExit) as exc:
        result.compile_status = "failed"
        detail = _error_text(exc)
        result.errors.append(f"compile: {detail}")
        out(f"  失败：{detail}")
    except Exception as exc:  # noqa: BLE001
        result.compile_status = "failed"
        detail = f"{type(exc).__name__}: {exc}"
        result.errors.append(f"compile: {detail}")
        out(f"  失败：{detail}")
    else:
        if compiled.skipped:
            result.compile_status = "skipped"
            out("  没有变化，跳过")
        elif not compiled.pages:
            result.compile_status = "empty"
            out("  没有需要沉淀的页面")
        else:
            result.compile_status = "ok"
            out(f"  页面：{len(compiled.pages)}")

    if any(v == "failed" for v in result.sources.values()) or result.compile_status == "failed":
        result.exit_code = 1
    out("完成" if result.exit_code == 0 else "结束：有失败项")
    return result


def trim_log(path: Path | None = None, max_bytes: int = 512 * 1024) -> None:
    """日志太大时只留后一半，避免 launchd 重定向的日志无限增长。"""
    target = Path(path) if path is not None else schedule_log_path()
    try:
        if target.stat().st_size <= max_bytes:
            return
        kept = target.read_bytes()[-(max_bytes // 2) :]
        newline = kept.find(b"\n")
        if 0 <= newline < len(kept) - 1:
            kept = kept[newline + 1 :]
        target.write_bytes(kept)
    except OSError:
        pass


def enable(schedule: Schedule, *, dry_run: bool = False, runner=None) -> InstallResult:
    """启用并安装调度；配置里的 enabled 由调用方保存。"""
    return install(replace(schedule, enabled=True), dry_run=dry_run, runner=runner)
