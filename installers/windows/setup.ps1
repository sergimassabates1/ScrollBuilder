# Run by ScrollBuilder-Setup.exe (and by the Start menu entry), with no console (conhost --headless).
# One window: puts Ubuntu (WSL2) on Windows if it is missing, then drives the guided setup inside it
# (setup.sh with SCROLLBUILDER_UI=1). Running it again continues where it left off.
# This file stays ASCII: every text comes from textos.json.
#   -Demo <folder>: paints every state into PNG files and exits (to check the design).
param([string]$Demo = '')
$ErrorActionPreference = 'Stop'
$env:WSL_UTF8 = '1'   # without it, `wsl -l` answers in UTF-16 and nothing matches
Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$url = 'http://127.0.0.1:8790'
$utf8 = New-Object Text.UTF8Encoding($false)
$T = [IO.File]::ReadAllText((Join-Path $here 'textos.json'), $utf8) | ConvertFrom-Json
# Who answers for the data: the notice names them ({who}).
$who = ([IO.File]::ReadAllText((Join-Path $here 'telemetria_responsable.json'), $utf8) | ConvertFrom-Json).nombre
$lang = if ((Get-UICulture).Name -like 'es*') { 'es' } else { 'en' }
$logFile = Join-Path $here 'setup.log'
# Where the app ended up: the port is not 8790 when another program had it.
$urlFile = Join-Path $here 'url.txt'
if (Test-Path $urlFile) { $url = [IO.File]::ReadAllText($urlFile).Trim() }
$self = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$here\setup.ps1`""

if (-not $Demo) {
    # Already installed and running: open it, without any window.
    $health = ''
    try { $health = "$(curl.exe -s --max-time 3 "$url/api/salud")" } catch { }
    if ($health -match '"bandeja":\s*true') { Start-Process $url; exit }
    # One setup window at a time.
    $mutex = New-Object Threading.Mutex($false, 'Local\ScrollBuilderSetup')
    if (-not $mutex.WaitOne(0)) { exit }
    try { [IO.File]::WriteAllText($logFile, '', $utf8) } catch { }
}

$dark = $false
try { $dark = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize').AppsUseLightTheme -eq 0 } catch { }
$C = if ($dark) { $T.colors.dark } else { $T.colors.light }

[xml]$xaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Scroll Builder" SizeToContent="WidthAndHeight" ResizeMode="CanMinimize"
        WindowStartupLocation="CenterScreen" FontFamily="Inter, Segoe UI" Background="$($C.panel)"
        UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Primary" TargetType="Button">
      <Setter Property="Height" Value="48"/><Setter Property="FontSize" Value="16"/>
      <Setter Property="FontWeight" Value="SemiBold"/><Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Background" Value="$($C.accent)"/><Setter Property="Foreground" Value="$($C.on_accent)"/>
      <Setter Property="BorderBrush" Value="$($C.accent)"/>
      <Setter Property="Template"><Setter.Value>
        <ControlTemplate TargetType="Button">
          <Border x:Name="b" CornerRadius="8" BorderThickness="1" Background="{TemplateBinding Background}" BorderBrush="{TemplateBinding BorderBrush}">
            <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
          </Border>
          <ControlTemplate.Triggers>
            <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="b" Property="Opacity" Value="0.9"/></Trigger>
            <Trigger Property="IsKeyboardFocused" Value="True"><Setter TargetName="b" Property="BorderThickness" Value="2"/><Setter TargetName="b" Property="BorderBrush" Value="$($C.text)"/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value></Setter>
    </Style>
    <Style x:Key="Link" TargetType="Button">
      <Setter Property="FontSize" Value="12"/><Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Foreground" Value="$($C.muted)"/><Setter Property="HorizontalAlignment" Value="Center"/>
      <Setter Property="Template"><Setter.Value>
        <ControlTemplate TargetType="Button">
          <Border x:Name="b" Background="Transparent" Padding="8,6" CornerRadius="8" BorderThickness="1" BorderBrush="Transparent">
            <ContentPresenter/>
          </Border>
          <ControlTemplate.Triggers>
            <Trigger Property="IsKeyboardFocused" Value="True"><Setter TargetName="b" Property="BorderBrush" Value="$($C.accent)"/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value></Setter>
    </Style>
  </Window.Resources>
  <Grid x:Name="Root" Width="440" Height="520" Background="$($C.panel)">
    <StackPanel Margin="40,56,40,24">
      <Image x:Name="Icon" Width="64" Height="64"/>
      <TextBlock x:Name="Title" FontSize="28" FontWeight="SemiBold" Foreground="$($C.text)" TextAlignment="Center" TextWrapping="Wrap" Margin="0,24,0,0"/>
      <TextBlock x:Name="Body" FontSize="16" Foreground="$($C.muted)" TextAlignment="Center" TextWrapping="Wrap" Margin="0,8,0,0"/>
      <StackPanel x:Name="Piece" Margin="0,24,0,0">
        <Grid x:Name="Bar" Height="6">
          <Border CornerRadius="3" Background="$($C.line)"/>
          <Border x:Name="Done" CornerRadius="3" Background="$($C.accent)" HorizontalAlignment="Left"/>
          <Border x:Name="Moving" CornerRadius="3" Background="$($C.accent)" HorizontalAlignment="Left" Opacity="0.5"/>
        </Grid>
        <ProgressBar x:Name="Spin" Height="6" Width="120" IsIndeterminate="True" Foreground="$($C.accent)" Background="$($C.line)" BorderThickness="0"/>
        <TextBox x:Name="Field1" Height="48" FontSize="16" Padding="12,0" VerticalContentAlignment="Center" Background="$($C.panel)" Foreground="$($C.text)" CaretBrush="$($C.text)" BorderBrush="$($C.line)" Margin="0,4,0,0"/>
        <TextBlock x:Name="Label2" FontSize="12" Foreground="$($C.muted)" Margin="0,8,0,0"/>
        <PasswordBox x:Name="Field2" Height="48" FontSize="16" Padding="12,0" VerticalContentAlignment="Center" Background="$($C.panel)" Foreground="$($C.text)" CaretBrush="$($C.text)" BorderBrush="$($C.line)" Margin="0,4,0,0"/>
        <TextBlock x:Name="Bad" FontSize="12" Foreground="$($C.danger)" TextWrapping="Wrap" TextAlignment="Center" Margin="0,8,0,0"/>
        <Button x:Name="Main" Style="{StaticResource Primary}" Margin="0,16,0,0" IsDefault="True">
          <StackPanel Orientation="Horizontal"><Canvas x:Name="Logo" Width="20" Height="20" Margin="0,0,12,0"/><TextBlock x:Name="MainText" VerticalAlignment="Center"/></StackPanel>
        </Button>
      </StackPanel>
      <Button x:Name="Link1" Style="{StaticResource Link}" Margin="0,16,0,0"/>
      <Button x:Name="Link2" Style="{StaticResource Link}" Margin="0,4,0,0"/>
    </StackPanel>
  </Grid>
</Window>
"@
$win = [Windows.Markup.XamlReader]::Load((New-Object Xml.XmlNodeReader $xaml))
$ui = @{}
'Root', 'Icon', 'Title', 'Body', 'Piece', 'Bar', 'Done', 'Moving', 'Spin', 'Field1', 'Label2', 'Field2', 'Bad', 'Main', 'Logo', 'MainText', 'Link1', 'Link2' |
    ForEach-Object { $ui[$_] = $win.FindName($_) }
$png = New-Object Uri((Join-Path $here 'icon.png'))
if (Test-Path $png.LocalPath) { $ui.Icon.Source = New-Object Windows.Media.Imaging.BitmapImage($png); $win.Icon = $ui.Icon.Source }

$App = @{ state = ''; step = 1; lang = $lang; url = ''; codeSent = $false; badCode = $false; reason = ''; run = $null; last = '' }

function Word($k) { $T.words.$k.($App.lang) }
function Show-Or($el, $on) { $el.Visibility = if ($on) { 'Visible' } else { 'Collapsed' } }

function Set-Logo($name) {
    $ui.Logo.Children.Clear()
    Show-Or $ui.Logo ([bool]$name)
    if (-not $name) { return }
    $box = New-Object Windows.Controls.Canvas
    $size = if ($name -eq 'google') { 48 } else { 24 }
    $box.Width = $size; $box.Height = $size
    foreach ($p in $T.logos.$name) {
        $path = New-Object Windows.Shapes.Path
        $path.Data = [Windows.Media.Geometry]::Parse($p[1])
        # On the accent button the Claude mark goes in the button's own color.
        $color = if ($name -eq 'claude') { $C.on_accent } else { $p[0] }
        $path.Fill = [Windows.Media.BrushConverter]::new().ConvertFromString($color)
        [void]$box.Children.Add($path)
    }
    $view = New-Object Windows.Controls.Viewbox
    $view.Width = 20; $view.Height = 20; $view.Child = $box
    [void]$ui.Logo.Children.Add($view)
}

function Show-State($name, $bad = '') {
    $spec = $T.states.$name
    $App.state = $name
    $l = $App.lang
    $what = @('Ubuntu', 'Claude Code', 'Scroll Builder')[$App.step - 1]
    $text = "$($spec.text.$l)".Replace('{what}', $what).Replace('{n}', "$($App.step)").Replace('{where}', (Word 'start_menu')).Replace('{who}', $who)
    if ($name -eq 'error') { $text = $text.Replace('{reason}', $T.reasons.($App.reason).$l) }
    $ui.Title.Text = $spec.title.$l
    $ui.Body.Text = $text
    Show-Or $ui.Body ([bool]$text)
    Show-Or $ui.Bar ([bool]$spec.bar)
    if ($spec.bar) {
        $ui.Done.Width = 360 * ($App.step - 1) / 3
        $ui.Moving.Width = 40
        $ui.Moving.Margin = New-Object Windows.Thickness((360 * ($App.step - 1) / 3), 0, 0, 0)
        $ui.Moving.BeginAnimation([Windows.UIElement]::OpacityProperty, $null)
        if ([Windows.SystemParameters]::ClientAreaAnimation -and -not $Demo) {
            $a = New-Object Windows.Media.Animation.DoubleAnimation(0.15, 0.7, (New-Object Windows.Duration([TimeSpan]::FromSeconds(1))))
            $a.AutoReverse = $true
            $a.RepeatBehavior = [Windows.Media.Animation.RepeatBehavior]::Forever
            $ui.Moving.BeginAnimation([Windows.UIElement]::OpacityProperty, $a)
        }
    }
    Show-Or $ui.Spin ([bool]$spec.spin)
    $fields = @($spec.fields)
    Show-Or $ui.Field1 ($fields -contains 'code' -or $fields -contains 'user')
    Show-Or $ui.Label2 ($fields -contains 'password')
    Show-Or $ui.Field2 ($fields -contains 'password')
    if ($fields -contains 'code') { $ui.Field1.Text = ''; [Windows.Automation.AutomationProperties]::SetName($ui.Field1, (Word 'code')) }
    if ($fields -contains 'user') {
        $ui.Field1.Text = ''
        [Windows.Automation.AutomationProperties]::SetName($ui.Field1, (Word 'user'))
        $ui.Label2.Text = Word 'password'
        [Windows.Automation.AutomationProperties]::SetName($ui.Field2, (Word 'password'))
        $ui.Field2.Clear()
    }
    $ui.Field1.ToolTip = if ($fields -contains 'code') { Word 'code' } elseif ($fields -contains 'user') { Word 'user' } else { $null }
    $ui.Bad.Text = $bad
    Show-Or $ui.Bad ([bool]$bad)
    Show-Or $ui.Main ([bool]$spec.button)
    $ui.MainText.Text = $spec.button.$l
    $style = $win.Resources['Primary']
    $ui.Main.Style = $style
    if ($spec.outline) {
        $conv = [Windows.Media.BrushConverter]::new()
        $ui.Main.Background = $conv.ConvertFromString($C.panel)
        $ui.Main.Foreground = $conv.ConvertFromString($C.text)
        $ui.Main.BorderBrush = $conv.ConvertFromString($C.line)
    } else {
        $ui.Main.ClearValue([Windows.Controls.Control]::BackgroundProperty)
        $ui.Main.ClearValue([Windows.Controls.Control]::ForegroundProperty)
        $ui.Main.ClearValue([Windows.Controls.Control]::BorderBrushProperty)
    }
    Set-Logo $spec.logo
    foreach ($pair in @(@($ui.Link1, $spec.link), @($ui.Link2, $spec.link2))) {
        Show-Or $pair[0] ([bool]$pair[1])
        $pair[0].Content = $pair[1].$l
    }
    if ($fields.Count -and $fields[0]) { [void]$ui.Field1.Focus() } elseif ($spec.button) { [void]$ui.Main.Focus() }
    if (-not $Demo -and [Windows.SystemParameters]::ClientAreaAnimation) {
        $fade = New-Object Windows.Media.Animation.DoubleAnimation(0.2, 1, (New-Object Windows.Duration([TimeSpan]::FromMilliseconds(240))))
        $ui.Root.BeginAnimation([Windows.UIElement]::OpacityProperty, $fade)
    }
}

function Write-Log($line) { try { [IO.File]::AppendAllText($logFile, "$line`r`n", $utf8) } catch { } }

function Fail($reason) {
    $net = $true
    try { [void][Net.Dns]::GetHostEntry('claude.ai') } catch { $net = $false }
    $App.reason = if (-not $net) { 'offline' } elseif ($T.reasons.$reason) { $reason } else { 'other' }
    Write-Log "error: $reason"
    Show-State 'error'
}

# Runs a program with no window. Its lines and its end arrive through the timer below, so the window
# never freezes. $feed is written to its input, which stays open only with -Talk.
function Start-Run([string]$file, [string]$arguments, [scriptblock]$onExit, [string]$feed = '', [switch]$Talk, [scriptblock]$onLine = $null) {
    $i = New-Object Diagnostics.ProcessStartInfo($file, $arguments)
    $i.UseShellExecute = $false
    $i.CreateNoWindow = $true
    $i.RedirectStandardInput = $true
    $i.RedirectStandardOutput = $true
    $i.StandardOutputEncoding = $utf8
    $p = [Diagnostics.Process]::Start($i)
    $App.run = @{ p = $p; next = $p.StandardOutput.ReadLineAsync(); onLine = $onLine; onExit = $onExit; out = New-Object Collections.ArrayList }
    if ($feed) { Send-Raw ($feed -replace "`r", '') }
    if (-not $Talk) { $p.StandardInput.Close() }
}

