"""契约一致性：skill 片段里的板块标题必须与 schemas.SECTION_FIELDS 对齐。

防止两处各改一半导致解析器与提示词漂移。
"""

import re
from pathlib import Path

from chatsift.schemas import SCHEMA_VERSION, SECTION_FIELDS
from chatsift.skills import SKILLS_ROOT

SKILL_DIR = SKILLS_ROOT / "sift-daily-summary"
SECTIONS_DIR = SKILL_DIR / "fragments" / "sections"

HEADING_RE = re.compile(r"^## (.+)$", re.MULTILINE)


def _fragment_headings() -> list[str]:
    headings: list[str] = []
    for path in sorted(SECTIONS_DIR.glob("*.md")):
        match = HEADING_RE.search(path.read_text(encoding="utf-8"))
        assert match, f"{path.name} 缺少二级标题"
        headings.append(match.group(1).strip())
    return headings


def test_section_fragments_match_contract():
    assert _fragment_headings() == list(SECTION_FIELDS.keys())


def test_schema_version_matches_frontmatter_contract():
    text = (SKILL_DIR / "fragments" / "output.md").read_text(encoding="utf-8")
    assert f"schema: {SCHEMA_VERSION}" in text


def test_skill_version_bumped():
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert 'version: "2.' in text


def test_contract_has_eight_sections():
    assert len(SECTION_FIELDS) == 8
    assert Path(SECTIONS_DIR).is_dir()
