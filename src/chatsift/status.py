"""体检：检查库路径、hook 与 skill 的配置状态。

供 ``sift doctor`` 与交互界面共用。所有检查都是只读的，只回答「现在是什么样」，
不做任何修改；修复动作交给 ``setup-hooks`` / ``setup-skills``。
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from chatsift import config, exclusions, hook_status
from chatsift.config import home_path, user_config_path, vault_path
from chatsift.hook_setup import (
    ANTIGRAVITY_HOOKS,
    CLAUDE_SETTINGS,
    CODEX_HOOKS,
    GEMINI_SETTINGS,
    OPENCODE_PLUGIN,
    _entry_has_sift,
    antigravity_hook_configured,
)
from chatsift.mcp_install import (
    AGENT_LABELS as MCP_LABELS,
    AGENTS as MCP_AGENTS,
    SERVER_NAME as MCP_SERVER_NAME,
    config_path as mcp_config_path,
    inherited_env,
    path_status,
)
from chatsift.skills import (
    ANTIGRAVITY_SKILLS,
    CLAUDE_SKILLS,
    CODEX_SKILLS,
    GEMINI_SKILLS,
    OPENCODE_SKILLS,
    render_skill_document,
)
from chatsift.vault import compiled_dir, iter_notes, layout, note_label
from chatsift.wiki_index import WikiIndex, wiki_root
from chatsift.wiki_link import BLOCK_START, build_relations
from chatsift.wiki_map import MAP_NAME

CODEX_CONFIG = Path.home() / ".codex" / "config.toml"
DEFAULT_SKILL = "sift-daily-summary"

LEGACY_NOTE = re.compile(r"^\d{4}-\d{2}-\d{2}-.+\.md$")

OK = "ok"
WARN = "warn"
FAIL = "fail"

_ICONS = {OK: "✅", WARN: "⚠️ ", FAIL: "❌"}


@dataclass(frozen=True)
class Check:
    """一条体检结果。"""

    level: str  # ok / warn / fail
    title: str
    detail: str = ""

    @property
    def icon(self) -> str:
        return _ICONS.get(self.level, "•")

    def line(self) -> str:
        return f"{self.icon} {self.title}" + (f"\n   {self.detail}" if self.detail else "")


_AGENT_LABELS = {
    "claude": "Claude Code",
    "codex": "Codex",
    "opencode": "OpenCode",
    "gemini": "Gemini CLI",
    "antigravity": "Antigravity",
}


def _stop_entries(path: Path, event: str = "Stop") -> list:
    """读出某个配置文件里指定事件的 hook 数组；读不到就返回空。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    hooks = data.get("hooks") if isinstance(data, dict) else None
    stop = hooks.get(event) if isinstance(hooks, dict) else None
    return stop if isinstance(stop, list) else []


def check_vault(root: Path | None = None) -> Check:
    """数据根是否可解析、目录是否存在、已有多少篇笔记。"""
    if root is None:
        try:
            root = vault_path()
        except SystemExit:
            return Check(
                FAIL,
                "项目地址未设置",
                f"运行 sift init --home <项目目录>，或把 SIFT_HOME 写进 {user_config_path()}",
            )
    if not root.is_dir():
        return Check(FAIL, f"库目录不存在：{root}", "检查路径是否拼错，或 Obsidian 库是否已同步")

    press = layout()
    where = "知识库" if press.is_knowledge else "库目录"
    count = len(iter_notes(root))
    if not count:
        return Check(
            WARN,
            f"{where}可用：{root}",
            f"{press.sessions}/ 下还没有笔记，先跑一次总结",
        )
    return Check(
        OK,
        f"{where}可用：{root}",
        f"{press.sessions}/ 下已有 {count} 篇笔记",
    )


def check_paths() -> Check:
    """项目地址 / 知识库 / 编译层的实际解析结果（顺带提示布局）。"""
    try:
        root = vault_path()
    except SystemExit:
        return Check(FAIL, "路径解析失败：项目地址未设置", "运行 sift init --home <项目目录>")

    press = layout()
    if press.is_knowledge:
        home = home_path()
        head = f"新布局：知识库 = {root}"
        detail = (
            f"项目地址：{home} · wiki：{compiled_dir()}"
            if home
            else f"知识库：{root} · wiki：{compiled_dir()}"
        )
        return Check(OK, head, detail)

    return Check(
        OK,
        f"旧布局（兼容模式）：{root}",
        f"wiki：{compiled_dir()} · 想升级结构就运行 sift init --home <项目目录>",
    )


