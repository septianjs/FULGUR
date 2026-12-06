$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $PSScriptRoot
$BinDir = Join-Path $RootDir "src-tauri\binaries"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null

Push-Location $PSScriptRoot
try {
    python -m PyInstaller `
        --onefile `
        --noconsole `
        --name "engine-x86_64-pc-windows-msvc" `
        --distpath $BinDir `
        main.py
    Write-Host "Sidecar berhasil dikemas ke $BinDir\engine-x86_64-pc-windows-msvc.exe"
}
finally {
    Pop-Location
}
