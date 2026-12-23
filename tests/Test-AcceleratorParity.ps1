#requires -Version 5.1
<#
.SYNOPSIS
Run the offline checks from reviewed, adjacent accelerator checkouts.
.DESCRIPTION
Use a standard account on Windows 11 x64. No downloads, activation or tenant calls.
Choose an approved interpreter and a short local NTFS path outside both checkouts.
#>
[CmdletBinding()]
param(
    [string] $DmaCheckout,
    [string] $WorkRoot,
    [string] $Python,
    [switch] $MeasureDashboards,
    [switch] $Rehearsal
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw 'Use the Python rehearsal command on non-Windows hosts.'
}
$root = Split-Path -Parent $PSScriptRoot
if (-not $WorkRoot) {
    $WorkRoot = Split-Path -Parent $root
}
if (-not $DmaCheckout) {
    $DmaCheckout = Join-Path (Split-Path -Parent $root) 'Data-Model-Accelerator'
}
foreach ($folder in @($WorkRoot, $DmaCheckout)) {
    if (-not $folder -or -not (Test-Path -LiteralPath $folder -PathType Container)) {
        throw 'Select the reviewed DMA checkout and an existing local work folder.'
    }
}
$launch = @()
if (-not $Python) {
    $launcher = Get-Command -Name py.exe -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($launcher) {
        $Python = $launcher.Source
    } else {
        $Python = (Get-Command -Name python.exe -CommandType Application -ErrorAction Stop |
            Select-Object -First 1).Source
    }
}
if ((Split-Path -Leaf $Python) -eq 'py.exe') {
    $launch += '-3.12'
}
$launch += @('-I', '-S', '-B', (Join-Path $PSScriptRoot 'accelerator_parity.py'),
    '--shell-version', $PSVersionTable.PSVersion.ToString(),
    '--dma-checkout', (Get-Item -LiteralPath $DmaCheckout).FullName,
    '--work-root', (Get-Item -LiteralPath $WorkRoot).FullName)
if ($MeasureDashboards) {
    $launch += '--measure-dashboards'
}
if ($Rehearsal) {
    $launch += '--rehearsal'
}
& $Python @launch
exit $LASTEXITCODE