def check_hook(agent: str, path: Path, event: str = "Stop") -> Check:
    """某个 agent 的 hook 里是否已有 sift。"""
    label = _AGENT_LABELS.get(agent, agent)
    entries = _stop_entries(path, event)
    if any(_entry_has_sift(entry) for entry in entries):
        return Check(OK, f"{label} hook 已配置", str(path))
    if not path.is_file():
        return Check(WARN, f"{label} hook 未配置", f"{path} 不存在，运行 sift setup-hooks")
    return Check(WARN, f"{label} hook 未配置", "运行 sift setup-hooks 写入")


def check_antigravity_hook(path: Path | None = None) -> Check:
    """Antigravity 原生 hooks.json：顶层「hook 名 → 事件」映射，Stop 直接列 handler。"""
    target = path or ANTIGRAVITY_HOOKS
    if not target.is_file():
        return Check(WARN, "Antigravity hook 未配置", f"{target} 不存在，运行 sift setup-hooks")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return Check(WARN, "Antigravity hook 未配置", f"{target} 不是合法 JSON")
    if antigravity_hook_configured(data):
        return Check(OK, "Antigravity hook 已配置", str(target))
    return Check(WARN, "Antigravity hook 未配置", "运行 sift setup-hooks 写入")


def check_opencode_hook(path: Path | None = None) -> Check:
    """OpenCode 用自动加载的 plugin 代替 shell hook。"""
    path = path or OPENCODE_PLUGIN
    if path.is_file() and "sift" in path.read_text(encoding="utf-8", errors="replace"):
        return Check(OK, "OpenCode hook 已配置", str(path))
    return Check(WARN, "OpenCode hook 未配置", "运行 sift setup-hooks 写入 plugin")


def _camel_to_snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _codex_sift_slots(hooks_path: Path) -> tuple[list[tuple[int, int]] | None, str]:
    """读取 hooks.json 的 Stop 数组，返回 sift 条目的 (外层索引, 内层索引)。"""
    try:
        data = json.loads(hooks_path.read_text(encoding="utf-8"))
    except OSError:
        return None, f"未找到或无法读取 {hooks_path}"
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, f"{hooks_path} 不是合法 JSON"
    if not isinstance(data, dict):
        return None, f"{hooks_path} 结构异常"
    hooks = data.get("hooks")
    stop = hooks.get("Stop") if isinstance(hooks, dict) else None
    if not isinstance(stop, list):
        return None, f"{hooks_path} 里没有 Stop hook"
    slots: list[tuple[int, int]] = []
    for outer, entry in enumerate(stop):
        if not _entry_has_sift(entry):
            continue
        inner_hooks = entry.get("hooks") if isinstance(entry, dict) else None
        if not isinstance(inner_hooks, list):
            continue
        for inner, hook in enumerate(inner_hooks):
            command = hook.get("command") if isinstance(hook, dict) else None
            if isinstance(command, str) and "sift" in command and "hook" in command:
                slots.append((outer, inner))
    if not slots:
        return None, f"{hooks_path} 里没有 sift Stop hook"
    return slots, ""


def _codex_state_key_candidates(
    hooks_path: Path, outer: int, inner: int
) -> list[str]:
    paths: list[str] = []
    for candidate in (str(hooks_path), str(hooks_path.expanduser()), str(hooks_path.resolve())):
        if candidate and candidate not in paths:
            paths.append(candidate)
    event = _camel_to_snake("Stop")
    return [f"{path}:{event}:{outer}:{inner}" for path in paths]


