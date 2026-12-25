"""校验 CLI 与 macOS 客户端版本号以及 README 下载文件名一致。"""

from __future__ import annotations

import os
import plistlib
import re
import shlex
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PROJECT_FILE = "pyproject.toml"
PLIST_FILE = "apps/macos/Resources/Info.plist"
README_FILES = ("README.md", "apps/macos/README.md")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
README_DMG_RE = re.compile(r"ChatSift-(\d+\.\d+\.\d+)\.dmg")
CHECK_VERSION_SCRIPT = REPO_ROOT / "apps/macos/scripts/check-version.sh"
BUILD_DMG_SCRIPT = REPO_ROOT / "apps/macos/scripts/build-dmg.sh"
PLISTBUDDY = Path("/usr/libexec/PlistBuddy")


class VersionCheckError(AssertionError):
    """版本校验失败，报错包含两处文件路径与实际值。"""


def read_project_version(path: Path) -> object:
    with Path(path).open("rb") as handle:
        data = tomllib.load(handle)
    project = data.get("project")
    if not isinstance(project, dict):
        return None
    return project.get("version")


def read_plist_version(path: Path) -> object:
    with Path(path).open("rb") as handle:
        data = plistlib.load(handle)
    if not isinstance(data, dict):
        return None
    return data.get("CFBundleShortVersionString")


def _version_error(
    project_path: Path,
    plist_path: Path,
    project_version: object,
    plist_version: object,
    reason: str,
) -> VersionCheckError:
    return VersionCheckError(
        f"版本号校验失败：{reason}\n"
        f"  pyproject.toml 路径：{project_path}\n"
        f"    实际值：{project_version!r}\n"
        f"  Info.plist 路径：{plist_path}\n"
        f"    实际值：{plist_version!r}\n"
        "  修复提示：请同步 pyproject.toml 与 apps/macos/Resources/Info.plist，"
        "使两处版本号均为非空且符合 X.Y.Z 格式并保持一致。"
    )


def check_versions(repo_root: Path = REPO_ROOT) -> str:
    root = Path(repo_root)
    project_path = root / PROJECT_FILE
    plist_path = root / PLIST_FILE
    project_version: object = None
    plist_version: object = None

    try:
        project_version = read_project_version(project_path)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise _version_error(
            project_path, plist_path, project_version, plist_version,
            f"无法读取 pyproject.toml：{exc}",
        ) from exc
    try:
        plist_version = read_plist_version(plist_path)
    except (OSError, plistlib.InvalidFileException) as exc:
        raise _version_error(
            project_path, plist_path, project_version, plist_version,
            f"无法读取 Info.plist：{exc}",
        ) from exc

    for label, value in (
        ("pyproject.toml 的 [project].version", project_version),
        ("Info.plist 的 CFBundleShortVersionString", plist_version),
    ):
        if not isinstance(value, str) or not value:
            raise _version_error(
                project_path, plist_path, project_version, plist_version,
                f"{label} 缺失或为空",
            )
        if not VERSION_RE.fullmatch(value):
            raise _version_error(
                project_path, plist_path, project_version, plist_version,
                f"{label} 格式不符合 X.Y.Z：{value!r}",
            )

    if project_version != plist_version:
        raise _version_error(
            project_path, plist_path, project_version, plist_version,
            f"两处版本号不一致：pyproject.toml={project_version!r}，"
            f"Info.plist={plist_version!r}",
        )
    return project_version


def extract_readme_versions(text: str) -> list[str]:
    return README_DMG_RE.findall(text)


