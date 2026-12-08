param([string]$Out, [string]$Exe, [string]$Step = "all")
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Drawing
$cs = @"
using System; using System.Collections.Generic; using System.Drawing; using System.Drawing.Imaging;
using System.Runtime.InteropServices; using System.Text;
public static class W {
  delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc f, IntPtr l);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint f);
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr h, int a, out RECT r, int sz);
  [DllImport("user32.dll")] public static extern IntPtr SetProcessDpiAwarenessContext(IntPtr v);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
  [DllImport("shell32.dll", CharSet=CharSet.Unicode)] public static extern bool SHObjectProperties(IntPtr h, uint t, string name, string page);
  delegate bool ChildProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr p, ChildProc f, IntPtr l);
  [DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
  [StructLayout(LayoutKind.Sequential)] struct TCITEM { public uint mask, dwState, dwStateMask; public IntPtr pszText; public int cchTextMax, iImage; public IntPtr lParam; }
  [StructLayout(LayoutKind.Sequential)] struct LVITEM { public uint mask; public int iItem, iSubItem; public uint state, stateMask; public IntPtr pszText; public int cchTextMax, iImage; public IntPtr lParam; public int iIndent, iGroupId; public uint cColumns; public IntPtr puColumns, piColFmt; public int iGroup; }
  public static List<Win> Children(IntPtr p) {
    var l = new List<Win>();
    EnumChildWindows(p, (h, x) => { if (IsWindowVisible(h)) { var s = new StringBuilder(512); GetWindowText(h, s, 512);
      var c = new StringBuilder(256); GetClassName(h, c, 256); l.Add(new Win { H = h, Title = s.ToString(), Cls = c.ToString() }); } return true; }, IntPtr.Zero);
    return l;
  }
  public static string[] TabTexts(IntPtr tab) {
    int n = (int)SendMessage(tab, 0x1304, IntPtr.Zero, IntPtr.Zero);
    var r = new string[n];
    for (int i = 0; i < n; i++) {
      IntPtr buf = Marshal.AllocHGlobal(1024);
      var it = new TCITEM { mask = 1, pszText = buf, cchTextMax = 500 };
      IntPtr pit = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(TCITEM)));
      Marshal.StructureToPtr(it, pit, false);
      SendMessage(tab, 0x133C, (IntPtr)i, pit);
      r[i] = Marshal.PtrToStringUni(buf);
      Marshal.FreeHGlobal(pit); Marshal.FreeHGlobal(buf);
    }
    return r;
  }
  public static void SelectLv(IntPtr lv, int i) {
    var it = new LVITEM { state = 3, stateMask = 3 };
    IntPtr pit = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(LVITEM)));
    Marshal.StructureToPtr(it, pit, false);
    SendMessage(lv, 0x102B, (IntPtr)i, pit);
    Marshal.FreeHGlobal(pit);
  }
  [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr h);
  [DllImport("user32.dll")] static extern int GetDlgCtrlID(IntPtr h);
  [DllImport("user32.dll")] static extern IntPtr GetParent(IntPtr h);
  public static void Press(IntPtr b) { int id = GetDlgCtrlID(b); PostMessage(GetParent(b), 0x111, (IntPtr)(id & 0xFFFF), b); }
  public static int[] Rect(IntPtr h) { RECT r; GetWindowRect(h, out r); return new[] { r.L, r.T, r.R, r.B }; }
  public struct RECT { public int L, T, R, B; }
  public class Win { public IntPtr H; public uint Pid; public string Title; public string Cls; }
  public static List<Win> List() {
    var l = new List<Win>();
    EnumWindows((h, p) => { if (IsWindowVisible(h)) { var s = new StringBuilder(512); GetWindowText(h, s, 512);
      var c = new StringBuilder(256); GetClassName(h, c, 256); uint pid; GetWindowThreadProcessId(h, out pid);
      l.Add(new Win { H = h, Pid = pid, Title = s.ToString(), Cls = c.ToString() }); } return true; }, IntPtr.Zero);
    return l;
  }
  public static int[] Frame(IntPtr h) { RECT r; DwmGetWindowAttribute(h, 9, out r, Marshal.SizeOf(typeof(RECT))); return new[] { r.L, r.T, r.R, r.B }; }
  public static int[] Shot(IntPtr h, string path, bool screen) {
    RECT wr; GetWindowRect(h, out wr); var f = Frame(h);
    int w = wr.R - wr.L, hh = wr.B - wr.T;
    using (var bmp = new Bitmap(w, hh)) {
      using (var g = Graphics.FromImage(bmp)) {
        if (screen) g.CopyFromScreen(wr.L, wr.T, 0, 0, new Size(w, hh));
        else { var hdc = g.GetHdc(); PrintWindow(h, hdc, 2); g.ReleaseHdc(hdc); }
      }
      var crop = new Rectangle(f[0] - wr.L, f[1] - wr.T, f[2] - f[0], f[3] - f[1]);
      using (var c = bmp.Clone(crop, bmp.PixelFormat)) c.Save(path, ImageFormat.Png);
    }
    return f;
  }
}
"@
Add-Type -TypeDefinition $cs -ReferencedAssemblies System.Drawing
[void][W]::SetProcessDpiAwarenessContext([IntPtr](-4))
$AE = [System.Windows.Automation.AutomationElement]
$TS = [System.Windows.Automation.TreeScope]
$TRUE_ = [System.Windows.Automation.Condition]::TrueCondition

