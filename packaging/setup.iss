; Inno Setup 脚本，由 packaging/build.sh 调用：ISCC /DUcVer=版本 /DSRC=免安装版目录 /DASSETS=图标目录 /DOUT=输出目录
; 加上 /DTEST 会生成一个完全独立的测试版，不影响电脑上正式安装的应用。
#ifdef TEST
  #define UcGuid "0B1E3C52-7E0A-4D0E-8F0B-5A7D2C9E1F10"
  #define UcId "UniConvertTest"
  #define UcSuffix " TEST"
#else
  #define UcGuid "6E0B7C1D-52C5-4B55-9C1B-7E5A3B0E9D41"
  #define UcId "UniConvert"
  #define UcSuffix ""
#endif
[Setup]
AppId={{{#UcGuid}}
AppName={cm:App}
AppVersion={#UcVer}
AppVerName={cm:App} {#UcVer}
DefaultDirName={localappdata}\Programs\{#UcId}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OUT}
OutputBaseFilename=UniConvert-setup-{#UcVer}
SetupIconFile={#ASSETS}\icon.ico
UninstallDisplayIcon={app}\UniConvert.exe
Compression=lzma2/normal
SolidCompression=yes
LZMANumBlockThreads=2
WizardStyle=modern
ShowLanguageDialog=auto
LanguageDetectionMethod=locale
AppMutex={#UcId}Running
VersionInfoVersion={#UcVer}

[Languages]
Name: "chs"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "cht"; MessagesFile: "compiler:Languages\ChineseTraditional.isl"

[CustomMessages]
chs.App=格式转换器{#UcSuffix}
cht.App=格式轉換器{#UcSuffix}
chs.Desktop=创建桌面快捷方式
cht.Desktop=建立桌面捷徑
chs.Run=打开格式转换器
cht.Run=開啟格式轉換器
chs.WipeData=是否同时删除转换记录、设置和已下载的辅助工具？%n%n转换好的文件不受影响。
cht.WipeData=是否同時刪除轉換記錄、設定和已下載的輔助工具？%n%n轉換好的檔案不受影響。

[Tasks]
Name: "desktop"; Description: "{cm:Desktop}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SRC}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\{cm:App}"; Filename: "{app}\UniConvert.exe"
Name: "{userdesktop}\{cm:App}"; Filename: "{app}\UniConvert.exe"; Tasks: desktop

[Run]
Filename: "{app}\UniConvert.exe"; Description: "{cm:Run}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\UniConvert.exe"; Flags: nowait; Check: IsUpdate

[UninstallRun]
Filename: "{app}\UniConvert.exe"; Parameters: "--unregister"; RunOnceId: "ContextMenu"; Flags: runhidden

[Code]
// 应用内更新时会带上 /UPDATE：等应用退出后再安装，装好自动重新打开
function IsUpdate: Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/UPDATE') = 0 then
      Result := True;
end;

function InitializeSetup: Boolean;
var
  I: Integer;
begin
  Result := True;
  if IsUpdate then
    for I := 1 to 120 do
    begin
      if not CheckForMutexes('{#UcId}Running') then
        Break;
      Sleep(250);
    end;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if (Step = usPostUninstall) and DirExists(ExpandConstant('{localappdata}\{#UcId}')) then
    if SuppressibleMsgBox(CustomMessage('WipeData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(ExpandConstant('{localappdata}\{#UcId}'), True, True, True);
end;
