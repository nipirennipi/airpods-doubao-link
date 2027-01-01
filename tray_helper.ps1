param(
    [Parameter(Mandatory = $true)][int]$Port,
    [Parameter(Mandatory = $true)][int]$ParentPid,
    [Parameter(Mandatory = $true)][string]$IconPath
)

$ErrorActionPreference = "SilentlyContinue"
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

function Send-TrayCommand([string]$Command) {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $client.Connect("127.0.0.1", $Port)
        $writer = New-Object System.IO.StreamWriter($client.GetStream())
        $writer.AutoFlush = $true
        $writer.Write($Command)
        $writer.Dispose()
        $client.Dispose()
    } catch { }
}

function Promote-TrayIcon {
    # Windows 11 may initially place a newly-created NotifyIcon in the
    # overflow area.  IsPromoted=1 is the per-icon setting for showing it in
    # the visible notification area.  Match only this app's tooltip.
    try {
        $root = 'HKCU:\Control Panel\NotifyIconSettings'
        $promoted = $false
        Get-ChildItem $root -ErrorAction SilentlyContinue | ForEach-Object {
            $entry = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
            $tooltip = [string]$entry.InitialTooltip + ' ' + [string]$entry.Tooltip
            $isPowerShell = ([string]$entry.ExecutablePath -match '(?i)\\powershell(?:\.exe)?$')
            if ($entry -and $isPowerShell -and $tooltip -match '(?i)AirPods') {
                New-ItemProperty -Path $_.PSPath -Name IsPromoted -PropertyType DWord -Value 1 -Force | Out-Null
                $promoted = $true
            }
        }
        return $promoted
    } catch {
        return $false
    }
}

$notify = New-Object System.Windows.Forms.NotifyIcon
$notify.Icon = New-Object System.Drawing.Icon -ArgumentList $IconPath
$notify.Text = "AirPods Mic Link"

$menu = New-Object System.Windows.Forms.ContextMenuStrip
$showItem = $menu.Items.Add("Show window")
$exitItem = $menu.Items.Add("Exit")
$notify.ContextMenuStrip = $menu

$showItem.add_Click({ Send-TrayCommand "show" })
$exitItem.add_Click({ Send-TrayCommand "exit" })
$notify.add_MouseClick({
    param($sender, $eventArgs)
    if ($eventArgs.Button -eq [System.Windows.Forms.MouseButtons]::Left) {
        Send-TrayCommand "show"
    }
})

$watch = New-Object System.Windows.Forms.Timer
$watch.Interval = 1000
$watch.add_Tick({
    if (-not (Get-Process -Id $ParentPid)) {
        $notify.Visible = $false
        $watch.Stop()
        $notify.Dispose()
        $menu.Dispose()
        [System.Windows.Forms.Application]::ExitThread()
    }
})

$promote = New-Object System.Windows.Forms.Timer
$promote.Interval = 750
$promote.add_Tick({
    if (Promote-TrayIcon) {
        $promote.Stop()
        $promote.Dispose()
    }
})

$notify.Visible = $true
$null = Promote-TrayIcon
$promote.Start()
$watch.Start()
[System.Windows.Forms.Application]::Run()