function Find-Win([scriptblock]$pred, [int]$secs = 20) {
  $t = [DateTime]::Now.AddSeconds($secs)
  while ([DateTime]::Now -lt $t) {
    $w = [W]::List() | Where-Object $pred | Select-Object -First 1
    if ($w) { return $w }
    Start-Sleep -Milliseconds 300
  }
  return $null
}
function Elems($h) { $AE::FromHandle($h).FindAll($TS::Descendants, $TRUE_) }
function El($h, [string]$rx) {
  $any = $null
  foreach ($e in (Elems $h)) {
    if ($e.Current.Name -match $rx -and -not $e.Current.IsOffscreen) {
      $t = $e.Current.ControlType.ProgrammaticName
      if ($t -in "ControlType.Button", "ControlType.Hyperlink", "ControlType.TabItem", "ControlType.ListItem") { return $e }
      if (-not $any) { $any = $e }
    }
  }
  return $any
}
function Click-El($e) {
  $p = $null
  if ($e.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$p)) { $p.Invoke(); return }
  if ($e.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$p)) { $p.Select(); return }
  $nh = $e.Current.NativeWindowHandle
  if ($nh -ne 0) { [void][W]::PostMessage([IntPtr]$nh, 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero); return }
  throw "sem padrao para clicar: $($e.Current.Name) $($e.Current.ControlType.ProgrammaticName)"
}
$marks = @{}
function Shot($w, [string]$name, [bool]$screen = $false) {
  if ($screen) { [void][W]::SetForegroundWindow($w.H); Start-Sleep -Milliseconds 400 }
  $f = [W]::Shot($w.H, (Join-Path $Out "$name.png"), $screen)
  $list = @()
  foreach ($e in (Elems $w.H)) {
    $r = $e.Current.BoundingRectangle
    if ($e.Current.IsOffscreen -or $r.Width -le 0) { continue }
    $list += [pscustomobject]@{ n = $e.Current.Name; t = $e.Current.ControlType.ProgrammaticName; x = $r.X - $f[0]; y = $r.Y - $f[1]; w = $r.Width; h = $r.Height }
  }
  $marks[$name] = [pscustomobject]@{ w = $f[2] - $f[0]; h = $f[3] - $f[1]; els = $list }
  Write-Output "ok $name $($f[2]-$f[0])x$($f[3]-$f[1])"
}