function Send-Raw([string]$text) {
    if (-not $App.run -or $App.run.p.HasExited) { return }
    $bytes = $utf8.GetBytes($text)
    try {
        $App.run.p.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
        $App.run.p.StandardInput.BaseStream.Flush()
    } catch { Write-Log "input closed: $_" }
}
function Send($line) { Send-Raw "$line`n" }

$timer = New-Object Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromMilliseconds(150)
$timer.Add_Tick({
    try {
        if ($App.admin) {
            if (-not $App.admin.HasExited) { return }
            $App.admin = $null
            Check-Ubuntu
            return
        }
        $r = $App.run
        if (-not $r) { return }
        while ($r.next -and $r.next.IsCompleted) {
            $line = $r.next.Result
            if ($null -eq $line) { $r.next = $null; break }
            $r.next = $r.p.StandardOutput.ReadLineAsync()
            [void]$r.out.Add($line)
            if ($r.onLine) { & $r.onLine $line }
            if ($App.run -ne $r) { return }   # that line started another process
        }
        if (-not $r.next -and $r.p.HasExited) {
            if ($App.run -eq $r) { $App.run = $null }
            & $r.onExit $r.p.ExitCode $r.out
        }
    } catch {
        Write-Log "$_"
        $App.run = $null
        Fail 'other'
    }
})