def _codex_state_trust(table: object) -> str:
    """判断一条 hooks.state 表：trusted / untrusted / uncertain。

    Codex 0.179 写的是 ``trusted_hash = "sha256:..."`` 而不是 ``trusted = true``；
    两者都接受，任一字段异常或互相矛盾都保守按待确认处理。
    """
    if not isinstance(table, dict):
        return "uncertain"
    values: set[bool] = set()
    if "trusted" in table:
        trusted = table["trusted"]
        if not isinstance(trusted, bool):
            return "uncertain"
        values.add(trusted)
    if "trusted_hash" in table:
        trusted_hash = table["trusted_hash"]
        if not isinstance(trusted_hash, str) or not trusted_hash.strip():
            return "uncertain"
        values.add(True)
    if not values:
        return "uncertain"
    if len(values) > 1:
        return "uncertain"
    return "trusted" if next(iter(values)) else "untrusted"


def _codex_state_key_looks_valid(key: str) -> bool:
    return bool(re.search(r":([a-z_]+):\d+:\d+$", key))


def check_codex_trust(config: Path | None = None, hooks: Path | None = None) -> Check:
    """精确判断 Codex 是否信任了 sift 的 Stop hook。

    读取 ``hooks.json`` 定位 sift 条目的外层 / 内层索引，再按 Codex 的
    ``[hooks.state."<hooks.json 路径>:<event>:<outer>:<inner>"]`` 规则匹配
    ``config.toml``；只认 sift 条目自己的记录，无法确认时保守返回 WARN。
    """
    config = config or CODEX_CONFIG
    hooks = hooks or CODEX_HOOKS
    guide = "重启 codex 后运行 /hooks，信任 sift hook 才会执行"
    try:
        text = config.read_text(encoding="utf-8")
    except OSError:
        return Check(WARN, "Codex hook 信任状态未知", f"未找到 {config}；{guide}")
    try:
        data = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, ValueError):
        return Check(
            WARN,
            "Codex hook 信任状态待确认",
            f"无法解析 {config} 中的 hooks.state；{guide}",
        )
    if not isinstance(data, dict):
        return Check(
            WARN,
            "Codex hook 信任状态待确认",
            f"{config} 结构异常；{guide}",
        )
    hooks_section = data.get("hooks")
    state: dict = {}
    if hooks_section is not None:
        if not isinstance(hooks_section, dict):
            return Check(
                WARN,
                "Codex hook 信任状态待确认",
                f"{config} 中的 hooks 结构异常；{guide}",
            )
        raw_state = hooks_section.get("state")
        if raw_state is not None:
            if not isinstance(raw_state, dict):
                return Check(
                    WARN,
                    "Codex hook 信任状态待确认",
                    f"{config} 中的 hooks.state 结构异常；{guide}",
                )
            state = raw_state

    slots, error = _codex_sift_slots(hooks)
    if slots is None:
        return Check(
            WARN,
            "Codex hook 信任状态待确认",
            f"{error}；{guide}",
        )

    matched_keys: list[str] = []
    outcome = "trusted"
    unknown_key_rule = bool(state) and not any(
        _codex_state_key_looks_valid(str(key)) for key in state
    )
    for outer, inner in slots:
        candidates = _codex_state_key_candidates(hooks, outer, inner)
        found = [(key, _codex_state_trust(state[key])) for key in candidates if key in state]
        if not found:
            if unknown_key_rule:
                return Check(
                    WARN,
                    "Codex hook 信任状态待确认",
                    f"未识别到 sift hook 的信任记录；{guide}",
                )
            if outcome == "trusted":
                outcome = "untrusted"
            continue
        values = {value for _, value in found}
        if "uncertain" in values or len(values) > 1:
            return Check(
                WARN,
                "Codex hook 信任状态待确认",
                f"hooks.state 中 sift hook 的信任记录异常或冲突；{guide}",
            )
        if values == {"untrusted"}:
            if outcome == "trusted":
                outcome = "untrusted"
            continue
        matched_keys.extend(key for key, _ in found)

    if outcome == "untrusted":
        return Check(WARN, "Codex hook 尚未信任", guide)
    keys_text = "、".join(matched_keys)
    return Check(
        OK,
        "Codex hook 已信任",
        f"已确认 {len(slots)} 个 sift hook 条目的 hooks.state 记录（{keys_text}）",
    )