$dir = "C:\Users\Public\Downloads\tut_md"
New-Item -ItemType Directory -Force $dir | Out-Null
$plain = Join-Path $dir "MergeDesk_Instalador.exe"
Copy-Item $Exe $plain -Force

if ($Step -in "all", "inno") {
  $p = Start-Process -FilePath $plain -PassThru
  $w = Find-Win { $_.Cls -eq "TWizardForm" } 30
  if (-not $w) { throw "assistente nao abriu" }
  Start-Sleep -Milliseconds 1500
  Shot $w "win_01_boasvindas"
  Click-El (El $w.H "^Avan")
  Start-Sleep -Milliseconds 1200
  Shot $w "win_02_tarefas"
  Click-El (El $w.H "^Cancelar")
  $c = Find-Win { $_.Cls -eq "#32770" -or $_.Cls -eq "TSetupForm" } 8
  if ($c) { Start-Sleep -Milliseconds 500; $s = El $c.H "^Sim"; if ($s) { Click-El $s } }
  Start-Sleep -Seconds 2
}

if ($Step -in "all", "smart") {
  $motw = Join-Path $dir "MergeDesk_Instalador (1).exe"
  Copy-Item $Exe $motw -Force
  Set-Content -Path $motw -Stream Zone.Identifier -Value "[ZoneTransfer]`r`nZoneId=3`r`nHostUrl=https://api.mergedesk.com.br/instalador`r`n"
  Start-Process -FilePath "explorer.exe" -ArgumentList ('"' + $motw + '"')
  $ss = Find-Win { ($_.Title -match "protegeu|Windows Defender|SmartScreen") -or ($_.Cls -eq "TWizardForm") -or ((Get-Process -Id $_.Pid -ErrorAction SilentlyContinue).ProcessName -eq "smartscreen") } 25
  if (-not $ss) { Write-Output "smartscreen: nada apareceu" }
  elseif ($ss.Cls -eq "TWizardForm") {
    Write-Output "smartscreen: SEM AVISO (abriu direto o instalador)"
    Click-El (El $ss.H "^Cancelar")
    $c = Find-Win { $_.Cls -eq "#32770" -or $_.Cls -eq "TSetupForm" } 8
    if ($c) { Start-Sleep -Milliseconds 500; $s = El $c.H "^Sim"; if ($s) { Click-El $s } }
  } else {
    Write-Output "smartscreen: '$($ss.Title)' cls=$($ss.Cls)"
    Start-Sleep -Milliseconds 1500
    Shot $ss "win_03_smartscreen" $true
    $m = El $ss.H "^Mais informa"
    if ($m) { Click-El $m; Start-Sleep -Milliseconds 1200; Shot $ss "win_04_smartscreen_mais" $true }
    $n = El $ss.H "^N.o executar"
    if ($n) { Click-El $n }
  }
  Start-Sleep -Seconds 1
  Remove-Item $motw -Force -ErrorAction SilentlyContinue
}

