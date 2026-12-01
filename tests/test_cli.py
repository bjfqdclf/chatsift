

def test_setup_hooks_command_does_not_clobber_subcommand_name():
    """--command 曾把子命令名覆盖成 None，导致 `sift` 误判为无子命令而打印帮助。"""
    from chatsift.cli import build_parser

    parser = build_parser()
    args = parser.parse_args(["setup-hooks", "--dry-run"])
    assert args.command == "setup-hooks"
    assert args.func.__name__ == "cmd_setup_hooks"

    args = parser.parse_args(["setup-hooks", "--command", "/x/sift hook"])
    assert args.hook_command == "/x/sift hook"
    assert args.command == "setup-hooks"


def test_user_config_path_follows_xdg(monkeypatch, tmp_path):
    from chatsift import config

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config.user_config_path() == tmp_path / "chatsift" / ".env"


def test_user_config_path_defaults_to_dot_config(monkeypatch, tmp_path):
    from chatsift import config

    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert config.user_config_path() == tmp_path / ".config" / "chatsift" / ".env"


def test_vault_path_error_mentions_user_config(monkeypatch):
    import pytest

    from chatsift import config

    monkeypatch.delenv("SIFT_VAULT", raising=False)
    with pytest.raises(SystemExit) as excinfo:
        config.vault_path()
    assert "chatsift" in str(excinfo.value)


def test_version_flag_prints_version(capsys):
    import pytest

    from chatsift.cli import build_parser

    with pytest.raises(SystemExit) as excinfo:
        build_parser().parse_args(["--version"])

    assert excinfo.value.code == 0
    assert capsys.readouterr().out.strip().startswith("sift ")


def test_package_version_never_empty():
    from chatsift.cli import package_version

    assert package_version().strip()


def test_migrate_command_moves_legacy_notes(tmp_path, monkeypatch, capsys):
    from chatsift import cli, config

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    daily = tmp_path / "Daily"
    daily.mkdir()
    (daily / "2026-11-30-claude.md").write_text("x", encoding="utf-8")

    args = cli.build_parser().parse_args(["migrate"])
    args.func(args)

    assert (daily / "2026-11-30" / "claude.md").is_file()
    assert "已移动" in capsys.readouterr().out
    assert config.vault_path() == tmp_path


def test_migrate_dry_run_reports_without_moving(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    daily = tmp_path / "Daily"
    daily.mkdir()
    (daily / "2026-11-30-claude.md").write_text("x", encoding="utf-8")

    args = cli.build_parser().parse_args(["migrate", "--dry-run"])
    args.func(args)

    assert (daily / "2026-11-30-claude.md").is_file()
    assert "预览" in capsys.readouterr().out


def test_migrate_reports_nothing_to_do(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    (tmp_path / "Daily").mkdir()

    args = cli.build_parser().parse_args(["migrate"])
    args.func(args)

    assert "没有需要迁移" in capsys.readouterr().out


def test_parse_locates_note_in_date_folder(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    day = tmp_path / "Daily" / "2026-11-30"
    day.mkdir(parents=True)
    (day / "claude.md").write_text(
        "---\ndate: 2026-11-30\nsource: claude\n---\n\n## 今日完成\n- 做完了\n", encoding="utf-8"
    )

    args = cli.build_parser().parse_args(["parse", "--date", "2026-11-30", "--source", "claude"])
    args.func(args)

    assert "2026-11-30" in capsys.readouterr().out


def test_parse_falls_back_to_legacy_path(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    daily = tmp_path / "Daily"
    daily.mkdir()
    (daily / "2026-11-30-claude.md").write_text(
        "---\ndate: 2026-11-30\nsource: claude\n---\n\n## 今日完成\n- 做完了\n", encoding="utf-8"
    )

    args = cli.build_parser().parse_args(["parse", "--date", "2026-11-30", "--source", "claude"])
    args.func(args)

    assert "2026-11-30" in capsys.readouterr().out