def check_skill(agent: str, base: Path, name: str = DEFAULT_SKILL) -> Check:
    """skill 是否安装，以及是否与仓库里的版本一致。"""
    label = _AGENT_LABELS.get(agent, agent)
    dest = base / name / "SKILL.md"
    if not dest.is_file():
        return Check(WARN, f"{label} skill 未安装", "运行 sift setup-skills")

    try:
        expected = render_skill_document(name)
    except (KeyError, OSError):
        return Check(WARN, f"{label} skill 无法比对", f"读取内置 skill {name} 失败")

    if dest.read_text(encoding="utf-8") != expected:
        return Check(WARN, f"{label} skill 已过期", "运行 sift setup-skills 更新到最新")
    return Check(OK, f"{label} skill 已安装且最新", str(dest.parent))


def check_agents() -> Check:
    """能直接跑「总结今天」的 agent 命令行是否就位。"""
    from chatsift.summarize import AGENTS, agent_available

    ready = [agent.label for key, agent in AGENTS.items() if agent_available(key)]
    missing = [f"{agent.label}（{agent.executable}）" for key, agent in AGENTS.items() if not agent_available(key)]

    if not ready:
        return Check(
            FAIL,
            "没有可用的 agent 命令行",
            "装好 claude / codex / opencode / gemini / agy 才能直接跑总结；否则只能用「生成提示词」手动粘贴",
        )

    detail = "可直接跑「总结今天」"
    if missing:
        detail += "；没找到：" + "、".join(missing)
        return Check(WARN, f"可用 agent：{'、'.join(ready)}", detail)
    return Check(OK, f"可用 agent：{'、'.join(ready)}", detail)


def check_api() -> Check:
    """OpenAI 兼容接口是否配齐（可选：给跨 agent 的整体总结用）。"""
    from chatsift import api

    info = api.current()
    if not any(info.values()):
        return Check(
            OK,
            "大模型接口未配置",
            "「汇总当天」「编译 Wiki」「摄入 raw/」要用：sift model set 填地址 / Key / 模型（当天总结不需要）",
        )

    missing = {
        "base_url": "接口地址",
        "api_key": "API Key",
        "model": "模型",
    }
    absent = [label for key, label in missing.items() if not info[key]]
    if absent:
        return Check(
            WARN,
            "大模型接口没配齐",
            "缺：" + "、".join(absent) + "；到设置 → 大模型接口补上",
        )
    return Check(
        OK,
        f"大模型接口已配置：{info['model']}",
        f"{info['base_url']} · Key {api.mask_key(info['api_key'])}",
    )


def recent_notes(root: Path | None = None, limit: int = 3) -> list[Path]:
    """Daily/ 下最近的笔记，新的在前（按日期文件夹排序）。"""
    return iter_notes(root, limit=limit)


def check_recent(root: Path | None = None) -> Check:
    """最近有没有产出笔记，提醒链路是否真的跑通过。"""
    notes = recent_notes(root, limit=1)
    if not notes:
        return Check(WARN, "还没有任何每日笔记", "在 agent 里说「总结今天」试试")
    newest = notes[0]
    return Check(OK, f"最近一篇：{note_label(newest)}", f"{newest}")


def check_layout(root: Path | None = None) -> Check:
    """旧版扁平笔记是否还散在每日笔记目录根下。"""
    if root is None:
        try:
            root = vault_path()
        except SystemExit:
            return Check(WARN, "笔记布局未知", "项目地址未设置，无法检查")
    press = layout()
    daily = root / press.sessions
    if not daily.is_dir():
        return Check(OK, "笔记布局：按日期分文件夹", "还没有笔记")

    # 只关心长得像旧命名的：YYYY-MM-DD-来源.md
    old = [p for p in daily.glob("*.md") if LEGACY_NOTE.match(p.name)]
    if not old:
        return Check(OK, "笔记布局：按日期分文件夹", f"{press.sessions}/日期/来源.md")
    return Check(
        WARN,
        f"有 {len(old)} 篇笔记还是旧布局",
        "运行 sift migrate 搬进日期文件夹",
    )


