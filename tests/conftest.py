"""测试公共设置：屏蔽本机真实配置，避免读到 ``~/.config/chatsift/.env``。

``config`` 在导入时就把两份 ``.env`` 读进了 ``os.environ``，所以每个测试开始前
统一清掉库路径相关的键；需要它们时由测试自己 ``monkeypatch.setenv``。
"""

import pytest

_ENV_KEYS = ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_VAULT", "SIFT_WIKI_DIR")


@pytest.fixture(autouse=True)
def _isolate_sift_env(monkeypatch, tmp_path):
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    # 公共操作锁位于用户配置目录：测试统一指到临时目录，避免碰真实配置锁。
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "chatsift-test-config"))