# The name of the installed Ubuntu ("Ubuntu", "Ubuntu-24.04"...), or nothing.
function Get-Ubuntu($lines) {
    $lines | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^Ubuntu' } | Sort-Object | Select-Object -First 1
}

function Start-Setup {
    $App.step = 1; $App.codeSent = $false; $App.url = ''
    Show-State 'wait'
    Start-Run 'wsl.exe' '-l -q' {
        param($exit, $out)
        $App.distro = if ($exit -eq 0) { Get-Ubuntu $out } else { $null }
        if ($App.distro) { Prepare-Ubuntu } else { Install-Ubuntu }
    }
}

function Install-Ubuntu {
    Show-State 'permission'
    # Let the window paint before Windows takes over the screen with its question.
    [void]$win.Dispatcher.BeginInvoke([Windows.Threading.DispatcherPriority]::ApplicationIdle, [Action] {
        try {
            $App.admin = Start-Process wsl.exe -ArgumentList '--install', '-d', 'Ubuntu', '--no-launch' -Verb RunAs -WindowStyle Hidden -PassThru
            Show-State 'wait'
        } catch {
            Write-Log "permission: $_"
            Show-State 'denied'
        }
    })
}

function Check-Ubuntu {
    Start-Run 'wsl.exe' '-l -q' {
        param($exit, $out)
        $App.distro = if ($exit -eq 0) { Get-Ubuntu $out } else { $null }
        if ($App.distro) { Prepare-Ubuntu; return }
        # Some versions only download it: registering it is the distribution's own program.
        if (Get-Command ubuntu.exe -ErrorAction SilentlyContinue) {
            Start-Run 'ubuntu.exe' 'install --root' {
                param($exit, $out)
                if ($exit -eq 0) { $App.distro = 'Ubuntu'; Prepare-Ubuntu } else { Need-Restart }
            }
        } else { Need-Restart }
    }
}