def check_summaries(root: Path | None = None) -> Check:
    """汇总与编译进度：汇总了几天、编译了多少页。"""
    if root is None:
        try:
            root = vault_path()
        except SystemExit:
            return Check(WARN, "汇总：库路径未知", "先运行 sift init --home <项目目录>")
    if not root.is_dir():
        return Check(WARN, "汇总：库目录不可用", f"检查路径是否拼错：{root}")

    press = layout()
    days = sorted(path.stem for path in (root / press.sources).glob("*.md"))
    compiled_root = compiled_dir(root=root)
    pages = [
        path
        for path in compiled_root.rglob("*.md")
        if ".backups" not in path.parts
        and path.relative_to(compiled_root)
        .as_posix()
        .startswith(("concepts/", "skills/", "procedures/"))
    ]
    if not days:
        return Check(WARN, "还没有当日汇总", "跑一次 sift digest（或界面里的「汇总当天」）")

    detail = f"已汇总 {len(days)} 天 · 编译 {len(pages)} 页 · 最近 {days[-1]}"
    return Check(OK, "当日汇总与编译", detail)


def _mcp_configured(agent: str, path: Path) -> bool:
    """某个 agent 的配置里是否已有 chatsift-wiki 这一项。"""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    if not text.strip():
        return False
    if agent == "codex":
        import tomlkit

        try:
            doc = tomlkit.parse(text)
        except Exception:  # tomlkit 的解析异常类型较杂，统一按「没配」处理
            return False
        servers = doc.get("mcp_servers")
        return servers is not None and MCP_SERVER_NAME in servers

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return False
    if not isinstance(data, dict):
        return False
    container = data.get("mcp" if agent == "opencode" else "mcpServers")
    return isinstance(container, dict) and MCP_SERVER_NAME in container


def check_mcp(paths: dict[str, Path] | None = None) -> Check:
    """SiftWiki 是否已通过 MCP 接入各 agent（只读检查）。"""
    configured: list[str] = []
    missing: list[str] = []
    for agent in MCP_AGENTS:
        if paths is None:
            path = mcp_config_path(agent)
        else:
            path = paths.get(agent)
        label = MCP_LABELS[agent]
        if path is None or not _mcp_configured(agent, path):
            missing.append(label)
        else:
            configured.append(label)

    if not configured:
        return Check(
            WARN,
            "MCP 未注册",
            "运行 sift mcp install，把 SiftWiki 接入 Claude Code / Codex / OpenCode / Gemini / Antigravity",
        )
    if missing:
        return Check(
            OK,
            f"MCP 已注册：{'、'.join(configured)}",
            "未注册：" + "、".join(missing) + "；补跑 sift mcp install",
        )
    return Check(OK, "MCP 已注册到全部 agent", "、".join(configured))


def check_mcp_paths(paths: dict[str, Path] | None = None) -> Check:
    """agent 配置里记录的库路径是否和当前解析结果一致。

    ``sift mcp install`` 写的是「当时的快照」，搬库 / 换布局后必须重跑，
    否则 agent 还在读旧目录。这里只比对，不改配置。
    """
    expected = inherited_env()
    if not expected:
        return Check(
            WARN,
            "MCP 库路径无法比对",
            "当前进程没有 SIFT_HOME / SIFT_VAULT，无法确认 agent 读到哪个库",
        )

    result = path_status(expected=expected, paths=paths)
    stale = [
        MCP_LABELS[item["agent"]]
        for item in result["agents"]
        if item["state"] in ("stale", "missing_env")
    ]

    if stale:
        return Check(
            WARN,
            f"MCP 库路径已过期：{'、'.join(stale)}",
            "重跑 sift mcp install，让 agent 读到新的知识库",
        )
    return Check(
        OK,
        "MCP 库路径与当前配置一致",
        "、".join(f"{key}={value}" for key, value in expected.items()),
    )


