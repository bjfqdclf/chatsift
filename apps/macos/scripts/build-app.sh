#!/usr/bin/env bash
# 构建 ChatSift.app：SPM 编出可执行文件，再手工组装 app bundle + ad-hoc 签名。
# 用法：./scripts/build-app.sh [debug|release]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CONFIG="${1:-release}"
APP_NAME="ChatSift"
DIST="$ROOT/dist"
APP="$DIST/$APP_NAME.app"

echo "==> swift build -c $CONFIG"
swift build -c "$CONFIG" --product "$APP_NAME"
BIN_DIR="$(swift build -c "$CONFIG" --show-bin-path)"
BIN="$BIN_DIR/$APP_NAME"
[[ -x "$BIN" ]] || { echo "找不到构建产物：$BIN" >&2; exit 1; }

echo "==> 组装 $APP"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/$APP_NAME"
cp "$ROOT/Resources/Info.plist" "$APP/Contents/Info.plist"
printf 'APPL????' > "$APP/Contents/PkgInfo"

# 多语言：Resources/*.lproj 原样拷进 bundle（中文为源语言，英文表在 en.lproj）。
for lproj in "$ROOT"/Resources/*.lproj; do
    if [[ -d "$lproj" ]]; then cp -R "$lproj" "$APP/Contents/Resources/"; fi
done

if [[ -f "$ROOT/Resources/AppIcon.icns" ]]; then
    cp "$ROOT/Resources/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
    /usr/libexec/PlistBuddy -c "Add :CFBundleIconFile string AppIcon" "$APP/Contents/Info.plist" 2>/dev/null || true
fi

echo "==> ad-hoc 签名"
if codesign --force --deep --sign - "$APP" 2>/dev/null; then
    echo "    已签名（ad-hoc）"
else
    echo "    跳过签名（沙箱或钥匙串不允许），仍可直接运行"
fi

echo
echo "完成：$APP"
echo "运行：open \"$APP\""
