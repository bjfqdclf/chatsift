"""交互式界面：不带子命令运行 ``sift`` 时进入。

纯标准库实现。TTY 下是方向键菜单，非 TTY（管道、CI）退化为编号选择，
任何环境都不会卡住。所有能力都能用普通子命令完成，这里只是把常用操作
摆到桌面上，省掉记参数。
"""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import unicodedata
import webbrowser
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from threading import Event

from chatsift import (
    api,
    compile as wiki_compile,
    digest,
    schedule as schedule_mod,
    setup as quickstart,
    status,
    style,
    summarize,
    wiki_view,
)
from chatsift.config import (
    knowledge_mode,
    set_api_config,
    set_vault_path,
    set_web_port,
    update_env,
    user_config_path,
    vault_origin,
    vault_path,
    web_port,
    web_port_origin,
)
from chatsift.hook import today
from chatsift.hook_setup import configure, resolve_sift_command
from chatsift.locking import BUSY_MESSAGE, OperationLockError, operation_lock
from chatsift.parse import parse_summary
from chatsift.progress import Spinner, spin
from chatsift.skills import (
    ANTIGRAVITY_SKILLS,
    CLAUDE_SKILLS,
    CODEX_SKILLS,
    GEMINI_SKILLS,
    OPENCODE_SKILLS,
    install,
    render_body,
)
from chatsift.vault import compiled_dir, iter_notes, note_label

DEFAULT_SKILL = "sift-daily-summary"

# 用来猜「你装了哪些 agent」，找不到就退回常见几项
SOURCE_MARKERS: tuple[tuple[str, Path], ...] = (
    ("claude", Path.home() / ".claude"),
    ("codex", Path.home() / ".codex"),
    ("opencode", Path.home() / ".local" / "share" / "opencode"),
    ("gemini", Path.home() / ".gemini" / "settings.json"),
    ("antigravity", Path.home() / ".gemini" / "antigravity"),
    ("antigravity", Path.home() / ".gemini" / "antigravity-ide"),
    ("antigravity", Path.home() / ".gemini" / "antigravity-cli"),
)

AGENT_TARGETS = {
    "claude": CLAUDE_SKILLS,
    "codex": CODEX_SKILLS,
    "opencode": OPENCODE_SKILLS,
    "gemini": GEMINI_SKILLS,
    "antigravity": ANTIGRAVITY_SKILLS,
}

AGENT_KEYS = ("claude", "codex", "opencode", "gemini", "antigravity")
AGENT_LABELS = {
    "claude": "Claude Code",
    "codex": "Codex",
    "opencode": "OpenCode",
    "gemini": "Gemini CLI",
    "antigravity": "Antigravity",
}


@dataclass(frozen=True)
class Item:
    """一个菜单项。"""

    key: str
    label: str
    hint: str = ""


MENU: tuple[Item, ...] = (
    Item(
        "quickstart",
        "一键配置",
        "刚装好 sift？建库、装 hook 和 skill 一步到位",
    ),
    Item("summarize_all", "一键总结", "选 agent 和日期，总结后自动汇总并生成 Wiki 页面"),
    Item("summarize", "总结今天", "直接调 agent 跑完并写入笔记，带进度"),
    Item("summarize_date", "按日期总结", "补某一天漏掉的总结（同样直接跑）"),
    Item("digest", "汇总当天", "把各 agent 的总结合并成来源页与待办"),
    Item("compile", "编译 Wiki", "把来源页编译成按概念组织的 wiki 页面"),
    Item("prompt", "生成提示词", "只渲染提示词，自己粘贴给 agent"),
    Item("browse", "查看笔记", "浏览已落盘的每日总结"),
    Item("web", "打开 Wiki 图谱", "后台起本地网页并自动打开浏览器"),
    Item("parse", "解析笔记", "还原成结构化数据（摘要 / JSON）"),
    Item("settings", "设置", "笔记库路径、hook、skill、大模型接口、Web 端口、体检"),
    Item("quit", "退出", ""),
)

# 设置是二级菜单：改配置、装 hook / skill、体检都收在这里，主菜单只留日常操作
SETTINGS_MENU: tuple[Item, ...] = (
    Item("vault", "笔记库路径", "Obsidian 库放哪，写进 ~/.config/chatsift/.env"),
    Item("hook", "配置 hook", "让总结自动落盘：安装 / 移除 / 预览"),
    Item("skill", "配置 skill", "装提示词：安装 / 移除 / 预览"),
    Item("model", "大模型接口", "OpenAI 兼容：自动拉模型列表并选一个"),
    Item("schedule", "定时任务", "按设定时间自动总结：当天执行 / 当天时间总结前一天"),
    Item("web", "Web 端口", "图谱网页端口，写进 ~/.config/chatsift/.env"),
    Item("doctor", "体检", "库目录、agent、hook、skill 的当前状态"),
    Item("uninstall", "卸载 sift", "移除 hook 与 skill，笔记和配置都保留"),
    Item("back", "返回", "回到主菜单"),
)


class QuitRequested(Exception):
    """用户在提示符下按了 q：立刻退出，不再二次确认。"""


# ---------------------------------------------------------------- 渲染与输入

# 提示文字统一从这一「显示列」开始。中文是全角，一个字符占两列，
# 所以不能直接用 str.ljust / f"{:<22}"（那是按字符数补空格）。
HINT_COLUMN = 24


def display_width(text: str) -> int:
    """字符串在终端里占的列数：全角/宽字符算 2，其余算 1。

    ``❯`` ``·`` ``…`` 这类「歧义宽度」(A) 按 1 算——等宽 CJK 字体下它们
    通常就是占一格。
    """
    width = 0
    for char in text:
        if unicodedata.combining(char):
            continue
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width


def pad_to(text: str, column: int) -> str:
    """按显示列补空格，至少留一列间隔。"""
    return text + " " * max(1, column - display_width(text))


TITLE = "ChatSift · 筛知"
SUBTITLE = "每天和 AI 的对话，沉淀成 Obsidian 笔记"
FOOTER = " ↑↓ 选择 · Enter 确认 · q 退出"


def terminal_columns(default: int = 80) -> int:
    """当前终端列数；拿不到（管道 / CI）时用默认值。"""
    try:
        return max(20, shutil.get_terminal_size((default, 24)).columns)
    except OSError:
        return default


def _clip(text: str, columns: int) -> str:
    """按显示列截断，超宽时以 ``…`` 结尾。"""
    if columns <= 0:
        return ""
    if display_width(text) <= columns:
        return text
    out = ""
    width = 0
    for char in text:
        step = display_width(char)
        if width + step > columns - 1:
            break
        out += char
        width += step
    return out + "…"


