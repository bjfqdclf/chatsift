#!/usr/bin/env bash
# install.sh 的隔离测试：装到临时目录，不碰真实的 ~/.local 与 ~/.config。
set -euo pipefail

cd "$(dirname "$0")/.."

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

PASS=0
FAIL=0
ok()   { echo "✅ $*"; PASS=$((PASS + 1)); }
fail() { echo "❌ $*"; FAIL=$((FAIL + 1)); }

export UV_TOOL_DIR="$TMP/tools"
export UV_TOOL_BIN_DIR="$TMP/bin"
export XDG_CONFIG_HOME="$TMP/config"

echo "== 1/3 参数校验 =="
set +e
./scripts/install.sh --bogus >/dev/null 2>&1
code=$?
set -e
if [ "$code" -eq 2 ]; then
  ok "未知参数退出码 2"
else
  fail "未知参数应退出 2，实际 $code"
fi

echo
echo "== 2/3 没装 uv 时给安装指引 =="
set +e
out="$(PATH=/usr/bin:/bin ./scripts/install.sh --no-pull 2>&1)"
code=$?
set -e
if [ "$code" -eq 2 ] && grep -q "brew install uv" <<<"$out"; then
  ok "缺 uv 时退出 2 并给出安装命令"
else
  fail "缺 uv 的处理不对（退出码 ${code}）"
fi

echo
echo "== 3/3 真实安装到临时目录 =="
if ./scripts/install.sh --no-pull >"$TMP/install.log" 2>&1; then
  ok "install.sh 执行成功"
else
  fail "install.sh 执行失败"
  sed 's/^/    /' "$TMP/install.log"
fi

if [ -x "$UV_TOOL_BIN_DIR/sift" ]; then
  ok "临时目录里出现可执行的 sift"
else
  fail "没在 $UV_TOOL_BIN_DIR 找到 sift"
fi

version="$("$UV_TOOL_BIN_DIR/sift" --version 2>/dev/null || true)"
if grep -qE '^sift [0-9]+\.[0-9]+\.[0-9]+' <<<"$version"; then
  ok "sift --version 可用（${version}）"
else
  fail "sift --version 输出异常：${version:-空}"
fi

if grep -q "命令：$UV_TOOL_BIN_DIR/sift" "$TMP/install.log"; then
  ok "脚本回报真实安装路径"
else
  fail "脚本没有回报安装路径"
fi

echo
echo "==============================="
echo "结果：通过 ${PASS}，失败 ${FAIL}"
[ "$FAIL" -eq 0 ]
