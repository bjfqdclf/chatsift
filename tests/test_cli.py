import json


def test_configure_stdio_enables_line_buffering_for_piped_output(monkeypatch):
    from chatsift import cli

    calls: list[dict] = []

    class FakeStream:
        def reconfigure(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(cli.sys, "stdout", FakeStream())
    monkeypatch.setattr(cli.sys, "stderr", FakeStream())
    cli.configure_stdio()

    assert calls == [{"line_buffering": True}, {"line_buffering": True}]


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


def test_mcp_print_outputs_all_agents(capsys):
    from chatsift.cli import build_parser

    args = build_parser().parse_args(["mcp", "print"])
    assert args.action == "print"
    args.func(args)
    out = capsys.readouterr().out

    assert "[mcp_servers.chatsift-wiki]" in out
    assert '"chatsift-wiki"' in out
    assert ".claude.json" in out and ".gemini" in out
    assert "Antigravity" in out and "mcp_config.json" in out


def test_mcp_print_single_agent_http(capsys):
    from chatsift.cli import build_parser

    args = build_parser().parse_args(
        ["mcp", "print", "--agent", "codex", "--transport", "http", "--url", "http://h:1/mcp"]
    )
    args.func(args)
    out = capsys.readouterr().out

    assert 'url = "http://h:1/mcp"' in out
    assert ".claude.json" not in out


def test_mcp_defaults_to_serve():
    from chatsift.cli import build_parser

    args = build_parser().parse_args(["mcp"])
    assert args.func.__name__ == "cmd_mcp_serve"
    assert args.transport == "stdio"
    assert args.port == 8765
    assert getattr(args, "token", None) is None

    args = build_parser().parse_args(["mcp", "serve", "--transport", "http", "--port", "9100"])
    assert args.func.__name__ == "cmd_mcp_serve"
    assert args.command == "mcp"
    assert args.port == 9100


def test_mcp_serve_token_flag_env_and_warnings(monkeypatch, capsys):
    from chatsift import cli, mcp_server

    calls: list[dict[str, object]] = []
    monkeypatch.setattr(mcp_server, "serve", lambda **kwargs: calls.append(kwargs))
    monkeypatch.delenv("SIFT_MCP_TOKEN", raising=False)

    args = cli.build_parser().parse_args(
        ["mcp", "serve", "--transport", "http", "--host", "0.0.0.0", "--token", "abc"]
    )
    args.func(args)
    err = capsys.readouterr().err
    assert "只读，已启用 Bearer Token 鉴权" in err
    assert "HTTP 鉴权：Bearer Token 已启用" in err
    assert calls[-1]["token"] == "abc"
    assert calls[-1]["host"] == "0.0.0.0"

    monkeypatch.setenv("SIFT_MCP_TOKEN", "env-token")
    args = cli.build_parser().parse_args(["mcp", "serve", "--transport", "http"])
    args.func(args)
    err = capsys.readouterr().err
    assert "无鉴权" not in err
    assert "Bearer Token 已启用" in err
    assert calls[-1]["token"] == "env-token"

    args = cli.build_parser().parse_args(
        ["mcp", "serve", "--transport", "http", "--token", "flag-wins"]
    )
    args.func(args)
    capsys.readouterr()
    assert calls[-1]["token"] == "flag-wins"

    # stdio 模式忽略 token，也不向 stderr 打印提示
    args = cli.build_parser().parse_args(["mcp", "serve", "--token", "ignored"])
    args.func(args)
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""
    assert calls[-1]["token"] is None


def test_mcp_defaults_view_save_backup_clear(monkeypatch, tmp_path, capsys):
    import pytest

    from chatsift import cli, config

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    for key in ("SIFT_MCP_SEARCH_SCOPE", "SIFT_MCP_SEARCH_LIMIT"):
        monkeypatch.delenv(key, raising=False)

    args = cli.build_parser().parse_args(["mcp", "defaults"])
    args.func(args)
    out = capsys.readouterr().out
    assert "scope=all（来源：未设置）" in out
    assert "limit=8（来源：未设置）" in out
    assert not (tmp_path / "chatsift" / ".env").exists()

    args = cli.build_parser().parse_args(
        ["mcp", "defaults", "--scope", "daily", "--limit", "12"]
    )
    args.func(args)
    out = capsys.readouterr().out
    assert "已保存 MCP 搜索默认值：scope=daily、limit=12" in out
    config_file = tmp_path / "chatsift" / ".env"
    content = config_file.read_text(encoding="utf-8")
    assert 'SIFT_MCP_SEARCH_SCOPE="daily"' in content
    assert 'SIFT_MCP_SEARCH_LIMIT="12"' in content

    # 修改前备份到同目录 .codex-backups/，只改一个键时另一个键保留
    args = cli.build_parser().parse_args(["mcp", "defaults", "--scope", "wiki"])
    args.func(args)
    out = capsys.readouterr().out
    assert "scope=wiki、limit=12" in out
    backups = list((tmp_path / "chatsift" / ".codex-backups").glob(".env.*"))
    assert len(backups) == 1
    assert 'SIFT_MCP_SEARCH_SCOPE="daily"' in backups[0].read_text(encoding="utf-8")
    content = config_file.read_text(encoding="utf-8")
    assert 'SIFT_MCP_SEARCH_SCOPE="wiki"' in content
    assert 'SIFT_MCP_SEARCH_LIMIT="12"' in content

    args = cli.build_parser().parse_args(["mcp", "defaults"])
    args.func(args)
    out = capsys.readouterr().out
    assert "scope=wiki" in out and "limit=12" in out
    assert str(config_file) in out

    # 非法值报错退出 2 且不写盘
    before = config_file.read_bytes()
    args = cli.build_parser().parse_args(["mcp", "defaults", "--limit", "0"])
    with pytest.raises(SystemExit) as exc:
        args.func(args)
    assert exc.value.code == 2
    assert "保存 MCP 搜索默认值失败" in capsys.readouterr().err
    assert config_file.read_bytes() == before

    args = cli.build_parser().parse_args(["mcp", "defaults", "--clear", "--scope", "wiki"])
    with pytest.raises(SystemExit) as exc:
        args.func(args)
    assert exc.value.code == 2
    assert "--clear 不能与 --scope / --limit 同时使用" in capsys.readouterr().err

    args = cli.build_parser().parse_args(["mcp", "defaults", "--clear"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已清除 MCP 搜索默认值（回退 scope=all、limit=8）" in out
    content = config_file.read_text(encoding="utf-8")
    assert "SIFT_MCP_SEARCH_SCOPE" not in content
    assert "SIFT_MCP_SEARCH_LIMIT" not in content
    assert config.mcp_search_default_scope() == "all"
    assert config.mcp_search_default_limit() == 8


def test_mcp_install_dispatch_and_dry_run(monkeypatch, tmp_path, capsys):
    from chatsift.cli import build_parser

    monkeypatch.setenv("HOME", str(tmp_path))

    args = build_parser().parse_args(["mcp", "install", "--agent", "claude", "--dry-run"])
    assert args.func.__name__ == "cmd_mcp_install"
    args.func(args)

    out = capsys.readouterr().out
    assert "dry-run" in out
    assert "将写入" in out
    assert not (tmp_path / ".claude.json").exists()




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


# ---------------------------------------------------------------- 大模型接口子命令


def _clear_api_env(monkeypatch):
    """接口配置的测试一律从「没配过」开始，避免测试之间互相污染。"""
    for key in ("SIFT_API_BASE_URL", "SIFT_API_KEY", "SIFT_API_MODEL"):
        monkeypatch.delenv(key, raising=False)


def test_model_without_subcommand_shows_config(monkeypatch, capsys):
    from chatsift import api, cli

    monkeypatch.setenv("SIFT_API_BASE_URL", "https://x/v1")
    monkeypatch.setenv("SIFT_API_KEY", "sk-1234567890abcd")
    monkeypatch.setenv("SIFT_API_MODEL", "gpt-4o-mini")

    parser = cli.build_parser()
    args = parser.parse_args(["model"])
    args.func(args)

    out = capsys.readouterr().out
    assert "gpt-4o-mini" in out
    assert "sk-…abcd" in out
    assert "sk-1234567890abcd" not in out
    assert api.current()["model"] == "gpt-4o-mini"


def test_model_set_saves_with_explicit_model(tmp_path, monkeypatch, capsys):
    from chatsift import api, cli

    cfg = tmp_path / "config" / "chatsift" / ".env"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    _clear_api_env(monkeypatch)
    calls: list[tuple] = []
    monkeypatch.setattr(
        api, "test_connection", lambda base, key, model: calls.append((base, key, model)) or 0.4
    )

    parser = cli.build_parser()
    args = parser.parse_args(
        ["model", "set", "--base-url", "https://x/v1/chat/completions", "--api-key", "sk", "--model", "m1"]
    )
    args.func(args)

    text = cfg.read_text(encoding="utf-8")
    assert 'SIFT_API_MODEL="m1"' in text
    assert 'SIFT_API_BASE_URL="https://x/v1/chat/completions"' in text
    assert cfg.stat().st_mode & 0o777 == 0o600
    assert calls == [("https://x/v1/chat/completions", "sk", "m1")]
    out = capsys.readouterr().out
    assert "已写入" in out
    assert "连接成功" in out
    assert out.index("已写入") < out.index("连接成功")
    assert api.current()["model"] == "m1"


def test_model_set_fetches_and_prompts_for_model(tmp_path, monkeypatch, capsys):
    from chatsift import api, cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    _clear_api_env(monkeypatch)
    monkeypatch.setattr(api, "list_models", lambda base, key: ["a", "b"])
    monkeypatch.setattr(api, "test_connection", lambda *a, **k: 0.2)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "2")

    parser = cli.build_parser()
    args = parser.parse_args(["model", "set", "--base-url", "https://x/v1", "--api-key", "sk"])
    args.func(args)

    assert 'SIFT_API_MODEL="b"' in (tmp_path / "config" / "chatsift" / ".env").read_text(encoding="utf-8")


def test_model_set_requires_credentials(monkeypatch, capsys):
    import pytest

    from chatsift import cli

    _clear_api_env(monkeypatch)
    parser = cli.build_parser()
    args = parser.parse_args(["model", "set", "--model", "m"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert "地址与 Key" in str(excinfo.value)


def test_model_list_prints_models(monkeypatch, capsys):
    from chatsift import api, cli

    monkeypatch.setenv("SIFT_API_BASE_URL", "https://x/v1")
    monkeypatch.setenv("SIFT_API_KEY", "sk")
    monkeypatch.setattr(api, "list_models", lambda base, key: ["a", "b"])

    parser = cli.build_parser()
    args = parser.parse_args(["model", "list"])
    args.func(args)

    assert capsys.readouterr().out.splitlines() == ["a", "b"]


def test_model_clear_removes_keys(tmp_path, monkeypatch, capsys):
    from chatsift import cli, config

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    _clear_api_env(monkeypatch)
    config.set_api_config("https://x/v1", "sk", "m")

    parser = cli.build_parser()
    args = parser.parse_args(["model", "clear"])
    args.func(args)

    text = (tmp_path / "config" / "chatsift" / ".env").read_text(encoding="utf-8")
    assert "SIFT_API_" not in text
    assert "已清除" in capsys.readouterr().out


def test_model_set_reports_connection_success(tmp_path, monkeypatch, capsys):
    from chatsift import api, cli, config

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    _clear_api_env(monkeypatch)
    cfg = tmp_path / "config" / "chatsift" / ".env"
    cfg.parent.mkdir(parents=True)
    cfg.write_text('# 注释\nSIFT_API_BASE_URL="https://old/v1"\nSIFT_API_KEY="sk-old"\nSIFT_API_MODEL="old"\nOTHER="keep"\n', encoding="utf-8")
    monkeypatch.setattr(api, "test_connection", lambda *a, **k: 0.42)

    parser = cli.build_parser()
    args = parser.parse_args(
        ["model", "set", "--base-url", "https://x/v1", "--api-key", "sk", "--model", "m"]
    )
    args.func(args)

    out = capsys.readouterr().out
    assert "连接成功" in out
    assert "m 可用" in out and "0.4 秒" in out
    text = cfg.read_text(encoding="utf-8")
    assert 'SIFT_API_MODEL="m"' in text
    assert 'SIFT_API_KEY="sk"' in text
    assert 'OTHER="keep"' in text
    assert "# 注释" in text
    backups = list((cfg.parent / ".codex-backups").glob(".env.*"))
    assert len(backups) == 1
    assert 'SIFT_API_MODEL="old"' in backups[0].read_text(encoding="utf-8")
    assert cfg.stat().st_mode & 0o777 == 0o600
    assert config.user_config_path() == cfg


def test_model_set_keeps_config_when_connection_fails(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import api, cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    _clear_api_env(monkeypatch)
    cfg = tmp_path / "config" / "chatsift" / ".env"
    cfg.parent.mkdir(parents=True)
    old_text = 'SIFT_API_BASE_URL="https://old/v1"\nSIFT_API_KEY="sk-old"\nSIFT_API_MODEL="old"\n'
    cfg.write_text(old_text, encoding="utf-8")
    before = cfg.read_bytes()
    monkeypatch.setattr(api, "current", lambda: {"base_url": "https://old/v1", "api_key": "sk-old", "model": "old"})

    def boom(*args, **kwargs):
        raise api.ApiError("401 Unauthorized（Key 不对或没权限）", status=401)

    monkeypatch.setattr(api, "test_connection", boom)

    parser = cli.build_parser()
    args = parser.parse_args(
        ["model", "set", "--base-url", "https://x/v1", "--api-key", "bad", "--model", "m"]
    )
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1

    assert cfg.read_bytes() == before
    assert not (cfg.parent / ".codex-backups").exists()
    assert api.current()["model"] == "old"
    assert "SIFT_API_MODEL" not in __import__("os").environ
    out = capsys.readouterr().out
    assert "连接失败" in out
    assert "未保存" in out
    assert "原配置保持不变" in out
    assert "--skip-test" in out
    assert "已写入" not in out


def test_model_set_failure_does_not_create_config_file(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import api, cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    _clear_api_env(monkeypatch)

    def boom(*args, **kwargs):
        raise api.ApiError("连不上", status=None)

    monkeypatch.setattr(api, "test_connection", boom)
    parser = cli.build_parser()
    args = parser.parse_args(
        ["model", "set", "--base-url", "https://x/v1", "--api-key", "bad", "--model", "m"]
    )
    with pytest.raises(SystemExit):
        args.func(args)
    assert not (tmp_path / "config" / "chatsift" / ".env").exists()
    assert not (tmp_path / "config" / "chatsift" / ".codex-backups").exists()


def test_model_set_skip_test_writes_without_connection(tmp_path, monkeypatch, capsys):
    from chatsift import api, cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    _clear_api_env(monkeypatch)
    called = []
    monkeypatch.setattr(api, "test_connection", lambda *a, **k: called.append(a))

    parser = cli.build_parser()
    args = parser.parse_args(
        ["model", "set", "--skip-test", "--base-url", "https://x/v1", "--api-key", "sk", "--model", "offline"]
    )
    assert args.skip_test is True
    args.func(args)

    cfg = tmp_path / "config" / "chatsift" / ".env"
    assert 'SIFT_API_MODEL="offline"' in cfg.read_text(encoding="utf-8")
    assert called == []
    out = capsys.readouterr().out
    assert "已写入" in out
    assert "已跳过连接测试" in out
    assert "连接成功" not in out

    capsys.readouterr()
    import pytest

    with pytest.raises(SystemExit):
        parser.parse_args(["model", "set", "--help"])
    assert "--skip-test" in capsys.readouterr().out


def test_model_set_prompt_then_failure_does_not_write(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import api, cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    _clear_api_env(monkeypatch)
    monkeypatch.setattr(api, "list_models", lambda base, key: ["a", "b"])
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "1")

    def boom(*args, **kwargs):
        raise api.ApiError("模型不存在", status=404)

    monkeypatch.setattr(api, "test_connection", boom)
    parser = cli.build_parser()
    args = parser.parse_args(["model", "set", "--base-url", "https://x/v1", "--api-key", "sk"])
    with pytest.raises(SystemExit):
        args.func(args)
    assert not (tmp_path / "config" / "chatsift" / ".env").exists()
    assert "连接失败" in capsys.readouterr().out


def test_model_set_write_failure_exits_nonzero(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import api, cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    _clear_api_env(monkeypatch)
    monkeypatch.setattr(api, "test_connection", lambda *a, **k: 0.1)

    def broken(*args, **kwargs):
        raise OSError("磁盘满")

    monkeypatch.setattr(cli, "set_api_config", broken)
    parser = cli.build_parser()
    args = parser.parse_args(
        ["model", "set", "--base-url", "https://x/v1", "--api-key", "sk", "--model", "m"]
    )
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    out = capsys.readouterr().out
    assert "写入配置失败" in out
    assert "原配置保持不变" in out
    assert "连接成功" not in out


def test_model_test_uses_saved_config(monkeypatch, capsys):
    from chatsift import api, cli

    monkeypatch.setenv("SIFT_API_BASE_URL", "https://x/v1")
    monkeypatch.setenv("SIFT_API_KEY", "sk")
    monkeypatch.setenv("SIFT_API_MODEL", "m")
    monkeypatch.setattr(api, "test_connection", lambda base, key, model: 0.3)

    parser = cli.build_parser()
    args = parser.parse_args(["model", "test"])
    args.func(args)

    assert "连接成功：m 可用（0.3 秒）" in capsys.readouterr().out


def test_model_test_fails_with_nonzero_exit(monkeypatch):
    import pytest

    from chatsift import api, cli

    monkeypatch.setenv("SIFT_API_BASE_URL", "https://x/v1")
    monkeypatch.setenv("SIFT_API_KEY", "sk")
    monkeypatch.setenv("SIFT_API_MODEL", "m")

    def boom(*args, **kwargs):
        raise api.ApiError("连不上 https://x/v1")

    monkeypatch.setattr(api, "test_connection", boom)

    parser = cli.build_parser()
    args = parser.parse_args(["model", "test"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert "连接失败" in str(excinfo.value)


DIGEST_OUT = """# SIFT-WIKI

## 问题与答案

- 问：worktree 是什么
  答：多工作区｜依据：对话｜标签：#git

# SIFT-TODO

## 今日完成

- 完成：合并 feature｜产出：提交 abc

## 待办

- [ ] 验证真机｜来源：刚合入｜优先级：高

## 未解决 / 待确认

无
"""

COMPILE_OUT = json.dumps(
    {
        "pages": [
            {
                "path": "concepts/git-worktree.md",
                "content": (
                    "---\ntitle: Git worktree\ntype: concept\ntags: [git]\n"
                    "sources:\n  - DailySiftWiki/2026-11-30.md\nupdated: 2026-11-30\n---\n\n"
                    "## 一句话\n\n多工作区。\n"
                ),
            }
        ],
        "log": "新增 concepts/git-worktree.md",
    },
    ensure_ascii=False,
)


def _pipeline_vault(tmp_path):
    daily = tmp_path / "Daily" / "2026-11-30"
    daily.mkdir(parents=True)
    (daily / "claude.md").write_text(
        "---\ndate: 2026-11-30\nsource: claude\nschema: 2\n---\n\n"
        "## 今日完成\n\n- 完成：合并 feature｜产出：提交 abc\n",
        encoding="utf-8",
    )


def test_pipeline_runs_digest_then_compile(tmp_path, monkeypatch, capsys):
    from chatsift import api, cli

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    _pipeline_vault(tmp_path)

    def fake_chat(messages, **kwargs):
        prompt = messages[0]["content"]
        return DIGEST_OUT if "# 当日整体总结" in prompt else COMPILE_OUT

    monkeypatch.setattr(api, "chat", fake_chat)

    args = cli.build_parser().parse_args(["pipeline", "--date", "2026-11-30"])
    args.func(args)

    out = capsys.readouterr().out
    assert "汇总：" in out
    assert "编译：1 页" in out
    assert (tmp_path / "DailySiftWiki" / "2026-11-30.md").is_file()
    assert (tmp_path / "DailySiftTODO" / "2026-11-30.md").is_file()
    assert (tmp_path / "SiftWiki" / "concepts" / "git-worktree.md").is_file()


def test_pipeline_skip_compile_only_digests(tmp_path, monkeypatch, capsys):
    from chatsift import api, cli

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    _pipeline_vault(tmp_path)
    monkeypatch.setattr(api, "chat", lambda *a, **k: DIGEST_OUT)

    args = cli.build_parser().parse_args(
        ["pipeline", "--date", "2026-11-30", "--skip-compile"]
    )
    args.func(args)

    assert "汇总：" in capsys.readouterr().out
    assert (tmp_path / "DailySiftWiki" / "2026-11-30.md").is_file()
    todo_page = tmp_path / "SiftWiki" / "TODO.md"
    assert todo_page.is_file()
    assert "open_count: 0\n" in todo_page.read_text(encoding="utf-8")
    assert not (tmp_path / "SiftWiki" / "concepts").exists()


def test_pipeline_reports_skip_on_second_run(tmp_path, monkeypatch, capsys):
    from chatsift import api, cli

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    _pipeline_vault(tmp_path)

    def fake_chat(messages, **kwargs):
        prompt = messages[0]["content"]
        return DIGEST_OUT if "# 当日整体总结" in prompt else COMPILE_OUT

    monkeypatch.setattr(api, "chat", fake_chat)

    args = cli.build_parser().parse_args(["pipeline", "--date", "2026-11-30"])
    args.func(args)
    capsys.readouterr()

    args.func(args)
    out = capsys.readouterr().out
    assert "汇总：2026-11-30 没有变化，跳过" in out
    assert "编译：2026-11-30 没有变化，跳过" in out


def test_pipeline_without_notes_exits(tmp_path, monkeypatch):
    import pytest

    from chatsift import cli

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    args = cli.build_parser().parse_args(["pipeline", "--date", "2026-11-30"])
    with pytest.raises(SystemExit, match="没有可汇总"):
        args.func(args)


def test_init_dry_run_prints_plan_without_writing(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("SIFT_HOME", raising=False)
    monkeypatch.delenv("SIFT_VAULT", raising=False)

    args = cli.build_parser().parse_args(["init", "--home", str(tmp_path / "项目"), "--dry-run"])
    args.func(args)

    out = capsys.readouterr().out
    assert "知识库" in out
    assert "预览" in out
    assert not (tmp_path / "项目" / "chatsift-knowledge").exists()


def test_init_builds_structure_and_writes_config(tmp_path, monkeypatch, capsys):
    from chatsift import cli, config

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("SIFT_HOME", raising=False)
    monkeypatch.delenv("SIFT_VAULT", raising=False)

    args = cli.build_parser().parse_args(["init", "--home", str(tmp_path / "项目")])
    args.func(args)

    root = tmp_path / "项目" / "chatsift-knowledge"
    assert (root / "wiki" / "index.md").is_file()
    assert config.vault_path() == root
    out = capsys.readouterr().out
    assert "已写入配置" in out
    assert "sift mcp install" in out


def test_init_without_home_exits_with_hint(monkeypatch):
    import pytest

    from chatsift import cli

    monkeypatch.delenv("SIFT_HOME", raising=False)
    monkeypatch.delenv("SIFT_VAULT", raising=False)

    args = cli.build_parser().parse_args(["init", "--dry-run"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert "home" in str(excinfo.value)


def test_setup_dry_run_prints_plan_without_writing(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(cli.quickstart, "detect_agents", lambda: ["claude"])
    monkeypatch.setattr(cli.quickstart.hook_setup, "configure", lambda *a: ["hook 装好"])
    monkeypatch.setattr(cli.quickstart.skills, "install", lambda *a, **k: ["skill 装好"])

    args = cli.build_parser().parse_args(
        ["setup", "--home", str(tmp_path / "项目"), "--dry-run"]
    )
    args.func(args)

    out = capsys.readouterr().out
    assert "一键配置" in out
    assert "将创建目录" in out
    assert "hook 装好" in out
    assert "预览" in out
    assert not (tmp_path / "项目" / "chatsift-knowledge").exists()


def test_setup_builds_kb_and_reports_doctor(tmp_path, monkeypatch, capsys):
    from chatsift import cli, config, status

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(cli.quickstart.hook_setup, "configure", lambda *a: ["hook 装好"])
    monkeypatch.setattr(cli.quickstart.skills, "install", lambda *a, **k: ["skill 装好"])

    args = cli.build_parser().parse_args(
        ["setup", "--home", str(tmp_path / "项目"), "--claude"]
    )
    args.func(args)

    root = tmp_path / "项目" / "chatsift-knowledge"
    assert (root / "wiki" / "index.md").is_file()
    assert config.vault_path() == root
    out = capsys.readouterr().out
    assert "已创建目录" in out
    assert "体检：" in out
    assert "sift doctor" in out
    assert status is not None


def test_setup_without_home_hints_home_flag(monkeypatch):
    import pytest

    from chatsift import cli

    monkeypatch.delenv("SIFT_HOME", raising=False)
    monkeypatch.delenv("SIFT_KB_DIR", raising=False)
    monkeypatch.delenv("SIFT_VAULT", raising=False)

    args = cli.build_parser().parse_args(["setup", "--dry-run"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert "--home" in str(excinfo.value)


def test_setup_yes_uses_default_home(monkeypatch, tmp_path):
    from chatsift import cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(cli.quickstart, "default_home", lambda: tmp_path / "默认")

    args = cli.build_parser().parse_args(["setup", "--yes", "--dry-run"])
    args.func(args)

    assert not (tmp_path / "默认").exists()


def test_wiki_serve_uses_configured_port(monkeypatch):
    from chatsift import cli

    seen = {}
    monkeypatch.setattr(cli, "web_port", lambda: 9111)
    monkeypatch.setattr(cli.wiki_view, "serve", lambda **kwargs: seen.update(kwargs))

    args = cli.build_parser().parse_args(["wiki", "serve", "--no-open"])
    args.func(args)

    assert seen == {"host": "127.0.0.1", "port": 9111, "open_browser": False}


def test_wiki_serve_explicit_port_wins(monkeypatch):
    from chatsift import cli

    seen = {}
    monkeypatch.setattr(cli, "web_port", lambda: 9111)
    monkeypatch.setattr(cli.wiki_view, "serve", lambda **kwargs: seen.update(kwargs))

    args = cli.build_parser().parse_args(["wiki", "serve", "--port", "9222"])
    args.func(args)

    assert seen["port"] == 9222


def test_wiki_link_json_includes_conflicts(monkeypatch, capsys):
    from chatsift import cli, wiki_link

    result = wiki_link.LinkResult(
        changed=["concepts/new.md"],
        unchanged=2,
        skipped=["concepts/manual.md"],
        conflicts=["concepts/gone.md（已删除）"],
    )
    monkeypatch.setattr(cli.wiki_link, "refresh", lambda **kwargs: result)

    args = cli.build_parser().parse_args(["wiki", "link", "--json"])
    args.func(args)

    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "changed": ["concepts/new.md"],
        "unchanged": 2,
        "skipped": ["concepts/manual.md"],
        "dry_run": False,
        "remove": False,
        "conflicts": ["concepts/gone.md（已删除）"],
    }


def test_wiki_link_text_warns_on_conflicts(monkeypatch, capsys):
    from chatsift import cli, wiki_link

    result = wiki_link.LinkResult(
        changed=["concepts/new.md"],
        unchanged=2,
        skipped=["concepts/manual.md"],
        conflicts=["concepts/gone.md（已删除）", "skills/locked.md（读取失败）"],
    )
    monkeypatch.setattr(cli.wiki_link, "refresh", lambda **kwargs: result)

    args = cli.build_parser().parse_args(["wiki", "link"])
    args.func(args)

    out = capsys.readouterr().out
    assert "更新 1 页的相关页面" in out
    assert "冲突：2 页" in out
    assert "concepts/gone.md（已删除）" in out
    assert "skills/locked.md（读取失败）" in out


def test_summarize_parser_accepts_force():
    from chatsift import cli

    args = cli.build_parser().parse_args(["summarize", "--force"])
    assert args.command == "summarize"
    assert args.force is True
    assert args.func.__name__ == "cmd_summarize"
    assert cli.build_parser().parse_args(["summarize"]).force is False


def test_cmd_summarize_prints_backup_after_note(monkeypatch, capsys):
    from pathlib import Path
    from types import SimpleNamespace

    from chatsift import cli

    seen = {}

    def fake_summarize(source, day, **kwargs):
        seen.update(source=source, day=day, **kwargs)
        return SimpleNamespace(
            path=Path("/tmp/new.md"),
            backup=Path("/tmp/backup.md"),
            elapsed=1.2,
            output_chars=345,
            counts={"done": 1},
        )

    monkeypatch.setattr(cli.summarize, "summarize", fake_summarize)
    args = cli.build_parser().parse_args(
        ["summarize", "--source", "claude", "--date", "2026-12-22", "--force"]
    )
    args.func(args)

    out = capsys.readouterr().out
    assert "笔记：/tmp/new.md" in out
    assert "备份：/tmp/backup.md" in out
    assert out.index("笔记：/tmp/new.md") < out.index("备份：/tmp/backup.md")
    assert seen["source"] == "claude"
    assert seen["force"] is True
    assert seen["write"] is True


def test_cmd_summarize_no_write_omits_backup_line(monkeypatch, capsys):
    from pathlib import Path
    from types import SimpleNamespace

    from chatsift import cli

    seen = {}

    def fake_summarize(source, day, **kwargs):
        seen.update(kwargs)
        return SimpleNamespace(
            path=Path(""),
            backup=None,
            elapsed=0.5,
            output_chars=10,
            counts={},
        )

    monkeypatch.setattr(cli.summarize, "summarize", fake_summarize)
    args = cli.build_parser().parse_args(
        ["summarize", "--source", "claude", "--date", "2026-12-22", "--no-write"]
    )
    args.func(args)

    out = capsys.readouterr().out
    assert "笔记：" in out
    assert "备份：" not in out
    assert seen["write"] is False
    assert seen["force"] is False


def test_cmd_summarize_conflict_exits_4_with_message(monkeypatch, capsys):
    import pytest

    from chatsift import cli, summarize

    def boom(*args, **kwargs):
        raise summarize.SummarizeConflictError(
            ["Daily/2026-12-22/claude.md（已修改）"]
        )

    monkeypatch.setattr(cli.summarize, "summarize", boom)
    args = cli.build_parser().parse_args(
        ["summarize", "--source", "claude", "--date", "2026-12-22"]
    )

    with pytest.raises(SystemExit) as excinfo:
        args.func(args)

    assert excinfo.value.code == cli.SUMMARY_CONFLICT_EXIT_CODE == 4
    assert "Daily/2026-12-22/claude.md（已修改）" in excinfo.value.log_message
    assert "--force" in excinfo.value.log_message
    captured = capsys.readouterr()
    assert "Daily/2026-12-22/claude.md（已修改）" in captured.err
    assert "--force" in captured.err
    assert "笔记：" not in captured.out


def test_cmd_summarize_empty_source_still_exits_3(monkeypatch, capsys):
    import pytest

    from chatsift import cli, summarize

    def empty(*args, **kwargs):
        raise summarize.EmptySourceError("今天没说话")

    monkeypatch.setattr(cli.summarize, "summarize", empty)
    args = cli.build_parser().parse_args(
        ["summarize", "--source", "claude", "--date", "2026-12-22"]
    )

    with pytest.raises(SystemExit) as excinfo:
        args.func(args)

    assert excinfo.value.code == cli.EMPTY_SOURCE_EXIT_CODE == 3
    assert "跳过" in capsys.readouterr().err


def test_mcp_status_parser_and_json_output(monkeypatch, tmp_path, capsys):
    from chatsift.cli import build_parser

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SIFT_HOME", "/new/home")
    (home / ".claude.json").write_text(
        json.dumps({"mcpServers": {"chatsift-wiki": {"env": {"SIFT_HOME": "/old/home"}}}}),
        encoding="utf-8",
    )
    before = (home / ".claude.json").stat().st_mtime_ns

    args = build_parser().parse_args(["mcp", "status", "--json", "--agent", "claude", "--agent", "codex"])
    assert args.func.__name__ == "cmd_mcp_status"
    args.func(args)

    out = json.loads(capsys.readouterr().out)
    assert out["expected"] == {"SIFT_HOME": "/new/home"}
    assert out["stale"] == ["claude"]
    assert [item["agent"] for item in out["agents"]] == ["claude", "codex"]
    assert out["agents"][0]["state"] == "stale"
    assert out["agents"][0]["error"] is None
    assert out["agents"][1]["state"] == "not_registered"
    assert out["agents"][1]["error"]
    assert (home / ".claude.json").stat().st_mtime_ns == before
    assert not (home / ".codex-backups").exists()


def test_mcp_status_human_output_lists_states(monkeypatch, tmp_path, capsys):
    from chatsift.cli import build_parser

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SIFT_HOME", "/new/home")
    (home / ".codex").mkdir()
    (home / ".codex" / "config.toml").write_text(
        '[mcp_servers.chatsift-wiki.env]\nSIFT_HOME = "/old/home"\n',
        encoding="utf-8",
    )

    args = build_parser().parse_args(["mcp", "status"])
    args.func(args)

    out = capsys.readouterr().out
    assert "Codex" in out
    assert "仍指向旧库" in out
    assert "/old/home" in out and "/new/home" in out
    assert "Claude Code" in out and "未注册" in out


# ---------------------------------------------------------------- IDEA-0024 公共操作锁


def _isolate_cli_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    return tmp_path


def _summarize_result():
    from pathlib import Path
    from types import SimpleNamespace

    return SimpleNamespace(
        path=Path("/tmp/new.md"),
        backup=None,
        elapsed=0.1,
        output_chars=10,
        counts={},
    )


def test_cli_five_commands_busy_exit_5_no_model_no_log(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import cli, locking, runlog

    base = _isolate_cli_home(tmp_path, monkeypatch)
    calls = []

    def fake_summarize(*args, **kwargs):
        calls.append("summarize")
        return _summarize_result()

    def fake_digest(*args, **kwargs):
        calls.append("digest")
        raise AssertionError("busy 不应调用 digest")

    def fake_compile(*args, **kwargs):
        calls.append("compile")
        raise AssertionError("busy 不应调用 compile")

    def fake_ingest(*args, **kwargs):
        calls.append("ingest")
        raise AssertionError("busy 不应调用 ingest")

    monkeypatch.setattr(cli.summarize, "summarize", fake_summarize)
    monkeypatch.setattr(cli.digest, "digest", fake_digest)
    monkeypatch.setattr(cli.wiki_compile, "compile_wiki", fake_compile)
    monkeypatch.setattr(cli.wiki_ingest, "ingest", fake_ingest)

    target = base / "home" / "chatsift-knowledge" / "raw" / "sessions" / "2026-12-23" / "claude.md"
    target.parent.mkdir(parents=True)
    target.write_text("原内容", encoding="utf-8")
    before = target.read_bytes()

    commands = [
        ["summarize", "--source", "claude", "--date", "2026-12-23"],
        ["digest", "--date", "2026-12-23", "--force"],
        ["compile", "--date", "2026-12-23", "--force"],
        ["ingest"],
        ["pipeline", "--date", "2026-12-23", "--force"],
    ]
    with locking.operation_lock() as acquired:
        assert acquired is True
        for argv in commands:
            monkeypatch.setattr(cli.sys, "argv", ["sift", *argv])
            with pytest.raises(SystemExit) as excinfo:
                cli.main()
            assert excinfo.value.code == cli.OPERATION_BUSY_EXIT_CODE == 5
            captured = capsys.readouterr()
            assert "已有任务正在运行，请稍后再试" in captured.err
            assert "报错原文已写入" not in captured.err

    assert calls == []
    assert target.read_bytes() == before
    assert not (base / "home" / "chatsift-knowledge" / ".codex-backups").exists()
    assert not runlog.log_path().exists()

    # 释放锁后同一命令（summarize）可正常成功并调用模型
    monkeypatch.setattr(cli.sys, "argv", ["sift", "summarize", "--source", "claude", "--date", "2026-12-23"])
    cli.main()
    assert calls == ["summarize"]


def test_summarize_no_write_still_requires_lock(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import cli, locking

    _isolate_cli_home(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(
        cli.summarize,
        "summarize",
        lambda *a, **k: calls.append(k.get("write")) or _summarize_result(),
    )
    args = cli.build_parser().parse_args(
        ["summarize", "--source", "claude", "--date", "2026-12-23", "--no-write"]
    )
    with locking.operation_lock() as acquired:
        assert acquired is True
        with pytest.raises(SystemExit) as excinfo:
            args.func(args)
        assert excinfo.value.code == 5
        assert "已有任务正在运行，请稍后再试" in capsys.readouterr().err
    assert calls == []

    args.func(args)
    assert calls == [False]


def test_digest_compile_ingest_dry_run_bypass_lock(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    from chatsift import cli, locking

    _isolate_cli_home(tmp_path, monkeypatch)
    calls = []

    def fake_digest(target, **kwargs):
        calls.append(("digest", kwargs.get("dry_run")))
        return SimpleNamespace(prompt="DIGEST PROMPT")

    def fake_compile(target, **kwargs):
        calls.append(("compile", kwargs.get("dry_run")))
        return SimpleNamespace(prompt="COMPILE PROMPT")

    def fake_ingest(paths, **kwargs):
        calls.append(("ingest", kwargs.get("dry_run")))
        return SimpleNamespace(items=[], dry_run=True, errors=[])

    monkeypatch.setattr(cli.digest, "digest", fake_digest)
    monkeypatch.setattr(cli.wiki_compile, "compile_wiki", fake_compile)
    monkeypatch.setattr(cli.wiki_ingest, "ingest", fake_ingest)

    with locking.operation_lock() as acquired:
        assert acquired is True
        for argv, expected in [
            (["digest", "--date", "2026-12-23", "--dry-run"], "DIGEST PROMPT"),
            (["compile", "--date", "2026-12-23", "--dry-run"], "COMPILE PROMPT"),
            (["ingest", "--dry-run"], "将摄入"),
        ]:
            args = cli.build_parser().parse_args(argv)
            args.func(args)
            assert expected in capsys.readouterr().out
    assert calls == [("digest", True), ("compile", True), ("ingest", True)]


def test_pipeline_holds_same_lock_across_digest_and_compile(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from chatsift import cli, locking

    _isolate_cli_home(tmp_path, monkeypatch)
    seen = []

    def fake_digest(target, **kwargs):
        with locking.operation_lock() as acquired:
            seen.append(("digest", acquired))
        return SimpleNamespace(
            wiki_path="/tmp/w.md", todo_path="/tmp/t.md", sources=["claude"], skipped=False
        )

    def fake_compile(target, **kwargs):
        with locking.operation_lock() as acquired:
            seen.append(("compile", acquired))
        return SimpleNamespace(pages=[], skipped=False, log="", linked=[])

    monkeypatch.setattr(cli.digest, "digest", fake_digest)
    monkeypatch.setattr(cli.wiki_compile, "compile_wiki", fake_compile)
    args = cli.build_parser().parse_args(["pipeline", "--date", "2026-12-23"])
    args.func(args)
    assert seen == [("digest", False), ("compile", False)]


# ---------------------------------------------------------------- 本地搜索


def _search_fixture(tmp_path, monkeypatch):
    from chatsift import search as search_mod

    search_mod.clear_cache()
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    home = tmp_path / "home"
    monkeypatch.setenv("SIFT_HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    base = home / "chatsift-knowledge"
    wiki = base / "wiki" / "concepts" / "git-worktree.md"
    wiki.parent.mkdir(parents=True)
    wiki.write_text(
        "---\ntitle: Git Worktree\ntype: concept\nupdated: 2026-12-05\n---\n\n"
        "用 git worktree 管理多分支。\n",
        encoding="utf-8",
    )
    todo = base / "raw" / "todo" / "2026-12-02.md"
    todo.parent.mkdir(parents=True)
    todo.write_text("# 2026-12-02 待办\n\n- [ ] 搜索 git 配置\n", encoding="utf-8")
    return base


def test_search_parser_defaults_and_validation():
    import pytest

    from chatsift.cli import build_parser

    parser = build_parser()
    args = parser.parse_args(["search", "git"])
    assert args.command == "search"
    assert args.query == "git"
    assert args.scope == "all"
    assert args.limit == 20
    assert args.json is False
    assert args.func.__name__ == "cmd_search"

    args = parser.parse_args(["search", "--scope", "wiki", "--limit", "5", "--json", "--", "-dash"])
    assert args.query == "-dash"
    assert args.scope == "wiki"
    assert args.limit == 5
    assert args.json is True

    with pytest.raises(SystemExit) as excinfo:
        parser.parse_args(["search"])
    assert excinfo.value.code == 2

    with pytest.raises(SystemExit) as excinfo:
        parser.parse_args(["search", "git", "--scope", "invalid"])
    assert excinfo.value.code == 2


def test_search_json_contract_and_scopes(tmp_path, monkeypatch, capsys):
    from chatsift import cli, search as search_mod

    base = _search_fixture(tmp_path, monkeypatch)
    assert base.is_dir()

    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "  git  ", "--scope", "wiki", "--json"])
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["query"] == "git"
    assert payload["scope"] == "wiki"
    assert isinstance(payload["truncated"], bool)
    assert len(payload["hits"]) == 1
    hit = payload["hits"][0]
    assert hit["scope"] == "wiki"
    assert hit["kind"] == "concept"
    assert hit["source"] == ""
    assert hit["day"] == ""
    assert hit["updated"] == "2026-12-05"
    assert hit["path"] == str((base / "wiki" / "concepts" / "git-worktree.md").absolute())

    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "git", "--scope", "daily", "--json"])
    cli.main()
    daily = json.loads(capsys.readouterr().out)
    assert daily["scope"] == "daily"
    assert len(daily["hits"]) == 1
    assert daily["hits"][0]["kind"] == "todo"
    assert daily["hits"][0]["day"] == "2026-12-02"

    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "git", "--json"])
    cli.main()
    both = json.loads(capsys.readouterr().out)
    assert both["scope"] == "all"
    assert {h["scope"] for h in both["hits"]} == {"wiki", "daily"}
    assert len(both["hits"]) == 2

    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "git", "--json", "--limit", "1"])
    cli.main()
    limited = json.loads(capsys.readouterr().out)
    assert len(limited["hits"]) == 1
    assert limited["truncated"] is True

    search_mod.clear_cache()


def test_search_empty_blank_and_no_hit_exit_zero(tmp_path, monkeypatch, capsys):
    from chatsift import cli, search as search_mod

    _search_fixture(tmp_path, monkeypatch)
    for query in ("", "   ", "zzz-not-found"):
        monkeypatch.setattr(cli.sys, "argv", ["sift", "search", query, "--json"])
        cli.main()
        payload = json.loads(capsys.readouterr().out)
        assert payload["hits"] == []
        assert payload["truncated"] is False
        assert payload["query"] == query.strip()
    search_mod.clear_cache()


def test_search_dash_query_after_separator(tmp_path, monkeypatch, capsys):
    from chatsift import cli, search as search_mod

    base = _search_fixture(tmp_path, monkeypatch)
    todo = base / "raw" / "todo" / "2026-12-03.md"
    todo.write_text("包含 -filter-flag 关键词\n", encoding="utf-8")
    monkeypatch.setattr(
        cli.sys, "argv", ["sift", "search", "--json", "--", "-filter-flag"]
    )
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["query"] == "-filter-flag"
    assert len(payload["hits"]) == 1
    search_mod.clear_cache()


def test_search_human_output_and_no_color(tmp_path, monkeypatch, capsys):
    from chatsift import cli, search as search_mod

    _search_fixture(tmp_path, monkeypatch)
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "git"])
    cli.main()
    out = capsys.readouterr().out
    assert "找到 2 条（范围：全部）" in out
    assert "[概念] Git Worktree · 2026-12-05 ·" in out
    assert "[待办]" in out
    assert "git worktree" in out
    assert "\x1b[" not in out

    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "zzz-not-found"])
    cli.main()
    out = capsys.readouterr().out
    assert "没有找到与「zzz-not-found」相关的内容。" in out
    search_mod.clear_cache()


def test_search_illegal_args_exit_2():
    import pytest

    from chatsift import cli

    parser = cli.build_parser()
    for argv in (
        ["search"],
        ["search", "git", "--scope", "bad"],
        ["search", "git", "--limit", "abc"],
    ):
        with pytest.raises(SystemExit) as excinfo:
            parser.parse_args(argv)
        assert excinfo.value.code == 2


def test_search_unconfigured_exits_nonzero_without_runlog(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import cli, runlog, search as search_mod

    search_mod.clear_cache()
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_VAULT", "SIFT_WIKI_DIR"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(
        cli.sys, "argv", ["sift", "search", "secret-query", "--json"]
    )
    with pytest.raises(SystemExit) as excinfo:
        cli.main()
    assert excinfo.value.code not in (0, None)
    captured = capsys.readouterr()
    assert "secret-query" not in captured.out
    assert "secret-query" not in captured.err
    assert not runlog.log_path().exists()


def test_search_works_while_operation_lock_held(tmp_path, monkeypatch, capsys):
    from chatsift import cli, locking, search as search_mod

    _search_fixture(tmp_path, monkeypatch)
    with locking.operation_lock() as acquired:
        assert acquired is True
        monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "git", "--json"])
        cli.main()
        payload = json.loads(capsys.readouterr().out)
        assert len(payload["hits"]) == 2
    search_mod.clear_cache()


def test_search_cli_never_calls_model_or_agent(tmp_path, monkeypatch, capsys):
    import socket
    import subprocess
    import urllib.request

    from chatsift import cli, search as search_mod

    _search_fixture(tmp_path, monkeypatch)
    calls: list[str] = []

    def forbidden(label):
        def _fail(*args, **kwargs):
            calls.append(label)
            raise AssertionError(f"search must not call {label}")

        return _fail

    monkeypatch.setattr(cli.summarize, "summarize", forbidden("summarize"))
    monkeypatch.setattr(cli.api, "chat", forbidden("api.chat"))
    monkeypatch.setattr(cli.api, "list_models", forbidden("api.list_models"))
    monkeypatch.setattr(subprocess, "Popen", forbidden("subprocess.Popen"))
    monkeypatch.setattr(subprocess, "run", forbidden("subprocess.run"))
    monkeypatch.setattr(socket.socket, "connect", forbidden("socket.connect"))
    monkeypatch.setattr(urllib.request, "urlopen", forbidden("urllib.urlopen"))

    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "git", "--json"])
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["hits"]) == 2
    assert calls == []
    search_mod.clear_cache()


def test_cli_lock_system_error_exits_1_and_logs_failure(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import cli, config, runlog

    _isolate_cli_home(tmp_path, monkeypatch)
    lock_path = config.operation_lock_path()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.mkdir()  # 让 open 锁文件失败（IsADirectoryError）
    calls = []
    monkeypatch.setattr(
        cli.summarize, "summarize", lambda *a, **k: calls.append(1) or _summarize_result()
    )
    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["sift", "summarize", "--source", "claude", "--date", "2026-12-23"],
    )
    with pytest.raises(SystemExit) as excinfo:
        cli.main()
    assert excinfo.value.code == 1
    assert calls == []
    captured = capsys.readouterr()
    assert "无法获取操作锁" in captured.err
    assert runlog.log_path().is_file()


# ---------------------------------------------------------------- 检索缺口试点


def test_gaps_parser_defaults_and_validation():
    import pytest

    from chatsift import cli

    parser = cli.build_parser()
    args = parser.parse_args(["gaps", "enable"])
    assert args.command == "gaps" and args.gaps_command == "enable"
    assert args.func.__name__ == "cmd_gaps_enable"

    args = parser.parse_args(["gaps", "status", "--json"])
    assert args.gaps_command == "status" and args.json is True

    args = parser.parse_args(["gaps", "report", "--min-count", "1", "--limit", "5", "--json"])
    assert args.min_count == 1 and args.limit == 5 and args.json is True

    error = parser.parse_args(["gaps", "report"])
    assert error.min_count == 2 and error.limit == 20 and error.json is False

    args = parser.parse_args(["gaps", "confirm", "部署 排查"])
    assert args.gaps_command == "confirm" and args.topic == "部署 排查"

    for argv in (
        ["gaps"],
        ["gaps", "unknown"],
        ["gaps", "report", "--min-count", "0"],
        ["gaps", "report", "--min-count", "abc"],
        ["gaps", "report", "--limit", "abc"],
        ["gaps", "confirm"],
    ):
        with pytest.raises(SystemExit) as excinfo:
            parser.parse_args(argv)
        assert excinfo.value.code == 2


def test_gaps_cli_lifecycle_status_report_disable_clear(tmp_path, monkeypatch, capsys):
    from chatsift import cli, gap_pilot, search as search_mod

    base = _search_fixture(tmp_path, monkeypatch)
    kb_before = {
        path.relative_to(base).as_posix(): path.read_bytes()
        for path in sorted(base.rglob("*"))
        if path.is_file()
    }

    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "enable"])
    cli.main()
    enable_out = capsys.readouterr().out
    assert "sift search" in enable_out and "MCP" in enable_out
    assert sorted(p.name for p in gap_pilot.gap_pilot_dir().iterdir()) == ["config.json"]
    assert gap_pilot.config_path().stat().st_mode & 0o777 == 0o600

    # 开启前后零命中 JSON 输出逐字节一致
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "zzz-gap", "--scope", "wiki", "--json"])
    cli.main()
    first = capsys.readouterr().out
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "zzz-gap", "--scope", "wiki", "--json"])
    cli.main()
    second = capsys.readouterr().out
    assert first == second
    assert set(json.loads(second)) == {"query", "scope", "hits", "truncated"}
    events = [
        json.loads(line)
        for line in gap_pilot.events_path().read_text(encoding="utf-8").splitlines()
    ]
    assert [e["topic"] for e in events] == ["zzz-gap", "zzz-gap"]

    # status 不输出主题文本且不写盘
    before_status = gap_pilot.events_path().read_bytes()
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "status"])
    cli.main()
    human = capsys.readouterr().out
    assert "zzz-gap" not in human and "已开启" in human
    assert gap_pilot.events_path().read_bytes() == before_status

    # report --json 稳定字段
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "report", "--json"])
    cli.main()
    report = json.loads(capsys.readouterr().out)
    assert set(report) == {"window_days", "events", "searches", "misses", "miss_rate", "topics"}
    assert report["topics"][0]["topic"] == "zzz-gap"
    assert report["topics"][0]["count"] == 2
    assert report["searches"] == 2 and report["misses"] == 2
    assert report["miss_rate"] == 1.0

    # 确认线索后 disable 保留数据、搜索不再新增
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "confirm", "zzz-gap"])
    cli.main()
    confirm_out = capsys.readouterr().out
    clue = base / "raw" / "notes" / f"search-gaps-{gap_pilot._today().isoformat()}.md"
    assert str(clue) in confirm_out
    assert f"sift ingest raw/notes/{clue.name}" in confirm_out
    assert clue.is_file()
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "disable"])
    cli.main()
    assert "已关闭" in capsys.readouterr().out
    before_events = gap_pilot.events_path().read_bytes()
    before_daily = gap_pilot.daily_path().read_bytes()
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "zzz-gap", "--scope", "wiki", "--json"])
    cli.main()
    capsys.readouterr()
    assert gap_pilot.events_path().read_bytes() == before_events
    assert gap_pilot.daily_path().read_bytes() == before_daily

    # clear 保留开关和线索，幂等
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "clear"])
    cli.main()
    assert "已清除" in capsys.readouterr().out
    assert not gap_pilot.events_path().exists()
    assert not gap_pilot.daily_path().exists()
    assert gap_pilot.config_path().is_file() and gap_pilot.is_enabled() is False
    assert clue.is_file()
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "clear"])
    cli.main()
    assert "0" in capsys.readouterr().out

    # 默认关闭时知识库完全不变；开启的两次零命中 + confirm 只新增 raw/notes 线索
    kb_after = {
        path.relative_to(base).as_posix(): path.read_bytes()
        for path in sorted(base.rglob("*"))
        if path.is_file()
    }
    clue_rel = clue.relative_to(base).as_posix()
    assert set(kb_after) - set(kb_before) == {clue_rel}
    for key, value in kb_before.items():
        assert kb_after[key] == value
    assert not (base / "outputs").exists()
    search_mod.clear_cache()


