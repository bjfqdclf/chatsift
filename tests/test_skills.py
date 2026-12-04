"""skill 渲染与安装测试：片段展开、占位符、循环检测、安装/幂等/移除/备份。"""

import json

import pytest

from chatsift import skills as sk
from chatsift.skills import (
    BACKUP_DIR_NAME,
    _expand_includes,
    _parse_frontmatter,
    get_skill,
    install,
    list_skills,
    render_body,
    render_skill_document,
)

NAME = "sift-daily-summary"


def test_list_skills_finds_daily_summary():
    names = [s.name for s in list_skills()]
    assert NAME in names


def test_skill_has_frontmatter_fields():
    skill = get_skill(NAME)
    assert skill.description
    assert skill.version
    assert "fragments/rules.md" in skill.body


def test_parse_frontmatter():
    meta, body = _parse_frontmatter('---\nname: x\nversion: "1.0.0"\n---\n\nhello\n')
    assert meta == {"name": "x", "version": "1.0.0"}
    assert body == "hello\n"


def test_parse_frontmatter_without_block():
    meta, body = _parse_frontmatter("hello\n")
    assert meta == {}
    assert body == "hello\n"


def test_render_body_substitutes_placeholders():
    text = render_body(NAME, date="2026-11-30", source="claude")
    assert "2026-11-30" in text
    assert "source: claude" in text
    # 片段已展开
    assert "{{include" not in text
    # 八个板块各出现一次
    for heading in (
        "## 今日完成",
        "## 问题与答案",
        "## 学到的知识点",
        "## 技能与套路",
        "## 代码 / 命令 / 配置",
        "## 结论与决策",
        "## 待办",
        "## 未解决 / 待确认",
    ):
        assert text.count(heading) == 1


def test_render_skill_document_keeps_frontmatter_and_placeholders_semantics():
    doc = render_skill_document(NAME)
    assert doc.startswith("---\n")
    assert f"name: {NAME}" in doc
    assert "{{include" not in doc
    assert "今天" in doc
    assert "本来源名" in doc
    assert "2026-11-30" not in doc


def test_expand_includes_rejects_escape(tmp_path):
    (tmp_path / "SKILL.md").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError):
        _expand_includes("{{include ../outside.md}}", tmp_path)


def test_expand_includes_rejects_cycle(tmp_path):
    (tmp_path / "a.md").write_text("{{include b.md}}", encoding="utf-8")
    (tmp_path / "b.md").write_text("{{include a.md}}", encoding="utf-8")
    with pytest.raises(ValueError):
        _expand_includes("{{include a.md}}", tmp_path)


def test_expand_includes_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        _expand_includes("{{include nope.md}}", tmp_path)


def test_get_skill_unknown_raises_with_hint():
    with pytest.raises(KeyError) as exc:
        get_skill("nope")
    assert NAME in str(exc.value)


def _read(path):
    return path.read_text(encoding="utf-8")


def test_install_writes_skill_to_both_agents(tmp_path):
    claude, codex = tmp_path / "claude", tmp_path / "codex"

    lines = install({"claude", "codex"}, roots={"claude": claude, "codex": codex}, names=[NAME])
    assert len(lines) == 2

    for base in (claude, codex):
        target = base / NAME / "SKILL.md"
        assert target.is_file()
        assert _read(target).startswith("---\n")
        assert f"name: {NAME}" in _read(target)


def test_install_reports_no_overwrite_on_first_install(tmp_path):
    """全新安装不应谎称「覆盖旧版」，也不应产生备份。"""
    base = tmp_path / "claude"
    lines = install({"claude"}, roots={"claude": base}, names=[NAME])
    assert "覆盖旧版" not in lines[0]
    assert not (base / BACKUP_DIR_NAME).exists()


def test_install_is_idempotent(tmp_path):
    roots = {"claude": tmp_path / "claude"}
    first = install({"claude"}, roots=roots, names=[NAME])
    second = install({"claude"}, roots=roots, names=[NAME])
    assert "已安装" in first[0]
    assert "无变更" in second[0]


def test_install_backs_up_previous_version(tmp_path):
    base = tmp_path / "claude"
    target = base / NAME / "SKILL.md"
    target.parent.mkdir(parents=True)
    target.write_text("old", encoding="utf-8")

    install({"claude"}, roots={"claude": base}, names=[NAME])

    backups = list((base / BACKUP_DIR_NAME).glob(f"{NAME}.SKILL.md.*"))
    assert len(backups) == 1
    assert _read(backups[0]) == "old"
    assert "name: " in _read(target)


def test_install_remove(tmp_path):
    base = tmp_path / "claude"
    roots = {"claude": base}
    install({"claude"}, roots=roots, names=[NAME])

    lines = install({"claude"}, remove=True, roots=roots, names=[NAME])
    assert "已移除" in lines[0]
    assert not (base / NAME).exists()


def test_install_remove_when_absent(tmp_path):
    lines = install({"claude"}, remove=True, roots={"claude": tmp_path / "claude"}, names=[NAME])
    assert "未安装" in lines[0]


def test_install_dry_run_does_not_write(tmp_path):
    base = tmp_path / "claude"
    lines = install({"claude"}, dry_run=True, roots={"claude": base}, names=[NAME])
    assert "dry-run" in lines[0]
    assert not (base / NAME).exists()


def test_install_failure_keeps_existing_on_dry_run_with_existing(tmp_path):
    """dry-run 下即使已有旧版本也不应改动文件。"""
    base = tmp_path / "claude"
    target = base / NAME / "SKILL.md"
    target.parent.mkdir(parents=True)
    target.write_text("old", encoding="utf-8")

    install({"claude"}, dry_run=True, roots={"claude": base}, names=[NAME])
    assert _read(target) == "old"