def check_readmes(repo_root: Path = REPO_ROOT, version: str | None = None) -> dict[str, list[str]]:
    root = Path(repo_root)
    expected = version if version is not None else check_versions(root)
    found: dict[str, list[str]] = {}
    for rel in README_FILES:
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise VersionCheckError(
                f"README 版本校验失败：无法读取 {path}（{exc}）；"
                f"未找到 ChatSift-<版本>.dmg 引用，期望 ChatSift-{expected}.dmg"
            ) from exc
        versions = extract_readme_versions(text)
        found[rel] = versions
        if not versions:
            raise VersionCheckError(
                f"README 版本校验失败：{path} 未找到 ChatSift-<版本>.dmg 引用"
                f"（期望 ChatSift-{expected}.dmg）"
            )
        mismatched = [value for value in versions if value != expected]
        if mismatched:
            listed = ", ".join(repr(value) for value in versions)
            raise VersionCheckError(
                f"README 版本校验失败：{path} 中 ChatSift-<版本>.dmg 匹配到 {listed}，"
                f"与仓库版本 {expected!r} 不一致"
            )
    return found


def _plist_bytes(version: object = "2.1.1", *, omit_key: bool = False) -> bytes:
    data: dict[str, object] = {"CFBundleVersion": "12"}
    if not omit_key:
        data["CFBundleShortVersionString"] = version
    return plistlib.dumps(data, fmt=plistlib.FMT_XML)


def _make_repo(
    root: Path,
    *,
    project_version: object = "2.1.1",
    project_text: str | None = None,
    plist_version: object = "2.1.1",
    plist_data: bytes | None = None,
    readme_text: str | None = None,
    macos_readme_text: str | None = None,
    write_project: bool = True,
    write_plist: bool = True,
) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    project_path = root / PROJECT_FILE
    if write_project:
        if project_text is None:
            project_text = (
                '[project]\nname = "chatsift"\n'
                f'version = "{project_version}"\n'
                '\n[tool.other]\nversion = "9.9.9"\n'
            )
        project_path.write_text(project_text, encoding="utf-8")

    plist_path = root / PLIST_FILE
    if write_plist:
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        if plist_data is None:
            plist_data = _plist_bytes(plist_version)
        plist_path.write_bytes(plist_data)

    if readme_text is None:
        readme_text = f"下载 ChatSift-{project_version}.dmg\n"
    if macos_readme_text is None:
        macos_readme_text = f"下载 ChatSift-{project_version}.dmg\n"
    (root / "README.md").write_text(readme_text, encoding="utf-8")
    macos_readme = root / "apps/macos/README.md"
    macos_readme.parent.mkdir(parents=True, exist_ok=True)
    macos_readme.write_text(macos_readme_text, encoding="utf-8")
    return project_path, plist_path


def _snapshot(*paths: Path) -> dict[Path, tuple[bytes, int]]:
    return {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}


def test_real_repo_versions_and_readmes_are_consistent():
    version = check_versions(REPO_ROOT)
    assert isinstance(version, str)
    assert VERSION_RE.fullmatch(version)
    found = check_readmes(REPO_ROOT, version)
    assert version in found["README.md"]
    assert version in found["apps/macos/README.md"]


def test_extract_readme_versions_ignores_placeholder_and_examples():
    text = (
        "占位符：ChatSift-<版本>.dmg\n"
        "格式示例：`v2.1.0` → `2.1.0`\n"
        "当前下载：ChatSift-2.1.1.dmg\n"
        "旧版本：ChatSift-2.1.0.dmg\n"
    )
    assert extract_readme_versions(text) == ["2.1.1", "2.1.0"]
    assert extract_readme_versions("ChatSift-<版本>.dmg 与 v2.1.0 → 2.1.0") == []


def test_check_versions_and_readmes_pass_on_fixture(tmp_path):
    root = tmp_path / "repo"
    _make_repo(
        root,
        readme_text=(
            "占位符 ChatSift-<版本>.dmg；示例 `v2.1.0` → `2.1.0`；"
            "当前 ChatSift-2.1.1.dmg\n"
        ),
        macos_readme_text="下载 ChatSift-2.1.1.dmg\n",
    )
    assert check_versions(root) == "2.1.1"
    found = check_readmes(root)
    assert found == {"README.md": ["2.1.1"], "apps/macos/README.md": ["2.1.1"]}