def test_gaps_cli_errors_exit_nonzero_without_runlog(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import cli, gap_pilot, runlog

    base = _search_fixture(tmp_path, monkeypatch)
    # 非候选确认失败：退出非零、不写知识库 / 失败日志
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "enable"])
    cli.main()
    capsys.readouterr()
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "confirm", "not-a-candidate"])
    with pytest.raises(SystemExit) as excinfo:
        cli.main()
    assert excinfo.value.code not in (0, None)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "失败" in captured.err
    assert not (base / "raw" / "notes").exists()
    assert not runlog.log_path().exists()

    # enable 写盘失败：报错非零
    monkeypatch.setattr(gap_pilot, "_atomic_write", lambda *a, **k: (_ for _ in ()).throw(OSError("denied")))
    gap_pilot.config_path().unlink()
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "enable"])
    with pytest.raises(SystemExit) as excinfo:
        cli.main()
    assert excinfo.value.code not in (0, None)
    assert not gap_pilot.is_enabled()


def test_search_enabled_while_operation_lock_held_writes_only_pilot(tmp_path, monkeypatch, capsys):
    from chatsift import cli, gap_pilot, locking, search as search_mod

    base = _search_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "enable"])
    cli.main()
    capsys.readouterr()
    with locking.operation_lock() as acquired:
        assert acquired is True
        monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "zzz-locked-gap", "--scope", "wiki", "--json"])
        cli.main()
        payload = json.loads(capsys.readouterr().out)
        assert payload["hits"] == []
    assert gap_pilot.events_path().is_file()
    assert not (base / "outputs" / "logs").exists()
    search_mod.clear_cache()


