"""立即总结：把某天的对话交给一个新会话跑完，边跑边报进度。

与 hook 链路的区别：

* **hook 链路**（日常）：agent 自己总结，``sift hook`` 只落盘，不读会话文件。
* **立即总结**（这里）：用户主动要求，需要先读会话文件凑素材，再起一个
  ``claude -p`` / ``codex exec`` 子进程把素材总结成笔记。

子进程的 stdout/stderr 各起一个线程抽干，避免管道写满导致死锁；同时按固定
间隔回调进度（已用时 + 已收到的字符数），交互界面靠它画转圈动画。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from chatsift import collect, exclusions, secrets_guard
from chatsift.hook import INTERNAL_RUN_ENV, is_summary, normalize_summary
from chatsift.skills import render_body
from chatsift.vault import data_root, note_path, save_daily_summary

DEFAULT_SKILL = "sift-daily-summary"
DEFAULT_TIMEOUT = 900.0  # 15 分钟；中文长素材实测 3~6 分钟

# 进度回调：(已用秒数, 已收到字符数)
ProgressFn = "callable[[float, int], None]"


@dataclass(frozen=True)
class Agent:
    """一个可被 sift 驱动的 agent 命令行。"""

    key: str
    label: str
    executable: str
    default_model: str | None = None
    model_env: str = ""
    stdin_prompt: bool = True

    def model(self, override: str | None = None) -> str | None:
        if override:
            return override
        if self.model_env and os.getenv(self.model_env):
            return os.getenv(self.model_env)
        return self.default_model


AGENTS: dict[str, Agent] = {
    "claude": Agent(
        key="claude",
        label="Claude Code",
        executable="claude",
        default_model="sonnet",
        model_env="SIFT_CLAUDE_MODEL",
    ),
    "codex": Agent(
        key="codex",
        label="Codex",
        executable="codex",
        default_model=None,  # 交给 ~/.codex/config.toml
        model_env="SIFT_CODEX_MODEL",
    ),
    "opencode": Agent(
        key="opencode",
        label="OpenCode",
        executable="opencode",
        default_model=None,  # 交给 opencode 自己的配置
        model_env="SIFT_OPENCODE_MODEL",
        stdin_prompt=False,  # 提示词作为位置参数
    ),
    "gemini": Agent(
        key="gemini",
        label="Gemini CLI",
        executable="gemini",
        default_model=None,  # 交给 gemini 自己的配置
        model_env="SIFT_GEMINI_MODEL",
        stdin_prompt=False,  # 提示词作为 -p 的参数
    ),
    "antigravity": Agent(
        key="antigravity",
        label="Antigravity",
        executable="agy",
        default_model=None,  # 交给 Antigravity 自己的配置
        model_env="SIFT_ANTIGRAVITY_MODEL",
        stdin_prompt=False,  # 提示词作为 -p 的参数
    ),
}


# 常见安装目录：Finder / launchd 启动的进程 PATH 往往很短，只看 PATH 会漏掉
# npm 全局、opencode、uv / bun / volta 等装进用户目录的命令。
_EXTRA_BIN_DIRS = (
    "~/.npm-global/bin",
    "~/.opencode/bin",
    "~/.local/bin",
    "~/.bun/bin",
    "~/.volta/bin",
    "~/.cargo/bin",
    "/opt/homebrew/bin",
    "/usr/local/bin",
)


def _extra_bin_dirs() -> list[Path]:
    dirs = [Path(path).expanduser() for path in _EXTRA_BIN_DIRS]
    nvm = Path.home() / ".nvm" / "versions" / "node"
    if nvm.is_dir():
        dirs.extend(sorted(nvm.glob("*/bin"), reverse=True))
    return [folder for folder in dirs if folder.is_dir()]


def resolve_executable(name: str) -> str | None:
    """解析 agent 可执行文件：先看 PATH，再补查常见安装目录。"""
    found = shutil.which(name)
    if found:
        return found
    if os.sep in name:
        return None
    for folder in _extra_bin_dirs():
        candidate = folder / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _child_env(executable: str | None = None) -> dict[str, str]:
    """给子进程的 PATH 补上实参目录与常见安装目录（兼容 `#!/usr/bin/env node`）。"""
    env = os.environ.copy()
    parts = [item for item in env.get("PATH", "").split(":") if item]
    extras: list[str] = []
    if executable and os.sep in executable:
        parent = str(Path(executable).parent)
        if parent:
            extras.append(parent)
    extras.extend(str(folder) for folder in _extra_bin_dirs())
    for item in extras:
        if item not in parts:
            parts.append(item)
    env["PATH"] = ":".join(parts)
    return env


class SummarizeError(RuntimeError):
    """总结失败（缺素材、agent 不可用、输出不是总结等）。"""


class EmptySourceError(SummarizeError):
    """当天该来源没有任何对话记录——不是失败，流水线里按「空」跳过即可。"""


class SummarizeConflictError(SummarizeError):
    """生成期间目标每日笔记发生变化：暂停写入，避免覆盖用户修改。"""

    def __init__(self, conflicts: list[str] | str, message: str | None = None) -> None:
        self.conflicts = [conflicts] if isinstance(conflicts, str) else list(conflicts)
        if message is None:
            details = "\n".join(f"- {item}" for item in self.conflicts)
            message = (
                "生成期间目标每日笔记发生变化，已暂停写入，避免覆盖你的修改：\n"
                f"{details}\n"
                "如果确认要覆盖，请重新运行并加 --force。"
            )
        super().__init__(message)


def _read_note_snapshot(path: Path) -> tuple[str, str | None]:
    """读取目标每日笔记快照：不存在 / 可读内容 / 不可读。"""
    try:
        return "file", path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return "missing", None
    except (OSError, UnicodeError):
        return "unreadable", None


def _note_display_path(path: Path) -> str:
    """冲突文案里展示相对数据根的路径（如 ``Daily/2026-12-22/claude.md``）。"""
    try:
        return str(path.relative_to(data_root()))
    except (ValueError, SystemExit):
        return str(path)


def _note_conflicts(path: Path, before: tuple[str, str | None]) -> list[str]:
    """重新读取目标笔记并与生成前快照比较，返回冲突描述列表。"""
    before_status, before_text = before
    after_status, after_text = _read_note_snapshot(path)
    label = _note_display_path(path)
    if before_status == "unreadable" or after_status == "unreadable":
        return [f"{label}（读取失败）"]
    if before_status == "missing" and after_status == "file":
        return [f"{label}（同名新建）"]
    if before_status == "file" and after_status == "missing":
        return [f"{label}（已删除）"]
    if before_status == "file" and after_status == "file" and before_text != after_text:
        return [f"{label}（已修改）"]
    return []


@dataclass
class RunResult:
    """一次子进程执行的结果。"""

    text: str
    returncode: int
    stderr: str
    elapsed: float
    chars_streamed: int = 0
    _transcript: list[str] = field(default_factory=list)


def agent_available(source: str) -> bool:
    agent = AGENTS.get(source)
    return bool(agent and resolve_executable(agent.executable))


def available_agents() -> list[str]:
    return [key for key in AGENTS if agent_available(key)]


def build_command(
    source: str,
    *,
    model: str | None = None,
    last_message_file: Path | None = None,
    prompt: str | None = None,
    workdir: Path | None = None,
) -> list[str]:
    """拼出子进程命令。

    ``claude`` / ``codex`` 从 stdin 读提示词；``opencode`` / ``gemini`` /
    ``antigravity`` 只接受位置参数，所以 ``prompt`` 会直接进命令行（素材上限
    100k 字符，远低于 ARG_MAX）。
    """
    agent = AGENTS.get(source)
    if not agent:
        raise SummarizeError(f"未知来源：{source}")

    exe = resolve_executable(agent.executable) or agent.executable
    chosen = agent.model(model)

    if source == "claude":
        cmd = [exe, "-p"]
        if chosen:
            cmd += ["--model", chosen]
        return cmd

    if source == "codex":
        cmd = [
            exe,
            "exec",
            "--ephemeral",  # 不落自己的会话文件，免得被下次总结重复读到
            "--skip-git-repo-check",
            "-s",
            "read-only",
            "--color",
            "never",
        ]
        if chosen:
            cmd += ["-m", chosen]
        if last_message_file:
            cmd += ["-o", str(last_message_file)]
        cmd.append("-")  # 从 stdin 读提示词
        return cmd

    if source == "opencode":
        cmd = [
            exe,
            "run",
            "--format",
            "json",  # 逐行 JSON 事件，便于只取 text part
            "--agent",
            "plan",  # 只读，避免总结时改文件
            "--title",
            collect.OPENCODE_INTERNAL_TITLE,
        ]
        if workdir:
            cmd += ["--dir", str(workdir)]
        if chosen:
            cmd += ["-m", chosen]
        cmd.append(prompt or "")
        return cmd

    if source == "gemini":
        cmd = [
            exe,
            "-p",
            # 末尾加标记，下次采集时据此跳过 sift 自己的总结会话（Gemini headless 会落盘）
            f"{prompt or ''}\n\n{collect.GEMINI_INTERNAL_MARKER}",
            "--output-format",
            "json",
            "--approval-mode",
            "plan",  # 只读
            "--skip-trust",  # 不弹工作区信任确认
        ]
        if chosen:
            cmd += ["-m", chosen]
        return cmd

    # antigravity（agy）：print 模式会落盘会话，同样用末尾标记识别 sift 自己的总结会话
    cmd = [
        exe,
        "-p",
        f"{prompt or ''}\n\n{collect.ANTIGRAVITY_INTERNAL_MARKER}",
        "--output-format",
        "json",
        "--mode",
        "plan",  # 只读
    ]
    if chosen:
        cmd += ["--model", chosen]
    return cmd


def _drain(stream, sink: list[str], counter: list[int]) -> None:
    """把管道抽干并计数；sink 只在最后一并拼回，避免频繁加锁。"""
    try:
        for chunk in iter(stream.readline, ""):
            sink.append(chunk)
            counter[0] += len(chunk)
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass


def _short(text: str, limit: int = 600) -> str:
    text = text.strip()
    return text if len(text) <= limit else f"{text[:limit]}…"


def final_text(source: str, text: str) -> str:
    """从 agent 的原始 stdout 里取最终回复。

    * ``opencode --format json``：逐行事件，拼 ``type=text`` 的 part。
    * ``gemini --output-format json`` / ``agy --output-format json``：单个对象，取 ``response``。
    * 其余（claude / codex）：stdout 本身就是回复，或走 last-message 文件。
    """
    raw = text.strip()
    if not raw:
        return raw

    if source == "opencode":
        parts: list[str] = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict) or event.get("type") != "text":
                continue
            part = event.get("part")
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "".join(parts).strip() or raw

    if source in ("gemini", "antigravity"):
        label = "Gemini" if source == "gemini" else "Antigravity"
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return raw
        if isinstance(payload, dict):
            response = payload.get("response")
            if isinstance(response, str) and response.strip():
                return response.strip()
            error = payload.get("error")
            if isinstance(error, dict) and isinstance(error.get("message"), str):
                raise SummarizeError(f"{label} 返回错误：{error['message']}")
            if isinstance(error, str) and error.strip():
                raise SummarizeError(f"{label} 返回错误：{error.strip()}")
            if source == "antigravity":
                status = payload.get("status")
                if isinstance(status, str) and status and status.upper() != "SUCCESS":
                    raise SummarizeError(f"Antigravity 返回状态：{status}")
                if isinstance(response, str):
                    return response.strip()
        return raw

    return raw


def _exec(
    agent: Agent,
    source: str,
    prompt: str,
    *,
    model: str | None,
    on_progress: ProgressFn | None,
    timeout: float,
    poll: float,
    workdir: Path,
) -> RunResult:
    """在 ``workdir`` 里真正跑一次子进程。"""
    last_message = workdir / "last-message.md" if source == "codex" else None
    cmd = build_command(
        source, model=model, last_message_file=last_message, prompt=prompt, workdir=workdir
    )

    started = time.monotonic()
    out: list[str] = []
    err: list[str] = []
    counter = [0]

    child_env = _child_env(cmd[0])
    # 标记这是 sift 自己起的总结子进程：agent 的 Stop hook 继承后会跳过写盘，
    # 否则 hook 会抢在 summarize 写盘前把同一份总结写进目标笔记，触发冲突保护。
    child_env[INTERNAL_RUN_ENV] = "1"

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(workdir),
            env=child_env,
        )
    except OSError as exc:
        raise SummarizeError(f"启动 {agent.label} 失败：{exc}") from exc

    readers = [
        threading.Thread(target=_drain, args=(proc.stdout, out, counter), daemon=True),
        threading.Thread(target=_drain, args=(proc.stderr, err, counter), daemon=True),
    ]
    for thread in readers:
        thread.start()

    def feed() -> None:
        try:
            assert proc.stdin is not None
            if agent.stdin_prompt:
                proc.stdin.write(prompt)
            proc.stdin.close()
        except (OSError, ValueError):
            pass

    writer = threading.Thread(target=feed, daemon=True)
    writer.start()

    timed_out = False
    try:
        while proc.poll() is None:
            elapsed = time.monotonic() - started
            if on_progress:
                on_progress(elapsed, counter[0])
            if timeout and elapsed > timeout:
                timed_out = True
                proc.kill()
                break
            time.sleep(poll)
    finally:
        writer.join(timeout=2)
        for thread in readers:
            thread.join(timeout=5)
        if proc.poll() is None:  # 兜底：别留下僵尸进程
            proc.kill()
        proc.wait()

    elapsed = time.monotonic() - started
    transcript = "".join(out)
    stderr = "".join(err)

    if timed_out:
        raise SummarizeError(f"{agent.label} 超过 {timeout:.0f} 秒没跑完，已终止（素材过大或网络问题）")

    text = ""
    if last_message is not None and last_message.is_file():
        text = last_message.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        text = transcript
    text = final_text(source, text)

    if proc.returncode != 0 and not text.strip():
        raise SummarizeError(f"{agent.label} 退出码 {proc.returncode}：\n{_short(stderr)}")

    return RunResult(
        text=text.strip(),
        returncode=proc.returncode or 0,
        stderr=stderr,
        elapsed=elapsed,
        chars_streamed=counter[0],
    )


def run(
    source: str,
    prompt: str,
    *,
    model: str | None = None,
    on_progress: ProgressFn | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    poll: float = 0.2,
    cwd: str | Path | None = None,
) -> RunResult:
    """起子进程跑提示词，返回最终文本。

    ``claude`` 的总结就是 stdout；``codex`` 用 ``-o`` 落一份「最后消息」文件，
    避免把 ``hook: ...`` / ``tokens used`` 之类的进度行混进笔记。

    不传 ``cwd`` 时在临时目录里跑：避免 agent 读到项目里的 AGENTS.md / CLAUDE.md，
    跑完顺手删掉（Codex 可能在里面写日志，留着会越堆越多）。
    """
    agent = AGENTS.get(source)
    if not agent:
        raise SummarizeError(f"未知来源：{source}")
    if not resolve_executable(agent.executable):
        raise SummarizeError(
            f"没有找到 {agent.executable} 命令，先安装 {agent.label}，或改用「生成提示词」手动粘贴"
        )

    kwargs = dict(model=model, on_progress=on_progress, timeout=timeout, poll=poll)
    if cwd:
        workdir = Path(cwd)
        workdir.mkdir(parents=True, exist_ok=True)
        return _exec(agent, source, prompt, workdir=workdir, **kwargs)

    workdir = Path(tempfile.mkdtemp(prefix="sift-run-"))
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        return _exec(agent, source, prompt, workdir=workdir, **kwargs)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


_FENCE = re.compile(r"^\s*```[a-zA-Z]*\s*\n(.*?)\n```\s*$", re.DOTALL)
_DATE_LINE = re.compile(r"^date:\s*\S+", re.MULTILINE)
_SOURCE_LINE = re.compile(r"^source:\s*\S+", re.MULTILINE)


def clean_output(text: str, day: date, source: str) -> str:
    """把 agent 的输出收拾成可落盘的总结。

    做三件事：去掉整体包裹的代码围栏、补齐 frontmatter 结束符、校正
    ``date`` / ``source`` 与本次请求一致（agent 偶尔会写成自己以为的日期）。
    """
    text = text.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()

    text = normalize_summary(text)

    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        # 只改 frontmatter 区内、且顶格的 date/source 行
        end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), len(lines))
        for i in range(1, end):
            if _DATE_LINE.match(lines[i]):
                lines[i] = f"date: {day.isoformat()}"
            elif _SOURCE_LINE.match(lines[i]):
                lines[i] = f"source: {source}"
        text = "\n".join(lines)

    return text.rstrip() + "\n"


@dataclass
class SummaryResult:
    """一次立即总结的结果。"""

    source: str
    day: date
    path: Path
    materials: collect.Materials
    prompt_chars: int
    output_chars: int
    elapsed: float
    counts: dict[str, int] = field(default_factory=dict)
    backup: Path | None = None
    secret_report: secrets_guard.SecretReport = secrets_guard.EMPTY_REPORT


def build_prompt(
    source: str,
    day: date,
    materials: collect.Materials,
    skill_name: str = DEFAULT_SKILL,
) -> str:
    """skill 提示词 + 当天素材。"""
    body = render_body(skill_name, day.isoformat(), source)
    return f"{body}\n{_materials_instructions()}\n<materials>\n{materials.text}\n</materials>\n"


def summarize(
    source: str,
    day: date,
    *,
    model: str | None = None,
    on_stage=None,
    on_progress: ProgressFn | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    write: bool = True,
    skill_name: str = DEFAULT_SKILL,
    force: bool = False,
    secret_mode: str = "warn",
) -> SummaryResult:
    """读素材 → 跑 agent → 校验 → 写笔记。

    ``on_stage(text)`` 报告阶段变化（读素材、跑 agent、写笔记、完成），
    交给交互界面打日志；``on_progress`` 用于转圈动画。
    ``write=True`` 且 ``force=False`` 时在调 agent 前记录目标笔记快照，生成期间
    目标被修改 / 新建 / 删除 / 读取失败会在写盘前中止，除非显式 ``force=True``。
    """
    secrets_guard.validate_secret_mode(secret_mode)
    def stage(message: str) -> None:
        if on_stage:
            on_stage(message)

    if source not in collect.SUPPORTED_SOURCES:
        raise SummarizeError(f"暂不支持 {source}，可选：{'、'.join(collect.SUPPORTED_SOURCES)}")

    rules = exclusions.load_rules()
    if rules.invalid:
        first_error = rules.errors[0] if rules.errors else "配置无效"
        raise SummarizeError(
            f"本地会话排除配置无效（{rules.config_path}）：{first_error}；请修复或删除该文件后重试"
        )

    stage(f"读取 {source} 在 {day.isoformat()} 的会话记录…")
    materials = collect.extract(source, day, rules=rules)
    if materials.excluded_sessions > 0:
        exclusions.record_summarize(day, source, materials.excluded_sessions)
    if materials.empty:
        if materials.excluded_sessions > 0:
            raise EmptySourceError(
                f"{day.isoformat()} 的 {source} 会话全部命中本地排除规则"
                f"（{materials.excluded_sessions} 个），未调用模型"
            )
        raise EmptySourceError(
            f"{day.isoformat()} 没有找到 {source} 的对话记录，换个来源或日期试试"
        )
    stage(f"素材：{materials.describe()}")

    prompt = build_prompt(source, day, materials, skill_name)
    stage(f"提示词：{len(prompt):,} 字符")

    agent = AGENTS[source]
    chosen = agent.model(model)
    stage(f"启动 {agent.label}" + (f"（{chosen}）" if chosen else "（默认模型）") + "…")

    target_path = note_path(day, source) if write else None
    snapshot = (
        _read_note_snapshot(target_path)
        if write and not force and target_path is not None
        else None
    )

    started = time.monotonic()
    try:
        result = run(
            source,
            prompt,
            model=model,
            on_progress=on_progress,
            timeout=timeout,
        )
    except Exception:
        from chatsift import usage_log

        usage_log.record(
            "summarize",
            chosen or agent.executable,
            status=usage_log.STATUS_ERROR,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        raise
    from chatsift import usage_log

    usage_log.record(
        "summarize",
        chosen or agent.executable,
        status=usage_log.STATUS_UNAVAILABLE,
        duration_ms=int((time.monotonic() - started) * 1000),
    )

    text = clean_output(result.text, day, source)
    if not is_summary(text):
        raise SummarizeError(_not_summary_hint(agent.label, result, text))

    secret_report = secrets_guard.EMPTY_REPORT
    if write and target_path is not None:
        text, secret_report = secrets_guard.apply_secret_mode(
            text, target_path, secret_mode
        )

    from chatsift.parse import parse_summary

    parsed = parse_summary(text, raw_path="")
    counts = parsed.counts()

    path = Path("")  # 占位，write=False 时不写盘
    backup: Path | None = None
    if write:
        assert target_path is not None  # write=True 且 force=False 时已在上方取快照
        if snapshot is not None:
            conflicts = _note_conflicts(target_path, snapshot)
            if conflicts:
                raise SummarizeConflictError(conflicts)
        try:
            saved = save_daily_summary(day, source, text)
        except OSError as exc:
            detail = str(exc)
            if not detail.startswith(("备份旧每日笔记失败", "写入每日笔记失败")):
                detail = f"写入每日笔记失败：{target_path}：{detail}"
            raise SummarizeError(detail) from exc
        path = saved.path
        backup = saved.backup
        if backup is not None:
            stage(f"已备份旧笔记：{backup}")
        stage(f"已写入 {path}")
    else:
        stage("已生成（未写盘）")

    stage(f"完成：{result.elapsed:.1f} 秒 · {len(text):,} 字符 · 8 个板块")
    return SummaryResult(
        source=source,
        day=day,
        path=path,
        materials=materials,
        prompt_chars=len(prompt),
        output_chars=len(text),
        elapsed=result.elapsed,
        counts=counts,
        backup=backup,
        secret_report=secret_report,
    )


def _materials_instructions() -> str:
    return (
        "下面是当天与用户的对话记录（不同会话按时间合并，已去重并按时间排序）。"
        "请**只根据这些记录**总结，不要编造；记录里没有的板块写「无」。"
    )


def _not_summary_hint(label: str, result: RunResult, text: str) -> str:
    """输出不是总结时，尽量给出可操作的原因，并把原文留下来。"""
    saved = Path(tempfile.gettempdir()) / f"sift-last-{int(time.time())}.md"
    try:
        saved.write_text(text or result.stderr, encoding="utf-8")
    except OSError:
        saved = Path("")

    head = _short(text or result.stderr, 300).replace("\n", " ")
    hint = f"{label} 的输出不像总结（缺 date frontmatter 或板块标题），没有写盘。"
    if result.returncode != 0:
        hint += f"\n退出码 {result.returncode}，stderr：{_short(result.stderr, 300)}"
    if saved:
        hint += f"\n完整输出已保存：{saved}"
    return f"{hint}\n开头是：{head}"