def test_check_versions_reports_mismatch_with_paths_and_values(tmp_path):
    root = tmp_path / "repo"
    project_path, plist_path = _make_repo(
        root, project_version="2.1.0", plist_version="2.1.1"
    )
    with pytest.raises(VersionCheckError) as excinfo:
        check_versions(root)
    message = str(excinfo.value)
    assert str(project_path) in message
    assert str(plist_path) in message
    assert "'2.1.0'" in message
    assert "'2.1.1'" in message
    assert "修复提示" in message


@pytest.mark.parametrize(
    ("kwargs", "reason_fragment"),
    [
        pytest.param({"plist_data": _plist_bytes(omit_key=True)}, "CFBundleShortVersionString", id="plist-missing-key"),
        pytest.param({"plist_version": ""}, "缺失或为空", id="plist-empty"),
        pytest.param({"plist_version": "v2.1.1"}, "格式不符合 X.Y.Z", id="plist-v-prefix"),
        pytest.param({"plist_version": "2.1"}, "格式不符合 X.Y.Z", id="plist-two-segments"),
        pytest.param({"project_text": '[project]\nname = "chatsift"\n'}, "缺失或为空", id="project-missing-version"),
        pytest.param({"project_text": '[tool.other]\nversion = "2.1.1"\n'}, "缺失或为空", id="project-missing-table"),
        pytest.param({"project_version": ""}, "缺失或为空", id="project-empty"),
        pytest.param({"project_version": "v2.1.1"}, "格式不符合 X.Y.Z", id="project-v-prefix"),
        pytest.param({"project_version": "2.1"}, "格式不符合 X.Y.Z", id="project-two-segments"),
    ],
)
def test_check_versions_rejects_missing_or_invalid_versions(tmp_path, kwargs, reason_fragment):
    root = tmp_path / "repo"
    project_path, plist_path = _make_repo(root, **kwargs)
    with pytest.raises(VersionCheckError) as excinfo:
        check_versions(root)
    message = str(excinfo.value)
    assert str(project_path) in message
    assert str(plist_path) in message
    assert "实际值" in message
    assert reason_fragment in message
    assert "修复提示" in message


def test_check_versions_reports_missing_files(tmp_path):
    root = tmp_path / "repo"
    project_path = root / PROJECT_FILE
    plist_path = root / PLIST_FILE
    with pytest.raises(VersionCheckError) as excinfo:
        check_versions(root)
    message = str(excinfo.value)
    assert str(project_path) in message
    assert str(plist_path) in message
    assert "无法读取 pyproject.toml" in message

    _make_repo(root, write_project=True, write_plist=False)
    with pytest.raises(VersionCheckError) as excinfo:
        check_versions(root)
    message = str(excinfo.value)
    assert str(plist_path) in message
    assert "无法读取 Info.plist" in message
    assert "'2.1.1'" in message


def test_check_readmes_rejects_mismatch_and_lists_file_and_versions(tmp_path):
    root = tmp_path / "repo"
    _make_repo(root, readme_text="当前 ChatSift-2.1.0.dmg\n")
    expected_path = root / "README.md"
    with pytest.raises(VersionCheckError) as excinfo:
        check_readmes(root)
    message = str(excinfo.value)
    assert str(expected_path) in message
    assert "'2.1.0'" in message
    assert "'2.1.1'" in message


@pytest.mark.parametrize("target", README_FILES)
def test_check_readmes_requires_at_least_one_dmg_reference(tmp_path, target):
    root = tmp_path / "repo"
    readme_kwargs = {"readme_text": "ChatSift-<版本>.dmg\n"} if target == "README.md" else {
        "macos_readme_text": "ChatSift-<版本>.dmg\n"
    }
    _make_repo(root, **readme_kwargs)
    with pytest.raises(VersionCheckError) as excinfo:
        check_readmes(root)
    message = str(excinfo.value)
    assert str(root / target) in message
    assert "未找到 ChatSift-<版本>.dmg 引用" in message