def _add_projects_fixture(tmp_path, monkeypatch):
    base = _search_fixture(tmp_path, monkeypatch)
    wiki = base / "wiki" / "concepts" / "git-worktree.md"
    text = wiki.read_text(encoding="utf-8")
    wiki.write_text(
        text.replace("---\n", "---\nprojects:\n  - ChatSift\n", 1),
        encoding="utf-8",
    )
    todo = base / "raw" / "todo" / "2026-12-02.md"
    todo.write_text(
        "---\nprojects: [CollectBox]\n---\n\n"
        "# 2026-12-02 待办\n\n- [ ] 搜索 git 配置\n",
        encoding="utf-8",
    )
    plain = base / "raw" / "todo" / "2026-12-04.md"
    plain.write_text("# 2026-12-04 待办\n\nplainword 普通待办\n", encoding="utf-8")
    dash = base / "raw" / "todo" / "2026-12-05.md"
    dash.write_text(
        "---\nprojects: [ChatSift]\n---\n\n-dashword 待办\n", encoding="utf-8"
    )
    return base


def test_search_project_parser_and_validation(capsys):
    import pytest

    from chatsift.cli import build_parser

    parser = build_parser()
    args = parser.parse_args(["search", "git", "--project", "ChatSift"])
    assert args.project == ["ChatSift"]
    assert args.exclude_project is None
    stripped = parser.parse_args(["search", "git", "--project", "  ChatSift  "])
    assert stripped.project == ["ChatSift"]
    separated = parser.parse_args(
        ["search", "--json", "--project", "ChatSift", "--", "-dash-query"]
    )
    assert separated.query == "-dash-query"
    assert separated.project == ["ChatSift"]
    multi = parser.parse_args(
        [
            "search", "git",
            "--project", "ChatSift", "--project", "CollectBox",
            "--exclude-project", "Other", "--exclude-project", "Legacy",
        ]
    )
    assert multi.project == ["ChatSift", "CollectBox"]
    assert multi.exclude_project == ["Other", "Legacy"]

    for value in ("", "   ", "无", "NONE", "-", "n/a"):
        with pytest.raises(SystemExit) as excinfo:
            parser.parse_args(["search", "git", "--project", value])
        assert excinfo.value.code == 2
        assert "项目名无效" in capsys.readouterr().err

    with pytest.raises(SystemExit) as excinfo:
        parser.parse_args(["search", "git", "--project"])
    assert excinfo.value.code == 2


