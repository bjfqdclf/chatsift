"""一键配置：把「建库 → 装 hook → 装 skill」串成一次操作。

给刚装好 sift 的人用：不用记住 ``init`` / ``setup-hooks`` / ``setup-skills``
三个命令，跑一次 ``sift setup`` 就把本机找得到的 agent 全配好。

每一步都复用已有实现，因此全部幂等：重复跑只补缺，不覆盖已有配置；写配置前
照旧备份。默认只配置「命令行真的存在」的 agent，避免给没装的工具建空配置。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from chatsift import hook_setup, kb, mcp_install, skills
from chatsift.config import KB_DIRNAME, home_path
from chatsift.summarize import AGENTS, agent_available
from chatsift.vault import vault_path

# 与 summarize.AGENTS 同一份顺序，保证输出稳定
AGENT_KEYS = tuple(AGENTS)
AGENT_LABELS = {key: agent.label for key, agent in AGENTS.items()}


def default_home() -> Path:
    """没配置过时建议的项目地址。"""
    return Path.home() / "chatsift"


def detect_agents() -> list[str]:
    """本机装了命令行的 agent，按固定顺序返回。"""
    return [key for key in AGENT_KEYS if agent_available(key)]


def parse_agents(value: str | Iterable[str] | None) -> list[str]:
    """把 ``claude,codex`` 或列表规范化成有序、去重的 agent 键。"""
    if value is None:
        return []
    if isinstance(value, str):
        raw = [chunk.strip() for chunk in value.split(",")]
    else:
        raw = [str(chunk).strip() for chunk in value]
    picked = {chunk.lower() for chunk in raw if chunk}
    unknown = sorted(picked - set(AGENT_KEYS))
    if unknown:
        valid = " / ".join(AGENT_KEYS)
        raise ValueError(f"不认识的 agent：{', '.join(unknown)}（可选：{valid}）")
    return [key for key in AGENT_KEYS if key in picked]


@dataclass(frozen=True)
class SetupReport:
    """一次一键配置的结果；只读数据结构，打印交给调用方。"""

    home: Path | None
    kb_root: Path | None
    init: kb.InitResult | None = None
    agents: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    hooks_enabled: bool = True
    skills_enabled: bool = True
    hooks: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()
    dry_run: bool = False
    mcp_enabled: bool = False
    mcp: tuple[str, ...] = ()
    skipped: tuple[str, ...] = field(default_factory=tuple)

    @property
    def labels(self) -> list[str]:
        return [AGENT_LABELS.get(key, key) for key in self.agents]


def run(
    home: Path | None = None,
    *,
    kb_dir: Path | None = None,
    migrate: bool = False,
    agents: str | Iterable[str] | None = None,
    hooks: bool = True,
    skills_enabled: bool = True,
    mcp: bool = False,
    dry_run: bool = False,
) -> SetupReport:
    """一次配完；``home`` 为空时沿用现有配置，不碰知识库。

    参数 ``agents`` 为空表示「自动检测」：只配置命令行确实存在的 agent。
    """
    init: kb.InitResult | None = None
    if home is not None or kb_dir is not None:
        init = kb.init(home=home, kb=kb_dir, migrate_old=migrate, dry_run=dry_run)
        root: Path | None = init.plan.root
        target_home = init.plan.home
    else:
        root = vault_path()  # 已有配置：不动它，只补 hook / skill
        target_home = home_path()
        if migrate:
            raise ValueError("--migrate 需要同时给 --home，或先运行 sift init")
        if not root.is_dir():
            # 配置还在但知识库被删了：按原路径重建，不偷偷换地方
            standard = target_home / KB_DIRNAME if target_home is not None else None
            init = (
                kb.init(home=target_home, dry_run=dry_run)
                if standard == root
                else kb.init(kb=root, dry_run=dry_run)
            )
            root = init.plan.root

    picked = parse_agents(agents) or detect_agents()
    missing = [key for key in picked if not agent_available(key)]

    hook_lines: list[str] = []
    skill_lines: list[str] = []
    if picked:
        if hooks:
            hook_lines = hook_setup.configure(set(picked), None, False, dry_run)
        if skills_enabled:
            skill_lines = skills.install(set(picked), dry_run=dry_run)

    mcp_lines: list[str] = []
    wanted_mcp = mcp and bool(picked)
    if wanted_mcp:
        for plan in mcp_install.install(
            tuple(picked), remove=False, dry_run=dry_run
        ):
            label = mcp_install.AGENT_LABELS[plan.agent]
            if plan.changed:
                verb = "将写入" if dry_run else "已写入"
                mcp_lines.append(f"{label} {verb} MCP：{plan.path}")
            else:
                mcp_lines.append(f"{label} MCP 已配置，无需改动：{plan.path}")

    skipped: list[str] = []
    if not picked:
        skipped.append("没检测到可配置的 agent 命令行")
    if not hooks:
        skipped.append("hook（--no-hooks）")
    if not skills_enabled:
        skipped.append("skill（--no-skills）")
    if mcp and not wanted_mcp:
        skipped.append("MCP（没有可配置的 agent）")

    return SetupReport(
        home=target_home,
        kb_root=root,
        init=init,
        agents=tuple(picked),
        missing=tuple(missing),
        hooks_enabled=hooks,
        skills_enabled=skills_enabled,
        hooks=tuple(hook_lines),
        skills=tuple(skill_lines),
        dry_run=dry_run,
        mcp_enabled=wanted_mcp,
        mcp=tuple(mcp_lines),
        skipped=tuple(skipped),
    )


def _lines(lines: Iterable[str], kind: str) -> list[tuple[str, str]]:
    """变化过的逐条列出，没变化的压成一行，避免一次打印几十行。"""
    changed: list[tuple[str, str]] = []
    unchanged = 0
    for line in lines:
        if "无变更" in line or "无需改动" in line:
            unchanged += 1
        else:
            changed.append(("info", line))
    if unchanged:
        changed.append(("dim", f"{kind}：{unchanged} 项已是最新，无变更"))
    return changed


def summary(report: SetupReport) -> list[tuple[str, str]]:
    """把结果压成 ``(tone, 文本)`` 列表，CLI 与交互界面共用一份措辞。"""
    rows: list[tuple[str, str]] = []
    init = report.init
    if init is not None:
        verb = "将创建" if report.dry_run else "已创建"
        if init.created_dirs or init.created_files:
            rows.append(
                ("dim", f"{verb}目录 {len(init.created_dirs)} 个、文件 {len(init.created_files)} 个")
            )
        if init.kept_files:
            rows.append(("dim", f"保留已有文件 {len(init.kept_files)} 个（不覆盖）"))
        if init.config_file is not None:
            rows.append(("ok", f"已写入配置：{init.config_file}"))
        for move in init.moves:
            if move.done:
                action = "将移动" if report.dry_run else "已移动"
                rows.append(("info", f"{action}：{move.src} → {move.dst}"))
            else:
                rows.append(("warn", f"跳过：{move.src}（{move.reason}）"))
        if init.backup is not None:
            rows.append(("dim", f"回滚备份：{init.backup}"))

    if report.agents:
        rows.append(("info", f"配置的 agent：{'、'.join(report.labels)}"))
    if report.missing:
        labels = "、".join(AGENT_LABELS.get(key, key) for key in report.missing)
        rows.append(("warn", f"这些 agent 命令行没装，配置照写、装好后即可生效：{labels}"))

    rows.extend(_lines(report.hooks, "hook"))
    rows.extend(_lines(report.skills, "skill"))
    rows.extend(_lines(report.mcp, "MCP"))

    if report.skipped:
        rows.append(("warn", "跳过：" + "、".join(report.skipped)))
    return rows


def next_steps(report: SetupReport) -> list[str]:
    """配好之后该干什么，按是否真的写过盘给不同提示。"""
    steps: list[str] = []
    if report.kb_root is not None:
        steps.append(f'open "{report.kb_root}"     # 用 Obsidian 打开这个库')
    steps.append("sift                        # 交互界面：总结 / 编译 / 图谱")
    steps.append("sift doctor                 # 随时重新体检")
    from chatsift import api

    if not all(api.current().values()):
        steps.append(
            "sift model set              # 汇总 / 编译 / 摄入用（当天总结不需要）"
        )
    if report.agents and not report.mcp_enabled:
        steps.append("sift setup --with-mcp       # 可选：让 agent 只读检索 wiki/")
    if "codex" in report.agents:
        steps.append("codex                       # 首次配置后重启，在 /hooks 里信任 sift hook")
    return steps