def _wrap(text: str, columns: int) -> list[str]:
    """按显示列折成多行；每行都不超过 ``columns``，避免终端自动换行。"""
    if columns <= 0:
        return [text]
    parts: list[str] = []
    current = ""
    width = 0
    for char in text:
        step = display_width(char)
        if current and width + step > columns:
            parts.append(current)
            current = ""
            width = 0
        current += char
        width += step
    parts.append(current)
    return parts


def render_menu(
    selected: int,
    items: tuple[Item, ...] = MENU,
    *,
    title: str = TITLE,
    subtitle: str = SUBTITLE,
    columns: int | None = None,
) -> list[str]:
    """把菜单渲染成若干行；非 TTY 不加色，方便测试与管道。

    ``columns`` 给定时按终端宽度折行 / 截断，保证返回的行数就是屏幕实际占用
    的行数——否则终端自动换行会让重绘时的光标上移算错，旧内容越积越多。
    """
    limit = max(10, columns - 1) if columns else 0
    if limit:
        lines = [style.title(_clip(title, limit))]
        lines.extend(style.dim(part) for part in _wrap(subtitle, limit))
        lines.append("")
    else:
        lines = [style.title(title), style.dim(subtitle), ""]

    for index, item in enumerate(items):
        cursor = "❯" if index == selected else " "
        head = f" {cursor} {item.label}"
        hint = item.hint
        if hint and limit:
            head = pad_to(head, HINT_COLUMN)
            room = limit - display_width(head)
            hint = _clip(hint, room) if room > 1 else ""
        elif hint:
            head = pad_to(head, HINT_COLUMN)
        if limit:
            head = _clip(head, limit)
        if index == selected:
            head = style.title(head)
        if hint:
            head += style.dim(hint)
        lines.append(head)

    footer = _clip(FOOTER, limit) if limit else FOOTER
    lines.extend(["", style.dim(footer)])
    return lines


def move_selection(selected: int, delta: int, total: int) -> int:
    """上下移动选择，到头循环。"""
    if total <= 0:
        return 0
    return (selected + delta) % total


_cbreak = {"depth": 0, "fd": None, "saved": None}


@contextlib.contextmanager
def raw_keys():
    """整段读键期间保持 cbreak 模式，退出时恢复。

    每读一个键就切一次终端模式会有代价：切回 canonical 时，那些「还没遇到
    换行」的行缓冲内容会被内核丢掉。按住方向键连发时，两次按键之间的字节
    就落在切换窗口里，表现为偶尔少走一格。

    因此菜单、确认提示这类连续读键的地方用 ``raw_keys()`` 把整段包起来；
    嵌套调用只计数，不会重复切换。非 TTY 下什么都不做。
    """
    if not sys.stdin.isatty():
        yield False
        return

    import termios
    import tty

    if _cbreak["depth"] == 0:
        fd = sys.stdin.fileno()
        try:
            saved = termios.tcgetattr(fd)
            tty.setcbreak(fd)
        except (OSError, termios.error):
            # 说自己是终端却拿不到 termios（伪终端、被重定向）就别硬来
            yield False
            return
        _cbreak["fd"] = fd
        _cbreak["saved"] = saved
    _cbreak["depth"] += 1
    try:
        yield True
    finally:
        _cbreak["depth"] -= 1
        if _cbreak["depth"] == 0:
            fd, saved = _cbreak["fd"], _cbreak["saved"]
            _cbreak["fd"] = _cbreak["saved"] = None
            try:
                termios.tcsetattr(fd, termios.TCSANOW, saved)
            except (OSError, termios.error):
                pass


def read_key() -> str:
    """读一个按键，返回 up / down / enter / space / yes / no / quit / other。

    必须用 ``os.read`` 直接读 fd：``sys.stdin.read`` 会把整块输入预读进
    Python 自己的缓冲区，之后的 ``select`` 就看不到剩余字节，方向键会被吞掉。
    """
    if not sys.stdin.isatty():
        return "enter"

    # 已经处在 raw_keys() 里（菜单、确认提示）就不再切换终端模式
    with raw_keys():
        return _read_key_now()


def _read_key_now() -> str:
    import select

    fd = sys.stdin.fileno()
    first = os.read(fd, 1)
    if not first:
        return "enter"
    char = first.decode("utf-8", "ignore")

    if char == "\x1b":
        # 等一小会儿，避免单独按 Esc 时卡住
        if not select.select([fd], [], [], 0.05)[0]:
            return "other"
        seq = os.read(fd, 2).decode("utf-8", "ignore")
        return {"[A": "up", "[B": "down"}.get(seq, "other")
    if char in ("\r", "\n"):
        return "enter"
    if char in ("q", "Q"):
        return "quit"
    if char == " ":
        return "space"
    if char in ("y", "Y"):
        return "yes"
    if char in ("n", "N"):
        return "no"
    if char == "\x03":
        raise KeyboardInterrupt
    return "other"


def ask(prompt: str, default: str = "") -> str:
    """普通文本输入；输入 q 表示退出，EOF 时返回默认值。"""
    try:
        raw = input(prompt)
    except EOFError:
        return default
    text = raw.strip()
    if text.lower() == "q":
        raise QuitRequested
    return text or default


def confirm(prompt: str, default: bool = False) -> bool:
    """确认；终端里单键生效（y / n / 回车），任何提示下按 q 直接退出。"""
    suffix = "[Y/n]" if default else "[y/N]"

    if not sys.stdin.isatty():
        answer = ask(f"{prompt} {suffix} ")
        if not answer:
            return default
        return answer.lower() in ("y", "yes", "是")

    sys.stdout.write(f"{prompt} {suffix} ")
    sys.stdout.flush()
    with raw_keys():
        while True:
            key = read_key()
            if key == "quit":
                sys.stdout.write("\n")
                raise QuitRequested
            if key == "enter":
                sys.stdout.write("\n")
                return default
            if key == "yes":
                sys.stdout.write("y\n")
                return True
            if key == "no":
                sys.stdout.write("n\n")
                return False
            # 其他键忽略，继续等，避免误触直接跳过


def discard_pending_input() -> None:
    """丢掉任务执行期间缓冲的按键。

    等 agent 跑总结时用户可能按了 q，退出子进程后这些字节还在终端缓冲里；
    不清掉的话，下一个提示会莫名其妙地立刻退出。
    """
    if not sys.stdin.isatty():
        return
    import termios

    try:
        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except (OSError, termios.error):
        pass


# ---------------------------------------------------------------- 菜单循环


def _draw(lines: list[str], previous: int) -> None:
    if previous:
        sys.stdout.write(f"\033[{previous}F\033[J")
    sys.stdout.write("\n".join(lines) + "\n")
    sys.stdout.flush()


