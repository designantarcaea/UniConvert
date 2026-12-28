"""测试的公共部分：造样本文件、运行一次转换。"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import convert, formats, tools  # noqa: E402
from app.engines import ConvertError, Ctx  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="uc-", ignore_cleanup_errors=True)
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)  # 最先登记，所以最后执行，在各测试自己的收尾之后
        self.n = 0

    def file(self, name, content):
        p = self.dir / name
        p.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return p

    def ctx(self, src, target, **opts):
        self.n += 1
        work = self.dir / f"w{self.n}"
        work.mkdir()
        self.seen = []
        return Ctx(Path(src), formats.ext_of(src), target, work, formats.stem_of(src), opts, self.seen.append)

    def conv(self, src, target, **opts):
        ext = formats.ext_of(src)
        self.assertIn(target, formats.targets_for(ext), f"{ext}→{target} 不在菜单里")
        lacking = tools.missing(formats.tools_needed(ext, target))
        self.assertEqual(lacking, [], "缺少工具")
        ctx = self.ctx(src, target, **opts)
        out = convert.run_engine(ctx)
        self.assertTrue(out)
        for p in out:
            self.assertTrue(p.exists() and (p.is_dir() or p.stat().st_size), f"空结果：{p}")
        return out if len(out) > 1 else out[0]