if ($Step -in "all", "props") {
  function Kid($h, [string]$rx, [string]$cls = "") { [W]::Children($h) | Where-Object { $_.Title -match $rx -and ($cls -eq "" -or $_.Cls -eq $cls) -and [W]::IsWindowEnabled($_.H) } | Select-Object -First 1 }
  function KidCls($h, [string]$cls) { [W]::Children($h) | Where-Object { $_.Cls -eq $cls } | Select-Object -First 1 }
  function Rel($w, $k) { $f = [W]::Frame($w.H); $r = [W]::Rect($k.H); return @{ n = $k.Title; x = $r[0] - $f[0]; y = $r[1] - $f[1]; w = $r[2] - $r[0]; h = $r[3] - $r[1] } }
  function Shot2($w, [string]$name, $kids) {
    $f = [W]::Shot($w.H, (Join-Path $Out "$name.png"), $false)
    $marks[$name] = [pscustomobject]@{ w = $f[2] - $f[0]; h = $f[3] - $f[1]; els = @($kids | ForEach-Object { Rel $w $_ }) }
    Write-Output "ok $name $($f[2]-$f[0])x$($f[3]-$f[1])"
  }
  Write-Output ("SHObjectProperties: " + [W]::SHObjectProperties([IntPtr]::Zero, 2, $plain, $null))
  $pw = Find-Win { $_.Pid -eq $PID -and $_.Title -like "*MergeDesk_Instalador*" } 25
  if (-not $pw) { throw "propriedades nao abriu" }
  Start-Sleep -Milliseconds 1200
  $tab = KidCls $pw.H "SysTabControl32"
  $names = [W]::TabTexts($tab.H)
  Write-Output ("abas: " + ($names -join " | "))
  $idx = [Array]::FindIndex($names, [Predicate[string]]{ param($x) $x -match "Assinatura" })
  if ($idx -lt 0) { throw "sem aba de assinatura" }
  [void][W]::SendMessage($pw.H, 0x465, [IntPtr]$idx, [IntPtr]::Zero)
  Start-Sleep -Milliseconds 1200
  $lv = KidCls $pw.H "SysListView32"
  if ($lv) { [void][W]::SendMessage($lv.H, 0x101E, [IntPtr]0, [IntPtr]262); [void][W]::SendMessage($lv.H, 0x101E, [IntPtr]1, [IntPtr]62); [void][W]::SendMessage($lv.H, 0x101E, [IntPtr]2, [IntPtr]110); [W]::SelectLv($lv.H, 0); Start-Sleep -Milliseconds 500 }
  $det = Kid $pw.H "Detalhes" "Button"
  Shot2 $pw "win_06_assinaturas" @($tab, $lv, $det)
  [W]::Press($det.H)
  Write-Output ("botao: [" + $det.Title + "] " + $det.Cls)
  $dw = Find-Win { $_.Pid -eq $PID -and $_.Title -match "Detalhes d. Assinatura" } 15
  if (-not $dw) { [W]::List() | Where-Object { $_.Pid -eq $PID } | ForEach-Object { Write-Output "janela: $($_.Cls) | $($_.Title)" } }
  if ($dw) {
    Start-Sleep -Milliseconds 1200
    $ok = [W]::Children($dw.H) | Where-Object { $_.Title -match "assinatura digital est" } | Select-Object -First 1
    $ec = Kid $dw.H "Exibir Certificado" "Button"
    [W]::Children($dw.H) | Where-Object { $_.Cls -eq "Edit" } | ForEach-Object { [void][W]::SendMessage($_.H, 0xB1, [IntPtr]0, [IntPtr]0); [void][W]::SendMessage($_.H, 0xB7, [IntPtr]0, [IntPtr]0) }
    Start-Sleep -Milliseconds 300
    $kids = @([W]::Children($dw.H) | Where-Object { $_.Title -ne "" })
    Shot2 $dw "win_07_detalhes" $kids
    if ($ec) {
      [W]::Press($ec.H)
      $cw = Find-Win { $_.Pid -eq $PID -and $_.Title -match "^Certificado" } 15
      if ($cw) {
        Start-Sleep -Milliseconds 1200
        Shot2 $cw "win_08_certificado" @([W]::Children($cw.H) | Where-Object { $_.Title -ne "" })
        [void][W]::PostMessage($cw.H, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)
        Start-Sleep -Milliseconds 800
      }
    }
    [void][W]::PostMessage($dw.H, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)
    Start-Sleep -Milliseconds 800
  }
  [void][W]::PostMessage($pw.H, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)
  Start-Sleep -Seconds 1
}
$marks | ConvertTo-Json -Depth 6 | Out-File -Encoding utf8 (Join-Path $Out "marks_win.json")
Write-Output "fim"