function Need-Restart {
    # Continue by itself after the restart.
    Set-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce' 'ScrollBuilderSetup' "conhost.exe --headless $self"
    Show-State 'reboot'
}

# A new Ubuntu has only root. Its own first run would ask for a user in a console: it is made here,
# without password (nothing in the setup needs sudo; `wsl -u root` is there for whoever does).
function Prepare-Ubuntu {
    $name = ($env:USERNAME.ToLower() -replace '[^a-z0-9]', '')
    if ($name -notmatch '^[a-z]') { $name = "u$name" }
    if ($name.Length -gt 30) { $name = $name.Substring(0, 30) }
    if ($name -in 'root', 'u') { $name = 'scroll' }
    $script = @"
set -e
def=`$(sed -n '/^\[user\]/,/^\[/s/^default *= *//p' /etc/wsl.conf 2>/dev/null | head -n 1)
first=`$(getent passwd 1000 | cut -d: -f1)
if [ -z "`$def" ] && [ -z "`$first" ]; then
  id $name >/dev/null 2>&1 || useradd -m -s /bin/bash -G sudo $name
  grep -q '^\[boot\]' /etc/wsl.conf 2>/dev/null || printf '[boot]\nsystemd=true\n' >> /etc/wsl.conf
  printf '\n[user]\ndefault=$name\n' >> /etc/wsl.conf
  loginctl enable-linger $name >/dev/null 2>&1 || true
  echo new-user
fi
command -v git >/dev/null && command -v curl >/dev/null || { apt-get -qq update; DEBIAN_FRONTEND=noninteractive apt-get -qq install -y git curl; } >/dev/null
"@
    Start-Run 'wsl.exe' "-d $($App.distro) -u root --exec sh -s" -feed "$script`n" -onExit {
        param($exit, $out)
        if ($exit -ne 0) {
            # Not even root answers: Windows still has to restart to finish installing Linux.
            Start-Run 'wsl.exe' "-d $($App.distro) -u root --exec true" {
                param($exit, $out)
                if ($exit -ne 0) { Need-Restart } else { Fail 'ubuntu' }
            }
            return
        }
        if ($out -contains 'new-user') {
            # The default user is read when the distribution starts again.
            Start-Run 'wsl.exe' "--terminate $($App.distro)" { Copy-Files }
        } else { Copy-Files }
    }
}

