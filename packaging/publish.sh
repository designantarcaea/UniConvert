#!/bin/sh
# 把打包好的文件发布到 GitHub。用法：OUT=打包输出目录 sh packaging/publish.sh
# 更新说明取自 CHANGELOG.md 里对应版本的那一段。发布后，已安装的应用一天内会提醒用户。
set -e
cd "$(dirname "$0")/.."
VER=$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' app/__init__.py)
NOTES=$(awk -v v="## $VER" '$0==v{on=1;next} /^## /{on=0} on' CHANGELOG.md)
[ -n "$NOTES" ] || { echo "CHANGELOG.md 里没有 $VER 的更新说明"; exit 1; }
SETUP="$OUT/release/UniConvert-setup-$VER.exe"; ZIP="$OUT/release/UniConvert-portable-$VER.zip"
[ -f "$SETUP" ] && [ -f "$ZIP" ] || { echo "没有找到 $VER 的安装文件，请先打包"; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "还有没提交的改动"; exit 1; }
git push origin HEAD
gh release create "v$VER" "$SETUP" "$ZIP" --target "$(git rev-parse HEAD)" --title "$VER" --notes "$NOTES"