def check_wiki_map(root: Path | None = None) -> Check:
    """库内图谱页 ``map.md`` 是否存在、关系块是否落后（只读）。"""
    try:
        folder = compiled_dir(root=root) if root is not None else wiki_root()
    except SystemExit:
        return Check(WARN, "路径未知：无法检查图谱页", "先运行 sift init --home <项目目录>")
    if not folder.is_dir():
        return Check(WARN, "编译层还没生成", "先跑 sift compile 生成概念页")

    index = WikiIndex(folder)
    pages = index.pages()
    if not pages:
        return Check(WARN, f"SiftWiki 还没有页面：{folder}", "先跑 sift compile")

    target = folder / MAP_NAME
    if not target.is_file():
        return Check(
            WARN,
            f"图谱页未生成：{target}",
            "运行 sift wiki map（sift compile 收尾也会自动生成）",
        )

    relations = build_relations(index)
    outdated = [
        page.relative
        for page in pages
        if relations.get(page.relative) and BLOCK_START not in page.text
    ]
    if outdated:
        return Check(
            WARN,
            f"图谱页存在：{target}",
            f"{len(outdated)} 页的相关页面块没刷新，跑 sift wiki link",
        )
    return Check(OK, f"图谱页可用：{target}", f"{len(pages)} 页已生成结构图")


def _manual_failure(schedule_mod, last_run) -> tuple[str, str] | None:
    """最新一条立即运行记录失败且未被同一次 last_run 覆盖时返回 (标题, 摘要)。"""
    try:
        records = schedule_mod.manual_records()
    except Exception:  # noqa: BLE001 - 执行记录读取异常按无记录处理
        return None
    if not isinstance(records, list):
        return None
    latest = next((item for item in records if isinstance(item, dict)), None)
    if latest is None:
        return None
    code = latest.get("exit_code")
    if not isinstance(code, int) or isinstance(code, bool) or code == 0:
        return None
    target = str(latest.get("target") or "未知日期")
    if isinstance(last_run, dict):
        last_code = last_run.get("exit_code")
        same_started = last_run.get("started_at") == latest.get("started_at")
        same_date = (
            not last_run.get("date")
            or not target
            or last_run.get("date") == target
        )
        if (
            last_run.get("trigger") == "now"
            and same_started
            and last_code == code
            and same_date
        ):
            return None
    errors = [str(item) for item in latest.get("errors") or [] if item]
    conflicts = [str(item) for item in latest.get("conflicts") or [] if item]
    if errors:
        reason = f"错误：{errors[0]}"
    elif conflicts:
        reason = f"冲突：{conflicts[0]}"
    else:
        reason = f"退出码 {code}"
    title = f"最近一次立即运行失败（{target}）"
    note = f"{title}：{reason}；运行 sift schedule history 查看"
    return title, note


