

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
