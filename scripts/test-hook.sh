#!/usr/bin/env bash
# ChatSift 自检：从头完整跑一遍核心流程。
# 全程使用临时库，不碰真实 Obsidian 库，也不修改真实 hook 配置。
set -euo pipefail

cd "$(dirname "$0")/.."

VAULT1=""
VAULT2=""
trap 'rm -rf "$VAULT1" "$VAULT2" 2>/dev/null || true' EXIT

PASS=0
FAIL=0
ok()   { echo "✅ $*"; PASS=$((PASS + 1)); }
fail() { echo "❌ $*"; FAIL=$((FAIL + 1)); }

echo "== 1/11 单元测试 =="
if uv run pytest -q; then
  ok "pytest 全部通过"
else
  fail "pytest 有失败"
fi
echo

echo "== 2/11 生成提示词 =="
PROMPT="$(uv run sift prompt --source claude --date 2026-11-30)"
SECTIONS="$(grep -c '^## ' <<<"$PROMPT" || true)"
if [ "$SECTIONS" -eq 8 ] && grep -q "## 问题与答案" <<<"$PROMPT"; then
  ok "提示词包含 8 个板块"
else
  fail "提示词异常（板块数 ${SECTIONS}）"
fi
echo

echo "== 3/11 总结落盘（模拟 agent Stop hook 的 JSON 输入）=="
VAULT1="$(mktemp -d /tmp/sift-selftest.XXXXXX)"
SIFT_VAULT="$VAULT1" uv run sift hook <<'EOF'
{"hook_event_name":"Stop","last_assistant_message":"---\ndate: 2026-11-30\nsource: claude\n---\n\n## 今日问题清单\n- 自检\n"}
EOF
if [ -f "$VAULT1/Daily/2026-11-30/claude.md" ]; then
  ok "总结已写入 Daily/2026-11-30/claude.md"
else
  fail "总结未写入"
fi
echo

echo "== 4/11 普通回复应被跳过 =="
VAULT2="$(mktemp -d /tmp/sift-selftest-skip.XXXXXX)"
SIFT_VAULT="$VAULT2" uv run sift hook <<'EOF'
{"hook_event_name":"Stop","last_assistant_message":"普通回复，不是总结。"}
EOF
if [ -z "$(find "$VAULT2" -type f 2>/dev/null)" ]; then
  ok "普通回复未落盘"
else
  fail "普通回复被误写"
fi
echo

echo "== 5/11 配置预览（dry-run，不写盘）=="
if uv run sift setup-hooks --dry-run | grep -q "sift hook"; then
  ok "可识别配置目标（Claude Code / Codex）"
else
  fail "配置预览异常"
fi
echo

echo "== 6/11 列出内置 skill =="
if uv run sift skills list | grep -q "sift-daily-summary"; then
  ok "skill 清单包含 sift-daily-summary"
else
  fail "skill 清单异常"
fi
echo

echo "== 7/11 skill 安装预览（dry-run，不写盘）=="
if uv run sift setup-skills --dry-run | grep -q "SKILL.md"; then
  ok "可识别 skill 安装目标（Claude Code / Codex）"
else
  fail "skill 安装预览异常"
fi
echo

echo "== 8/11 解析笔记为结构化数据 =="
if uv run sift parse "$VAULT1/Daily/2026-11-30/claude.md" --json | grep -q '"schema_version"'; then
  ok "解析器可用（输出 JSON）"
else
  fail "解析失败"
fi
echo

echo "== 9/11 体检（doctor）=="
if uv run sift doctor 2>&1 | grep -q "库目录可用"; then
  ok "体检可用（库路径检查通过）"
else
  fail "体检失败"
fi
echo

echo "== 10/11 立即总结（空日期应快速失败而非卡住）=="
# 命令本身会以 1 退出（这是预期），用 || true 消掉 pipefail 的影响
if (uv run sift summarize --source claude --date 1999-01-01 2>&1 || true) | grep -q "没有找到"; then
  ok "立即总结可用（缺素材时给出明确提示）"
else
  fail "立即总结异常"
fi
echo

echo "== 11/11 旧布局迁移（扁平 → 日期文件夹）=="
VAULT3="$(mktemp -d /tmp/sift-selftest-migrate.XXXXXX)"
mkdir -p "$VAULT3/Daily"
printf -- "---\ndate: 2026-11-29\nsource: codex\n---\n\n## 今日完成\n- 旧笔记\n" >"$VAULT3/Daily/2026-11-29-codex.md"
SIFT_VAULT="$VAULT3" uv run sift migrate >/dev/null 2>&1
if [ -f "$VAULT3/Daily/2026-11-29/codex.md" ] && [ ! -f "$VAULT3/Daily/2026-11-29-codex.md" ]; then
  ok "旧笔记已搬进 Daily/2026-11-29/codex.md"
else
  fail "迁移没有生效"
fi
echo

echo "==============================="
echo "结果：通过 ${PASS}，失败 ${FAIL}"
[ "$FAIL" -eq 0 ]
