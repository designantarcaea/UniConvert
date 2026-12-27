#!/bin/sh
# 打包。用法：PY=python路径 OUT=较短的输出目录 [ISCC=ISCC.exe路径] sh packaging/build.sh
# 指定 ISCC 时，还会在 $OUT/release 里生成安装程序和免安装版压缩包。ISCC_FLAGS=/DTEST 生成独立的测试版。
set -e
cd "$(dirname "$0")/.."
export PYTHONUTF8=1 UC_ASSETS="$OUT/assets"
VER=$("$PY" -c "from app import VERSION; print(VERSION)" | tr -d '\r')
"$PY" packaging/make_assets.py "$UC_ASSETS"
"$PY" -m PyInstaller packaging/app.spec --noconfirm --log-level WARN --distpath "$OUT/dist" --workpath "$OUT/build"
cp "$UC_ASSETS/第三方许可.txt" LICENSE "$OUT/dist/UniConvert/"
[ -z "$ISCC" ] && exit 0
mkdir -p "$OUT/release"
( export MSYS_NO_PATHCONV=1
  "$ISCC" /Qp $ISCC_FLAGS "/DUcVer=$VER" "/DSRC=$(cygpath -w "$OUT/dist/UniConvert")" "/DASSETS=$(cygpath -w "$UC_ASSETS")" \
    "/DOUT=$(cygpath -w "$OUT/release")" "$(cygpath -w packaging/setup.iss)" )
[ -n "$ISCC_FLAGS" ] && exit 0
"$PY" - "$OUT/dist" "$OUT/release/UniConvert-portable-$VER.zip" <<'PYEOF'
import sys, zipfile
from pathlib import Path
root, out = Path(sys.argv[1]), sys.argv[2]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for p in sorted((root / "UniConvert").rglob("*")):
        if p.is_file():
            z.write(p, p.relative_to(root).as_posix())
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None
PYEOF
