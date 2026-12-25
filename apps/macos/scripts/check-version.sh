#!/usr/bin/env bash
# 校验仓库内 CLI 与 macOS 客户端版本号一致（pyproject.toml 与 Info.plist）。
# 用法：bash apps/macos/scripts/check-version.sh [仓库根路径]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${1:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"

PYPROJECT="$REPO_ROOT/pyproject.toml"
PLIST="$REPO_ROOT/apps/macos/Resources/Info.plist"
PROJECT_VERSION=""
PLIST_VERSION=""

if [ -f "$PYPROJECT" ]; then
    PROJECT_VERSION="$(awk '
        /^[[:space:]]*\[/ {
            in_project = ($0 ~ /^[[:space:]]*\[project\][[:space:]]*$/)
            next
        }
        in_project && /^[[:space:]]*version[[:space:]]*=/ {
            line = $0
            sub(/^[[:space:]]*version[[:space:]]*=[[:space:]]*/, "", line)
            if (line ~ /^"[^"]*"[[:space:]]*$/) {
                sub(/^"/, "", line)
                sub(/"[[:space:]]*$/, "", line)
                print line
                exit
            }
        }
    ' "$PYPROJECT")"
fi

if [ -f "$PLIST" ]; then
    PLIST_VERSION="$(/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "$PLIST" 2>/dev/null || true)"
fi

fail() {
    echo "版本号校验失败：$1" >&2
    echo "  pyproject.toml 路径：$PYPROJECT" >&2
    echo "    实际值：'$PROJECT_VERSION'" >&2
    echo "  Info.plist 路径：$PLIST" >&2
    echo "    实际值：'$PLIST_VERSION'" >&2
    echo "  修复提示：请同步 pyproject.toml 与 apps/macos/Resources/Info.plist，使两处版本号均为非空且符合 X.Y.Z 格式并保持一致。" >&2
    exit 1
}

valid_version() {
    printf '%s\n' "$1" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'
}

if [ ! -f "$PYPROJECT" ]; then
    fail "找不到 pyproject.toml"
fi
if [ ! -f "$PLIST" ]; then
    fail "找不到 Info.plist"
fi
if ! valid_version "$PROJECT_VERSION"; then
    fail "pyproject.toml 的 [project].version 缺失、为空或格式不符合 X.Y.Z"
fi
if ! valid_version "$PLIST_VERSION"; then
    fail "Info.plist 的 CFBundleShortVersionString 缺失、为空或格式不符合 X.Y.Z"
fi
if [ "$PROJECT_VERSION" != "$PLIST_VERSION" ]; then
    fail "两处版本号不一致：pyproject.toml='$PROJECT_VERSION'，Info.plist='$PLIST_VERSION'"
fi

echo "版本号校验通过：${PROJECT_VERSION}（pyproject.toml 与 Info.plist 一致）"
