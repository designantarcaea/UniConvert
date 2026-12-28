"""开发时用：从源码里取出界面文字，生成 app/ui/tw.json（简体 → 台湾繁体）。需要 opencc。"""
import json
import re
from pathlib import Path

import opencc

ROOT = Path(__file__).resolve().parent.parent
RUN = re.compile(r"[\u4e00-\u9fff]+")
cc = opencc.OpenCC("s2twp")
# 软件界面的台湾习惯用语；优先于 opencc 的词库
WORDS = {
    "文件夹": "資料夾", "文件名": "檔案名稱", "文件": "檔案", "文档": "文件", "视频": "影片", "音频": "音訊", "设置": "設定",
    "压缩包": "壓縮檔", "图片质量": "圖片品質", "音质": "音質", "画质": "畫質", "帧率": "影格率", "采样率": "取樣率",
    "单声道": "單聲道", "扫描件": "掃描檔", "字体": "字型", "数据": "資料", "网络": "網路", "服务器": "伺服器", "程序": "程式",
    "磁盘": "磁碟", "内存": "記憶體", "右键菜单": "右鍵選單", "菜单": "選單", "打开": "開啟", "保存位置": "儲存位置", "保存到": "儲存到",
    "保存为": "儲存為", "保存": "儲存", "添加": "新增", "窗口": "視窗", "演示文稿": "簡報", "幻灯片": "投影片", "识别": "辨識",
    "支持": "支援", "界面": "介面", "布局": "版面", "默认": "預設", "扩展名": "副檔名", "资源管理器": "檔案總管", "应用到": "套用到",
    "应用": "套用", "本应用": "本程式", "分号": "分號", "点击": "點選", "右键点击": "右鍵點選", "清晰度": "清晰度", "启用": "啟用", "新建": "新增",
    "照片信息": "照片資訊", "信息": "資訊", "页码": "頁碼", "单页": "單頁", "里": "裡", "解析": "解析", "参数": "參數", "卸载": "解除安裝", "视频编辑": "影片編輯", "编辑视频": "編輯影片", "导出": "匯出", "音量": "音量", "横屏": "橫向", "竖屏": "直向", "画面大小": "畫面大小",
}
runs, chars = set(), set()
for f in [*ROOT.glob("app/**/*.py"), ROOT / "app/ui/app.js", ROOT / "app/ui/editor.js", ROOT / "app/ui/fx.js"]:
    text = f.read_text(encoding="utf-8")
    text = re.sub(r'(?m)^\s*(#|//|/?\*).*$|\s#\s[^"\n]*$|\s//\s.*$|"""[\s\S]*?"""', "", text)
    for r in RUN.findall(text):
        runs.add(r)
        chars.update(r)

keys = sorted(WORDS, key=len, reverse=True)
pat = re.compile("|".join(keys))


def convert(run: str) -> str:
    out, last = [], 0
    for m in pat.finditer(run):
        out += [cc.convert(run[last:m.start()]), WORDS[m[0]]]
        last = m.end()
    return "".join(out + [cc.convert(run[last:])])


table = {"runs": {r: c for r in sorted(runs) if (c := convert(r)) != r},
         "words": {**{c: t for c in sorted(chars) if (t := cc.convert(c)) != c}, **WORDS}}
(ROOT / "app/ui/tw.json").write_text(json.dumps(table, ensure_ascii=False, indent=0), encoding="utf-8")
print(len(table["runs"]), "句，", len(table["words"]), "词")
for r in ("把文件或文件夹拖到这里", "要转换什么文件", "转换好的文件保存到哪里", "支持图片", "应用到同类", "需要保持本应用打开", "不支持这些文件", "右键菜单", "识别扫描件里的文字", "文档", "只会缩小"):
    print(r, "→", table["runs"].get(r, r))