def test_check_readmes_rejects_old_version_among_multiple_matches(tmp_path):
    root = tmp_path / "repo"
    _make_repo(
        root,
        macos_readme_text=(
            "当前 ChatSift-2.1.1.dmg\n"
            "历史 ChatSift-2.1.0.dmg\n"
        ),
    )
    expected_path = root / "apps/macos/README.md"
    with pytest.raises(VersionCheckError) as excinfo:
        check_readmes(root)
    message = str(excinfo.value)
    assert str(expected_path) in message
    assert "'2.1.1'" in message
    assert "'2.1.0'" in message


NEEDS_PLISTBUDDY = shutil.which("bash") is None or not PLISTBUDDY.exists()
SHELL_SKIP_REASON = "需要 bash 与 macOS /usr/libexec/PlistBuddy（如 Ubuntu CI 无 PlistBuddy）"


def _run_check_version(root: Path, *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(CHECK_VERSION_SCRIPT), str(root)],
        cwd=cwd if cwd is not None else root,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.skipif(NEEDS_PLISTBUDDY, reason=SHELL_SKIP_REASON)
def test_shell_check_version_passes_and_is_readonly_in_path_with_spaces(tmp_path):
    root = tmp_path / "repo with spaces"
    project_path, plist_path = _make_repo(root)
    before = _snapshot(project_path, plist_path)
    result = _run_check_version(root)
    assert result.returncode == 0, result.stderr
    assert "版本号校验通过" in result.stdout
    assert "2.1.1" in result.stdout
    assert result.stderr == ""
    assert _snapshot(project_path, plist_path) == before


@pytest.mark.skipif(NEEDS_PLISTBUDDY, reason=SHELL_SKIP_REASON)
def test_shell_check_version_rejects_mismatch_with_paths_values_and_hint(tmp_path):
    root = tmp_path / "repo with spaces"
    project_path, plist_path = _make_repo(
        root, project_version="2.1.0", plist_version="2.1.1"
    )
    before = _snapshot(project_path, plist_path)
    result = _run_check_version(root)
    assert result.returncode != 0
    assert str(project_path) in result.stderr
    assert str(plist_path) in result.stderr
    assert "'2.1.0'" in result.stderr
    assert "'2.1.1'" in result.stderr
    assert "请同步 pyproject.toml 与 apps/macos/Resources/Info.plist" in result.stderr
    assert _snapshot(project_path, plist_path) == before


@pytest.mark.skipif(NEEDS_PLISTBUDDY, reason=SHELL_SKIP_REASON)
@pytest.mark.parametrize(
    ("kwargs", "expected_fragment"),
    [
        pytest.param({"plist_data": _plist_bytes(omit_key=True)}, "CFBundleShortVersionString", id="plist-missing-key"),
        pytest.param({"plist_version": ""}, "", id="plist-empty"),
        pytest.param({"plist_version": "v2.1.1"}, "格式", id="plist-v-prefix"),
        pytest.param({"plist_version": "2.1"}, "格式", id="plist-two-segments"),
        pytest.param({"project_text": '[project]\nname = "chatsift"\n'}, "格式", id="project-missing-version"),
        pytest.param({"project_text": '[tool.other]\nversion = "2.1.1"\n'}, "格式", id="project-missing-table"),
        pytest.param({"project_version": "v2.1.1"}, "格式", id="project-v-prefix"),
        pytest.param({"project_version": "2.1"}, "格式", id="project-two-segments"),
    ],
)
def test_shell_check_version_rejects_missing_or_invalid_versions(
    tmp_path, kwargs, expected_fragment
):
    root = tmp_path / "repo with spaces"
    project_path, plist_path = _make_repo(root, **kwargs)
    before = _snapshot(project_path, plist_path)
    result = _run_check_version(root)
    assert result.returncode != 0
    assert result.stdout == ""
    assert str(project_path) in result.stderr
    assert str(plist_path) in result.stderr
    assert "实际值" in result.stderr
    assert "修复提示" in result.stderr
    if expected_fragment:
        assert expected_fragment in result.stderr
    assert _snapshot(project_path, plist_path) == before