def test_search_cli_project_filter_json_text_and_dash_query(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli, search as search_mod

    _add_projects_fixture(tmp_path, monkeypatch)

    # 无项目筛选项时旧输出不出现项目字段外的文本变化
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "plainword"])
    monkeypatch.setenv("NO_COLOR", "1")
    cli.main()
    plain_out = capsys.readouterr().out
    assert "plainword" in plain_out and "项目：" not in plain_out

    monkeypatch.setattr(
        cli.sys, "argv", ["sift", "search", "git", "--project", "chatsift", "--json"]
    )
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"query", "scope", "hits", "truncated"}
    assert payload["query"] == "git"
    assert payload["scope"] == "all"
    assert len(payload["hits"]) == 1
    assert payload["hits"][0]["scope"] == "wiki"
    assert payload["hits"][0]["projects"] == ["ChatSift"]

    monkeypatch.setattr(
        cli.sys, "argv", ["sift", "search", "git", "--project", "CollectBox", "--json"]
    )
    cli.main()
    box = json.loads(capsys.readouterr().out)
    assert len(box["hits"]) == 1
    assert box["hits"][0]["kind"] == "todo"
    assert box["hits"][0]["projects"] == ["CollectBox"]

    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "git", "--project", "ChatSift"])
    cli.main()
    human = capsys.readouterr().out
    assert "项目：ChatSift" in human
    assert "项目：CollectBox" not in human

    # -- 后的前导 - 查询配合 --project 正常解析
    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["sift", "search", "--json", "--project", "ChatSift", "--", "-dashword"],
    )
    cli.main()
    dash = json.loads(capsys.readouterr().out)
    assert dash["query"] == "-dashword"
    assert len(dash["hits"]) == 1
    assert dash["hits"][0]["projects"] == ["ChatSift"]

    # 无命中仍退出码 0、JSON 四键
    monkeypatch.setattr(
        cli.sys, "argv", ["sift", "search", "git", "--project", "不存在", "--json"]
    )
    cli.main()
    empty = json.loads(capsys.readouterr().out)
    assert set(empty) == {"query", "scope", "hits", "truncated"}
    assert empty["hits"] == [] and empty["truncated"] is False
    search_mod.clear_cache()


