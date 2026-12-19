; Inno Setup 6 Script — Tần Số Đêm (@tansodem.fm) Studio Pro
; Biên dịch bằng: iscc desktop\installer.iss (từ thư mục gốc dự án)

#define MyAppName "Tần Số Đêm Studio Pro"
#define MyAppVersion "3.1.0"
#define MyAppPublisher "Tần Số Đêm (@tansodem.fm)"
#define MyAppExeName "TanSoDemStudio.exe"

[Setup]
AppId={{8F4B9D2A-7C61-4E53-9A1B-3D4F8E2C6109}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\TanSoDemStudio
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=TanSoDemStudio_Setup
SetupIconFile=..\assets\brand\logo.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Tạo biểu tượng ngoài màn hình Desktop"; GroupDescription: "Biểu tượng truy cập nhanh:"

[Files]
Source: "..\dist\TanSoDemStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\brand\logo.ico"
Name: "{group}\Cài đặt phụ trợ lần đầu (Node & FFmpeg)"; Filename: "{app}\CAI_DAT_LAN_DAU.bat"
Name: "{group}\Gỡ cài đặt {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\brand\logo.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Khởi chạy {#MyAppName} ngay bây giờ"; Flags: nowait postinstall skipifsilent