def check_schedule() -> Check:
    """定时任务配置与系统调度是否就位（只读，不装、不改）。"""
    from chatsift import schedule as schedule_mod

    try:
        last_run = schedule_mod.load_last_run()
    except Exception:  # noqa: BLE001 - 摘要读取异常按缺失处理
        last_run = None
    manual_failure = _manual_failure(schedule_mod, last_run)
    if manual_failure is not None:
        manual_title, manual_note = manual_failure
    else:
        manual_title, manual_note = "", ""

    def with_manual(detail: str) -> str:
        return f"{detail}；{manual_note}" if manual_note else detail

    try:
        config = schedule_mod.load_schedule()
    except schedule_mod.ScheduleError as exc:
        return Check(WARN, "定时任务配置无效", with_manual(str(exc)))
    if config is None:
        hint = "想每天自动总结：sift schedule set --time 23:30 --target today（或 --target yesterday）"
        if manual_failure is not None:
            return Check(WARN, manual_title, with_manual(hint))
        return Check(OK, "定时任务未配置", hint)

    try:
        preflight_issues = schedule_mod.preflight(config)
    except Exception as exc:  # noqa: BLE001 - 预检探测异常按问题项提示，不让体检失败
        preflight_issues = [
            schedule_mod.PreflightIssue(
                schedule_mod.PREFLIGHT_PROBE_ERROR,
                f"启用前检查失败：{exc}",
                "稍后重试，或运行 sift schedule preflight 复查",
            )
        ]
    if preflight_issues:
        preflight_detail = (
            "启用前检查：" + "；".join(schedule_mod.format_preflight_lines(preflight_issues))
        )
    else:
        preflight_detail = "启用前检查：通过"

    def with_preflight(detail: str) -> str:
        return f"{detail}；{preflight_detail}" if detail else preflight_detail

    def finalize(detail: str) -> str:
        return with_manual(with_preflight(detail))

    summary = f"每天 {config.time} · {schedule_mod.TARGET_LABELS[config.target]}"
    try:
        installed = schedule_mod.is_installed()
    except Exception:  # noqa: BLE001 - 只读探测失败按未安装提示
        installed = False
    if not config.enabled:
        tail = (
            "系统里还留着调度条目，运行 sift schedule disable 清理"
            if installed
            else "重新启用用 sift schedule enable"
        )
        if manual_failure is not None:
            return Check(WARN, manual_title, finalize(tail))
        return Check(OK, f"定时任务已停用（{summary}）", finalize(tail))
    if not installed:
        return Check(
            WARN,
            "定时任务已配置但未安装",
            finalize("运行 sift schedule enable 重新注册系统调度（launchd / cron）"),
        )
    try:
        next_at = schedule_mod.next_run(config)
        next_text = f"下次 {next_at:%m-%d %H:%M} · "
    except Exception:  # noqa: BLE001
        next_text = ""
    try:
        retryable = [
            rec for rec in schedule_mod.history_records() if rec.get("retryable")
        ]
    except Exception:  # noqa: BLE001 - 只读体检不让执行记录异常打断
        retryable = []
    if retryable:
        return Check(
            WARN,
            f"定时任务有 {len(retryable)} 条失败或错过补跑窗口",
            finalize(
                "运行 sift schedule history 查看原因并重跑（sift schedule retry YYYY-MM-DD）"
            ),
        )
    if isinstance(last_run, dict):
        code = last_run.get("exit_code")
        if isinstance(code, int) and not isinstance(code, bool) and code != 0:
            day_text = last_run.get("date") or "未知日期"
            errors = [str(item) for item in last_run.get("errors") or [] if item]
            conflicts = [str(item) for item in last_run.get("conflicts") or [] if item]
            parts = [f"日期：{day_text}"]
            if errors:
                parts.append(f"错误：{errors[0]}")
            if conflicts:
                parts.append(f"冲突：{'；'.join(conflicts[:3])}")
            parts.append(
                f"运行 sift schedule show 查看详情；重跑：sift schedule retry {day_text}"
            )
            return Check(
                WARN,
                f"最近一次定时任务执行失败（{day_text}）",
                finalize(" · ".join(parts)),
            )
    detail = (
        f"{next_text}来源：{'、'.join(config.sources)} · "
        f"日志：{schedule_mod.schedule_log_path()}"
    )
    try:
        if not schedule_mod.heartbeat_installed():
            detail += " · 旧系统调度缺少心跳，运行 sift schedule enable 启用漏跑补跑"
    except Exception:  # noqa: BLE001
        pass
    if preflight_issues:
        head = preflight_issues[0].message
        title = (
            f"定时任务启用前检查未通过：{head}"
            if len(preflight_issues) == 1
            else f"定时任务启用前检查未通过（{len(preflight_issues)} 项）：{head}"
        )
        return Check(WARN, title, finalize(detail))
    if manual_failure is not None:
        return Check(WARN, manual_title, finalize(detail))
    return Check(OK, f"定时任务：{summary}", detail)


def _exclusion_skip_summary() -> str:
    """最近跳过摘要：只有计数 / 来源 / 日期，不含路径或正文。"""
    state = exclusions.read_state()
    summarize = state.get("last_summarize")
    hook = state.get("last_hook")
    parts: list[str] = []
    if isinstance(summarize, dict):
        parts.append(
            f"{summarize.get('day')} {summarize.get('source')} "
            f"总结 {summarize.get('excluded')} 个会话"
        )
    if isinstance(hook, dict):
        if parts:
            parts.append(f"hook 1 次（{hook.get('source')}）")
        else:
            parts.append(f"hook 1 次（{hook.get('source')}）")
    return " / ".join(parts) if parts else "暂无跳过记录"


def check_exclusions() -> Check:
    """本地会话排除规则与最近跳过统计（只读，不创建 / 修复文件）。"""
    rules = exclusions.load_rules()
    if rules.invalid:
        first_error = rules.errors[0] if rules.errors else "配置无效"
        return Check(
            WARN,
            "会话排除配置无效（已阻止总结与 hook 写盘）",
            f"{rules.config_path}：{first_error}；修复或删除该文件后恢复",
        )
    if not rules.exists:
        return Check(
            OK,
            "会话排除规则：未配置（默认不生效）",
            f"可选：创建 {rules.config_path} 按项目或会话路径排除敏感来源",
        )
    summary = rules.summary() or "无"
    detail = (
        f"配置：{rules.config_path} · 规则：{summary} · "
        f"最近跳过：{_exclusion_skip_summary()}"
    )
    return Check(OK, f"会话排除规则：{len(rules.rules)} 条生效", detail)


