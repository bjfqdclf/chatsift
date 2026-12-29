#!/usr/bin/env bash
# 同步仓库内版本号（pyproject / Info.plist / README / 内置 skill）并刷新 uv.lock。
# 用法：./scripts/bump-version.sh <新版本号> [仓库根路径]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NEW_VERSION="${1:-}"
REPO_ROOT="${2:-$(cd "$SCRIPT_DIR/.." && pwd)}"

if [ -z "$NEW_VERSION" ]; then
    echo "用法：$0 <新版本号> [仓库根路径]" >&2
    exit 2
fi

VERSION_ERE='^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?([+][0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$'
if ! printf '%s\n' "$NEW_VERSION" | grep -Eq "$VERSION_ERE"; then
    echo "版本号格式不合法：'$NEW_VERSION'（应为 X.Y.Z 或预发布 X.Y.Z-rc.1，可带 +build）" >&2
    exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "找不到 uv，无法刷新 uv.lock" >&2
    exit 1
fi

PROJECT_FILE="$REPO_ROOT/pyproject.toml"
PLIST_FILE="$REPO_ROOT/apps/macos/Resources/Info.plist"
README_MAIN="$REPO_ROOT/README.md"
README_MAIN_ZH="$REPO_ROOT/README.zh-CN.md"
README_MACOS="$REPO_ROOT/apps/macos/README.md"
README_MACOS_ZH="$REPO_ROOT/apps/macos/README.zh-CN.md"
LOCK_FILE="$REPO_ROOT/uv.lock"

for required in "$PROJECT_FILE" "$PLIST_FILE" "$README_MAIN" "$README_MAIN_ZH" "$README_MACOS" "$README_MACOS_ZH" "$LOCK_FILE"; do
    if [ ! -f "$required" ]; then
        echo "找不到文件：$required" >&2
        exit 1
    fi
done

OLD_VERSION="$(awk '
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
' "$PROJECT_FILE")"
if [ -z "$OLD_VERSION" ]; then
    echo "无法从 pyproject.toml 读取 [project].version：$PROJECT_FILE" >&2
    exit 1
fi
if [ "$OLD_VERSION" = "$NEW_VERSION" ]; then
    echo "版本号已经是 ${NEW_VERSION}，无需修改" >&2
    exit 1
fi

PLIST_OLD="$(awk '
    /<key>CFBundleShortVersionString<\/key>/ { want = 1; next }
    want && /<string>/ {
        line = $0
        sub(/^.*<string>/, "", line)
        sub(/<\/string>.*$/, "", line)
        print line
        exit
    }
' "$PLIST_FILE")"
if [ "$PLIST_OLD" != "$OLD_VERSION" ]; then
    echo "Info.plist 版本 '$PLIST_OLD' 与 pyproject.toml 版本 '$OLD_VERSION' 不一致，请先运行 apps/macos/scripts/check-version.sh" >&2
    exit 1
fi

TMP_WORK="$(mktemp "${TMPDIR:-/tmp}/chatsift-bump.XXXXXX")"
trap 'rm -f "$TMP_WORK"' EXIT

backup_file() {
    local file="$1"
    local dir base stamp backup_dir old
    dir="$(dirname "$file")"
    base="$(basename "$file")"
    backup_dir="$dir/.codex-backups"
    mkdir -p "$backup_dir"
    stamp="$(date +%Y%m%d-%H%M%S)"
    cp -p "$file" "$backup_dir/$base.$stamp"
    {
        ls -1t "$backup_dir/$base".* 2>/dev/null || true
    } | awk 'NR > 20' | while IFS= read -r old; do
        rm -f "$old"
    done
}

apply_tmp() {
    backup_file "$1"
    cat "$TMP_WORK" > "$1"
}

