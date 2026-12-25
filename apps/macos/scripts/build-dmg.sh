#!/usr/bin/env bash
# 打包 DMG：先构建 ChatSift.app，再把 .app（以及 /Applications 快捷方式）装进压缩镜像。
#
# 两种镜像生成路径：
#   1. hdiutil create -srcfolder  —— 正常桌面会话下用这条，带 Applications 快捷方式；
#   2. makehybrid + convert        —— 沙箱/无 DiskArbitration 环境下的降级路径
#      （此时能生成合法的 UDZO 镜像，但放不了符号链接，靠 安装说明.txt 提示拖拽）。
#
# 用法：./scripts/build-dmg.sh [debug|release]
# 产物：dist/ChatSift-<版本>.dmg，并在末尾打印体积与 SHA-256。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CONFIG="${1:-release}"
APP_NAME="ChatSift"
DIST="$ROOT/dist"
APP="$DIST/$APP_NAME.app"
PLIST="$ROOT/Resources/Info.plist"

REPO_ROOT="$(cd "$ROOT/../.." && pwd)"
bash "$ROOT/scripts/check-version.sh" "$REPO_ROOT"

VERSION="$(/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "$PLIST")"
VOLUME="$APP_NAME $VERSION"
DMG="$DIST/$APP_NAME-$VERSION.dmg"

echo "==> 构建 app"
"$ROOT/scripts/build-app.sh" "$CONFIG" >/dev/null
echo "    $APP"

STAGE="$(mktemp -d "${TMPDIR:-/tmp}/chatsift-dmg.XXXXXX")"
# 临时文件放在 STAGE 之外，避免被打进镜像
WORK="$(mktemp -d "${TMPDIR:-/tmp}/chatsift-work.XXXXXX")"
trap 'rm -rf "$STAGE" "$WORK"' EXIT

echo "==> 准备镜像内容"
cp -R "$APP" "$STAGE/"
cat > "$STAGE/安装说明.txt" <<EOF
ChatSift $VERSION

1. 把 ChatSift 拖进「应用程序」，或双击运行。
2. 首次打开如被 Gatekeeper 拦住：右键 →「打开」，或执行
   xattr -dr com.apple.quarantine /Applications/ChatSift.app
3. app 只是 sift 命令行的界面，仍需先安装 CLI：
   uv tool install git+https://github.com/bjfqdclf/chatsift
4. 在「设置 → 接入模型」里填接口地址、API Key、模型名。

本项目为 ad-hoc 签名（无开发者证书），不会自动做后台静默升级；
app 内置更新检查：发现新版会弹窗，点「一键更新」下载本页同款 DMG、
校验版本后替换自身并自动重启（日志在 ~/Library/Logs/ChatSift/update.log）。
EOF

rm -f "$DMG"

echo "==> 生成 DMG：$DMG"
mode="create"
if ! hdiutil create -volname "$VOLUME" -srcfolder "$STAGE" -fs HFS+ -format UDZO -ov "$DMG" >/dev/null 2>"$WORK/err.log"; then
    echo "    hdiutil create 不可用（$(tail -1 "$WORK/err.log" | sed 's/^hdiutil: //')），改用 makehybrid"
    mode="hybrid"
    rm -f "$DMG"
    RAW="$WORK/raw.dmg"
    hdiutil makehybrid -quiet -hfs -hfs-volume-name "$VOLUME" -o "$RAW" "$STAGE" >/dev/null
    hdiutil convert "$RAW" -format UDZO -o "$DMG" >/dev/null
fi

echo "==> 校验"
hdiutil verify "$DMG" >/dev/null
echo "    镜像校验通过（${mode} 模式）"

cat <<EOF

完成：$DMG
体积：$(du -h "$DMG" | awk '{print $1}')
SHA-256：$(shasum -a 256 "$DMG" | awk '{print $1}')
EOF
