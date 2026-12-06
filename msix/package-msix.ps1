param(
    [string]$IdentityName = "FulgurTeam.FulgurAssistant",
    [string]$Publisher = "CN=FulgurTeam",
    [string]$PublisherDisplayName = "Fulgur Desktop Team",
    [string]$CertThumbprint = ""
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $PSScriptRoot
$StageDir = Join-Path $PSScriptRoot "dist-stage"
$OutMsix = Join-Path $PSScriptRoot "Fulgur_0.1.0.0_x64.msix"

# 1. Build Python Sidecar (.exe)
& (Join-Path $RootDir "sidecar\build_sidecar.ps1")

# 2. Build Tauri Release Binary
Push-Location $RootDir
try {
    npm run tauri build -- --no-bundle
}
finally {
    Pop-Location
}

$TauriExe = Join-Path $RootDir "src-tauri\target\release\fulgur.exe"
$SidecarExe = Join-Path $RootDir "src-tauri\binaries\engine-x86_64-pc-windows-msvc.exe"

if (-not (Test-Path $TauriExe)) {
    throw "Executable Tauri belum ditemukan: $TauriExe"
}

# 3. Siapkan staging folder MSIX
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $StageDir
New-Item -ItemType Directory -Force -Path $StageDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "binaries") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "Assets") | Out-Null

Copy-Item $TauriExe (Join-Path $StageDir "fulgur.exe")
Copy-Item $SidecarExe (Join-Path $StageDir "binaries\engine.exe")
Copy-Item (Join-Path $PSScriptRoot "Assets\*") (Join-Path $StageDir "Assets\")

$ManifestContent = Get-Content (Join-Path $PSScriptRoot "AppxManifest.xml.template") -Raw
$ManifestContent = $ManifestContent.Replace("__STORE_IDENTITY_NAME__", $IdentityName)
$ManifestContent = $ManifestContent.Replace("__STORE_PUBLISHER__", $Publisher)
$ManifestContent = $ManifestContent.Replace("__PUBLISHER_DISPLAY_NAME__", $PublisherDisplayName)
Set-Content -Path (Join-Path $StageDir "AppxManifest.xml") -Value $ManifestContent -Encoding UTF8

# 4. Kemas dengan MakeAppx.exe (Windows 10/11 SDK)
$MakeAppx = Get-ChildItem "C:\Program Files (x86)\Windows Kits\10\bin\*\x64\MakeAppx.exe" -ErrorAction SilentlyContinue |
    Sort-Object FullName -Descending |
    Select-Object -First 1

if (-not $MakeAppx) {
    throw "MakeAppx.exe tidak ditemukan. Pasang Windows 10/11 SDK terlebih dahulu."
}

& $MakeAppx.FullName pack /d $StageDir /p $OutMsix /o

# 5. Opsional tanda tangani untuk sideload lokal (Microsoft Store menandatangani ulang saat publikasi)
if ($CertThumbprint) {
    $SignTool = Get-ChildItem "C:\Program Files (x86)\Windows Kits\10\bin\*\x64\SignTool.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending |
        Select-Object -First 1
    if ($SignTool) {
        & $SignTool.FullName sign /fd SHA256 /sha1 $CertThumbprint $OutMsix
    }
}

Write-Host "Paket MSIX siap di: $OutMsix"
