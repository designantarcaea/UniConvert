# 格式转换器

Windows 桌面应用：转换图片、视频、音频、文档、PDF、表格、压缩包、字体和字幕，还能简单编辑和合并视频，加字幕、背景音乐，调颜色，加模糊、马赛克、暗角等效果。所有转换都在本机完成，文件不会上传。界面有简体中文和繁體中文。

**[下载最新版](https://github.com/designantarcaea/UniConvert/releases/latest)**（Windows 10 1809 及以上，64 位）

- `UniConvert-setup-版本.exe`：安装程序，不需要管理员权限
- `UniConvert-portable-版本.zip`：免安装版，解压后打开 `UniConvert.exe`

程序没有付费的数字签名，第一次打开时 Windows 可能会弹出安全提示。

## 升级

- 1.0.1 起，应用每天最多检查一次新版本并提醒（可在设置里关闭）。安装版点「下载并更新」即可；免安装版会打开下载页面。
- 1.0.0 不会提醒，请下载新的安装程序直接运行，不用先卸载。免安装版请删掉旧文件夹，再解压新的。
- 设置、转换记录和辅助工具都会保留。

## 数据和辅助工具

设置、转换记录和已下载的辅助工具保存在 `%LOCALAPPDATA%\UniConvert`。

辅助工具在第一次用到时征求同意后下载，电脑上已经装过的会直接使用：

| 工具 | 用途 | 下载 | 安装后占用 |
|---|---|---|---|
| FFmpeg | 视频和音频 | 114 MB | 约 0.2 GB |
| Pandoc | Markdown、EPUB、Word 等文档 | 44 MB | 约 0.3 GB |
| LibreOffice | Office 文件、PDF 转 Word | 359 MB | 约 1.5 GB |

装了 Microsoft Office 或 WPS 时会先用它们，失败了才需要 LibreOffice。应用只打开文件的副本，会禁用宏，也不会动你正开着的文档。WPS 不同版本未必都能用。如果转换总是失败，可以把 `%LOCALAPPDATA%\UniConvert\office.log` 附在反馈里，里面只有程序名和错误，没有文件名。

## 支持的格式

| 类别 | 可以读取 | 可以转成 |
|---|---|---|
| 图片 | PNG JPG WebP AVIF HEIC GIF BMP TIFF ICO ICNS TGA JP2 PSD PCX DDS PPM SVG | PNG JPG WebP AVIF HEIC GIF BMP TIFF ICO ICNS TGA JP2 PDF，或识别文字为 TXT |
| 视频 | MP4 MKV MOV WebM AVI WMV FLV MPG TS M4V 3GP OGV VOB | MP4 MKV MOV WebM AVI WMV FLV MPG TS M4V GIF，或只取声音 |
| 音频 | MP3 WAV FLAC M4A OGG Opus AAC WMA AIFF AC3 AMR APE MKA | MP3 WAV FLAC M4A OGG Opus AAC WMA AIFF AC3 |
| 文档 | DOCX DOC ODT RTF Markdown HTML EPUB TXT RST TeX Org IPYNB | PDF DOCX Markdown HTML EPUB ODT RTF TXT RST TeX |
| PDF | PDF | DOCX TXT PNG JPG WebP TIFF；另有合并、拆分、文字识别 |
| 演示文稿 | PPTX PPT ODP | PDF PPTX ODP TXT PNG JPG WebP TIFF |
| 表格和数据 | XLSX XLSM XLS ODS CSV TSV JSON JSONL YAML XML TOML | XLSX CSV TSV JSON JSONL YAML XML TOML Markdown HTML；表格还可转 PDF、ODS |
| 压缩包 | ZIP 7Z TAR（GZ XZ BZ2 ZST）RAR ISO CAB | ZIP 7Z TAR（GZ XZ BZ2 ZST） |
| 字体 | TTF OTF WOFF WOFF2 TTC | TTF OTF WOFF WOFF2 |
| 字幕 | SRT VTT ASS SSA LRC | SRT VTT ASS LRC TXT |

不支持：MOBI / AZW3 电子书、CAD 和 3D 模型、有密码或版权保护的文件。

## 开发

```powershell
python -m venv C:\uc\v            # 路径要短，避免超过 260 个字符
C:\uc\v\Scripts\pip install -r requirements.txt
C:\uc\v\Scripts\python run.py     # 直接运行
```

- 测试：`PY=C:/uc/v/Scripts/python sh scripts/test.sh`（需要已装好 FFmpeg、Pandoc、LibreOffice）
- 用环境变量 `UC_LO_MSI` 指定 LibreOffice 安装包后，会额外测试它的自动安装和取消
- 打包：`PY=C:/uc/v/Scripts/python OUT=C:/uc/b ISCC=路径/ISCC.exe sh packaging/build.sh`（需要 Inno Setup 7），结果在 `C:/uc/b/release`
- 发布新版：改 `app/__init__.py` 里的版本号，在 `CHANGELOG.md` 最上面写更新内容，打包后运行 `OUT=C:/uc/b sh packaging/publish.sh`
- 改了界面文字后运行 `python scripts/make_tw.py` 更新繁体对照表（需要 opencc）

## 许可

本项目采用 [GPL-3.0](LICENSE) 许可。第三方组件的许可见程序目录里的「第三方许可.txt」，其中 HEIC 组件包含 x265（GPLv2）和 libheif（LGPLv3）。