def test_search_cli_invalid_project_exits_2(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import cli, search as search_mod

    _search_fixture(tmp_path, monkeypatch)
    for value in ("  ", "无", "none"):
        monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "git", "--project", value])
        with pytest.raises(SystemExit) as excinfo:
            cli.main()
        assert excinfo.value.code == 2
        captured = capsys.readouterr()
        assert "项目名无效" in captured.err
    search_mod.clear_cache()


def test_search_cli_gap_pilot_uses_filtered_counts_and_never_records_project(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli, gap_pilot, search as search_mod

    base = _add_projects_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "enable"])
    cli.main()
    capsys.readouterr()

    # 未过滤时 git 有 wiki 命中；按 CollectBox 过滤后 wiki 命中为 0，应记为缺口
    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["sift", "search", "git", "--scope", "wiki", "--project", "CollectBox", "--json"],
    )
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["hits"] == []
    events_text = gap_pilot.events_path().read_text(encoding="utf-8")
    daily_text = gap_pilot.daily_path().read_text(encoding="utf-8")
    assert "CollectBox" not in events_text
    assert "CollectBox" not in daily_text
    assert "CollectBox" not in gap_pilot.config_path().read_text(encoding="utf-8")
    events = [json.loads(line) for line in events_text.splitlines()]
    assert len(events) == 1 and events[0]["topic"] == "git"
    status = gap_pilot.status()
    assert status["wiki_searches"] == 1 and status["wiki_misses"] == 1

    # 过滤后仍有 wiki 命中：计入搜索但不计缺口，不新增事件
    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["sift", "search", "git", "--scope", "wiki", "--project", "ChatSift", "--json"],
    )
    cli.main()
    matched = json.loads(capsys.readouterr().out)
    assert len(matched["hits"]) == 1
    events_after = gap_pilot.events_path().read_text(encoding="utf-8")
    assert "ChatSift" not in events_after
    assert len(events_after.splitlines()) == 1
    assert gap_pilot.status()["wiki_searches"] == 2
    assert gap_pilot.status()["wiki_misses"] == 1
    assert not (base / "outputs" / "logs").exists()
    search_mod.clear_cache()


# ---------------------------------------------------------------------------
# IDEA-0035：sift search 日期 / 来源 / 类型过滤（FR-05）
# ---------------------------------------------------------------------------


def _facet_cli_fixture(tmp_path, monkeypatch):
    from chatsift import search as search_mod

    search_mod.clear_cache()
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    home = tmp_path / "home"
    monkeypatch.setenv("SIFT_HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    base = home / "chatsift-knowledge"
    wiki = base / "wiki" / "concepts" / "w.md"
    wiki.parent.mkdir(parents=True)
    wiki.write_text(
        "---\ntitle: Wiki 边界\ntype: concept\nprojects: [ChatSift]\nupdated: 2026-12-01\n---\n\n"
        "facetword wiki 内容。\n",
        encoding="utf-8",
    )
    session = base / "raw" / "sessions" / "2026-12-01" / "codex.md"
    session.parent.mkdir(parents=True)
    session.write_text(
        "---\ntitle: Codex 12-01\nprojects: [ChatSift]\n---\n\nfacetword codex 会话。\n",
        encoding="utf-8",
    )
    claude = base / "raw" / "sessions" / "2026-12-02" / "claude.md"
    claude.parent.mkdir(parents=True)
    claude.write_text(
        "---\ntitle: Claude 12-02\n---\n\nfacetword claude 会话。\n",
        encoding="utf-8",
    )
    todo = base / "raw" / "todo" / "2026-12-02.md"
    todo.parent.mkdir(parents=True)
    todo.write_text(
        "---\ntitle: 12-02 待办\n---\n\nfacetword -dashword 待办。\n",
        encoding="utf-8",
    )
    return base


def test_search_filters_parser_validation_and_errors(capsys):
    import pytest

    from chatsift import cli

    parser = cli.build_parser()
    args = parser.parse_args(
        [
            "search", "--json",
            "--from", "2026-12-01", "--to", "2026-12-03",
            "--source", "  codex  ", "--kind", "session",
            "--", "-dash query",
        ]
    )
    assert args.query == "-dash query"
    assert args.date_from == "2026-12-01"
    assert args.date_to == "2026-12-03"
    assert args.source == ["codex"]
    assert args.kind == ["session"]

    multi = parser.parse_args(
        [
            "search",
            "--source", "codex", "--source", "CLAUDE",
            "--exclude-source", "gemini",
            "--kind", "session", "--kind", "todo",
            "--exclude-kind", "daily-source",
            "--facets",
            "--", "git",
        ]
    )
    assert multi.source == ["codex", "CLAUDE"]
    assert multi.exclude_source == ["gemini"]
    assert multi.kind == ["session", "todo"]
    assert multi.exclude_kind == ["daily-source"]
    assert multi.facets is True

    invalid = [
        (["--from", "2026-2-1"], "日期必须是 YYYY-MM-DD"),
        (["--to", "2026-02-30"], "日期无效"),
        (["--kind", "bogus"], "invalid choice"),
        (["--exclude-kind", "bogus"], "invalid choice"),
        (["--source", "  "], "来源名不能为空"),
        (["--exclude-source", "  "], "来源名不能为空"),
    ]
    for extra, expected in invalid:
        with pytest.raises(SystemExit) as excinfo:
            parser.parse_args(["search", "git", *extra])
        assert excinfo.value.code == 2
        assert expected in capsys.readouterr().err


def test_search_cli_reverse_dates_exit_2(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import cli, search as search_mod

    _facet_cli_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["sift", "search", "facetword", "--from", "2026-12-02", "--to", "2026-12-01"],
    )
    with pytest.raises(SystemExit) as excinfo:
        cli.main()
    assert excinfo.value.code == 2
    err = capsys.readouterr().err
    assert "起始日期不能晚于结束日期" in err
    search_mod.clear_cache()


def test_search_cli_filters_json_text_and_dash_query(tmp_path, monkeypatch, capsys):
    from chatsift import cli, search as search_mod

    _facet_cli_fixture(tmp_path, monkeypatch)
    monkeypatch.setenv("NO_COLOR", "1")

    monkeypatch.setattr(
        cli.sys,
        "argv",
        [
            "sift", "search", "facetword", "--json",
            "--from", "2026-12-01", "--to", "2026-12-01",
            "--source", "CODEX", "--kind", "session",
            "--project", "ChatSift",
        ],
    )
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"query", "scope", "hits", "truncated"}
    assert len(payload["hits"]) == 1
    hit = payload["hits"][0]
    assert set(hit) == {
        "scope", "path", "title", "kind", "source", "day",
        "updated", "score", "snippet", "projects",
    }
    assert hit["kind"] == "session" and hit["source"] == "codex"
    assert hit["day"] == "2026-12-01"
    assert payload["truncated"] is False

    # 与项目 AND：项目不对时过滤为空，退出码 0
    monkeypatch.setattr(
        cli.sys,
        "argv",
        [
            "sift", "search", "facetword", "--json",
            "--source", "claude", "--kind", "session", "--project", "ChatSift",
        ],
    )
    cli.main()
    empty = json.loads(capsys.readouterr().out)
    assert set(empty) == {"query", "scope", "hits", "truncated"}
    assert empty["hits"] == [] and empty["truncated"] is False

    # -- 后的前导 - 查询配合新筛选
    monkeypatch.setattr(
        cli.sys,
        "argv",
        [
            "sift", "search", "--json",
            "--from", "2026-12-02", "--kind", "todo", "--", "-dashword",
        ],
    )
    cli.main()
    dash = json.loads(capsys.readouterr().out)
    assert dash["query"] == "-dashword"
    assert len(dash["hits"]) == 1
    assert dash["hits"][0]["kind"] == "todo"

    # 文本输出保持现有句式
    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["sift", "search", "facetword", "--kind", "session", "--source", "codex"],
    )
    cli.main()
    text = capsys.readouterr().out
    assert "找到 1 条（范围：全部）" in text
    assert "[每日笔记] Codex 12-01" in text
    search_mod.clear_cache()


def test_search_cli_gap_pilot_uses_filtered_counts_without_filter_values(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli, gap_pilot, search as search_mod

    _facet_cli_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "enable"])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(
        cli.sys,
        "argv",
        [
            "sift", "search", "facetword", "--json",
            "--source", "claude", "--kind", "session",
            "--from", "2026-12-02", "--to", "2026-12-02",
            "--project", "ChatSift",
        ],
    )
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["hits"] == []
    events_text = gap_pilot.events_path().read_text(encoding="utf-8")
    daily_text = gap_pilot.daily_path().read_text(encoding="utf-8")
    for value in ("claude", "session", "2026-12-02", "ChatSift"):
        assert value not in events_text
        assert value not in daily_text
    events = [json.loads(line) for line in events_text.splitlines()]
    assert len(events) == 1 and events[0]["topic"] == "facetword"
    status = gap_pilot.status()
    assert status["wiki_searches"] == 1 and status["wiki_misses"] == 1
    search_mod.clear_cache()


