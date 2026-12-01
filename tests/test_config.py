"""配置读写测试：SIFT_VAULT 的来源判断与写入（含备份）。

都用临时 XDG_CONFIG_HOME，不碰真实的 ``~/.config``。
"""

import os

import pytest

from chatsift import config


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    """把用户级配置指到临时目录，并清掉环境里的 SIFT_VAULT。"""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("SIFT_VAULT", raising=False)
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
