#!/usr/bin/env bash
# 校验仓库内 CLI 与 macOS 客户端版本号、uv.lock 项目包版本与中英文 README 下载文件名一致。
# 用法：bash apps/macos/scripts/check-version.sh [仓库根路径]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${1:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"

PYPROJECT="$REPO_ROOT/pyproject.toml"
PLIST="$REPO_ROOT/apps/macos/Resources/Info.plist"
LOCK="$REPO_ROOT/uv.lock"
PROJECT_VERSION=""
PLIST_VERSION=""
LOCK_VERSION=""

VERSION_ERE='^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?([+][0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$'
README_MARKER='ChatSift-[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?([+][0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?\.dmg'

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

if [ -f "$LOCK" ]; then
    LOCK_VERSION="$(awk '
        function emit() {
            if (in_pkg && name == "chatsift" && version != "") {
                print version
                found = 1
                exit
            }
        }
        /^\[\[package\]\]/ { emit(); in_pkg = 1; name = ""; version = ""; next }
        /^\[/ { emit(); in_pkg = 0; name = ""; version = ""; next }
        in_pkg && /^name[[:space:]]*=/ {
            line = $0
            sub(/^name[[:space:]]*=[[:space:]]*"/, "", line)
            sub(/".*$/, "", line)
            name = line
        }
        in_pkg && /^version[[:space:]]*=/ {
            line = $0
            sub(/^version[[:space:]]*=[[:space:]]*"/, "", line)
            sub(/".*$/, "", line)
            version = line
        }
        END { if (!found) emit() }
    ' "$LOCK")"
fi

fail() {
    echo "版本号校验失败：$1" >&2
    echo "  pyproject.toml 路径：$PYPROJECT" >&2
    echo "    实际值：'$PROJECT_VERSION'" >&2
    echo "  Info.plist 路径：$PLIST" >&2
    echo "    实际值：'$PLIST_VERSION'" >&2
    echo "  uv.lock 路径：$LOCK" >&2
    echo "    实际值：'$LOCK_VERSION'" >&2
    echo "  修复提示：请同步 pyproject.toml 与 apps/macos/Resources/Info.plist（并在仓库根运行 uv lock 刷新 uv.lock），使两处版本号均为非空且符合 X.Y.Z（可带预发布后缀）格式并保持一致。" >&2
    exit 1
}

valid_version() {
    printf '%s\n' "$1" | grep -Eq "$VERSION_ERE"
}

if [ ! -f "$PYPROJECT" ]; then
    fail "找不到 pyproject.toml"
fi
if [ ! -f "$PLIST" ]; then
    fail "找不到 Info.plist"
fi
if [ ! -f "$LOCK" ]; then
    fail "找不到 uv.lock"
fi
if ! valid_version "$PROJECT_VERSION"; then
    fail "pyproject.toml 的 [project].version 缺失、为空或格式不符合 X.Y.Z"
fi
if ! valid_version "$PLIST_VERSION"; then
    fail "Info.plist 的 CFBundleShortVersionString 缺失、为空或格式不符合 X.Y.Z"
fi
if ! valid_version "$LOCK_VERSION"; then
    fail "uv.lock 中项目包 chatsift 的 version 缺失、为空或格式不符合 X.Y.Z"
fi
if [ "$PROJECT_VERSION" != "$PLIST_VERSION" ]; then
    fail "两处版本号不一致：pyproject.toml='$PROJECT_VERSION'，Info.plist='$PLIST_VERSION'"
fi
if [ "$LOCK_VERSION" != "$PROJECT_VERSION" ]; then
    fail "uv.lock 项目包 chatsift 版本 '$LOCK_VERSION' 与仓库版本 '$PROJECT_VERSION' 不一致"
fi

check_readme() {
    local file="$REPO_ROOT/$1"
    local matches match version bad
    if [ ! -f "$file" ]; then
        fail "找不到 README：$file"
    fi
    matches="$(grep -Eo "$README_MARKER" "$file" || true)"
    if [ -z "$matches" ]; then
        fail "README 未找到 ChatSift-<版本>.dmg 引用：${file}（期望 ChatSift-${PROJECT_VERSION}.dmg）"
    fi
    bad=0
    while IFS= read -r match; do
        [ -n "$match" ] || continue
        version="${match#ChatSift-}"
        version="${version%.dmg}"
        if [ "$version" != "$PROJECT_VERSION" ]; then
            bad=1
            echo "README 版本不一致：${file} 匹配到 ${match}（版本 ${version}），期望 ChatSift-${PROJECT_VERSION}.dmg" >&2
        fi
    done <<EOF
$matches
EOF
    if [ "$bad" -ne 0 ]; then
        fail "README 下载文件名与仓库版本不一致"
    fi
}

check_readme "README.md"
check_readme "README.zh-CN.md"
check_readme "apps/macos/README.md"
check_readme "apps/macos/README.zh-CN.md"

echo "版本号校验通过：${PROJECT_VERSION}（pyproject.toml、Info.plist、uv.lock 与 README 一致）"
