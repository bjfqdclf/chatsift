"""配置读写测试：SIFT_VAULT 的来源判断与写入（含备份）。

都用临时 XDG_CONFIG_HOME，不碰真实的 ``~/.config``。
"""

import os
from pathlib import Path

import pytest

from chatsift import config


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    """把用户级配置指到临时目录，并清掉环境里的库路径与接口配置。"""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for key in (
        "SIFT_VAULT",
        "SIFT_API_BASE_URL",
        "SIFT_API_KEY",
        "SIFT_API_MODEL",
        "SIFT_WEB_PORT",
    ):
        monkeypatch.delenv(key, raising=False)
    return tmp_path / "config" / "chatsift" / ".env"


def test_set_vault_path_creates_config_file(cfg, tmp_path):
    vault = tmp_path / "库"
    vault.mkdir()

    written = config.set_vault_path(vault)

    assert written == cfg
    assert cfg.is_file()
    text = cfg.read_text(encoding="utf-8")
    assert f'SIFT_VAULT="{vault.resolve()}"' in text
    assert os.environ["SIFT_VAULT"] == str(vault.resolve())


def test_set_vault_path_keeps_other_keys(cfg, tmp_path):
    cfg.parent.mkdir(parents=True)
    cfg.write_text('SIFT_CLAUDE_MODEL="haiku"\n', encoding="utf-8")
    vault = tmp_path / "库"
    vault.mkdir()

    config.set_vault_path(vault)

    text = cfg.read_text(encoding="utf-8")
    assert 'SIFT_CLAUDE_MODEL="haiku"' in text
    assert "SIFT_VAULT=" in text


def test_set_vault_path_replaces_existing_value(cfg, tmp_path):
    cfg.parent.mkdir(parents=True)
    cfg.write_text('SIFT_VAULT="/old"\nSIFT_CODEX_MODEL="x"\n', encoding="utf-8")
    vault = tmp_path / "new"
    vault.mkdir()

    config.set_vault_path(vault)

    lines = cfg.read_text(encoding="utf-8").splitlines()
    assert sum(line.startswith("SIFT_VAULT=") for line in lines) == 1
    assert lines[0] == f'SIFT_VAULT="{vault.resolve()}"'
    assert lines[1] == 'SIFT_CODEX_MODEL="x"'


def test_set_vault_path_ignores_commented_key(cfg, tmp_path):
    cfg.parent.mkdir(parents=True)
    cfg.write_text('# SIFT_VAULT="/old"\n', encoding="utf-8")
    vault = tmp_path / "new"
    vault.mkdir()

    config.set_vault_path(vault)

    lines = cfg.read_text(encoding="utf-8").splitlines()
    assert lines[0] == '# SIFT_VAULT="/old"'
    assert lines[-1] == f'SIFT_VAULT="{vault.resolve()}"'


def test_set_vault_path_backs_up_previous_file(cfg, tmp_path):
    cfg.parent.mkdir(parents=True)
    cfg.write_text('SIFT_VAULT="/old"\n', encoding="utf-8")
    vault = tmp_path / "new"
    vault.mkdir()

    config.set_vault_path(vault)

    backups = sorted((cfg.parent / ".codex-backups").glob(".env.*"))
    assert len(backups) == 1
    assert 'SIFT_VAULT="/old"' in backups[0].read_text(encoding="utf-8")


def test_set_vault_path_keeps_only_twenty_backups(cfg, tmp_path):
    cfg.parent.mkdir(parents=True)
    cfg.write_text("SIFT_VAULT=\"/old\"\n", encoding="utf-8")
    folder = cfg.parent / ".codex-backups"
    folder.mkdir()
    for index in range(25):
        (folder / f".env.20260101-{index:06d}").write_text("old", encoding="utf-8")

    vault = tmp_path / "new"
    vault.mkdir()
    config.set_vault_path(vault)

    assert len(list(folder.glob(".env.*"))) == 20