def choose(
    items: tuple[Item, ...] = MENU,
    *,
    title: str = TITLE,
    subtitle: str = SUBTITLE,
) -> str | None:
    """让用户选一项，返回 key；退出返回 None。"""
    if not sys.stdin.isatty():
        return _choose_numbered(items, title=title, subtitle=subtitle)

    selected = 0
    drawn = 0
    # 整段菜单期间保持 cbreak：连按方向键时不会有字节漏在模式切换窗口里
    with raw_keys():
        try:
            while True:
                # 每帧重新取宽度：中途拉宽 / 缩窄窗口也不会让自动换行破坏重绘
                lines = render_menu(
                    selected,
                    items,
                    title=title,
                    subtitle=subtitle,
                    columns=terminal_columns(),
                )
                _draw(lines, drawn)
                drawn = len(lines)

                key = read_key()
                if key == "up":
                    selected = move_selection(selected, -1, len(items))
                elif key == "down":
                    selected = move_selection(selected, 1, len(items))
                elif key == "quit":
                    sys.stdout.write("\n")
                    return None
                elif key == "enter":
                    sys.stdout.write("\n")
                    return items[selected].key
        except KeyboardInterrupt:
            sys.stdout.write("\n")
            return None


def _choose_numbered(
    items: tuple[Item, ...], *, title: str = "", subtitle: str = ""
) -> str | None:
    """非 TTY 时的降级：编号选择。"""
    if title:
        print(style.title(title))
        if subtitle:
            print(style.dim(subtitle))
        print()
    for index, item in enumerate(items, start=1):
        line = style.info(f"{index}. {item.label}")
        if item.hint:
            line += style.dim(f" — {item.hint}")
        print(line)
    raw = ask("选择编号（回车退出）：")
    if not raw:
        return None
    if not raw.isdigit() or not 1 <= int(raw) <= len(items):
        print(style.error("编号不对，已退出。"))
        return None
    return items[int(raw) - 1].key


def choose_from(options: list[str], title: str) -> int | None:
    """从一组文本里选一个，返回下标；取消返回 None。"""
    if not options:
        return None
    items = tuple(Item(str(i), text) for i, text in enumerate(options))
    key = choose(items, title=title, subtitle="")
    return None if key is None else int(key)


def render_many(
    cursor: int,
    options: list[str],
    chosen: set[int],
    *,
    title: str,
    confirm_label: str = "确认开始",
    warn: bool = False,
    columns: int | None = None,
) -> list[str]:
    """多选清单的渲染；非 TTY 不加色，方便测试与管道。"""
    limit = max(10, columns - 1) if columns else 0

    def fit(text: str) -> str:
        return _clip(text, limit) if limit else text

    lines = [style.title(fit(title)), ""]
    for index, text in enumerate(options):
        pointer = "❯" if index == cursor else " "
        box = "[x]" if index in chosen else "[ ]"
        line = fit(f" {pointer} {box} {text}")
        lines.append(style.ok(line) if index in chosen else line)
    pointer = "❯" if cursor == len(options) else " "
    lines.append(style.accent(fit(f" {pointer}   {confirm_label}")))
    lines.append("")
    if warn:
        lines.append(style.warn(fit(" 至少选择一个（空格打勾，q 退出）")))
    else:
        lines.append(style.dim(fit(" ↑↓ 移动 · 空格 选择 / 取消 · Enter 确认 · q 退出")))
    return lines


