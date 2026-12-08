; Inno Setup — INSTALADOR LEVE do MergeDesk (gera MergeDesk_Instalador.exe, ~2 MB).
; É o arquivo que o site entrega. Ele baixa o instalador completo do servidor, confere o SHA-256 e o roda em
; modo silencioso. Por que existe:
;   - o SmartScreen e o Chrome avaliam só o que veio do navegador (com "Mark of the Web"); o instalador completo,
;     baixado por aqui, não passa por essa checagem;
;   - este arquivo NÃO muda a cada versão do app (não leva a versão dentro), então acumula reputação no
;     SmartScreen/Chrome em vez de recomeçar do zero a cada release; e cabe no limite de envio para análise
;     da Microsoft (falso positivo).
; Só recompile quando mudar algo AQUI. Compilar: scripts\build_instalador_leve.bat

#define MyAppName "MergeDesk"
#define MyAppExe "MergeDesk.exe"
#define MyPublisher "67.715.244 ANTONIO AUGUSTO RIGONI STEFANO"
#ifndef Api
  #define Api "https://api.mergedesk.com.br"
#endif

[Setup]
AppId={{3B8E1D47-9C2A-4F6B-A5D3-6E0F1A2B7C99}
AppName={#MyAppName}
AppVersion=1.0
AppVerName={#MyAppName}
AppPublisher={#MyPublisher}
AppPublisherURL=https://mergedesk.com.br
VersionInfoVersion=1.0.0.0
VersionInfoCompany={#MyPublisher}
VersionInfoDescription=Instalador do MergeDesk
VersionInfoProductName={#MyAppName}
AppCopyright=Copyright 2026 {#MyPublisher} (CNPJ 67.715.244/0001-21)
CreateAppDir=no
Uninstallable=no
DisableProgramGroupPage=yes
DisableReadyPage=yes
OutputDir=..\dist
OutputBaseFilename=MergeDesk_Instalador
SetupIconFile=..\assets\batis_icon.ico
#ifdef SIGN
; assinatura de código (Certum, SimplySign): o ISCC recebe /DSIGN e /Ssfasign=... dos scripts de build;
; assina o Setup e o desinstalador
SignTool=sfasign
SignedUninstaller=yes
#endif
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern dark includetitlebar hidebevels
WizardBackColor=#0E1119
WizardBackImageFile=art\fundo_596.png,art\fundo_894.png,art\fundo_1192.png,art\fundo_1630.png
WizardImageFile=art\lateral_100.png,art\lateral_125.png,art\lateral_150.png,art\lateral_175.png,art\lateral_200.png,art\lateral_225.png,art\lateral_250.png
WizardSmallImageFile=art\logo_100.png,art\logo_125.png,art\logo_150.png,art\logo_175.png,art\logo_200.png,art\logo_225.png,art\logo_250.png
DisableWelcomePage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Messages]
pt.WelcomeLabel1=Bem-vindo ao MergeDesk
pt.WelcomeLabel2=Este instalador baixa a versão mais recente do MergeDesk direto do nosso servidor, confere a integridade do arquivo e instala no seu computador.%n%nPrecisa de internet. Leva cerca de um minuto.
pt.FinishedHeadingLabel=Tudo pronto
pt.FinishedLabel=O MergeDesk foi instalado. Abra o app para começar o seu teste grátis ou ativar a sua chave de licença.

[Tasks]
Name: "desktopicon"; Description: "Criar um atalho na Área de Trabalho"; GroupDescription: "Atalhos adicionais:"

[Run]
Filename: "{code:AppExePath}"; Description: "Abrir o {#MyAppName} agora"; Flags: nowait postinstall skipifsilent skipifdoesntexist

[Code]
var
  DownloadPage: TDownloadWizardPage;

{ quem instalou antes da troca de nome continua na pasta antiga: o setup reaproveita a pasta da instalação anterior }
function AppExePath(Param: String): String;
begin
  Result := ExpandConstant('{autopf}\MergeDesk\{#MyAppExe}');
  if not FileExists(Result) then
    Result := ExpandConstant('{autopf}\SF Analyser\{#MyAppExe}');
  { até a 1.9.41 o programa se chamava BatisAnalyser.exe }
  if not FileExists(Result) then
    Result := ExpandConstant('{autopf}\MergeDesk\BatisAnalyser.exe');
  if not FileExists(Result) then
    Result := ExpandConstant('{autopf}\SF Analyser\BatisAnalyser.exe');
end;

function OnDownloadProgress(const Url, FileName: String; const Progress, ProgressMax: Int64): Boolean;
begin
  Result := True;
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage('Baixando o MergeDesk', 'Baixando a versão mais recente e conferindo a integridade do arquivo…', @OnDownloadProgress);
end;

function ExpectedSha256(): String;
var
  S: AnsiString;
begin
  Result := '';
  DownloadTemporaryFile('{#Api}/instalador/sha256', 'md_sha256.txt', '', nil);
  if LoadStringFromFile(ExpandConstant('{tmp}\md_sha256.txt'), S) then
    Result := Lowercase(Trim(String(S)));
  if Length(Result) <> 64 then
    RaiseException('O servidor não informou a assinatura do arquivo.');
end;

function DownloadSetup(): Boolean;
var
  Tries: Integer;
begin
  Result := False;
  for Tries := 1 to 2 do begin           { se uma versão nova for publicada no meio do download, tenta de novo }
    try
      DownloadTemporaryFile('{#Api}/instalador/completo', 'MergeDesk_Setup.exe', ExpectedSha256(), @OnDownloadProgress);
      Result := True;
      Exit;
    except
      if Tries = 2 then
        RaiseException(GetExceptionMessage);
    end;
  end;
end;

function RunSetup(): Boolean;
var
  Params: String;
  Code: Integer;
begin
  Params := '/SILENT /SP- /SUPPRESSMSGBOXES /NORESTART /NOCANCEL';
  if WizardIsTaskSelected('desktopicon') then
    Params := Params + ' /MERGETASKS="desktopicon"'
  else
    Params := Params + ' /MERGETASKS="!desktopicon"';
  Result := Exec(ExpandConstant('{tmp}\MergeDesk_Setup.exe'), Params, '', SW_SHOW, ewWaitUntilTerminated, Code) and (Code = 0);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectTasks then begin
    DownloadPage.Clear;
    DownloadPage.Show;
    try
      try
        DownloadSetup();
      except
        SuppressibleMsgBox('Não consegui baixar o MergeDesk agora.' + #13#10 + #13#10 +
          'Confira a internet e tente de novo. Se a sua empresa usa proxy ou antivírus corporativo, peça ao TI para liberar ' +
          'api.mergedesk.com.br.' + #13#10 + #13#10 + 'Detalhe: ' + GetExceptionMessage, mbError, MB_OK, IDOK);
        Result := False;
        Exit;
      end;
      DownloadPage.SetText('Instalando o MergeDesk…', 'Isso leva alguns segundos.');
      if not RunSetup() then begin
        SuppressibleMsgBox('A instalação não foi concluída. Tente de novo; se continuar, fale com a gente em contato@mergedesk.com.br.',
          mbError, MB_OK, IDOK);
        Result := False;
      end;
    finally
      DownloadPage.Hide;
    end;
  end;
end;
