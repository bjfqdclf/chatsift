"""vault 写入测试：把当日总结写入 Daily/。"""

from datetime import date

from chatsift.vault import write_daily_summary


def test_write_daily_summary(tmp_path, monkeypatch):
    import chatsift.vault as vault

    monkeypatch.setattr(vault, "vault_path", lambda: tmp_path)

    markdown = "---\ndate: 2026-11-30\nsource: claude\n---\n\n## 今日问题清单\n- 问题一\n"
    path = write_daily_summary(date(2026, 11, 30), "claude", markdown)

    assert path == tmp_path / "Daily" / "2026-11-30-claude.md"
    assert path.read_text(encoding="utf-8") == markdown.rstrip() + "\n"


def test_write_daily_summary_overwrites(tmp_path, monkeypatch):
    import chatsift.vault as vault

    monkeypatch.setattr(vault, "vault_path", lambda: tmp_path)

    first = write_daily_summary(date(2026, 11, 30), "claude", "# 第一次\n")
    second = write_daily_summary(date(2026, 11, 30), "claude", "# 第二次\n")

    assert first == second
    assert second.read_text(encoding="utf-8") == "# 第二次\n"
