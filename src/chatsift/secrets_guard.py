"""写入知识库前的高置信凭据扫描与打码。

纯本地、标准库实现：不读盘、不联网、不调用模型、不写日志，也不会把命中的
原始值放进报告、警告文案或异常消息里。对外只暴露路径、行号与类型。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SECRET_MODES = ("warn", "redact", "allow")
REDACTION_PREFIX = "[REDACTED:"

# 占位符与误报排除（对候选值转小写后判断）
_PLACEHOLDER_TOKENS = (
    "example",
    "placeholder",
    "your_",
    "your-",
    "changeme",
    "redacted",
    "dummy",
    "sample",
)
_TEMPLATE_PREFIXES = ("$", "${", "{{", "<")
_PATH_PREFIXES = ("/", "./", "http://", "https://")
_KNOWN_PREFIX_RE = re.compile(
    r"^(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|AKIA|ASIA|AIza)"
)

# 8 类高置信规则；顺序即重叠优先级（私钥单独整块处理）。
_OPENAI_RE = re.compile(r"sk-(?:proj-|ant-(?:api\d+-)?)?[A-Za-z0-9_-]{20,}")
_GITHUB_RE = re.compile(r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")
_SLACK_RE = re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")
_AWS_RE = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_GOOGLE_RE = re.compile(r"AIza[0-9A-Za-z_-]{30,}")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{20,}")
_ASSIGN_RE = re.compile(
    r"(?i)\b(api[_-]?key|secret|token|password|passwd|pwd|access[_-]?token|"
    r"client[_-]?secret|auth[_-]?token)\b\s*[=:]\s*[\"']?([A-Za-z0-9_\-./+=]{20,})[\"']?"
)

_PRIVATE_BEGIN_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
)
_PRIVATE_END_RE = re.compile(
    r"-----END (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
)

# 逐行快速过滤：命中任一提示才跑正则，1 MB 文本也能保持低开销。
_CASE_SENSITIVE_HINTS = ("sk-", "gh", "github_pat_", "xox", "AKIA", "ASIA", "AIza")
_CASE_INSENSITIVE_HINTS = ("bearer", "key", "secret", "token", "password", "passwd", "pwd")


@dataclass(frozen=True)
class Finding:
    """一条命中摘要：只保留行号、列号、类型与合并计数，绝不携带原值。"""

    line: int
    column: int
    kind: str
    count: int = 1
    target: str = field(default="", repr=False, compare=False)

    def to_public_dict(self) -> dict[str, object]:
        return {"line": self.line, "kind": self.kind}


@dataclass(frozen=True)
class SecretReport:
    """一次扫描/打码的结果。"""

    findings: tuple[Finding, ...] = ()
    redacted: int = 0
    truncated: bool = False

    def to_dict(self) -> list[dict[str, object]]:
        """对外只输出 ``{line, kind}``，不含值、列号或原片段。"""
        return [{"line": finding.line, "kind": finding.kind} for finding in self.findings]

    @property
    def total(self) -> int:
        """总命中处数（同行同类合并后的 count 累加）。"""
        return sum(finding.count for finding in self.findings)

    def warnings(self, fallback_target: str = "") -> list[dict[str, object]]:
        """JSON ``secret_warnings`` 结构；不包含任何原始值。"""
        return [
            {
                "file": finding.target or fallback_target,
                "line": finding.line,
                "kind": finding.kind,
            }
            for finding in self.findings
        ]


EMPTY_REPORT = SecretReport(())


def validate_secret_mode(mode: str) -> str:
    if mode not in SECRET_MODES:
        raise ValueError(f"未知 secret_mode：{mode!r}（可选 warn / redact / allow）")
    return mode


def merge_reports(*reports: SecretReport) -> SecretReport:
    findings: list[Finding] = []
    redacted = 0
    truncated = False
    for report in reports:
        if report is None:
            continue
        findings.extend(report.findings)
        redacted += report.redacted
        truncated = truncated or report.truncated
    if not findings and redacted == 0 and not truncated:
        return EMPTY_REPORT
    return SecretReport(tuple(findings), redacted, truncated)


def _is_placeholder(value: str) -> bool:
    lowered = value.lower()
    if any(token in lowered for token in _PLACEHOLDER_TOKENS):
        return True
    if value and len(set(value)) == 1:
        return True
    if value.startswith(_TEMPLATE_PREFIXES):
        return True
    if value == "***" or value.startswith(REDACTION_PREFIX) or "redacted" in lowered:
        return True
    return False


def _valid_assignment_value(value: str) -> bool:
    if _is_placeholder(value):
        return False
    lowered = value.lower()
    if lowered.startswith(_PATH_PREFIXES):
        return False
    if value.isalpha() or value.isdigit():
        return False
    if _KNOWN_PREFIX_RE.match(value):
        return True
    classes = 0
    if any(ch.islower() for ch in value):
        classes += 1
    if any(ch.isupper() for ch in value):
        classes += 1
    if any(ch.isdigit() for ch in value):
        classes += 1
    if any(not ch.isalnum() for ch in value):
        classes += 1
    return classes >= 3


# 候选匹配：(priority, start, end, kind, edit_start, edit_end, column)
def _line_candidates(line: str) -> list[tuple[int, int, int, str, int, int, int]]:
    candidates: list[tuple[int, int, int, str, int, int, int]] = []
    if not line:
        return candidates
    lowered = line.lower()
    if not any(hint in line for hint in _CASE_SENSITIVE_HINTS) and not any(
        hint in lowered for hint in _CASE_INSENSITIVE_HINTS
    ):
        return candidates

    for kind, regex in (
        ("openai_key", _OPENAI_RE),
        ("github_token", _GITHUB_RE),
        ("slack_token", _SLACK_RE),
        ("aws_access_key", _AWS_RE),
        ("google_api_key", _GOOGLE_RE),
    ):
        for match in regex.finditer(line):
            value = match.group(0)
            if _is_placeholder(value):
                continue
            candidates.append((1, match.start(), match.end(), kind, match.start(), match.end(), match.start() + 1))

    for match in _BEARER_RE.finditer(line):
        token_start = match.start() + match.group(0).lower().find("bearer") + len("bearer")
        while token_start < match.end() and line[token_start].isspace():
            token_start += 1
        value = line[token_start : match.end()]
        if not value or _is_placeholder(value):
            continue
        candidates.append((2, match.start(), match.end(), "bearer_token", token_start, match.end(), token_start + 1))

    for match in _ASSIGN_RE.finditer(line):
        value = match.group(2)
        if not _valid_assignment_value(value):
            continue
        start = match.start(2)
        end = match.end(2)
        candidates.append((3, match.start(), match.end(), "credential_assignment", start, end, start + 1))

    return candidates


def _select_line_matches(
    line: str,
) -> list[tuple[int, int, str, int, int, int]]:
    """按重叠优先级筛选候选；返回按替换起点排序的 (start, end, kind, edit_start, edit_end, column)。"""
    candidates = _line_candidates(line)
    if not candidates:
        return []
    ordered = sorted(candidates, key=lambda item: (item[0], item[1], -(item[2] - item[1])))
    selected: list[tuple[int, int, int, str, int, int, int]] = []
    occupied: list[tuple[int, int]] = []
    for candidate in ordered:
        _, full_start, full_end, *_ = candidate
        if any(full_start < end and start < full_end for start, end in occupied):
            continue
        occupied.append((full_start, full_end))
        selected.append(candidate)
    selected.sort(key=lambda item: item[4])
    return [(item[4], item[5], item[3], item[4], item[5], item[6]) for item in selected]


def _line_findings(
    line: str, line_number: int, target: str
) -> tuple[list[Finding], list[tuple[int, int, str]]]:
    matches = _select_line_matches(line)
    if not matches:
        return [], []
    grouped: dict[str, list[int]] = {}
    order: list[str] = []
    edits: list[tuple[int, int, str]] = []
    for edit_start, edit_end, kind, _full_start, _full_end, column in matches:
        edits.append((edit_start, edit_end, kind))
        if kind not in grouped:
            grouped[kind] = [column, 0]
            order.append(kind)
        grouped[kind][1] += 1
    findings = [
        Finding(line=line_number, column=grouped[kind][0], kind=kind, count=grouped[kind][1], target=target)
        for kind in order
    ]
    return findings, edits


def _split_line(raw: str) -> tuple[str, str]:
    if raw.endswith("\r\n"):
        return raw[:-2], "\r\n"
    if raw.endswith("\n"):
        return raw[:-1], "\n"
    if raw.endswith("\r"):
        return raw[:-1], "\r"
    return raw, ""


def _find_private_blocks(lines: list[str]) -> dict[int, int]:
    """返回 {起始行下标: 结束行下标}；没有 END 时只覆盖开始行。"""
    blocks: dict[int, int] = {}
    index = 0
    total = len(lines)
    while index < total:
        if _PRIVATE_BEGIN_RE.search(lines[index]):
            end = index
            cursor = index + 1
            while cursor < total:
                if _PRIVATE_END_RE.search(lines[cursor]):
                    end = cursor
                    break
                cursor += 1
            blocks[index] = end
            index = end + 1
            continue
        index += 1
    return blocks


def _normalize_limit(limit: object) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int):
        return 0
    return limit if limit > 0 else 0


def scan(text: str, *, target: str | None = None, limit: int = 50) -> SecretReport:
    """逐行扫描文本，返回只含 ``{line, kind}`` 的报告；不改文本。"""
    if not text:
        return EMPTY_REPORT
    display_target = "" if target is None else str(target)
    max_items = _normalize_limit(limit)
    raw_lines = text.splitlines()
    contents = [_split_line(line)[0] for line in raw_lines]
    blocks = _find_private_blocks(contents)

    findings: list[Finding] = []
    truncated = False
    for index, content in enumerate(contents):
        line_number = index + 1
        if index in blocks:
            begin = _PRIVATE_BEGIN_RE.search(content)
            column = (begin.start() + 1) if begin else 1
            line_findings = [
                Finding(line=line_number, column=column, kind="private_key", count=1, target=display_target)
            ]
        elif any(start < index <= end for start, end in blocks.items()):
            continue
        else:
            line_findings, _ = _line_findings(content, line_number, display_target)

        for finding in line_findings:
            if max_items == 0:
                return SecretReport((), 0, True)
            if len(findings) >= max_items:
                truncated = True
                return SecretReport(tuple(findings), 0, truncated)
            findings.append(finding)
    if not findings:
        return EMPTY_REPORT
    return SecretReport(tuple(findings), 0, truncated)


def redact(text: str, *, target: str | None = None) -> tuple[str, SecretReport]:
    """把所有命中替换为 ``[REDACTED:<kind>]``，返回新文本与报告。"""
    if not text:
        return text, EMPTY_REPORT
    display_target = "" if target is None else str(target)
    raw_lines = text.splitlines(keepends=True)
    contents = [_split_line(line)[0] for line in raw_lines]
    blocks = _find_private_blocks(contents)

    output: list[str] = []
    findings: list[Finding] = []
    redacted = 0
    truncated = False
    max_items = 50
    index = 0
    total = len(raw_lines)
    while index < total:
        if index in blocks:
            end = blocks[index]
            _content, ending = _split_line(raw_lines[end])
            begin = _PRIVATE_BEGIN_RE.search(contents[index])
            column = (begin.start() + 1) if begin else 1
            output.append(f"{REDACTION_PREFIX}private_key]" + ending)
            if len(findings) < max_items:
                findings.append(
                    Finding(
                        line=index + 1,
                        column=column,
                        kind="private_key",
                        count=1,
                        target=display_target,
                    )
                )
            else:
                truncated = True
            redacted += 1
            index = end + 1
            continue
        raw = raw_lines[index]
        content, ending = _split_line(raw)
        line_findings, edits = _line_findings(content, index + 1, display_target)
        if not edits:
            output.append(raw)
        else:
            pieces: list[str] = []
            cursor = 0
            for start, end, kind in edits:
                pieces.append(content[cursor:start])
                pieces.append(f"{REDACTION_PREFIX}{kind}]")
                cursor = end
            pieces.append(content[cursor:])
            output.append("".join(pieces) + ending)
            for finding in line_findings:
                if len(findings) < max_items:
                    findings.append(finding)
                else:
                    truncated = True
            redacted += len(edits)
        index += 1
    return "".join(output), SecretReport(tuple(findings), redacted, truncated)


def format_lines(target: str | None, report: SecretReport, *, mode: str = "warn") -> list[str]:
    """每处命中一行统一警告文案；不含任何原值或原行内容。"""
    label = "" if target is None else str(target)
    lines = [
        f"⚠️ 凭据提示：{label}:{finding.line} · {finding.kind}"
        for finding in report.findings
    ]
    if report.truncated and lines:
        lines[-1] += "（仅显示前 50 处）"
    return lines


def format_warning(target: str | None, report: SecretReport, *, mode: str = "warn") -> str:
    return "\n".join(format_lines(target, report, mode=mode))


def format_summary(report: SecretReport, *, mode: str = "warn") -> str:
    """命中后的汇总提示行；零命中返回空串。"""
    if not report.findings:
        return ""
    count = report.redacted if (mode == "redact" and report.redacted) else report.total
    if mode == "redact":
        kinds: list[str] = []
        for finding in report.findings:
            if finding.kind not in kinds:
                kinds.append(finding.kind)
        placeholders = "、".join(f"{REDACTION_PREFIX}{kind}]" for kind in kinds)
        text = f"已打码 {count} 处疑似凭据（{placeholders}）"
    else:
        text = f"提示：发现 {count} 处疑似凭据，内容未修改；可用 --redact-secrets 打码后重跑"
    if report.truncated:
        text += "（仅显示前 50 处）"
    return text


def apply_secret_mode(
    text: str, target: str | None, mode: str
) -> tuple[str, SecretReport]:
    """按模式处理单份即将写入的文本；单文档扫描/打码异常吞掉且不改写文本。"""
    validate_secret_mode(mode)
    if mode == "allow":
        return text, EMPTY_REPORT
    try:
        if mode == "redact":
            return redact(text, target=target)
        return text, scan(text, target=target)
    except Exception:  # noqa: BLE001 - 单文档扫描失败不得阻断写盘
        return text, EMPTY_REPORT


__all__ = [
    "EMPTY_REPORT",
    "Finding",
    "REDACTION_PREFIX",
    "SECRET_MODES",
    "SecretReport",
    "apply_secret_mode",
    "format_lines",
    "format_summary",
    "format_warning",
    "merge_reports",
    "redact",
    "scan",
    "validate_secret_mode",
]
