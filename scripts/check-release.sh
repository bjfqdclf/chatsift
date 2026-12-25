#!/usr/bin/env bash
# 发版预检：校验版本号 / README 一致、发布说明存在，可选校验 tag 指向当前提交。
# 用法：./scripts/check-release.sh [--require-tag] [仓库根路径]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REQUIRE_TAG=0
REPO_ROOT=""

while [ "$#" -gt 0 ]; do
    case "$1" in
        --require-tag)
            REQUIRE_TAG=1
            ;;
        -h|--help)
            echo "用法：$0 [--require-tag] [仓库根路径]"
            exit 0
            ;;
        -*)
            echo "未知选项：$1" >&2
            exit 2
            ;;
        *)
            if [ -n "$REPO_ROOT" ]; then
                echo "只接受一个仓库根路径参数" >&2
                exit 2
            fi
            REPO_ROOT="$1"
            ;;
    esac
    shift
done

REPO_ROOT="${REPO_ROOT:-$(cd "$SCRIPT_DIR/.." && pwd)}"

bash "$REPO_ROOT/apps/macos/scripts/check-version.sh" "$REPO_ROOT" >/dev/null

VERSION="$(awk '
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
' "$REPO_ROOT/pyproject.toml")"

NOTES="$REPO_ROOT/docs/release/v${VERSION}.md"
if [ ! -s "$NOTES" ]; then
    echo "发版预检失败：缺少或为空的发布说明 ${NOTES}（请先创建 docs/release/v${VERSION}.md）" >&2
    exit 1
fi

TAG="v${VERSION}"
if command -v git >/dev/null 2>&1 && git -C "$REPO_ROOT" rev-parse --git-dir >/dev/null 2>&1; then
    if git -C "$REPO_ROOT" rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
        TAG_COMMIT="$(git -C "$REPO_ROOT" rev-parse "$TAG^{commit}")"
        HEAD_COMMIT="$(git -C "$REPO_ROOT" rev-parse HEAD)"
        if [ "$TAG_COMMIT" != "$HEAD_COMMIT" ]; then
            echo "发版预检失败：tag ${TAG} 未指向当前 HEAD（${TAG_COMMIT} != ${HEAD_COMMIT}）" >&2
            exit 1
        fi
    elif [ "$REQUIRE_TAG" -eq 1 ]; then
        echo "发版预检失败：缺少 tag ${TAG}（请先创建并指向当前提交）" >&2
        exit 1
    fi
elif [ "$REQUIRE_TAG" -eq 1 ]; then
    echo "发版预检失败：需要 git 仓库与 tag $TAG" >&2
    exit 1
fi

echo "发版预检通过：版本 ${VERSION}，发布说明 ${NOTES}"