def test_search_cli_multi_filters_exclude_facets_and_text_summary(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli, search as search_mod

    _facet_cli_fixture(tmp_path, monkeypatch)
    monkeypatch.setenv("NO_COLOR", "1")

    common = [
        "sift", "search", "facetword",
        "--source", "codex", "--source", "claude",
        "--kind", "session",
    ]
    monkeypatch.setattr(cli.sys, "argv", [*common, "--json"])
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"query", "scope", "hits", "truncated"}
    assert {hit["source"] for hit in payload["hits"]} == {"codex", "claude"}

    # 排除来源：只剩 codex；排除类型 todo 不影响会话
    monkeypatch.setattr(
        cli.sys,
        "argv",
        [
            *common,
            "--exclude-source", "CLAUDE",
            "--exclude-kind", "todo",
            "--json",
        ],
    )
    cli.main()
    excluded = json.loads(capsys.readouterr().out)
    assert {hit["source"] for hit in excluded["hits"]} == {"codex"}

    # --facets 只影响文本输出；JSON 顶层仍严格四键且不含分面
    monkeypatch.setattr(cli.sys, "argv", [*common, "--facets", "--json"])
    cli.main()
    json_with_facets = json.loads(capsys.readouterr().out)
    assert set(json_with_facets) == {"query", "scope", "hits", "truncated"}
    assert "facets" not in json_with_facets

    monkeypatch.setattr(
        cli.sys,
        "argv",
        [
            *common,
            "--exclude-source", "CLAUDE",
            "--exclude-kind", "todo",
            "--facets",
        ],
    )
    cli.main()
    text = capsys.readouterr().out
    assert "筛选：" in text
    assert "来源 codex / claude" in text
    assert "排除来源 claude" in text
    assert "排除类型 待办" in text
    assert "分面：" in text
    assert "每日笔记 1" in text
    assert "codex 1" in text

    # 无筛选文本输出保持旧句式（不出现筛选项）
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "facetword", "--facets"])
    cli.main()
    plain = capsys.readouterr().out
    assert "筛选：" not in plain
    assert "分面：" in plain
    search_mod.clear_cache()


def test_setup_hooks_accepts_antigravity_flag():
    from chatsift.cli import _selected_agents, build_parser

    args = build_parser().parse_args(["setup-hooks", "--antigravity"])
    assert _selected_agents(args) == {"antigravity"}
    args = build_parser().parse_args(["setup-hooks"])
    assert _selected_agents(args) == {"claude", "codex", "opencode", "gemini", "antigravity"}


def test_cmd_summarize_prints_exclusion_line_only_when_excluded(monkeypatch, capsys):
    from datetime import date
    from pathlib import Path

    from chatsift import cli, collect, summarize

    result = summarize.SummaryResult(
        source="claude",
        day=date(2026, 12, 22),
        path=Path("/tmp/new.md"),
        materials=collect.Materials(source="claude", day=date(2026, 12, 22), text="素材", excluded_sessions=2),
        prompt_chars=10,
        output_chars=20,
        elapsed=1.0,
        counts={"done": 1},
    )
    monkeypatch.setattr(cli.summarize, "summarize", lambda *a, **k: result)
    args = cli.build_parser().parse_args(
        ["summarize", "--source", "claude", "--date", "2026-12-22"]
    )
    args.func(args)
    out = capsys.readouterr().out
    assert "排除：2 个会话（命中本地排除规则）" in out
    assert out.index("条目：") < out.index("排除：")


def test_cmd_summarize_all_excluded_message_and_exit_3(monkeypatch, capsys):
    import pytest

    from chatsift import cli, summarize

    def empty(*args, **kwargs):
        raise summarize.EmptySourceError(
            "2026-12-22 的 claude 会话全部命中本地排除规则（2 个），未调用模型"
        )

    monkeypatch.setattr(cli.summarize, "summarize", empty)
    args = cli.build_parser().parse_args(
        ["summarize", "--source", "claude", "--date", "2026-12-22"]
    )
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 3
    err = capsys.readouterr().err
    assert "全部命中本地排除规则" in err


def _hook_status_fixture(tmp_path, monkeypatch, entries=None):
    from chatsift import hook_status

    xdg = tmp_path / "hook-status-xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = xdg / "chatsift" / "hook-status.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if entries is not None:
        path.write_text(
            json.dumps({"version": 1, "entries": entries}, ensure_ascii=False),
            encoding="utf-8",
        )
    return path, hook_status


def _sample_entries():
    return [
        {
            "at": "2026-12-29T10:00:00+08:00",
            "source": "claude",
            "result": "written",
            "day": "2026-12-29",
            "project": "3f9a1c2e",
        },
        {
            "at": "2026-12-29T11:00:00+08:00",
            "source": "codex",
            "result": "skipped_not_summary",
        },
    ]