awk -v new="$NEW_VERSION" '
    /^[[:space:]]*\[/ { in_project = ($0 ~ /^[[:space:]]*\[project\][[:space:]]*$/) }
    in_project && !done && /^[[:space:]]*version[[:space:]]*=/ {
        if ($0 ~ /^[[:space:]]*version[[:space:]]*=[[:space:]]*"[^"]*"[[:space:]]*$/) {
            sub(/version[[:space:]]*=[[:space:]]*"[^"]*"/, "version = \"" new "\"")
            done = 1
        }
    }
    { print }
    END { if (!done) exit 1 }
' "$PROJECT_FILE" > "$TMP_WORK" || { echo "更新 pyproject.toml 失败" >&2; exit 1; }
apply_tmp "$PROJECT_FILE"

awk -v new="$NEW_VERSION" '
    /<key>CFBundleShortVersionString<\/key>/ { want = 1; print; next }
    want && /<string>/ {
        if (!done) {
            sub(/<string>[^<]*<\/string>/, "<string>" new "</string>")
            done = 1
        }
        want = 0
    }
    { print }
    END { if (!done) exit 1 }
' "$PLIST_FILE" > "$TMP_WORK" || { echo "更新 Info.plist 失败" >&2; exit 1; }
apply_tmp "$PLIST_FILE"

update_readme() {
    local file="$1"
    awk -v old="$OLD_VERSION" -v new="$NEW_VERSION" '
        BEGIN {
            old_marker = "ChatSift-" old ".dmg"
            new_marker = "ChatSift-" new ".dmg"
            count = 0
        }
        {
            line = $0
            out = ""
            while ((idx = index(line, old_marker)) > 0) {
                out = out substr(line, 1, idx - 1) new_marker
                line = substr(line, idx + length(old_marker))
                count++
            }
            print out line
        }
        END { if (count == 0) exit 1 }
    ' "$file" > "$TMP_WORK" || {
        echo "README 未找到 ChatSift-${OLD_VERSION}.dmg：$file" >&2
        exit 1
    }
    apply_tmp "$file"
}

update_readme "$README_MAIN"
update_readme "$README_MAIN_ZH"
update_readme "$README_MACOS"
update_readme "$README_MACOS_ZH"

SKILL_COUNT=0
for skill in "$REPO_ROOT"/src/chatsift/skills/*/SKILL.md; do
    [ -f "$skill" ] || continue
    awk -v new="$NEW_VERSION" '
        BEGIN { fm_count = 0; in_fm = 0; done = 0 }
        /^---[[:space:]]*$/ {
            fm_count++
            if (fm_count == 1) {
                in_fm = 1
            } else if (fm_count == 2) {
                in_fm = 0
            }
            print
            next
        }
        in_fm && !done && $0 ~ /^version:[[:space:]]*"[^"]*"[[:space:]]*$/ {
            sub(/^version:[[:space:]]*"[^"]*"/, "version: \"" new "\"")
            done = 1
        }
        { print }
        END { if (!done) exit 1 }
    ' "$skill" > "$TMP_WORK" || {
        echo "更新 skill 版本失败：$skill" >&2
        exit 1
    }
    apply_tmp "$skill"
    SKILL_COUNT=$((SKILL_COUNT + 1))
done
if [ "$SKILL_COUNT" -eq 0 ]; then
    echo "未找到内置 skill 文件：$REPO_ROOT/src/chatsift/skills/*/SKILL.md" >&2
    exit 1
fi

echo "==> 刷新 uv.lock（${OLD_VERSION} -> ${NEW_VERSION}）"
(cd "$REPO_ROOT" && uv lock)

LOCK_NEW="$(awk '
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
' "$LOCK_FILE")"
if [ "$LOCK_NEW" != "$NEW_VERSION" ]; then
    echo "uv lock 后 uv.lock 中项目包 chatsift 版本为 '$LOCK_NEW'，与目标版本 '$NEW_VERSION' 不一致" >&2
    exit 1
fi

echo "版本号已更新：${OLD_VERSION} -> ${NEW_VERSION}（pyproject.toml、Info.plist、README.md、README.zh-CN.md、apps/macos/README.md、apps/macos/README.zh-CN.md、内置 skill、uv.lock）"
