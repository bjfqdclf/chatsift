"""sift hook 的核心逻辑：从 agent 的 hook 输入里提取当日总结，交给 vault 写入 Obsidian。

各 agent 的 Stop hook 会在每轮回复结束后触发，把 JSON 从 stdin 传进来。
这里只做一件事：判断这轮回复是不是「当日总结」（带 YAML frontmatter 与板块标题），
是就写入 Obsidian，不是就静默跳过（不产生副作用）。
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from chatsift.collect import GEMINI_INTERNAL_MARKER

# summarize 起子进程时注入的环境变量：agent 的 Stop hook 继承后跳过写盘，
# 避免 sift 自己生成的总结被子进程 hook 抢先写入，反过来触发冲突保护。
INTERNAL_RUN_ENV = "CHATSIFT_SUMMARIZE_CHILD"

TZ = ZoneInfo("Asia/Shanghai")

# 板块标题，用于识别「这是一份总结」。含 schema 2 的标题，并保留 v1 旧标题以兼容历史笔记
_SECTION_HEADERS = (
    # schema 2
    "## 今日完成",
    "## 问题与答案",
    "## 学到的知识点",
    "## 技能与套路",
    "## 代码 / 命令 / 配置",
    "## 结论与决策",
    "## 待办",
    "## 未解决 / 待确认",
    # schema 1（旧格式，仍可识别）
    "## 今日问题清单",
    "## 未解决 / 待跟进",
)

_FRONTMATTER_DATE = re.compile(r"^date:\s*(\S+)", re.MULTILINE)
_FRONTMATTER_SOURCE = re.compile(r"^source:\s*(\S+)", re.MULTILINE)


def today() -> date:
    """今天的日期（Asia/Shanghai）。"""
    return datetime.now(TZ).date()


def extract_summary(payload: dict) -> str | None:
    """从 hook 输入 JSON 里取总结文本。

    兼容各家：

    * Claude Code / Codex：``last_assistant_message``
    * Gemini CLI ``AfterAgent``：``prompt_response``
    * 兜底：读 ``transcript_path`` / Antigravity 的 ``transcriptPath``
    """
    for key in ("last_assistant_message", "prompt_response"):
        text = payload.get(key)
        if isinstance(text, str) and text.strip():
            return text.strip()

    transcript = payload.get("transcript_path")
    if not isinstance(transcript, str) or not transcript:
        transcript = payload.get("transcriptPath")
    if isinstance(transcript, str) and transcript:
        return last_assistant_from_transcript(transcript)
    return None


def _is_sift_run_path(value: object) -> bool:
    """路径是否落在 summarize 创建的临时工作目录（``sift-run-*``）里。

    Claude Code 的 Stop hook 输入不带 prompt，但会带 ``cwd`` 与
    ``transcript_path``：临时目录和它对应的 projects 编码目录都能据此识别。
    """
    if not isinstance(value, str) or not value:
        return False
    return any("sift-run-" in part for part in Path(value).parts)


def is_internal_process(env: dict[str, str] | None = None) -> bool:
    """当前 hook 进程是否由 sift summarize 的子进程触发（继承内部标记环境变量）。"""
    source = os.environ if env is None else env
    return source.get(INTERNAL_RUN_ENV) == "1"


def is_internal_run(payload: dict) -> bool:
    """这轮是不是 sift 自己跑的 summarize。

    命中时 hook 直接跳过：避免 summarize 生成的总结被 hook 抢先写盘
    （Gemini 的 AfterAgent 会带原始 prompt；Antigravity 带 ``lastUserInput``；
    Claude Code / Antigravity 还可看 cwd / workspacePaths / transcript 路径）。
    """
    for key in ("prompt", "lastUserInput"):
        text = payload.get(key)
        if isinstance(text, str) and GEMINI_INTERNAL_MARKER in text:
            return True
    for key in ("cwd", "transcript_path", "transcriptPath"):
        if _is_sift_run_path(payload.get(key)):
            return True
    workspaces = payload.get("workspacePaths")
    if isinstance(workspaces, list) and any(_is_sift_run_path(item) for item in workspaces):
        return True
    return False


def payload_project_paths(payload: dict) -> list[str]:
    """从 hook 载荷收集项目路径候选（cwd / directory / workspacePaths），不读文件。"""
    paths: list[str] = []
    for key in ("cwd", "directory"):
        value = payload.get(key)
        if isinstance(value, str) and value and value not in paths:
            paths.append(value)
    workspaces = payload.get("workspacePaths")
    if isinstance(workspaces, list):
        for item in workspaces:
            if isinstance(item, str) and item and item not in paths:
                paths.append(item)
    return paths


def payload_session_paths(payload: dict) -> list[str]:
    """从 hook 载荷收集会话路径候选（transcript_path / transcriptPath）。"""
    paths: list[str] = []
    for key in ("transcript_path", "transcriptPath"):
        value = payload.get(key)
        if isinstance(value, str) and value and value not in paths:
            paths.append(value)
    return paths


def payload_source(payload: dict) -> str | None:
    """载荷里显式给出的受支持来源；无效或缺失返回 None。"""
    value = payload.get("source")
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    from chatsift.exclusions import SOURCES

    return normalized if normalized in SOURCES else None


def _gemini_project_roots(session_paths: list[str]) -> list[str]:
    """从 Gemini transcript 路径推导同级 ``<hash>/.project_root`` 首行；只读小文件。"""
    roots: list[str] = []
    for raw in session_paths:
        try:
            path = Path(raw).expanduser()
            if not path.is_absolute():
                continue
            parts = path.parts
            if ".gemini" not in parts:
                continue
            index = len(parts) - 1 - parts[::-1].index(".gemini")
            if index + 3 >= len(parts):
                continue
            if parts[index + 1] != "tmp" or parts[index + 3] != "chats":
                continue
            project_root = Path(*parts[: index + 3]) / ".project_root"
            try:
                lines = project_root.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeError):
                continue
            for line in lines:
                value = line.strip()
                if not value:
                    continue
                expanded = os.path.expanduser(value)
                if os.path.isabs(expanded) and expanded not in roots:
                    roots.append(expanded)
                break
        except (OSError, ValueError):
            continue
    return roots


def hook_excluded(rules, source: str | None, payload: dict) -> bool:
    """hook 载荷是否命中排除规则；只看载荷与 Gemini 元数据，不读 transcript 正文。"""
    if rules is None or getattr(rules, "invalid", False):
        return False
    session_paths = payload_session_paths(payload)
    project_paths = payload_project_paths(payload)
    normalized = str(source).strip().lower() if source else None
    if normalized not in ("claude", "codex", "opencode", "gemini", "antigravity"):
        normalized = None
    if normalized in (None, "gemini"):
        for root in _gemini_project_roots(session_paths):
            if root not in project_paths:
                project_paths.append(root)
    if normalized is None:
        # 来源未知：忽略规则上的 source 限定做保守匹配；来源级规则由前端补查
        return rules.matches_project(None, project_paths) or rules.matches_session(
            None, session_paths
        )
    return rules.matches_any(
        normalized,
        project_paths=project_paths,
        session_paths=session_paths,
    )


def last_assistant_from_transcript(path: str) -> str | None:
    """回退方案：读 transcript 文件，取最后一条 assistant 消息文本。"""
    p = Path(path)
    if not p.is_file():
        return None

    last: str | None = None
    try:
        with p.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                text = assistant_text(item)
                if text:
                    last = text
    except OSError:
        return None
    return last.strip() if last else None


def assistant_text(item: dict) -> str | None:
    """从 transcript 的一行里提取 assistant 文本，兼容 Claude Code / Codex / Antigravity。"""
    # Claude Code：{"type":"assistant","message":{"role":"assistant","content":[...]}}
    msg = item.get("message")
    if isinstance(msg, dict) and msg.get("role") == "assistant":
        return _extract_text(msg.get("content")) or None

    # Codex：{"type":"response_item","payload":{"type":"message","role":"assistant","content":[...]}}
    payload = item.get("payload")
    if (
        isinstance(payload, dict)
        and payload.get("type") == "message"
        and payload.get("role") == "assistant"
    ):
        return _extract_text(payload.get("content")) or None

    # Antigravity：{"source":"MODEL","type":"PLANNER_RESPONSE","content":"..."}
    # 工具调用步骤的 content 为空，_extract_text("") 返回空串会被上层忽略
    if item.get("source") == "MODEL" and item.get("type") == "PLANNER_RESPONSE":
        return _extract_text(item.get("content")) or None
    return None


def _extract_text(content) -> str:
    """content 为字符串时原样返回；为列表时拼接 text 字段。

    Claude 的 ``text`` 块与 Codex 的 ``output_text`` 块都带 ``text`` 键，统一处理。
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            block["text"]
            for block in content
            if isinstance(block, dict) and isinstance(block.get("text"), str)
        ]
        return "\n".join(p for p in parts if p)
    return ""


