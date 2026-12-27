#!/bin/sh
# 按单个用例并行运行测试（最多 4 个同时）。用法：PY=python路径 sh scripts/test.sh [名称...]
cd "$(dirname "$0")/.." || exit 1
export PYTHONUTF8=1
[ $# -eq 0 ] && set -- $(ls tests/test_*.py | sed 's#tests/test_##; s#\.py##')
for n in "$@"; do
  awk -v n="$n" '/^class /{c=$2; sub(/\(.*/,"",c)} /^    def test_/{f=$2; sub(/\(.*/,"",f); print n" "c"."f}' "tests/test_$n.py"
done | xargs -P 4 -L 1 sh -c 'out=$("$PY" "tests/test_$0.py" "$1" 2>&1); c=$?
  if [ $c = 0 ]; then echo "ok    $0 $1"; else echo "FAIL  $0 $1"; echo "$out" | grep -v "^  File\|^    [~^ ]*$" | tail -n 25; fi; exit $c' | tee "${TMPDIR:-/tmp}/uc-test.log"
echo "通过 $(grep -c "^ok " "${TMPDIR:-/tmp}/uc-test.log")，失败 $(grep -c "^FAIL " "${TMPDIR:-/tmp}/uc-test.log")"
! grep -q "^FAIL " "${TMPDIR:-/tmp}/uc-test.log"