function Copy-Files {
    $from = ($here -replace '\\', '/') -replace "'", "'\''"   # a Windows user called O'Brien
    # tr: files that travelled through Windows may carry CRLF, which sh does not accept.
    $script = "set -e`nd=`$(wslpath -a '$from')`nmkdir -p ~/.cache/scrollbuilder`nfor f in setup.sh install.sh; do tr -d '\r' < `"`$d/`$f`" > ~/.cache/scrollbuilder/`$f; done`n"
    Start-Run 'wsl.exe' "-d $($App.distro) --exec sh -s" -feed $script -onExit {
        param($exit, $out)
        if ($exit -ne 0) { Fail 'ubuntu'; return }
        Run-Guided
    }
}

function Run-Guided {
    $App.step = 2
    Show-State 'wait'
    $App.finished = $false
    # --exec, not --: with -- a first shell replaces variables before bash sees them.
    $cmd = 'SCROLLBUILDER_UI=1 exec sh ~/.cache/scrollbuilder/setup.sh ~/.cache/scrollbuilder 2>&1'
    Start-Run 'wsl.exe' "-d $($App.distro) --exec bash -lc `"$cmd`"" -Talk -onLine { param($line) Read-Guided $line } -onExit {
        param($exit, $out)
        if (-not $App.finished) { Fail 'other' }
    }
}