def test_hook_status_text_output(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    path, _ = _hook_status_fixture(tmp_path, monkeypatch, _sample_entries())
    args = cli.build_parser().parse_args(["hook-status"])
    assert args.func.__name__ == "cmd_hook_status"
    args.func(args)
    out = capsys.readouterr().out
    assert "hook 运行记录：开启" in out
    assert str(path) in out
    assert "最近触发：2026-12-29 11:00:00 · codex · 非总结" in out
    assert "最近 2 条：写入 1 · 非总结 1 · 无文本 0 · 内部跳过 0 · 排除跳过 0 · 配置无效 0 · 写入失败 0 · 异常 0" in out
    assert "按来源最近：" in out and "claude 2026-12-29 10:00 已写入" in out
    assert "最近记录：" in out
    assert "2026-12-29 10:00:00 · claude · 已写入（2026-12-29）" in out


def test_hook_status_json_schema_and_recent_20(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    entries = [
        {
            "at": f"2026-12-29T10:{index:02d}:00+08:00",
            "source": "claude",
            "result": "skipped_not_summary",
            "secret": "NOT_ALLOWED",
        }
        for index in range(25)
    ]
    path, _ = _hook_status_fixture(tmp_path, monkeypatch, entries)
    args = cli.build_parser().parse_args(["hook-status", "--json"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {
        "enabled",
        "path",
        "version",
        "corrupt",
        "counts",
        "sources",
        "last",
        "entries",
    }
    assert payload["enabled"] is True
    assert payload["path"] == str(path)
    assert payload["version"] == 1
    assert payload["corrupt"] is False
    assert len(payload["entries"]) == 20
    assert all(set(entry) == {"at", "source", "result"} for entry in payload["entries"])
    assert "secret" not in json.dumps(payload)
    assert "NOT_ALLOWED" not in json.dumps(payload)
    assert set(payload["counts"]) == {
        "written",
        "skipped_internal",
        "skipped_no_text",
        "skipped_not_summary",
        "skipped_excluded",
        "skipped_invalid_config",
        "failed_write",
        "error",
    }
    assert payload["counts"]["skipped_not_summary"] == 25
    assert payload["last"]["at"] == "2026-12-29T10:24:00+08:00"
    assert set(payload["sources"]["claude"]) == {"at", "source", "result"}


def test_hook_status_empty_corrupt_and_disabled(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    path, _ = _hook_status_fixture(tmp_path, monkeypatch)
    args = cli.build_parser().parse_args(["hook-status"])
    args.func(args)
    out = capsys.readouterr().out
    assert "暂无 hook 触发记录（下次 agent 触发 hook 后会出现）" in out

    path.write_text("{broken", encoding="utf-8")
    args.func(args)
    out = capsys.readouterr().out
    assert "hook 运行记录文件无法解析，可用 sift hook-status --clear 重建" in out

    args_json = cli.build_parser().parse_args(["hook-status", "--json"])
    args_json.func(args_json)
    payload = json.loads(capsys.readouterr().out)
    assert payload["corrupt"] is True
    assert payload["entries"] == []

    path.write_text(
        json.dumps({"version": 1, "entries": _sample_entries()}, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setenv("SIFT_HOOK_STATUS", "0")
    args.func(args)
    out = capsys.readouterr().out
    assert "已关闭（SIFT_HOOK_STATUS=0）" in out
    args_json.func(args_json)
    payload = json.loads(capsys.readouterr().out)
    assert payload["enabled"] is False
    assert len(payload["entries"]) == 2


def test_hook_status_clear_success_and_missing(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    path, _ = _hook_status_fixture(tmp_path, monkeypatch, _sample_entries())
    args = cli.build_parser().parse_args(["hook-status", "--clear"])
    args.func(args)
    assert "已清空 hook 运行记录" in capsys.readouterr().out
    assert not path.exists()

    args.func(args)
    assert "暂无记录可清空" in capsys.readouterr().out

    # 关闭状态下依然可以清空
    monkeypatch.setenv("SIFT_HOOK_STATUS", "0")
    path.write_text(json.dumps({"version": 1, "entries": []}), encoding="utf-8")
    args.func(args)
    assert "已清空 hook 运行记录" in capsys.readouterr().out
    assert not path.exists()


def test_hook_status_clear_failure_exits_nonzero(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import cli

    path, hook_status = _hook_status_fixture(tmp_path, monkeypatch, _sample_entries())
    monkeypatch.setattr(hook_status, "clear", lambda *a, **k: False)
    args = cli.build_parser().parse_args(["hook-status", "--clear"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code != 0
    captured = capsys.readouterr()
    assert "清空 hook 运行记录失败" in captured.err
    assert path.exists()


def test_hook_status_json_and_clear_mutually_exclusive():
    import pytest

    from chatsift import cli

    with pytest.raises(SystemExit) as excinfo:
        cli.build_parser().parse_args(["hook-status", "--json", "--clear"])
    assert excinfo.value.code == 2


# ---------------------------------------------------------------- 凭据提示（IDEA-0053）

CLI_SECRET = "sk-proj-CliSentinelValue1234567890"
_DIGEST_SOURCE_NOTE = (
    "---\ndate: 2026-11-30\nsource: claude\nschema: 2\n---\n\n"
    "## 今日完成\n\n- 完成：合并 feature｜产出：提交 abc\n"
)
_COMPILE_DIGEST = """---
date: 2026-11-30
source: digest
kind: daily-wiki
schema: 2
sources:
  - claude
---

## 问题与答案

- 问：worktree 是什么
  答：多工作区｜依据：对话｜标签：#git
"""
_INGEST_DOC = """---
title: Git worktree
tags: [git]
---

# Git worktree

多工作区，一个仓库多个工作目录。
"""
_INGEST_PAGE_BASE = (
    "---\ntitle: Git worktree\ntype: concept\ntags: [git]\n"
    "sources:\n  - raw/articles/git.md\nupdated: 2026-11-30\n---\n\n"
    "## 一句话\n\n多工作区。\n"
)


def _cli_isolate_xdg(tmp_path, monkeypatch):
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_VAULT", "SIFT_WIKI_DIR"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))


def _secret_digest_output() -> str:
    return DIGEST_OUT.replace(
        "- 问：worktree 是什么", f"- 问：worktree 是什么 {CLI_SECRET}"
    )


def _secret_compile_output(log_secret: bool = False) -> str:
    log = f"新增 concepts/git-worktree.md {CLI_SECRET}" if log_secret else "新增 concepts/git-worktree.md"
    content = (
        "---\ntitle: Git worktree\ntype: concept\ntags: [git]\n"
        "sources:\n  - DailySiftWiki/2026-11-30.md\nupdated: 2026-11-30\n---\n\n"
        f"## 一句话\n\n多工作区 {CLI_SECRET}。\n"
    )
    return json.dumps(
        {"pages": [{"path": "concepts/git-worktree.md", "content": content}], "log": log},
        ensure_ascii=False,
    )


def _secret_ingest_output(log_secret: bool = True) -> str:
    content = _INGEST_PAGE_BASE.replace("多工作区。", f"多工作区 {CLI_SECRET}。")
    log = f"新增 concepts/git-worktree.md {CLI_SECRET}" if log_secret else "新增 concepts/git-worktree.md"
    return json.dumps(
        {"pages": [{"path": "concepts/git-worktree.md", "content": content}], "log": log},
        ensure_ascii=False,
    )


def test_secret_flags_mutually_exclusive_on_six_commands():
    import pytest

    from chatsift import cli

    parser = cli.build_parser()
    for argv in (
        ["summarize", "--redact-secrets", "--allow-secrets"],
        ["hook", "--redact-secrets", "--allow-secrets"],
        ["digest", "--redact-secrets", "--allow-secrets"],
        ["compile", "--redact-secrets", "--allow-secrets"],
        ["ingest", "--redact-secrets", "--allow-secrets"],
        ["pipeline", "--redact-secrets", "--allow-secrets"],
    ):
        with pytest.raises(SystemExit) as excinfo:
            parser.parse_args(argv)
        assert excinfo.value.code == 2, argv


def test_cmd_summarize_secret_modes_and_stderr_warning(monkeypatch, tmp_path, capsys):
    from pathlib import Path
    from types import SimpleNamespace

    from chatsift import cli, secrets_guard

    _cli_isolate_xdg(tmp_path, monkeypatch)
    seen: list[str] = []
    report = secrets_guard.SecretReport(
        (
            secrets_guard.Finding(
                line=2,
                column=1,
                kind="openai_key",
                count=1,
                target="/tmp/new.md",
            ),
        )
    )

    def fake_summarize(source, day, **kwargs):
        seen.append(kwargs["secret_mode"])
        return SimpleNamespace(
            path=Path("/tmp/new.md"),
            backup=None,
            elapsed=0.1,
            output_chars=10,
            counts={},
            secret_report=report if kwargs["secret_mode"] != "allow" else secrets_guard.EMPTY_REPORT,
        )

    monkeypatch.setattr(cli.summarize, "summarize", fake_summarize)

    args = cli.build_parser().parse_args(
        ["summarize", "--source", "claude", "--date", "2026-12-22"]
    )
    args.func(args)
    captured = capsys.readouterr()
    assert "⚠️ 凭据提示：/tmp/new.md:2 · openai_key" in captured.err
    assert "提示：发现 1 处疑似凭据，内容未修改；可用 --redact-secrets 打码后重跑" in captured.err
    assert "凭据提示" not in captured.out
    assert seen[-1] == "warn"

    args = cli.build_parser().parse_args(
        ["summarize", "--source", "claude", "--date", "2026-12-22", "--redact-secrets"]
    )
    args.func(args)
    captured = capsys.readouterr()
    assert "已打码 1 处疑似凭据（[REDACTED:openai_key]）" in captured.err
    assert seen[-1] == "redact"

    args = cli.build_parser().parse_args(
        ["summarize", "--source", "claude", "--date", "2026-12-22", "--allow-secrets"]
    )
    args.func(args)
    captured = capsys.readouterr()
    assert captured.err == ""
    assert seen[-1] == "allow"


def test_cmd_summarize_no_write_passes_mode_without_warning(monkeypatch, tmp_path, capsys):
    from pathlib import Path
    from types import SimpleNamespace

    from chatsift import cli

    _cli_isolate_xdg(tmp_path, monkeypatch)
    seen = {}

    def fake_summarize(source, day, **kwargs):
        seen.update(kwargs)
        return SimpleNamespace(
            path=Path(""),
            backup=None,
            elapsed=0.1,
            output_chars=0,
            counts={},
            secret_report=cli.secrets_guard.EMPTY_REPORT,
        )

    monkeypatch.setattr(cli.summarize, "summarize", fake_summarize)
    args = cli.build_parser().parse_args(
        [
            "summarize",
            "--source",
            "claude",
            "--date",
            "2026-12-22",
            "--no-write",
            "--redact-secrets",
        ]
    )
    args.func(args)
    captured = capsys.readouterr()
    assert seen["write"] is False
    assert seen["secret_mode"] == "redact"
    assert captured.err == ""
    assert "凭据" not in captured.out


def _digest_cli_vault(tmp_path, monkeypatch):
    from chatsift import api, digest

    vault = tmp_path / "vault"
    _cli_isolate_xdg(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(vault))
    folder = vault / "Daily" / "2026-11-30"
    folder.mkdir(parents=True)
    (folder / "claude.md").write_text(_DIGEST_SOURCE_NOTE, encoding="utf-8")
    return vault, api, digest


def test_cmd_digest_json_zero_hit_keeps_old_shape(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    vault, api, _digest = _digest_cli_vault(tmp_path, monkeypatch)
    monkeypatch.setattr(api, "chat", lambda *a, **k: DIGEST_OUT)
    args = cli.build_parser().parse_args(["digest", "--date", "2026-11-30", "--json"])
    args.func(args)

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert list(payload) == [
        "date",
        "sources",
        "wiki",
        "todo",
        "skipped",
        "input_chars",
        "output_chars",
    ]
    assert "secret_warnings" not in payload
    assert "secret_warnings_truncated" not in payload
    assert "凭据" not in captured.err
    assert CLI_SECRET not in captured.out


def test_cmd_digest_json_warn_redact_allow(tmp_path, monkeypatch, capsys):
    from chatsift import cli, secrets_guard

    vault, api, _digest = _digest_cli_vault(tmp_path, monkeypatch)
    monkeypatch.setattr(api, "chat", lambda *a, **k: _secret_digest_output())
    args = cli.build_parser().parse_args(["digest", "--date", "2026-11-30", "--json"])
    args.func(args)

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["secret_warnings_truncated"] is False
    assert len(payload["secret_warnings"]) == 1
    warning = payload["secret_warnings"][0]
    wiki_path = vault / "DailySiftWiki" / "2026-11-30.md"
    wiki_text = wiki_path.read_text(encoding="utf-8")
    expected_line = next(
        number
        for number, line in enumerate(wiki_text.splitlines(), 1)
        if CLI_SECRET in line
    )
    assert warning == {
        "file": str(wiki_path),
        "line": expected_line,
        "kind": "openai_key",
    }
    assert f"⚠️ 凭据提示：{wiki_path}:{expected_line} · openai_key" in captured.err
    assert "提示：发现 1 处疑似凭据" in captured.err
    assert CLI_SECRET not in captured.out
    assert CLI_SECRET not in captured.err
    assert CLI_SECRET in wiki_text

    # 红字模式：新写入打码，备份保留旧字节，JSON 仍带命中摘要
    args = cli.build_parser().parse_args(
        ["digest", "--date", "2026-11-30", "--json", "--redact-secrets", "--force"]
    )
    args.func(args)
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    redacted_text = wiki_path.read_text(encoding="utf-8")
    todo_path = vault / "DailySiftTODO" / "2026-11-30.md"
    todo_text = todo_path.read_text(encoding="utf-8")
    assert CLI_SECRET not in redacted_text
    assert CLI_SECRET not in todo_text
    assert "[REDACTED:openai_key]" in redacted_text
    assert secrets_guard.scan(redacted_text).findings == ()
    assert "已打码 1 处疑似凭据（[REDACTED:openai_key]）" in captured.err
    assert "secret_warnings" in payload and payload["secret_warnings_truncated"] is False
    assert CLI_SECRET not in captured.out and CLI_SECRET not in captured.err
    backups = sorted((vault / ".backups" / "digest").iterdir())
    assert len(backups) == 1
    assert (backups[0] / "DailySiftWiki" / "2026-11-30.md").read_text(
        encoding="utf-8"
    ) == wiki_text
    assert (backups[0] / "DailySiftTODO" / "2026-11-30.md").read_text(
        encoding="utf-8"
    ) == todo_text

    # allow：不扫描、无警告、不新增字段
    args = cli.build_parser().parse_args(
        ["digest", "--date", "2026-11-30", "--json", "--allow-secrets", "--force"]
    )
    args.func(args)
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert "secret_warnings" not in payload
    assert "secret_warnings_truncated" not in payload
    assert "凭据" not in captured.err
    assert CLI_SECRET in wiki_path.read_text(encoding="utf-8")


def _compile_cli_vault(tmp_path, monkeypatch):
    from chatsift import api, compile as wiki_compile

    vault = tmp_path / "vault"
    _cli_isolate_xdg(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(vault))
    folder = vault / "DailySiftWiki"
    folder.mkdir(parents=True)
    (folder / "2026-11-30.md").write_text(_COMPILE_DIGEST, encoding="utf-8")
    return vault, api, wiki_compile


def test_cmd_compile_json_warn_redact_allow_and_sanitized_log(tmp_path, monkeypatch, capsys):
    from chatsift import cli, secrets_guard

    vault, api, _compile = _compile_cli_vault(tmp_path, monkeypatch)
    monkeypatch.setattr(api, "chat", lambda *a, **k: _secret_compile_output(log_secret=True))
    args = cli.build_parser().parse_args(
        ["compile", "--date", "2026-11-30", "--json"]
    )
    args.func(args)

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    page = vault / "SiftWiki" / "concepts" / "git-worktree.md"
    log_path = vault / "SiftWiki" / "log.md"
    assert page.is_file() and log_path.is_file()
    page_text = page.read_text(encoding="utf-8")
    log_text = log_path.read_text(encoding="utf-8")
    assert CLI_SECRET in page_text
    assert CLI_SECRET in log_text
    assert CLI_SECRET not in captured.out
    assert CLI_SECRET not in captured.err
    # JSON 的 log 字段不携带原值（warn 不改写盘字节，仅输出脱敏）
    assert CLI_SECRET not in payload["log"]
    assert "[REDACTED:openai_key]" in payload["log"]
    assert payload["secret_warnings_truncated"] is False
    warning_files = {entry["file"] for entry in payload["secret_warnings"]}
    assert str(page) in warning_files
    assert str(log_path) in warning_files
    assert any(
        entry["file"] == str(log_path) and entry["line"] == 1 and entry["kind"] == "openai_key"
        for entry in payload["secret_warnings"]
    )
    assert f"⚠️ 凭据提示：{page}:" in captured.err
    assert "提示：发现 2 处疑似凭据" in captured.err

    # redact：页面和日志都打码、旧页面备份保留原字节
    # warn 模式曾把原值追加进旧日志；redact 只保证本次新写入内容被打码，先清掉旧日志行再验证
    log_path.write_text("# 编译日志\n", encoding="utf-8")
    args = cli.build_parser().parse_args(
        ["compile", "--date", "2026-11-30", "--json", "--redact-secrets", "--force"]
    )
    args.func(args)
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    redacted_page = page.read_text(encoding="utf-8")
    redacted_log = log_path.read_text(encoding="utf-8")
    assert CLI_SECRET not in redacted_page
    assert CLI_SECRET not in redacted_log
    assert "[REDACTED:openai_key]" in redacted_page
    assert "[REDACTED:openai_key]" in redacted_log
    assert secrets_guard.scan(redacted_page).findings == ()
    assert secrets_guard.scan(redacted_log).findings == ()
    assert "已打码 2 处疑似凭据" in captured.err
    assert "secret_warnings" in payload
    backups = list((vault / "SiftWiki" / ".backups").rglob("git-worktree.md"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == page_text

    # allow：无扫描、无警告、JSON 无新字段
    args = cli.build_parser().parse_args(
        ["compile", "--date", "2026-11-30", "--json", "--allow-secrets", "--force"]
    )
    args.func(args)
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert "secret_warnings" not in payload
    assert "secret_warnings_truncated" not in payload
    assert "凭据" not in captured.err
    assert CLI_SECRET in page.read_text(encoding="utf-8")


def test_cmd_compile_json_zero_hit_keeps_old_shape(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _vault, api, _compile = _compile_cli_vault(tmp_path, monkeypatch)
    normal = json.dumps(
        {
            "pages": [
                {
                    "path": "concepts/git-worktree.md",
                    "content": (
                        "---\ntitle: Git worktree\ntype: concept\ntags: [git]\n"
                        "sources:\n  - DailySiftWiki/2026-11-30.md\nupdated: 2026-11-30\n---\n\n"
                        "## 一句话\n\n多工作区。\n"
                    ),
                }
            ],
            "log": "新增 concepts/git-worktree.md",
        },
        ensure_ascii=False,
    )
    monkeypatch.setattr(api, "chat", lambda *a, **k: normal)
    args = cli.build_parser().parse_args(["compile", "--date", "2026-11-30", "--json"])
    args.func(args)
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert list(payload) == [
        "date",
        "pages",
        "skipped",
        "log",
        "linked",
        "input_chars",
        "output_chars",
    ]
    assert "secret_warnings" not in payload
    assert "凭据" not in captured.err


def _ingest_cli_kb(tmp_path, monkeypatch):
    from chatsift import api, ingest as wiki_ingest

    kb = tmp_path / "kb"
    _cli_isolate_xdg(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_KB_DIR", str(kb))
    folder = kb / "raw" / "articles"
    folder.mkdir(parents=True)
    (folder / "git.md").write_text(_INGEST_DOC, encoding="utf-8")
    return kb, api, wiki_ingest


def test_cmd_ingest_json_warn_redact_allow(tmp_path, monkeypatch, capsys):
    from chatsift import cli, secrets_guard

    # 每个模式用独立知识库，避免前一次 warn 写入的旧日志行影响后续断言
    cases = [
        ([], "warn"),
        (["--redact-secrets", "--force"], "redact"),
        (["--allow-secrets", "--force"], "allow"),
    ]
    for mode_args, mode in cases:
        case = tmp_path / mode
        case.mkdir()
        kb, api, wiki_ingest = _ingest_cli_kb(case, monkeypatch)
        monkeypatch.setattr(api, "chat", lambda *a, **k: _secret_ingest_output())
        args = cli.build_parser().parse_args(["ingest", "--json", *mode_args])
        args.func(args)
        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        page = kb / "wiki" / "concepts" / "git-worktree.md"
        log_path = kb / "wiki" / "log.md"
        page_text = page.read_text(encoding="utf-8")
        log_text = log_path.read_text(encoding="utf-8")
        if mode == "allow":
            assert CLI_SECRET in page_text
            assert CLI_SECRET in log_text
            assert "secret_warnings" not in payload
            assert "secret_warnings_truncated" not in payload
            assert "凭据" not in captured.err
            continue
        assert CLI_SECRET not in captured.out and CLI_SECRET not in captured.err
        assert CLI_SECRET not in payload["items"][0]["log"]
        assert "[REDACTED:openai_key]" in payload["items"][0]["log"]
        assert payload["secret_warnings_truncated"] is False
        assert {entry["file"] for entry in payload["secret_warnings"]} == {
            str(page),
            str(log_path),
        }
        if mode == "warn":
            assert CLI_SECRET in page_text
            assert CLI_SECRET in log_text
            assert "提示：发现 2 处疑似凭据" in captured.err
            # warn 模式输出脱敏，但写盘原字节不变
            assert f"⚠️ 凭据提示：{page}:" in captured.err
            assert f"⚠️ 凭据提示：{log_path}:1" in captured.err
        else:
            assert CLI_SECRET not in page_text
            assert CLI_SECRET not in log_text
            assert "[REDACTED:openai_key]" in page_text
            assert "[REDACTED:openai_key]" in log_text
            assert secrets_guard.scan(page_text).findings == ()
            assert secrets_guard.scan(log_text).findings == ()
            assert "已打码 2 处疑似凭据" in captured.err
            assert f"⚠️ 凭据提示：{page}:" in captured.err
            assert f"⚠️ 凭据提示：{log_path}:1" in captured.err


def test_cmd_compile_ingest_digest_dry_run_does_not_scan(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _cli_isolate_xdg(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    folder = tmp_path / "vault" / "Daily"
    folder.mkdir(parents=True)
    (folder / "__none__")

    def boom(*args, **kwargs):
        raise AssertionError("dry-run 不应扫描")

    for module_name in ("digest", "compile", "ingest"):
        module = getattr(cli, "wiki_" + module_name if module_name != "digest" else "digest")
        monkeypatch.setattr(module.secrets_guard, "apply_secret_mode", boom)

    # digest dry-run（有来源笔记）
    note_dir = tmp_path / "vault" / "Daily" / "2026-11-30"
    note_dir.mkdir(parents=True)
    (note_dir / "claude.md").write_text(_DIGEST_SOURCE_NOTE, encoding="utf-8")
    args = cli.build_parser().parse_args(
        ["digest", "--date", "2026-11-30", "--dry-run"]
    )
    args.func(args)
    captured = capsys.readouterr()
    assert "凭据" not in captured.err and "凭据" not in captured.out


def test_cmd_pipeline_json_combines_reports_and_passes_secret_mode(
    tmp_path, monkeypatch, capsys
):
    from chatsift import api, cli, secrets_guard

    def fake_chat(messages, **kwargs):
        prompt = messages[0]["content"]
        return _secret_digest_output() if "# 当日整体总结" in prompt else _secret_compile_output(log_secret=True)

    # warn / redact / allow 三套隔离知识库
    for mode_args, expect_masked in (
        ([], False),
        (["--redact-secrets"], True),
        (["--allow-secrets"], False),
    ):
        case = tmp_path / ("case-" + ("".join(mode_args) or "warn"))
        vault = case / "vault"
        _cli_isolate_xdg(case, monkeypatch)
        monkeypatch.setenv("SIFT_VAULT", str(vault))
        daily = vault / "Daily" / "2026-11-30"
        daily.mkdir(parents=True)
        (daily / "claude.md").write_text(_DIGEST_SOURCE_NOTE, encoding="utf-8")
        monkeypatch.setattr(api, "chat", fake_chat)

        args = cli.build_parser().parse_args(
            ["pipeline", "--date", "2026-11-30", "--json", *mode_args]
        )
        args.func(args)
        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        wiki = vault / "DailySiftWiki" / "2026-11-30.md"
        page = vault / "SiftWiki" / "concepts" / "git-worktree.md"
        log_path = vault / "SiftWiki" / "log.md"
        if mode_args == ["--allow-secrets"]:
            assert "secret_warnings" not in payload
            assert "secret_warnings_truncated" not in payload
            assert "凭据" not in captured.err
            assert CLI_SECRET in wiki.read_text(encoding="utf-8")
            assert CLI_SECRET in page.read_text(encoding="utf-8")
        else:
            assert payload["secret_warnings_truncated"] is False
            files = {entry["file"] for entry in payload["secret_warnings"]}
            assert str(wiki) in files
            assert str(page) in files
            assert str(log_path) in files
            assert CLI_SECRET not in captured.out
            assert CLI_SECRET not in captured.err
            assert CLI_SECRET not in payload["compile"]["log"]
            if expect_masked:
                wiki_text = wiki.read_text(encoding="utf-8")
                page_text = page.read_text(encoding="utf-8")
                log_text = log_path.read_text(encoding="utf-8")
                assert CLI_SECRET not in wiki_text
                assert CLI_SECRET not in page_text
                assert CLI_SECRET not in log_text
                assert "[REDACTED:openai_key]" in wiki_text
                assert "[REDACTED:openai_key]" in page_text
                assert "[REDACTED:openai_key]" in log_text
                assert "已打码 2 处疑似凭据" in captured.err
                assert secrets_guard.scan(wiki_text).findings == ()
                assert secrets_guard.scan(page_text).findings == ()
            else:
                assert CLI_SECRET in wiki.read_text(encoding="utf-8")
                assert CLI_SECRET in page.read_text(encoding="utf-8")
                assert CLI_SECRET in log_path.read_text(encoding="utf-8")
                assert "提示：发现 1 处疑似凭据" in captured.err
                assert "提示：发现 2 处疑似凭据" in captured.err


def test_pipeline_secret_mode_passthrough_to_core(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from chatsift import cli

    _cli_isolate_xdg(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    seen: list[tuple[str, str]] = []

    def fake_digest(target, **kwargs):
        seen.append(("digest", kwargs["secret_mode"]))
        return SimpleNamespace(
            wiki_path=tmp_path / "w.md",
            todo_path=tmp_path / "t.md",
            sources=["claude"],
            skipped=False,
            secret_report=cli.secrets_guard.EMPTY_REPORT,
        )

    def fake_compile(target, **kwargs):
        seen.append(("compile", kwargs["secret_mode"]))
        return SimpleNamespace(
            pages=[],
            skipped=False,
            log="",
            linked=[],
            secret_report=cli.secrets_guard.EMPTY_REPORT,
        )

    monkeypatch.setattr(cli.digest, "digest", fake_digest)
    monkeypatch.setattr(cli.wiki_compile, "compile_wiki", fake_compile)
    args = cli.build_parser().parse_args(
        ["pipeline", "--date", "2026-12-23", "--redact-secrets"]
    )
    args.func(args)
    assert seen == [("digest", "redact"), ("compile", "redact")]


def test_hook_status_filters_by_since_source_and_result(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    entries = [
        {
            "at": "2026-12-29T10:00:00+08:00",
            "source": "claude",
            "result": "written",
            "day": "2026-12-29",
            "project": "3f9a1c2e",
        },
        {
            "at": "2026-12-29T11:00:00+08:00",
            "source": "codex",
            "result": "skipped_not_summary",
        },
        {
            "at": "2026-12-28T10:00:00+08:00",
            "source": "claude",
            "result": "written",
            "day": "2026-12-28",
        },
    ]
    _hook_status_fixture(tmp_path, monkeypatch, entries)

    args = cli.build_parser().parse_args(
        [
            "hook-status",
            "--since",
            "2026-12-29T00:00:00+08:00",
            "--source",
            "claude",
            "--result",
            "written",
        ]
    )
    args.func(args)
    out = capsys.readouterr().out
    assert "筛选：" in out
    assert "since=2026-12-29T00:00:00+08:00" in out
    assert "source=claude" in out
    assert "result=written" in out
    assert "最近 1 条：" in out
    assert "最近触发：2026-12-29 10:00:00 · claude · 已写入（日期：2026-12-29）" in out
    assert "2026-12-28 10:00:00" not in out
    assert "codex" not in out

    json_args = cli.build_parser().parse_args(
        ["hook-status", "--json", "--source", "codex", "--result", "skipped_not_summary"]
    )
    json_args.func(json_args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["filters"] == {
        "since": None,
        "sources": ["codex"],
        "results": ["skipped_not_summary"],
    }
    assert len(payload["entries"]) == 1
    assert payload["entries"][0]["source"] == "codex"
    assert payload["counts"]["skipped_not_summary"] == 1
    assert payload["counts"]["written"] == 0
    assert payload["last"]["source"] == "codex"

    empty_args = cli.build_parser().parse_args(
        ["hook-status", "--result", "error"]
    )
    empty_args.func(empty_args)
    out = capsys.readouterr().out
    assert "暂无符合筛选条件的 hook 触发记录" in out


def test_hook_status_invalid_since_exits_with_usage_error(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import cli

    _hook_status_fixture(tmp_path, monkeypatch, _sample_entries())
    args = cli.build_parser().parse_args(["hook-status", "--since", "not-a-time"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 2
    assert "无法解析的时间" in capsys.readouterr().err


def test_hook_status_follow_prints_only_new_matching_entries(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    initial = _sample_entries()[:1]
    path, _ = _hook_status_fixture(tmp_path, monkeypatch, initial)
    appended = [
        *initial,
        {
            "at": "2026-12-29T12:00:00+08:00",
            "source": "codex",
            "result": "written",
            "day": "2026-12-29",
        },
        {
            "at": "2026-12-29T12:01:00+08:00",
            "source": "claude",
            "result": "error",
        },
    ]
    state = {"calls": 0}

    def fake_sleep(_interval):
        state["calls"] += 1
        if state["calls"] == 1:
            path.write_text(
                json.dumps({"version": 1, "entries": appended}, ensure_ascii=False),
                encoding="utf-8",
            )
            return
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "HOOK_FOLLOW_INTERVAL", 0)
    monkeypatch.setattr(cli.time, "sleep", fake_sleep)

    args = cli.build_parser().parse_args(
        ["hook-status", "--follow", "--source", "codex", "--result", "written"]
    )
    args.func(args)
    out = capsys.readouterr().out
    assert "正在跟踪 hook 运行记录（Ctrl-C 退出）" in out
    assert "2026-12-29 12:00:00 · codex · 已写入（2026-12-29）" in out
    assert "2026-12-29 12:01:00" not in out
    assert "2026-12-29 10:00:00" not in out
    assert state["calls"] >= 2


def test_hook_status_export_bundle_is_redacted(tmp_path, monkeypatch, capsys):
    from chatsift import cli, status

    secret_path = str(tmp_path / "PrivateVault" / "nested")
    entries = [
        {
            "at": "2026-12-29T10:00:00+08:00",
            "source": "claude",
            "result": "written",
            "day": "2026-12-29",
            "project": "3f9a1c2e",
        },
        {
            "at": "2026-12-29T11:00:00+08:00",
            "source": "codex",
            "result": "failed_write",
            "project": "deadbeef",
        },
    ]
    _hook_status_fixture(tmp_path, monkeypatch, entries)
    checks = [
        status.Check(status.OK, f"知识库可用：{secret_path}", f"详情 {secret_path}"),
        status.Check(status.WARN, "最近一次失败", "运行 sift doctor"),
    ]
    monkeypatch.setattr(cli.status, "collect", lambda: checks)

    target = tmp_path / "diag.json"
    args = cli.build_parser().parse_args(
        ["hook-status", "--export", str(target), "--source", "claude"]
    )
    args.func(args)
    assert "已导出脱敏诊断包" in capsys.readouterr().out
    raw = target.read_text(encoding="utf-8")
    assert secret_path not in raw
    assert "PrivateVault" not in raw
    assert "3f9a1c2e" not in raw
    assert "deadbeef" not in raw
    payload = json.loads(raw)
    assert payload["schema"] == "chatsift-hook-diagnostics"
    assert payload["version"] == 1
    assert payload["hook_status"]["total"] == 1
    assert payload["hook_status"]["counts"]["written"] == 1
    assert len(payload["hook_status"]["entries"]) == 1
    assert set(payload["hook_status"]["entries"][0]) == {
        "at",
        "source",
        "result",
        "day",
    }
    assert payload["hook_status"]["last"]["source"] == "claude"
    assert "project" not in payload["hook_status"]["last"]
    assert payload["doctor"]["status"] == "warn"
    assert payload["doctor"]["summary"] == {"ok": 1, "warn": 1, "fail": 0}
    assert "<path>" in payload["doctor"]["checks"][0]["title"]
    assert "<path>" in payload["doctor"]["checks"][0]["detail"]


def test_hook_status_export_stdout_and_failure(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import cli, status

    _hook_status_fixture(tmp_path, monkeypatch, _sample_entries())
    monkeypatch.setattr(
        cli.status,
        "collect",
        lambda: [status.Check(status.OK, "一切正常", "")],
    )
    args = cli.build_parser().parse_args(["hook-status", "--export", "-"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["doctor"]["status"] == "ok"
    assert payload["hook_status"]["total"] == 2

    bad_dir = tmp_path / "not-a-dir"
    bad_dir.write_text("x", encoding="utf-8")
    args = cli.build_parser().parse_args(
        ["hook-status", "--export", str(bad_dir / "diag.json")]
    )
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    assert "导出诊断包失败" in capsys.readouterr().err


def test_hook_status_audit_association_json_and_text(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _hook_status_fixture(tmp_path, monkeypatch, _sample_entries())
    monkeypatch.setattr(
        cli.session_audit,
        "sessions_without_notes",
        lambda entries: [
            {"day": "2026-12-29", "source": "claude", "materials_chars": 123}
        ],
    )
    args = cli.build_parser().parse_args(["hook-status", "--audit"])
    args.func(args)
    out = capsys.readouterr().out
    assert "有会话但无笔记：2026-12-29 claude（123 字符）" in out

    json_args = cli.build_parser().parse_args(["hook-status", "--json", "--audit"])
    json_args.func(json_args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["sessions_without_notes"] == [
        {"day": "2026-12-29", "source": "claude", "materials_chars": 123}
    ]

    # 未带 --audit 时不触发扫描，也不新增字段
    monkeypatch.setattr(
        cli.session_audit,
        "sessions_without_notes",
        lambda entries: (_ for _ in ()).throw(AssertionError("should not scan")),
    )
    plain_args = cli.build_parser().parse_args(["hook-status", "--json"])
    plain_args.func(plain_args)
    payload = json.loads(capsys.readouterr().out)
    assert "sessions_without_notes" not in payload


def test_doctor_json_output_and_exit_code(monkeypatch, capsys):
    import pytest

    from chatsift import cli, status

    checks = [
        status.Check(status.OK, "知识库正常", "详情"),
        status.Check(status.WARN, "模型未配置", "可选"),
    ]
    monkeypatch.setattr(cli, "status", status)
    monkeypatch.setattr(cli.status, "collect", lambda: checks)
    args = cli.build_parser().parse_args(["doctor", "--json"])
    assert args.func.__name__ == "cmd_doctor"
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"status", "summary", "checks"}
    assert payload["status"] == "warn"
    assert payload["summary"] == {"ok": 1, "warn": 1, "fail": 0}
    assert payload["checks"][0] == {
        "level": "ok",
        "title": "知识库正常",
        "detail": "详情",
    }

    monkeypatch.setattr(
        cli.status,
        "collect",
        lambda: [status.Check(status.FAIL, "库目录不存在", "检查路径")],
    )
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "fail"
    assert payload["summary"] == {"ok": 0, "warn": 0, "fail": 1}


def test_hook_status_export_and_other_modes_mutually_exclusive():
    import pytest

    from chatsift import cli

    for extra in ("--clear", "--json", "--follow"):
        with pytest.raises(SystemExit) as excinfo:
            cli.build_parser().parse_args(["hook-status", "--export", "x.json", extra])
        assert excinfo.value.code == 2