def test_set_vault_path_creates_parent_dirs(cfg, tmp_path):
    vault = tmp_path / "库"
    vault.mkdir()
    assert not cfg.parent.exists()

    config.set_vault_path(vault)

    assert cfg.parent.is_dir()


def test_set_vault_path_makes_file_private(cfg, tmp_path):
    vault = tmp_path / "库"
    vault.mkdir()

    config.set_vault_path(vault)

    assert (cfg.stat().st_mode & 0o777) == 0o600


def test_vault_origin_reports_unset(cfg, monkeypatch):
    monkeypatch.delenv("SIFT_VAULT", raising=False)
    assert config.vault_origin() == "未设置"


def test_vault_origin_finds_user_config(cfg, tmp_path, monkeypatch):
    vault = tmp_path / "库"
    vault.mkdir()
    cfg.parent.mkdir(parents=True)
    cfg.write_text(f'SIFT_VAULT="{vault}"\n', encoding="utf-8")
    monkeypatch.setenv("SIFT_VAULT", str(vault))

    assert config.vault_origin() == str(cfg)


def test_vault_origin_falls_back_to_environment(cfg, tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "只在 shell 里"))

    assert config.vault_origin() == "环境变量"


# ---------------------------------------------------------------- 大模型接口配置


def test_set_api_config_writes_three_keys(cfg):
    written = config.set_api_config("https://x/v1", "sk-secret", "gpt-4o-mini")

    assert written == cfg
    lines = cfg.read_text(encoding="utf-8").splitlines()
    assert lines == [
        'SIFT_API_BASE_URL="https://x/v1"',
        'SIFT_API_KEY="sk-secret"',
        'SIFT_API_MODEL="gpt-4o-mini"',
    ]
    assert (cfg.stat().st_mode & 0o777) == 0o600
    assert os.environ["SIFT_API_MODEL"] == "gpt-4o-mini"