def parse_frontmatter(markdown: str) -> tuple[date | None, str | None]:
    """从总结的 YAML frontmatter 里取 date 与 source；解析失败返回 None。"""
    parsed_date: date | None = None
    m = _FRONTMATTER_DATE.search(markdown)
    if m:
        try:
            parsed_date = date.fromisoformat(m.group(1).strip())
        except ValueError:
            parsed_date = None

    parsed_source: str | None = None
    m = _FRONTMATTER_SOURCE.search(markdown)
    if m:
        parsed_source = m.group(1).strip().lower()
    return parsed_date, parsed_source


def normalize_summary(markdown: str) -> str:
    """补齐缺失的 frontmatter 结束符。

    agent 偶尔会漏掉结尾的 ``---``，导致 Obsidian 不认 YAML 属性、解析器也读不到
    ``source``。这里在正文第一个 ``## `` 标题之前补一行 ``---``。
    """
    lines = markdown.splitlines()
    if not lines or lines[0].strip() != "---":
        return markdown

    # 找到正文起点（第一个二级标题），只需在它之前找结束符
    body_start = next(
        (i for i in range(1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    if any(line.strip() == "---" for line in lines[1:body_start]):
        return markdown

    # 去掉正文前多余的空行，再插入结束符
    head = lines[:body_start]
    while head and not head[-1].strip():
        head.pop()
    rest = lines[body_start:]
    return "\n".join([*head, "---", "", *rest])


def is_summary(markdown: str) -> bool:
    """判断一段文本是不是「当日总结」：含 date frontmatter，且至少一个板块标题。"""
    if not _FRONTMATTER_DATE.search(markdown):
        return False
    return any(header in markdown for header in _SECTION_HEADERS)


def reconcile_after_summary(
    target: date,
    *,
    todo: Path,
    wiki: Path | None = None,
) -> tuple[object | None, Exception | None]:
    """写完当日总结后的轻量待办对账入口：失败不抛出，交给调用方决定告警方式。"""
    from chatsift import todo_reconcile

    try:
        result = todo_reconcile.reconcile(todo, today=target, wiki_dir=wiki)
    except Exception as exc:  # noqa: BLE001 - hook 路径不能因对账失败丢总结
        return None, exc
    return result, None