def _hook_activity_time(value: object) -> str:
    text = str(value or "").replace("T", " ")
    return text[:19] if len(text) >= 19 else text


def _hook_activity_distribution(counts: dict) -> str:
    order = (
        "written",
        "skipped_not_summary",
        "skipped_no_text",
        "skipped_internal",
        "skipped_excluded",
        "skipped_invalid_config",
        "failed_write",
        "error",
    )
    parts = [
        f"{hook_status.result_label(name)} {counts.get(name, 0)}"
        for name in order
        if counts.get(name, 0)
    ]
    return " · ".join(parts) if parts else "无"


def check_hook_activity() -> Check:
    """hook 最近触发与跳过原因（只读，不创建 / 修复 / 清空记录文件）。"""
    path = config.hook_status_path()
    if not hook_status.is_enabled():
        return Check(
            OK,
            "hook 运行记录：已关闭（SIFT_HOOK_STATUS=0）",
            f"记录文件：{path}；删除 .env 里的 SIFT_HOOK_STATUS 或设为 1 可重新开启",
        )
    if not path.exists():
        return Check(
            OK,
            "hook 运行记录：暂无触发记录",
            "触发 agent hook 后自动记录；可用 sift hook-status 查看",
        )
    data = hook_status.read(path)
    if data["corrupt"]:
        return Check(
            WARN,
            "hook 运行记录文件损坏（不影响 hook 运行）",
            f"{path}；运行 sift hook-status --clear 重建",
        )
    entries = data["entries"]
    if not entries:
        return Check(
            OK,
            "hook 运行记录：暂无触发记录",
            f"触发 agent hook 后自动记录；可用 sift hook-status 查看（{path}）",
        )

    summary = hook_status.summarize(entries)
    last = summary["last"]
    total = summary["total"]
    distribution = _hook_activity_distribution(summary["counts"])
    when = _hook_activity_time(last["at"])
    if last["result"] in ("failed_write", "error"):
        detail = (
            f"{when} · 共 {total} 条 · {distribution} · "
            "运行 sift doctor 排查；sift hook-status 查看最近记录"
        )
        return Check(
            WARN,
            f"最近一次 hook 触发失败（{last['source']} "
            f"{hook_status.result_label(last['result'])}）",
            detail,
        )
    detail = f"共 {total} 条 · {distribution} · {path}"
    if last["result"] == "written":
        return Check(
            OK,
            f"hook 运行记录：最近写入 {when}（{last['source']}）",
            detail,
        )
    return Check(
        OK,
        f"hook 运行记录：最近 {when} · {last['source']} · "
        f"{hook_status.result_label(last['result'])}",
        detail,
    )


def collect(root: Path | None = None) -> list[Check]:
    """跑一遍全部检查。"""
    return [
        check_vault(root),
        check_paths(),
        check_agents(),
        check_api(),
        check_exclusions(),
        check_hook("claude", CLAUDE_SETTINGS),
        check_codex_trust(),
        check_opencode_hook(),
        check_hook("gemini", GEMINI_SETTINGS, event="AfterAgent"),
        check_antigravity_hook(),
        check_hook_activity(),
        check_skill("claude", CLAUDE_SKILLS),
        check_skill("codex", CODEX_SKILLS),
        check_skill("opencode", OPENCODE_SKILLS),
        check_skill("gemini", GEMINI_SKILLS),
        check_skill("antigravity", ANTIGRAVITY_SKILLS),
        check_mcp(),
        check_mcp_paths(),
        check_wiki_map(root),
        check_layout(root),
        check_summaries(root),
        check_recent(root),
        check_schedule(),
    ]


def has_problem(checks: list[Check]) -> bool:
    return any(check.level in (WARN, FAIL) for check in checks)
