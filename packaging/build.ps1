param(
    [string]$Python = "",
    [string]$Dist = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not $Python) {
    $Python = if ($env:EVERYTOKEN_BUILD_PYTHON) { $env:EVERYTOKEN_BUILD_PYTHON } else { "python" }
}
if (-not $Dist) {
    $Dist = Join-Path $root "release"
}
$work = Join-Path $root "build"

Push-Location $root
try {
    # PyInstaller logs to stderr. Windows PowerShell can turn that into a
    # terminating NativeCommandError under ErrorActionPreference=Stop; capture
    # the real exit code instead and relay the log after it finishes.
    $oldPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $buildOutput = & $Python -m PyInstaller --noconfirm --clean --distpath $Dist --workpath $work "$PSScriptRoot\EveryTokenSidecarGUI.spec" 2>&1
    $buildCode = $LASTEXITCODE
    $ErrorActionPreference = $oldPreference
    $buildOutput | ForEach-Object { Write-Host $_ }
    if ($buildCode -ne 0) { throw "PyInstaller failed with exit code $buildCode" }
    $folder = Join-Path $Dist "EveryTokenSidecarGUI"
    Copy-Item -LiteralPath "$root\LICENSE" -Destination $folder -Force
    Copy-Item -LiteralPath "$root\THIRD_PARTY_NOTICES.md" -Destination $folder -Force
    Copy-Item -LiteralPath "$root\README.md" -Destination (Join-Path $folder "README.md") -Force
    Copy-Item -LiteralPath "$root\PRIVACY.md" -Destination $folder -Force
    Copy-Item -LiteralPath "$root\SECURITY.md" -Destination $folder -Force
    Copy-Item -LiteralPath "$root\licenses" -Destination (Join-Path $folder "licenses") -Recurse -Force
    Copy-Item -LiteralPath "$root\docs" -Destination (Join-Path $folder "docs") -Recurse -Force
    Write-Host "Built: $(Join-Path $folder 'EveryTokenSidecarGUI.exe')"
} finally {
    Pop-Location
}