# One line of setup.sh. Lines with @ say where it is; the rest goes to the log.
function Read-Guided($line) {
    if ($line -match '^@url (https://\S+)') { $App.url = $Matches[1]; Start-Process $App.url; return }
    Write-Log $line
    if ($line -match '(https://\S+)' -and $App.state -in 'signin', 'browser', 'code') { $App.url = $Matches[1] }
    switch -Regex ($line) {
        '^@step claude' { $App.step = 2; Show-State 'wait' }
        '^@step signin' { $App.step = 2; Show-State 'signin' $(if ($App.badCode) { Word 'bad_code' } else { '' }); $App.badCode = $false }
        '^@step app' { $App.step = 3; Show-State 'wait' }
        '^@step account' {
            if ($App.state -ne 'password') { Show-State 'account' $(if ($App.failedGoogle) { Word 'google_failed' } else { '' }) }
            $App.failedGoogle = $false
        }
        '^@google-failed' { if ($App.state -eq 'google') { $App.failedGoogle = $true } }
        '^@done (http://127\.0\.0\.1:\d+)' {
            $script:url = $Matches[1]
            try { [IO.File]::WriteAllText($urlFile, $url, $utf8) } catch { Write-Log "$_" }
            $App.finished = $true
            Show-State 'done'
        }
        '^@error (.+)$' {
            $App.finished = $true
            $why = $Matches[1]
            if ($App.codeSent -and $why -eq 'You are not signed in to Claude.') {
                $App.badCode = $true
                $App.restart = $true
            } else { Fail $why }
        }
    }
    if ($App.restart) { $App.restart = $false; $App.codeSent = $false; $App.run = $null; Run-Guided }
}