def test_set_api_config_keeps_vault_and_comments(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text('SIFT_VAULT="/库"\n# 注释留着\n', encoding="utf-8")

    config.set_api_config("https://x/v1", "sk-secret", "m")

    text = cfg.read_text(encoding="utf-8")
    assert 'SIFT_VAULT="/库"' in text
    assert "# 注释留着" in text
    assert 'SIFT_API_MODEL="m"' in text


def test_set_api_config_replaces_existing_keys_in_place(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text(
        'SIFT_API_KEY="old"\nSIFT_VAULT="/库"\nSIFT_API_BASE_URL="https://old/v1"\n',
        encoding="utf-8",
    )

    config.set_api_config("https://new/v1", "new-key", "new-model")

    lines = [line for line in cfg.read_text(encoding="utf-8").splitlines() if line]
    assert lines[0] == 'SIFT_API_KEY="new-key"'
    assert lines[1] == 'SIFT_VAULT="/库"'
    assert lines[2] == 'SIFT_API_BASE_URL="https://new/v1"'
    assert lines[3] == 'SIFT_API_MODEL="new-model"'
    assert sum(line.startswith("SIFT_API_KEY=") for line in lines) == 1


def test_set_api_config_backs_up_previous_file(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text('SIFT_API_KEY="old"\n', encoding="utf-8")

    config.set_api_config("https://x/v1", "new", "m")

    backups = sorted((cfg.parent / ".codex-backups").glob(".env.*"))
    assert len(backups) == 1
    assert 'SIFT_API_KEY="old"' in backups[0].read_text(encoding="utf-8")


def test_clear_api_config_removes_only_api_keys(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text(
        'SIFT_VAULT="/库"\nSIFT_API_KEY="sk"\nSIFT_API_BASE_URL="https://x/v1"\nSIFT_API_MODEL="m"\n',
        encoding="utf-8",
    )
    os.environ["SIFT_API_KEY"] = "sk"

    config.clear_api_config()

    text = cfg.read_text(encoding="utf-8")
    assert 'SIFT_VAULT="/库"' in text
    assert "SIFT_API_" not in text
    assert "SIFT_API_KEY" not in os.environ


def test_clear_api_config_does_not_create_empty_file(cfg):
    config.clear_api_config()

    assert not cfg.exists()
    assert "SIFT_API_KEY" not in os.environ


def test_update_env_escapes_quotes_and_backslashes(cfg):
    config.update_env({"SIFT_API_KEY": 'a"b\\c'})

    assert 'SIFT_API_KEY="a\\"b\\\\c"' in cfg.read_text(encoding="utf-8")
    assert os.environ["SIFT_API_KEY"] == 'a"b\\c'


def test_web_port_defaults_when_unset(cfg):
    assert config.web_port() == config.WEB_PORT_DEFAULT


def test_web_port_reads_environment(cfg, monkeypatch):
    monkeypatch.setenv("SIFT_WEB_PORT", "9123")

    assert config.web_port() == 9123


@pytest.mark.parametrize("bad", ["abc", "0", "-1", "70000", ""])
def test_web_port_falls_back_on_invalid_values(cfg, monkeypatch, bad):
    monkeypatch.setenv("SIFT_WEB_PORT", bad)

    assert config.web_port() == config.WEB_PORT_DEFAULT


def test_set_web_port_writes_user_config(cfg):
    written = config.set_web_port(8899)

    assert written == cfg
    assert 'SIFT_WEB_PORT="8899"' in cfg.read_text(encoding="utf-8")
    assert os.environ["SIFT_WEB_PORT"] == "8899"


@pytest.mark.parametrize("bad", [0, -1, 65536])
def test_set_web_port_rejects_out_of_range(cfg, bad):
    with pytest.raises(ValueError, match="1–65535"):
        config.set_web_port(bad)

    assert not cfg.exists()


def test_web_port_origin_reports_user_config(cfg):
    config.set_web_port(8899)

    assert config.web_port_origin() == str(cfg)


def test_update_env_atomic_replace_failure_keeps_old_file(cfg, monkeypatch):
    config.set_api_config("https://old/v1", "sk-old", "old")
    before = cfg.read_bytes()

    def boom(*args, **kwargs):
        raise OSError("磁盘满")

    monkeypatch.setattr(config.os, "replace", boom)
    with pytest.raises(OSError, match="磁盘满"):
        config.set_api_config("https://new/v1", "sk-new", "new")

    assert cfg.read_bytes() == before
    leftovers = [p.name for p in cfg.parent.iterdir() if p.name.startswith(".env.")]
    assert leftovers == []


# ------------------------------------------------------------ 配置目录解析（与 Swift SiftConfigDirectory 对照）


@pytest.mark.parametrize(
    ("xdg", "expected"),
    [
        (None, "{home}/.config/chatsift/.env"),
        ("", "{home}/.config/chatsift/.env"),
        ("/tmp/x", "/tmp/x/chatsift/.env"),
        ("/tmp/x/", "/tmp/x/chatsift/.env"),
        ("/tmp/x//", "/tmp/x/chatsift/.env"),
        ("/", "/chatsift/.env"),
        ("//tmp/x", "//tmp/x/chatsift/.env"),
        ("///tmp/x", "/tmp/x/chatsift/.env"),
        ("//", "//chatsift/.env"),
        ("///", "/chatsift/.env"),
        ("~/cfg", "~/cfg/chatsift/.env"),
        ("rel/dir", "rel/dir/chatsift/.env"),
        ("rel/dir/", "rel/dir/chatsift/.env"),
    ],
)
def test_user_config_path_matches_swift_resolver(tmp_path, monkeypatch, xdg, expected):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    if xdg is None:
        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    else:
        monkeypatch.setenv("XDG_CONFIG_HOME", xdg)

    assert config.user_config_path() == Path(expected.format(home=home))
