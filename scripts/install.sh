#!/usr/bin/env bash
# ChatSift 一键安装 / 更新：把 sift 装成全局命令。
#
# 用法：
#   ./scripts/install.sh            安装或更新（总是 git pull --ff-only，失败即停）
#   ./scripts/install.sh --no-pull  不拉代码，用当前 checkout 安装
#   ./scripts/install.sh --help
#
# 只装命令本身；hook / skill / 库路径仍由 sift setup-* 与 ~/.config/chatsift/.env 管理。
set -euo pipefail

cd "$(dirname "$0")/.."

usage() {
  cat <<'EOF'
用法：./scripts/install.sh [--no-pull]

  默认      先 git pull --ff-only，再 uv tool install --force .
  --no-pull 跳过 git pull，用当前 checkout 安装（改代码时用）
  -h, --help 显示这段说明
EOF
}

PULL=1
for arg in "$@"; do
  case "$arg" in
    --no-pull) PULL=0 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数：$arg" >&2; usage >&2; exit 2 ;;
  esac
done

say()  { printf '%s\n' "$*"; }
step() { printf '\n→ %s\n' "$*"; }
die()  { printf '\n❌ %s\n' "$*" >&2; exit 1; }

# 1) uv -----------------------------------------------------------------------
if ! command -v uv >/dev/null 2>&1; then
  cat >&2 <<'EOF'

❌ 没找到 uv（ChatSift 用 uv 装成独立工具，不污染系统 Python）。

安装 uv：
  macOS / Homebrew:  brew install uv
  官方脚本:          curl -LsSf https://astral.sh/uv/install.sh | sh

装好重开终端再跑一次。
EOF
  exit 2
fi

# 2) 拉代码 -------------------------------------------------------------------
if git rev-parse --git-dir >/dev/null 2>&1; then
  if [ "$PULL" -eq 1 ]; then
    if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
      say "工作区有未提交的改动："
      git status --short --untracked-files=no | sed 's/^/    /'
      die "先 commit / stash，或用 --no-pull 直接用当前代码安装。"
    fi
    step "git pull --ff-only"
    if ! git pull --ff-only; then
      die "git pull 失败（分支分叉或远端不可达）。脚本已停止，现有安装未变动。"
    fi
  else
    say "ℹ️  跳过 git pull（--no-pull）"
  fi
else
  say "⚠️  不是 git 仓库，跳过 git pull，直接用当前代码安装"
fi

# 3) 记录旧版本 ---------------------------------------------------------------
BIN_DIR="$(uv tool dir --bin)"
SIFT_BIN="$BIN_DIR/sift"
OLD=""
if [ -x "$SIFT_BIN" ]; then
  OLD="$("$SIFT_BIN" --version 2>/dev/null | awk '{print $2}')" || OLD=""
fi
# 老版本没有 --version，退回 uv tool list（输出形如 "chatsift v0.1.0"）
if [ -z "$OLD" ]; then
  OLD="$(uv tool list 2>/dev/null | awk '$1=="chatsift"{print $2; exit}' | sed 's/^v//')" || OLD=""
fi

# 4) 安装 / 更新 --------------------------------------------------------------
step "uv tool install --force ."
if ! uv tool install --force .; then
  die "安装失败。原有 sift 仍在 ${SIFT_BIN}，可回到上一个提交再试。"
fi

# 5) 验证 ---------------------------------------------------------------------
[ -x "$SIFT_BIN" ] || die "安装结束但没找到 ${SIFT_BIN}，检查上面的输出"
NEW="$("$SIFT_BIN" --version 2>/dev/null | awk '{print $2}')"
[ -n "$NEW" ] || die "无法执行 $SIFT_BIN --version，安装可能不完整"

say ""
if [ -z "$OLD" ]; then
  say "✅ sift ${NEW}（首次安装）"
elif [ "$OLD" = "$NEW" ]; then
  say "✅ sift ${NEW}（版本未变，已按当前代码重装）"
else
  say "✅ sift $OLD → $NEW"
fi
say "   命令：$SIFT_BIN"

# 6) PATH ---------------------------------------------------------------------
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    say ""
    say "⚠️  $BIN_DIR 不在 PATH 里，加一行到 ~/.zshrc："
    say "      export PATH=\"$BIN_DIR:\$PATH\""
    ;;
esac

# 7) 下一步 -------------------------------------------------------------------
say ""
say "下一步："
say "  sift doctor   体检（库路径 / agent / hook / skill）"
say "  sift          交互界面"