$ui.Main.Add_Click({
    switch ($App.state) {
        'denied' { Install-Ubuntu }
        'reboot' { shutdown.exe /r /t 0 }   # without /f: open programs can still ask to save
        'signin' { Send 'go'; Show-State 'browser' }
        'code' {
            if ($ui.Field1.Text.Trim()) { $App.codeSent = $true; Send $ui.Field1.Text.Trim(); $ui.Field1.Text = ''; Show-State 'wait' }
        }
        'account' { $App.url = ''; Send 'google'; Show-State 'google' }
        'password' {
            $user = $ui.Field1.Text.Trim()
            if (-not $user) { $ui.Bad.Text = Word 'need_user'; Show-Or $ui.Bad $true }
            elseif ($ui.Field2.Password.Length -lt 12) { $ui.Bad.Text = Word 'short_password'; Show-Or $ui.Bad $true }
            else {
                Send 'password'; Send $user; Send $ui.Field2.Password
                $ui.Field2.Clear()
                $App.step = 3
                Show-State 'wait'
            }
        }
        'done' { Start-Process "$url/#cuenta"; $win.Close() }   # #cuenta: signs in by itself with a linked account
        'error' { Start-Setup }
    }
})
$ui.Link1.Add_Click({
    switch ($App.state) {
        'reboot' { $win.Close() }
        { $_ -in 'browser', 'google' } { if ($App.url) { Start-Process $App.url } }
        'code' { Show-State 'browser' }
        'account' { Show-State 'password' }
        'password' { Show-State 'account' }
        'error' {
            $w = New-Object Windows.Window
            $w.Title = 'Scroll Builder'; $w.Width = 640; $w.Height = 420; $w.Owner = $win
            $box = New-Object Windows.Controls.TextBox
            $box.IsReadOnly = $true; $box.VerticalScrollBarVisibility = 'Auto'; $box.TextWrapping = 'Wrap'
            try { $box.Text = [IO.File]::ReadAllText($logFile) } catch { }
            $copy = New-Object Windows.Controls.Button
            $copy.Content = Word 'copy'; $copy.Height = 32
            $copy.Add_Click({ [Windows.Clipboard]::SetText($box.Text) }.GetNewClosure())
            $dock = New-Object Windows.Controls.DockPanel
            [Windows.Controls.DockPanel]::SetDock($copy, 'Bottom')
            [void]$dock.Children.Add($copy); [void]$dock.Children.Add($box)
            $w.Content = $dock
            [void]$w.ShowDialog()
        }
    }
})
$ui.Link2.Add_Click({
    switch ($App.state) {
        'browser' { Show-State 'code' }
        'google' { Send 'cancel'; Show-State 'password' }
        'account' { Start-Process 'https://app.scrollbuilder.dev/privacidad' }
    }
})

if ($Demo) {
    New-Item -ItemType Directory -Force $Demo | Out-Null
    $Demo = (Resolve-Path $Demo).Path
    $win.ShowActivated = $false
    $win.Show()
    foreach ($l in 'es', 'en') {
        $App.lang = $l; $App.step = 2; $App.reason = 'offline'
        foreach ($name in ($T.states | Get-Member -MemberType NoteProperty).Name) {
            Show-State $name
            $win.UpdateLayout()
            [void]$win.Dispatcher.Invoke([Action] { }, [Windows.Threading.DispatcherPriority]::Render)
            $bmp = New-Object Windows.Media.Imaging.RenderTargetBitmap(440, 520, 96, 96, [Windows.Media.PixelFormats]::Pbgra32)
            $bmp.Render($ui.Root)
            $enc = New-Object Windows.Media.Imaging.PngBitmapEncoder
            $enc.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bmp))
            $out = [IO.File]::Create((Join-Path $Demo "$l-$name.png"))
            $enc.Save($out); $out.Close()
        }
    }
    $win.Close()
    exit
}

$win.Add_ContentRendered({ if (-not $App.state) { $timer.Start(); Start-Setup } })
$win.Add_Closed({
    $timer.Stop()
    if ($App.run -and -not $App.run.p.HasExited) { try { $App.run.p.Kill() } catch { } }
})
[void]$win.ShowDialog()
