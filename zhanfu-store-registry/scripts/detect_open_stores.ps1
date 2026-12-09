$ErrorActionPreference = 'Stop'

Add-Type @'
using System;
using System.Text;
using System.Runtime.InteropServices;

public static class ZhanFuWindowReader
{
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")]
    public static extern bool EnumWindows(EnumWindowsProc callback, IntPtr lParam);

    [DllImport("user32.dll")]
    public static extern bool IsWindowVisible(IntPtr hWnd);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int count);

    [DllImport("user32.dll")]
    public static extern int GetWindowTextLength(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);
}
'@

$browserProcesses = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.Name -ieq 'zhanfubrowser.exe' -and
            $_.CommandLine -match '--browser_id=(\d+)'
        }
)

$processIndex = @{}
foreach ($processInfo in $browserProcesses) {
    $browserId = [regex]::Match($processInfo.CommandLine, '--browser_id=(\d+)').Groups[1].Value
    if ($browserId) {
        $processIndex[[uint32]$processInfo.ProcessId] = $browserId
    }
}

$detected = [System.Collections.Generic.List[object]]::new()
$callback = [ZhanFuWindowReader+EnumWindowsProc] {
    param([IntPtr]$windowHandle, [IntPtr]$lParam)

    if (-not [ZhanFuWindowReader]::IsWindowVisible($windowHandle)) {
        return $true
    }

    [uint32]$processId = 0
    [void][ZhanFuWindowReader]::GetWindowThreadProcessId($windowHandle, [ref]$processId)
    if (-not $processIndex.ContainsKey($processId)) {
        return $true
    }

    $titleLength = [ZhanFuWindowReader]::GetWindowTextLength($windowHandle)
    if ($titleLength -le 0) {
        return $true
    }

    $titleBuffer = [Text.StringBuilder]::new($titleLength + 1)
    [void][ZhanFuWindowReader]::GetWindowText($windowHandle, $titleBuffer, $titleBuffer.Capacity)
    $environmentName = $titleBuffer.ToString().Trim()
    if (-not $environmentName) {
        return $true
    }

    # Exclude browser-owned transient windows such as translation prompts and
    # extension-install notices. ZhanFu environments use a country/platform prefix.
    if ($environmentName -notmatch '^[A-Z]{2}-(SP|TK|LZD)-') {
        return $true
    }

    $platform = switch -Regex ($environmentName) {
        '-TK-广告$' { 'TikTok Ads'; break }
        '-SP-'  { 'Shopee'; break }
        '-TK-'  { 'TikTok Shop'; break }
        '-LZD-' { 'Lazada'; break }
        default { 'Unknown' }
    }

    $detected.Add([pscustomobject]@{
        environment_name = $environmentName
        environment_id   = [string]$processIndex[$processId]
        platform         = $platform
    })

    return $true
}

[void][ZhanFuWindowReader]::EnumWindows($callback, [IntPtr]::Zero)

$uniqueStores = @(
    $detected |
        Sort-Object environment_name, environment_id -Unique
)

ConvertTo-Json -InputObject $uniqueStores -Depth 4