@pytest.mark.skipif(NEEDS_PLISTBUDDY, reason=SHELL_SKIP_REASON)
@pytest.mark.parametrize("missing", ["project", "plist"])
def test_shell_check_version_rejects_missing_files(tmp_path, missing):
    root = tmp_path / "repo with spaces"
    project_path, plist_path = _make_repo(root)
    if missing == "project":
        project_path.unlink()
    else:
        plist_path.unlink()
    before = _snapshot(*(p for p in (project_path, plist_path) if p.exists()))
    result = _run_check_version(root)
    assert result.returncode != 0
    assert str(project_path) in result.stderr
    assert str(plist_path) in result.stderr
    assert "修复提示" in result.stderr
    assert _snapshot(*(p for p in (project_path, plist_path) if p.exists())) == before


@pytest.mark.skipif(shutil.which("bash") is None, reason="需要 bash")
def test_shell_scripts_pass_bash_syntax_check():
    for script in (BUILD_DMG_SCRIPT, CHECK_VERSION_SCRIPT):
        result = subprocess.run(
            ["bash", "-n", str(script)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, f"{script}: {result.stderr}"


def _make_macos_script_repo(
    root: Path, *, project_version: str, plist_version: str
) -> tuple[Path, Path, Path]:
    _make_repo(root, project_version=project_version, plist_version=plist_version)
    scripts_dir = root / "apps/macos/scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(CHECK_VERSION_SCRIPT, scripts_dir / "check-version.sh")
    shutil.copy2(BUILD_DMG_SCRIPT, scripts_dir / "build-dmg.sh")
    marker = root / "build-app-called.txt"
    stub = scripts_dir / "build-app.sh"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        f"printf '%s\\n' \"${{1:-}}\" > {shlex.quote(str(marker))}\n"
        "exit 97\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return root / "apps/macos/scripts/build-dmg.sh", marker, root / "dist"


@pytest.mark.skipif(NEEDS_PLISTBUDDY, reason=SHELL_SKIP_REASON)
def test_build_dmg_fails_before_build_app_and_leaves_dist_untouched(tmp_path):
    root = tmp_path / "repo with spaces"
    build_dmg, marker, dist = _make_macos_script_repo(
        root, project_version="2.1.0", plist_version="2.1.1"
    )
    dist.mkdir(parents=True, exist_ok=True)
    existing = dist / "ChatSift-2.1.1.dmg"
    existing.write_bytes(b"existing-dmg")
    dist_before = sorted(path.name for path in dist.iterdir())
    tmp_dir = tmp_path / "tmpdir"
    tmp_dir.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(tmp_dir)
    result = subprocess.run(
        ["bash", str(build_dmg), "release"],
        cwd=build_dmg.parent,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert result.returncode != 0
    assert "==> 构建 app" not in result.stdout
    assert not marker.exists()
    assert str(root / PROJECT_FILE) in result.stderr
    assert str(root / PLIST_FILE) in result.stderr
    assert "'2.1.0'" in result.stderr
    assert "'2.1.1'" in result.stderr
    assert "请同步 pyproject.toml 与 apps/macos/Resources/Info.plist" in result.stderr
    assert sorted(path.name for path in dist.iterdir()) == dist_before
    assert existing.read_bytes() == b"existing-dmg"
    assert list(tmp_dir.iterdir()) == []


@pytest.mark.skipif(NEEDS_PLISTBUDDY, reason=SHELL_SKIP_REASON)
def test_build_dmg_runs_version_check_before_build_app_with_config(tmp_path):
    root = tmp_path / "repo with spaces"
    build_dmg, marker, _dist = _make_macos_script_repo(
        root, project_version="2.1.1", plist_version="2.1.1"
    )
    result = subprocess.run(
        ["bash", str(build_dmg), "release"],
        cwd=build_dmg.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 97
    assert "版本号校验通过" in result.stdout
    assert result.stdout.index("版本号校验通过") < result.stdout.index("==> 构建 app")
    assert marker.read_text(encoding="utf-8") == "release\n"