def _choose_many_numbered(
    options: list[str], title: str, confirm_label: str
) -> list[int] | None:
    """非 TTY 时的降级：输入编号，逗号分隔多选。"""
    if title:
        print(style.title(title))
        print()
    for index, text in enumerate(options, start=1):
        print(style.info(f"{index}. [ ] {text}"))
    print(style.accent(f"确认后执行：{confirm_label}"))
    raw = ask("选择编号（逗号分隔，回车退出）：")
    if not raw:
        return None
    picked: set[int] = set()
    for chunk in raw.replace("，", ",").replace(" ", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if not chunk.isdigit() or not 1 <= int(chunk) <= len(options):
            print(style.error(f"编号不对：{chunk}"))
            return None
        picked.add(int(chunk) - 1)
    if not picked:
        return None
    return sorted(picked)


def choose_many(
    options: list[str],
    title: str,
    *,
    confirm_label: str = "确认开始",
    preselected: set[int] | None = None,
) -> list[int] | None:
    """多选：空格打勾 / 取消，回车确认；取消返回 None。

    ``确认开始`` 固定在最后一行；光标停在任何位置按回车都算确认。
    """
    if not options:
        return None
    if not sys.stdin.isatty():
        return _choose_many_numbered(options, title, confirm_label)

    chosen = set(preselected or ())
    cursor = 0
    drawn = 0
    warn = False
    with raw_keys():
        try:
            while True:
                lines = render_many(
                    cursor,
                    options,
                    chosen,
                    title=title,
                    confirm_label=confirm_label,
                    warn=warn,
                    columns=terminal_columns(),
                )
                _draw(lines, drawn)
                drawn = len(lines)
                warn = False

                key = read_key()
                if key == "up":
                    cursor = move_selection(cursor, -1, len(options) + 1)
                elif key == "down":
                    cursor = move_selection(cursor, 1, len(options) + 1)
                elif key == "space":
                    if cursor < len(options):
                        if cursor in chosen:
                            chosen.discard(cursor)
                        else:
                            chosen.add(cursor)
                elif key == "quit":
                    sys.stdout.write("\n")
                    return None
                elif key == "enter":
                    if not chosen:
                        warn = True
                        continue
                    sys.stdout.write("\n")
                    return sorted(chosen)
        except KeyboardInterrupt:
            sys.stdout.write("\n")
            return None


# ---------------------------------------------------------------- 剪贴板与分页


def clipboard_command() -> list[str] | None:
    """挑一个可用的剪贴板命令（macOS / Wayland / X11）。"""
    for name, args in (
        ("pbcopy", ["pbcopy"]),
        ("wl-copy", ["wl-copy"]),
        ("xclip", ["xclip", "-selection", "clipboard"]),
    ):
        if shutil.which(name):
            return args
    return None


def copy_to_clipboard(text: str) -> bool:
    cmd = clipboard_command()
    if not cmd:
        return False
    try:
        subprocess.run(cmd, input=text, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return False
    return True


def page(text: str) -> None:
    """有分页器就交给它，否则直接打印。"""
    if not sys.stdout.isatty():
        print(text)
        return
    pager = os.environ.get("PAGER") or ("less" if shutil.which("less") else "")
    if not pager:
        print(text)
        return
    try:
        subprocess.run([*shlex.split(pager), "-R"], input=text, text=True)
    except OSError:
        print(text)


# ---------------------------------------------------------------- 选择器


def detect_sources() -> list[str]:
    found: list[str] = []
    for name, path in SOURCE_MARKERS:
        if path.exists() and name not in found:
            found.append(name)
    return found or list(AGENT_KEYS)


def pick_source() -> str | None:
    """选来源；「其他」允许手输。"""
    sources = detect_sources()
    options = [f"{name}（已检测到）" for name in sources]
    options.append("其他（手动输入）")
    index = choose_from(options, "来源")
    if index is None:
        return None
    if index == len(sources):
        return ask("来源名（如 cursor）：").lower() or None
    return sources[index]


def pick_summarize_sources() -> list[str] | None:
    """多选能直接跑的 agent；没装命令行的会被标出来，确认后跳过。"""
    keys = list(summarize.AGENTS)
    ready = {key: summarize.agent_available(key) for key in keys}
    options = []
    for key in keys:
        agent = summarize.AGENTS[key]
        if ready[key]:
            options.append(f"{agent.label}（{agent.executable} 已就绪）")
        else:
            options.append(f"{agent.label}（没找到 {agent.executable}）")

    indexes = choose_many(options, "用哪些 agent 总结")
    if not indexes:
        return None

    usable = []
    for index in indexes:
        key = keys[index]
        if ready[key]:
            usable.append(key)
        else:
            agent = summarize.AGENTS[key]
            print(style.warn(f"跳过 {agent.label}：没找到 {agent.executable} 命令。"))
    if not usable:
        print(style.error("选中的 agent 都不可用。装好命令，或改用「生成提示词」自己粘贴。"))
        return None
    return usable


def parse_date(value: str) -> str | None:
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        return None


def pick_date() -> str | None:
    today_iso = today().isoformat()
    yesterday = (today() - timedelta(days=1)).isoformat()
    index = choose_from([f"今天（{today_iso}）", f"昨天（{yesterday}）", "指定日期…"], "日期")
    if index is None:
        return None
    if index == 0:
        return today_iso
    if index == 1:
        return yesterday
    raw = ask("日期 YYYY-MM-DD：")
    iso = parse_date(raw)
    if not iso:
        print(style.error(f"日期格式不对：{raw}"))
    return iso


def note_paths() -> list[Path]:
    """Daily/ 下的笔记，新的在前（兼容旧的扁平布局）。"""
    try:
        vault_path()
    except SystemExit:
        return []
    return iter_notes()


def pick_agent() -> set[str] | None:
    """多选目标 agent：空格打勾 / 取消，回车确认。"""
    options = [AGENT_LABELS[key] for key in AGENT_KEYS]
    indexes = choose_many(options, "目标 agent")
    if not indexes:
        return None
    return {AGENT_KEYS[index] for index in indexes}


# ---------------------------------------------------------------- 各个动作


@contextmanager
def _operation_guard():
    """TUI 动作开始前非阻塞取公共锁；拿到 yield True，忙碌 / 系统错误 yield False。"""
    ctx = operation_lock()
    try:
        acquired = ctx.__enter__()
    except OperationLockError as exc:
        print(style.error(f"\n无法获取操作锁：{exc}"))
        yield False
        return
    exc_info = (None, None, None)
    try:
        if not acquired:
            print(style.warn(f"\n{BUSY_MESSAGE}"))
            yield False
        else:
            yield True
    except BaseException:
        exc_info = sys.exc_info()
        raise
    finally:
        ctx.__exit__(*exc_info)


def run_summary(source: str, day_iso: str, *, ask_open: bool = True) -> str:
    """调 agent 跑一次总结，全程打进度。返回 ok / failed / interrupted。"""
    spinner = Spinner()
    try:
        result = summarize.summarize(
            source,
            date.fromisoformat(day_iso),
            on_stage=spinner.stage,
            on_progress=lambda elapsed, chars: spinner.tick(elapsed, chars),
        )
    except summarize.SummarizeError as exc:
        spinner.done()
        print(style.error(f"\n没成功：{exc}"))
        return "failed"
    except KeyboardInterrupt:
        spinner.done()
        print(style.warn("\n已中断（已写入的部分不受影响：写盘是最后一步，中断时还没写）。"))
        return "interrupted"
    finally:
        spinner.done()

    counts = result.counts
    print()
    print(style.ok(f"  笔记：{result.path}"))
    if result.backup is not None:
        print(style.info(f"  备份：{result.backup}"))
    if counts:
        print(style.info("  条目：" + "  ".join(f"{key}={value}" for key, value in counts.items())))
    excluded_sessions = getattr(getattr(result, "materials", None), "excluded_sessions", 0)
    if excluded_sessions > 0:
        print(style.info(f"  排除：{excluded_sessions} 个会话（命中本地排除规则）"))

    if ask_open and confirm("现在打开这篇笔记吗？"):
        try:
            page(result.path.read_text(encoding="utf-8"))
        except OSError as exc:
            print(style.warn(f"读取失败：{exc}"))
    return "ok"


def _summarize_many(sources: list[str], day_iso: str) -> tuple[list[str], list[str], bool]:
    """按选中的顺序逐个跑。

    返回 ``(成功, 失败, 是否中断)``；中断时不再继续后面的 agent。
    """
    done: list[str] = []
    failed: list[str] = []
    interrupted = False
    for index, source in enumerate(sources):
        if index:
            print()
        status = run_summary(source, day_iso, ask_open=len(sources) == 1)
        if status == "ok":
            done.append(source)
        else:
            failed.append(source)
            if status == "interrupted":
                interrupted = True
                break
    return done, failed, interrupted


def action_summarize() -> None:
    sources = pick_summarize_sources()
    if not sources:
        return
    with _operation_guard() as acquired:
        if not acquired:
            return
        _summarize_many(sources, today().isoformat())


def action_summarize_date() -> None:
    sources = pick_summarize_sources()
    if not sources:
        return
    day_iso = pick_date()
    if not day_iso:
        return
    with _operation_guard() as acquired:
        if not acquired:
            return
        _summarize_many(sources, day_iso)


def action_summarize_all() -> None:
    """一键：选 agent → 选日期 → 逐个总结 → 汇总当天 → 编译 Wiki。"""
    sources = pick_summarize_sources()
    if not sources:
        return
    day_iso = pick_date()
    if not day_iso:
        return

    with _operation_guard() as acquired:
        if not acquired:
            return
        done, failed, interrupted = _summarize_many(sources, day_iso)
        if interrupted:
            print(style.warn("\n已中断：后面的汇总与编译不再执行。"))
            return
        if not done:
            print(style.error("\n没有成功的总结，汇总与编译已取消。"))
            return
        if failed:
            print(style.warn(f"\n没成功：{'、'.join(failed)}（继续用已完成的总结）。"))

        print()
        print(style.accent("── 自动汇总当天 ──"))
        if run_digest(day_iso) == "failed":
            print(style.error("\n汇总没成功，编译已取消。"))
            return
        print()
        print(style.accent("── 自动编译 Wiki ──"))
        run_compile(day_iso)


def run_compile(day_iso: str) -> None:
    """调模型把某天的 DailySiftWiki 编译成概念页，全程打进度。"""
    spinner = Spinner()
    abort = Event()
    try:
        result = spin(
            lambda: wiki_compile.compile_wiki(
                date.fromisoformat(day_iso),
                on_stage=spinner.stage,
                on_progress=spinner.update,
                abort=abort,
            ),
            label="编译中",
            spinner=spinner,
        )
    except wiki_compile.CompileError as exc:
        print(style.error(f"\n没成功：{exc}"))
        return
    except KeyboardInterrupt:
        abort.set()
        print(style.warn("\n已中断：不等模型了，返回后也不会写盘。"))
        return

    if result.skipped:
        print(style.warn(f"{day_iso} 没有变化，跳过（想重跑用 sift compile --force）"))
        return
    if not result.pages:
        print(style.dim(f"{day_iso} 没有需要沉淀的页面"))
        return

    print()
    print(style.ok(f"  页面：{len(result.pages)}"))
    for path in result.pages:
        print(style.info(f"    {path}"))


def run_digest(day_iso: str) -> str:
    """合并当天各来源总结；返回 ok / skipped / failed。"""
    spinner = Spinner()
    abort = Event()
    try:
        result = spin(
            lambda: digest.digest(
                date.fromisoformat(day_iso),
                on_stage=spinner.stage,
                on_progress=spinner.update,
                abort=abort,
            ),
            label="合并中",
            spinner=spinner,
        )
    except digest.DigestError as exc:
        print(style.error(f"\n没成功：{exc}"))
        return "failed"
    except KeyboardInterrupt:
        abort.set()
        print(style.warn("\n已中断：不等模型了，返回后也不会写盘。"))
        return "failed"

    if result.skipped:
        print(style.warn(f"{day_iso} 没有变化，跳过（想重跑用 sift digest --force）"))
        return "skipped"

    print()
    print(style.ok(f"  Wiki：{result.wiki_path}"))
    print(style.ok(f"  TODO：{result.todo_path}"))
    print(style.info(f"  来源：{'、'.join(result.sources)}"))
    return "ok"


def action_digest() -> None:
    day_iso = pick_date()
    if not day_iso:
        return
    with _operation_guard() as acquired:
        if not acquired:
            return
        if run_digest(day_iso) == "ok" and confirm("接着编译进 Wiki 吗？", default=True):
            run_compile(day_iso)


def action_compile() -> None:
    day_iso = pick_date()
    if not day_iso:
        return
    with _operation_guard() as acquired:
        if not acquired:
            return
        run_compile(day_iso)


def action_prompt(preset_date: str | None = None) -> None:
    source = pick_source()
    if not source:
        return
    iso = preset_date or pick_date()
    if not iso:
        return

    try:
        text = render_body(DEFAULT_SKILL, iso, source)
    except KeyError as e:
        print(style.error(f"渲染失败：{e.args[0]}"))
        return

    print()
    if copy_to_clipboard(text):
        print(style.ok(f"已复制 {len(text)} 字符的提示词到剪贴板（{iso} · {source}）。"))
        print(style.dim("去 agent 里粘贴，让它按上面格式总结当天对话即可。"))
        if confirm("要顺便在终端里看一遍吗？"):
            print()
            page(text)
    else:
        print(style.warn(f"没找到可用的剪贴板命令，下面是提示词（{iso} · {source}）："))
        print()
        page(text)


def note_choices(notes: list[Path]) -> list[str]:
    """笔记列表的显示文本：``日期 · 来源`` 右边统一对齐文件大小。"""
    limited = notes[:30]
    labels = [note_label(p) for p in limited]
    width = max((display_width(label) for label in labels), default=0) + 4
    return [
        f"{pad_to(label, width)}{p.stat().st_size // 1024 or 1} KB"
        for label, p in zip(labels, limited, strict=True)
    ]


def action_browse() -> None:
    notes = note_paths()
    if not notes:
        print(style.warn("还没有笔记。先在 agent 里说「总结今天」。"))
        return
    index = choose_from(note_choices(notes), "笔记")
    if index is None:
        return
    path = notes[index]
    page(path.read_text(encoding="utf-8"))


def action_parse() -> None:
    notes = note_paths()
    if not notes:
        print(style.warn("还没有笔记，没什么可解析的。"))
        return
    index = choose_from(note_choices(notes), "笔记")
    if index is None:
        return
    path = notes[index]
    summary = parse_summary(path.read_text(encoding="utf-8"), raw_path=str(path))

    print()
    print(style.title(f"{summary.date} · {summary.source} · schema {summary.schema_version}"))
    counts = summary.counts()
    print(style.info("  " + "  ".join(f"{k}={v}" for k, v in counts.items())))
    if summary.tags:
        print(style.info("  标签：" + " ".join(summary.tags)))
    if summary.projects:
        print(style.info("  项目：" + "、".join(summary.projects)))
    if summary.todos:
        print(style.accent("  待办："))
        for todo in summary.todos:
            print(f"    [{'x' if todo.done else ' '}] {todo.text}")

    if confirm("\n看完整 JSON 吗？"):
        print(json.dumps(summary.model_dump(mode="json"), ensure_ascii=False, indent=2))


def _run_setup(kind: str) -> None:
    """hook / skill 的安装流程：做什么 → 哪些 agent。"""
    action_index = choose_from(["安装或更新", "移除", "预览（不写盘）"], "做什么")
    if action_index is None:
        return
    agents = pick_agent()
    if not agents:
        return

    remove = action_index == 1
    dry_run = action_index == 2
    if kind == "hook":
        lines = configure(agents, None, remove, dry_run)
    else:
        lines = install(agents, remove=remove, dry_run=dry_run)

    print()
    for line in lines:
        print(style.info(f"  {line}"))
    if kind == "hook" and not remove and not dry_run:
        print(style.dim("\n  提示：Codex 首次配置后需重启，并在 /hooks 界面信任 sift hook。"))


def action_setup_hook() -> None:
    _run_setup("hook")


def action_setup_skill() -> None:
    _run_setup("skill")


def vault_status_line() -> str:
    """一行说明当前库路径与来源，给设置页当副标题。"""
    try:
        current = vault_path()
    except SystemExit:
        return "笔记库未设置"
    label = "知识库" if knowledge_mode() else "笔记库"
    return f"{label}：{current}（{vault_origin()}）"


def action_vault() -> None:
    print()
    print(style.info(f"  当前：{vault_status_line()}"))
    print(style.dim(f"  配置：{user_config_path()}"))
    if vault_origin() == "环境变量":
        print(style.warn("  注意：当前值来自 shell 环境变量，优先级高于配置文件；"))
        print(style.warn("        如果一直 export 旧路径，改了这里也不会生效。"))
    print()

    raw = ask("新的库路径（回车保持不变）：")
    if not raw:
        return

    target = Path(raw).expanduser()
    if not target.exists():
        if not confirm(f"{target} 不存在，创建这个目录吗？", default=True):
            return
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            print(style.error(f"创建失败：{exc}"))
            return
    if not target.is_dir():
        print(style.warn("这不是目录，换一个。"))
        return
    if not os.access(target, os.W_OK):
        print(style.warn("目录不可写，换一个。"))
        return

    if knowledge_mode():
        # 新布局：这一项是知识库根（$SIFT_HOME/chatsift-knowledge），只覆盖它本身，
        # 项目地址仍由 SIFT_HOME 决定，避免把两者搅在一起。
        config_file = update_env({"SIFT_KB_DIR": str(target)})
        hint = "之后写入的笔记会放到这个知识库的 raw/sessions/<日期>/<来源>.md。"
    else:
        config_file = set_vault_path(target)
        hint = "之后写入的笔记会放到这个库的 Daily/<日期>/<来源>.md。"

    print()
    print(style.ok(f"  已写入：{config_file}"))
    print(style.info(f"  库路径：{target}"))
    print(style.dim(f"  {hint}"))


def pick_model(base_url: str, api_key: str, *, current: str = "") -> str | None:
    """拉模型列表让用户选；拉不到就退回手输。"""
    print()
    print(style.info("  正在拉取模型列表…"))
    try:
        models = api.list_models(base_url, api_key)
    except api.ApiError as exc:
        print(style.error(f"  拉取失败：{exc}"))
        models = []

    if not models:
        fallback = f"（回车沿用 {current}）" if current else "（留空则不保存）"
        return ask(f"  模型名{fallback}：") or current or None

    print(style.ok(f"  拉取到 {len(models)} 个模型。"))
    index = choose_from(models + ["手动输入模型名…"], "模型")
    if index is None:
        return None
    if index == len(models):
        return ask("  模型名：") or None
    return models[index]


def action_model() -> None:
    """配置 OpenAI 兼容接口：地址 + Key → 拉模型列表 → 选一个存下来。"""
    info = api.current()
    print()
    print(style.info(f"  当前地址：{info['base_url'] or '（未设置）'}"))
    print(style.info(f"  当前 Key：{api.mask_key(info['api_key']) or '（未设置）'}"))
    print(style.info(f"  当前模型：{info['model'] or '（未设置）'}"))
    print(style.dim(f"  配置：{user_config_path()}"))
    print()
    print(style.dim("  这里只保存接口信息，供之后把所有 agent 的总结放在一起做整体总结。"))
    print()

    base_url = ask("接口地址（如 https://api.openai.com/v1，回车保持不变）：") or info["base_url"]
    if not base_url:
        print(style.warn("  没填地址，先不保存。"))
        return

    api_key = ask("API Key（回车保持不变）：") or info["api_key"]
    if not api_key:
        print(style.warn("  没填 Key，先不保存。"))
        return

    model = pick_model(base_url, api_key, current=info["model"])
    if not model:
        return

    changed = (
        base_url != info["base_url"] or api_key != info["api_key"] or model != info["model"]
    )
    if changed:
        config_file = set_api_config(base_url, api_key, model)
        print()
        print(style.ok(f"  已写入：{config_file}"))
        print(style.info(f"  地址：{api.normalize_base(base_url)}"))
        print(style.info(f"  模型：{model}"))
        print(style.dim("  Key 已按 0600 权限保存，只会在本机配置文件里出现。"))
    else:
        print()
        print(style.dim("  配置没有变化，直接测试当前连接。"))

    print()
    print(style.info("  正在测试模型连接…"))
    try:
        elapsed = api.test_connection(base_url, api_key, model)
    except api.ApiError as exc:
        print(style.error(f"  ❌ 连接失败：{exc}"))
        print(style.dim("     配置已保存；检查地址 / Key / 模型名后，可再进来测一次。"))
    else:
        print(style.ok(f"  ✅ 连接成功：{model} 可用（{elapsed:.1f} 秒）"))
    print(style.dim("  已返回设置。"))


def action_uninstall() -> None:
    """卸载 sift 写进 agent 的那部分：hook + skill。笔记与配置一律不动。"""
    print()
    print(style.warn("  即将移除："))
    print(style.info("    · Claude Code、Codex、OpenCode、Gemini CLI 与 Antigravity 的 sift hook"))
    print(style.info("    · 五个 agent 的 sift-daily-summary skill"))
    print()
    print(style.info("  会保留：Obsidian 笔记、~/.config/chatsift/.env、sift 命令本身"))
    print()
    if not confirm("确定卸载吗？"):
        print(style.dim("  已取消。"))
        return

    agents = set(AGENT_KEYS)
    lines = configure(agents, None, True, False)
    lines += install(agents, remove=True)

    print()
    for line in lines:
        print(style.info(f"  {line}"))

    print()
    print(style.ok("  已移除 sift 在 agent 里的 hook 与 skill。"))
    print(style.dim("  笔记与配置都没有动，重新安装只需回设置里点「配置 hook」「配置 skill」。"))
    print()
    print(style.dim("  想把命令本身也删掉，在终端运行："))
    print(style.dim("    uv tool uninstall chatsift"))


def web_status_line(*, origin: bool = False) -> str:
    """一行说明当前 Web 端口；``origin`` 为真时附带配置来源。"""
    value = f"Web 端口：{web_port()}"
    return f"{value}（{web_port_origin()}）" if origin else value


# 交互界面里后台跑的图谱服务；退出 sift 时一并停掉
_WEB: wiki_view.RunningServer | None = None


def stop_web() -> None:
    """停掉后台图谱服务（没启动过就是空操作）。"""
    global _WEB
    if _WEB is not None:
        _WEB.stop()
        _WEB = None


def action_web_open() -> None:
    """主菜单：后台起服务并打开浏览器，重复点不会重复起。"""
    global _WEB
    print()
    try:
        wiki = compiled_dir()
    except SystemExit as exc:
        print(style.warn(f"  {exc}"))
        return

    if not wiki.is_dir() or not any(wiki.rglob("*.md")):
        print(style.warn(f"  {wiki} 里还没有页面，先编译一次再看图谱。"))
        return

    if _WEB is not None and _WEB.thread.is_alive():
        print(style.info(f"  服务已在运行：{_WEB.url}"))
    else:
        try:
            _WEB = wiki_view.start_background(port=web_port())
        except OSError as exc:
            print(style.error(f"  启动失败：{exc}"))
            return
        print(style.ok(f"  已启动：{_WEB.url}"))
        actual = _WEB.server.server_address[1]
        hint = f"  端口 {actual}（配置值 {web_port()}，被占用会自动后移）"
        print(style.dim(hint))

    if webbrowser.open(_WEB.url):
        print(style.dim("  浏览器已打开；退出 sift 时服务自动停止。"))
    else:
        print(style.dim("  浏览器没打开的话，手动访问上面的地址。"))


def action_web_port() -> None:
    """设置：改图谱网页端口，写进用户级 .env。"""
    print()
    print(style.info(f"  当前：{web_status_line(origin=True)}"))
    print(style.dim(f"  配置：{user_config_path()}"))
    if web_port_origin() == "环境变量":
        print(style.warn("  注意：当前值来自 shell 环境变量 SIFT_WEB_PORT，优先级高于配置文件；"))
        print(style.warn("        如果一直 export 旧端口，改了这里也不会生效。"))
    print()

    raw = ask("新的端口（1–65535，回车保持不变）：").strip()
    if not raw:
        return
    if not raw.isdigit() or not (1 <= int(raw) <= 65535):
        print(style.warn("端口要是 1–65535 之间的整数。"))
        return

    try:
        config_file = set_web_port(int(raw))
    except ValueError as exc:
        print(style.warn(str(exc)))
        return

    was_running = _WEB is not None
    stop_web()
    print()
    print(style.ok(f"  已写入：{config_file}"))
    print(style.info(f"  Web 端口：{int(raw)}"))
    hint = "  下次「打开 Wiki 图谱」或 sift wiki serve 生效。"
    if was_running:
        hint = "  正在运行的服务已停止，下次打开会用新端口。"
    print(style.dim(hint))


def _schedule_history_menu(current: schedule_mod.Schedule | None) -> None:
    """查看定时任务执行记录，并可直接重跑失败 / 错过窗口的日期。"""
    payload = schedule_mod.history_payload()
    records = payload.get("records") or []
    print()
    print(style.info(f"  执行记录：{payload.get('total', len(records))} 条"))
    if not records:
        print(style.dim("  还没有执行记录"))
        return
    for rec in records:
        status = rec.get("status")
        label = rec.get("status_label") or status or ""
        target = rec.get("target") or "—"
        slot = (rec.get("slot_at") or "").replace("T", " ")[:16] or "—"
        started = (rec.get("started_at") or "").replace("T", " ")[:19] or "尚未补跑"
        line = (
            f"  {target}  {label}  原定 {slot}  实际 {started}  "
            f"尝试 {rec.get('attempts', 0)} 次"
        )
        if status in ("ok", "preexisting"):
            print(style.ok(line))
        elif status == "running":
            print(style.info(line))
        else:
            print(style.warn(line))
        if rec.get("last_error"):
            print(style.dim(f"      原因：{rec['last_error']}"))
    retryable = [rec for rec in records if rec.get("retryable")]
    if not retryable:
        return
    options = [f"重新运行 {rec['target']}（{rec.get('status_label', '')}）" for rec in retryable]
    options.append("返回")
    choice = choose_from(options, "选择要重跑的日期")
    if choice is None or choice == len(options) - 1:
        return
    target = retryable[choice]["target"]
    if current is None:
        try:
            current = schedule_mod.load_schedule()
        except schedule_mod.ScheduleError as exc:
            print(style.warn(f"  {exc}"))
            return
    if current is None:
        print(style.warn("  还没有配置定时任务"))
        return
    try:
        result = schedule_mod.retry_target(
            current, date.fromisoformat(target), trigger=schedule_mod.TRIGGER_MANUAL
        )
    except schedule_mod.ScheduleError as exc:
        print(style.error(f"  重跑失败：{exc}"))
        return
    if result.exit_code == 0:
        print(style.ok(f"  已重跑 {target}"))
    else:
        print(style.warn(f"  {target} 重跑失败，原因已记入执行记录"))


def _print_schedule_preflight(config: schedule_mod.Schedule, indent: str = "  ") -> list:
    """展示一份定时任务配置的启用前预检结果，返回问题列表。"""
    issues = schedule_mod.preflight(config)
    if not issues:
        print(style.ok(f"{indent}启用前检查：通过"))
        return issues
    print(style.warn(f"{indent}启用前检查发现 {len(issues)} 个问题："))
    for issue in issues:
        print(style.warn(f"{indent}  - {issue.message}"))
        if issue.hint:
            print(style.dim(f"{indent}    建议：{issue.hint}"))
    return issues


def action_schedule() -> None:
    """设置：定时任务（当天执行 / 当天时间执行前一天的总结）。"""
    print()
    try:
        current = schedule_mod.load_schedule()
    except schedule_mod.ScheduleError as exc:
        print(style.warn(f"  {exc}"))
        current = None
    installed = schedule_mod.is_installed()
    if current is None:
        print(style.info("  当前：未配置定时任务"))
    else:
        if current.enabled and installed:
            state = "已启用"
        elif not current.enabled:
            state = "已停用"
        else:
            state = "已启用，但系统调度还没安装"
        print(style.info(f"  当前：{state}"))
        for line in schedule_mod.format_schedule(current):
            print(style.dim(f"    {line}"))
        next_at = schedule_mod.next_run(current)
        target_day = schedule_mod.resolve_target(current.target, next_at)
        print(style.dim(f"    下次执行：{next_at:%Y-%m-%d %H:%M} → 总结 {target_day.isoformat()}"))
        _print_schedule_preflight(current, indent="    ")
    print(style.dim(f"  日志：{schedule_mod.schedule_log_path()}"))
    print()

    options = (
        ["设置定时任务", "查看执行记录", "返回"]
        if current is None
        else ["设置 / 更新定时任务", "停用并移除定时任务", "查看执行记录", "返回"]
    )
    index = choose_from(options, "定时任务")
    if index is None:
        return
    choice = options[index]
    if choice == "返回":
        return
    if choice == "查看执行记录":
        _schedule_history_menu(current)
        return
    if choice == "停用并移除定时任务":
        if current is None:
            return
        if not confirm("停用并移除系统里的定时任务吗？（配置会保留为已停用）"):
            return
        try:
            changed = schedule_mod.uninstall()
        except schedule_mod.ScheduleError as exc:
            print(style.error(f"  移除失败：{exc}"))
            return
        disabled = schedule_mod.Schedule.from_dict({**current.to_dict(), "enabled": False})
        schedule_mod.save_schedule(disabled)
        print(style.ok("  已停用定时任务"))
        print(style.dim("  系统调度条目已移除" if changed else "  系统里本来就没有调度条目"))
        return

    default_time = current.time if current is not None else schedule_mod.DEFAULT_TIME
    raw = ask(f"每天执行时间 HH:MM [{default_time}]：").strip()
    try:
        scheduled_time = schedule_mod.normalize_time(raw or default_time)
    except ValueError as exc:
        print(style.warn(f"  {exc}"))
        return

    target_index = choose_from(
        [schedule_mod.TARGET_LABELS[target] for target in schedule_mod.TARGETS],
        "到点总结哪一天",
    )
    if target_index is None:
        return
    target = schedule_mod.TARGETS[target_index]

    try:
        sources = schedule_mod.default_sources()
    except ValueError as exc:
        print(style.warn(f"  {exc}"))
        return
    print(style.info(f"  总结来源：{'、'.join(sources)}（默认来源）"))

    with_wiki = confirm(
        "总结后继续汇总并编译 Wiki 吗？", default=current.pipeline if current is not None else True
    )
    try:
        config = schedule_mod.Schedule(
            time=scheduled_time,
            target=target,
            sources=sources,
            model=current.model if current is not None else "",
            pipeline=with_wiki,
            enabled=True,
        )
    except ValueError as exc:
        print(style.warn(f"  {exc}"))
        return

    print()
    issues = _print_schedule_preflight(config, indent="  ")
    print()
    for line in schedule_mod.format_schedule(config):
        print(style.info(f"  {line}"))
    if not confirm("\n按上面配置安装定时任务吗？", default=not issues):
        return
    try:
        result = schedule_mod.install(config)
    except schedule_mod.ScheduleError as exc:
        print(style.error(f"  安装失败：{exc}"))
        return
    config_file = schedule_mod.save_schedule(config)
    next_at = schedule_mod.next_run(config)
    target_day = schedule_mod.resolve_target(config.target, next_at)
    where = result.path if result.backend == "launchd" else "crontab"
    print(style.ok(f"  已安装：{result.backend} · {where}"))
    print(style.info(f"  下次执行：{next_at:%Y-%m-%d %H:%M} → 总结 {target_day.isoformat()}"))
    print(style.dim(f"  配置：{config_file}"))
    print(style.dim(f"  日志：{schedule_mod.schedule_log_path()}"))


def action_settings() -> None:
    """设置二级菜单：改配置、装 hook / skill、体检。"""
    while True:
        print()
        key = choose(SETTINGS_MENU, title="设置", subtitle=f"{vault_status_line()} · {web_status_line()}")
        if key is None:  # 在设置里按 q 也是直接退出整个程序
            raise QuitRequested
        if key == "back":
            return
        SETTINGS_ACTIONS[key]()
        print()


def action_doctor() -> None:
    print()
    checks = status.collect()
    for check in checks:
        if check.level == status.OK:
            head = style.ok(f"  {check.icon} {check.title}")
        elif check.level == status.FAIL:
            head = style.error(f"  {check.icon} {check.title}")
        else:
            head = style.warn(f"  {check.icon} {check.title}")
        print(head)
        if check.detail:
            print(style.dim(f"     {check.detail}"))
    if status.has_problem(checks):
        print(style.warn("\n  有需要处理的项目：主菜单「一键配置」可以一次修完，"))
        print(style.warn("  也可以回「设置」里逐项修（笔记库路径 / hook / skill / MCP）。"))
    else:
        print(style.ok("\n  一切正常。"))


def action_quickstart() -> None:
    """一键配置：建库 → 装 hook → 装 skill → 体检，给刚装好 sift 的人。"""
    print()

    try:
        current = vault_path()
    except SystemExit:
        current = None

    home: Path | None = None
    if current is None:
        default = quickstart.default_home()
        raw = ask(f"项目地址（知识库建在 <项目地址>/chatsift-knowledge）[{default}]：")
        home = Path(raw or default).expanduser()
        print(style.dim(f"  知识库：{home / 'chatsift-knowledge'}"))
    else:
        print(style.dim(f"  已有知识库：{current}"))

    detected = quickstart.detect_agents()
    auto = "、".join(AGENT_LABELS.get(key, key) for key in detected) or "没检测到"
    options = [
        f"自动检测：{auto}",
        "全部五个：Claude Code、Codex、OpenCode、Gemini CLI、Antigravity",
        "手动选择",
    ]
    index = choose_from(options, "配置哪些 agent")
    if index is None:
        return

    agents: str | None = None
    if index == 1:
        agents = ",".join(AGENT_KEYS)
    elif index == 2:
        picked = pick_agent()
        if not picked:
            return
        agents = ",".join(key for key in AGENT_KEYS if key in picked)

    picked = quickstart.parse_agents(agents) or quickstart.detect_agents()
    with_mcp = bool(picked) and confirm(
        "顺便注册 chatsift-wiki MCP（让 agent 只读检索 wiki/）吗？", default=True
    )

    try:
        preview = quickstart.run(home, agents=agents, mcp=with_mcp, dry_run=True)
        for tone, text in quickstart.summary(preview):
            print(getattr(style, tone)(f"  {text}"))
        if not confirm("\n按上面的计划配置吗？", default=True):
            return
        report = quickstart.run(home, agents=agents, mcp=with_mcp)
    except ValueError as exc:
        print(style.error(str(exc)))
        return

    print()
    for tone, text in quickstart.summary(report):
        print(getattr(style, tone)(f"  {text}"))

    checks = status.collect()
    bad = [check for check in checks if check.level != status.OK]
    print()
    print(style.info(f"  体检：{len(checks) - len(bad)}/{len(checks)} 项通过"))
    print(style.dim("\n  下一步："))
    for line in quickstart.next_steps(report):
        print(style.dim(f"    {line}"))


ACTIONS = {
    "quickstart": action_quickstart,
    "summarize_all": action_summarize_all,
    "summarize": action_summarize,
    "summarize_date": action_summarize_date,
    "digest": action_digest,
    "compile": action_compile,
    "prompt": action_prompt,
    "browse": action_browse,
    "web": action_web_open,
    "parse": action_parse,
    "settings": action_settings,
}

SETTINGS_ACTIONS = {
    "vault": action_vault,
    "hook": action_setup_hook,
    "skill": action_setup_skill,
    "model": action_model,
    "schedule": action_schedule,
    "web": action_web_port,
    "doctor": action_doctor,
    "uninstall": action_uninstall,
}


# ---------------------------------------------------------------- 入口


def run() -> int:
    """交互主循环。"""
    print(style.dim(f"sift hook 将使用命令：{resolve_sift_command()}"))
    print(style.dim("提示：任何提示符下按 q 直接退出（任务执行中除外）。"))

    try:
        while True:
            key = choose()
            if key is None or key == "quit":
                break

            try:
                ACTIONS[key]()
            except KeyboardInterrupt:
                print(style.warn("\n已取消。"))
            except QuitRequested:
                raise
            except Exception as exc:  # 单个动作出错不该踢出整个界面
                print(style.error(f"\n出错了：{exc}"))
            finally:
                # 任务期间按的键一律作废，别让迟到的 q 在下个提示里引爆
                discard_pending_input()

            print()
    except QuitRequested:
        print()
    finally:
        stop_web()

    print(style.dim("再见。"))
    return 0
