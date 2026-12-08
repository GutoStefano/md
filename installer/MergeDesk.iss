; Inno Setup — instalador assistente do MergeDesk (gera MergeDesk_Setup.exe).
; Compilar: ISCC.exe installer\MergeDesk.iss  (o build_installer.bat faz isso).

#define MyAppName "MergeDesk"
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppExe "MergeDesk.exe"
#define MyPublisher "67.715.244 ANTONIO AUGUSTO RIGONI STEFANO"

[Setup]
AppId={{7C3F9A2E-5D14-4B8A-9E6F-2A1B3C4D5E6F}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyPublisher}
AppPublisherURL=https://mergedesk.com.br
AppSupportURL=https://mergedesk.com.br/tutorial
AppCopyright=Copyright 2026 {#MyPublisher} (CNPJ 67.715.244/0001-21)
VersionInfoCompany={#MyPublisher}
AppVerName={#MyAppName} {#MyAppVersion}
; só vale para instalações novas: com o mesmo AppId, o setup reaproveita a pasta da instalação anterior (a antiga "SF Analyser")
DefaultDirName={autopf}\MergeDesk
UsePreviousAppDir=yes
DefaultGroupName={#MyAppName}
; sem isto, quem já tinha o app continua com a pasta "SF Analyser" no menu Iniciar
UsePreviousGroup=no
DisableProgramGroupPage=yes
DisableDirPage=auto
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExe}
OutputDir=..\dist
OutputBaseFilename=MergeDesk_Setup
SetupIconFile=..\assets\batis_icon.ico
#ifdef SIGN
; assinatura de código (Certum, SimplySign): o ISCC recebe /DSIGN e /Ssfasign=... dos scripts de build;
; assina o Setup e o desinstalador
SignTool=sfasign
SignedUninstaller=yes
#endif
Compression=lzma2/max
SolidCompression=yes
; visual nas cores do site (escuro + dourado); imagens geradas por scripts/make_installer_art.py
WizardStyle=modern dark includetitlebar hidebevels
WizardBackColor=#0E1119
WizardBackImageFile=art\fundo_596.png,art\fundo_894.png,art\fundo_1192.png,art\fundo_1630.png
WizardImageFile=art\lateral_100.png,art\lateral_125.png,art\lateral_150.png,art\lateral_175.png,art\lateral_200.png,art\lateral_225.png,art\lateral_250.png
WizardSmallImageFile=art\logo_100.png,art\logo_125.png,art\logo_150.png,art\logo_175.png,art\logo_200.png,art\logo_225.png,art\logo_250.png
DisableWelcomePage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
CloseApplicationsFilter=*.exe

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Messages]
pt.WelcomeLabel1=Bem-vindo ao MergeDesk
pt.WelcomeLabel2=Inteligência artificial para avaliar empresas: Scorecard e PIM, estudos setoriais, múltiplos de transações e triagem jurídica, direto no seu computador.%n%nVersão {#MyAppVersion}.
pt.FinishedHeadingLabel=Tudo pronto
pt.FinishedLabel=O MergeDesk foi instalado. Abra o app para começar o seu teste grátis ou ativar a sua chave de licença.

[Tasks]
Name: "desktopicon"; Description: "Criar um atalho na Área de Trabalho"; GroupDescription: "Atalhos adicionais:"

[Files]
Source: "..\dist\{#MyAppExe}"; DestDir: "{app}"; Flags: ignoreversion

[InstallDelete]
; o programa se chamava BatisAnalyser.exe até a 1.9.41 (o cliente não pode ver esse nome)
Type: files; Name: "{app}\BatisAnalyser.exe"
Type: files; Name: "{app}\BatisAnalyser.old.exe"
Type: files; Name: "{app}\BatisAnalyser.update.exe"
; atalhos com o nome antigo
Type: files; Name: "{autodesktop}\SF Analyser.lnk"
Type: filesandordirs; Name: "{autoprograms}\SF Analyser"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; WorkingDir: "{app}"
Name: "{group}\Desinstalar o {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[UninstallDelete]
; sobras da atualização automática (o exe antigo e o baixado pela metade)
Type: files; Name: "{app}\MergeDesk.old.exe"
Type: files; Name: "{app}\MergeDesk.update.exe"

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Abrir o {#MyAppName} agora"; Flags: nowait postinstall skipifsilent
; instalação silenciosa (é como o instalador leve do site roda este setup): abre o app no fim. O instalador leve já publicado
; procura o exe pelo nome antigo e não acha mais, então quem abre o app é este setup.
Filename: "{app}\{#MyAppExe}"; Flags: nowait runasoriginaluser; Check: WizardSilent
