# One-command installer for ComfyUI ACE Music Studio (Windows x86_64).
# Enhanced Score Roll is now built right in — no separate Score Roll install required!
# Installs:
#   1. ComfyUI ACE Music Studio (prebuilt abi3-py310 binary + built-in enhanced Score Roll, SHA-256 verified)
#   2. Optional companion ComfyUI-JanRT-Songwriter (v0.2.1) for local LLM lyric rewriting
#   3. Starter workflows into ComfyUI\user\default\workflows\

param(
    [string]$ComfyDir = $(if ($env:COMFY_DIR) { $env:COMFY_DIR } else { Join-Path $HOME "ComfyUI" }),
    [string]$Version = $(if ($env:ACE_STUDIO_VERSION) { $env:ACE_STUDIO_VERSION } else { "latest" })
)

$ErrorActionPreference = "Stop"
$Repo = "babureddy-h/ComfyUI-ACE-Music-Workflow"
$CustomNodes = Join-Path $ComfyDir "custom_nodes"
$WorkflowsDir = Join-Path $ComfyDir "user\default\workflows"

if (-not (Test-Path $CustomNodes)) {
    throw "ComfyUI custom_nodes folder not found at '$CustomNodes'. Pass -ComfyDir C:\path\to\ComfyUI."
}

Write-Host "==> Installing ComfyUI ACE Music Studio into $ComfyDir (windows-x86_64)..."

if ($Version -eq "latest") {
    $Tag = (Invoke-RestMethod "https://api.github.com/repos/$Repo/releases/latest").tag_name
} else {
    $Tag = $Version
}

$Archive = "comfyui-ace-music-studio-$Tag-windows-x86_64.zip"
$BaseUrl = "https://github.com/$Repo/releases/download/$Tag"
$TmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("ace-studio-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $TmpDir | Out-Null

try {
    $ArchivePath = Join-Path $TmpDir $Archive
    $SumsPath = Join-Path $TmpDir "SHA256SUMS.txt"
    Write-Host "==> Downloading $Archive ($Tag)..."
    Invoke-WebRequest -Uri "$BaseUrl/$Archive" -OutFile $ArchivePath
    Invoke-WebRequest -Uri "$BaseUrl/SHA256SUMS.txt" -OutFile $SumsPath

    $Line = Get-Content $SumsPath | Where-Object { $_ -match ([regex]::Escape($Archive)) } | Select-Object -First 1
    if (-not $Line) { throw "Checksum entry missing for $Archive." }
    $Expected = ($Line -split "\s+")[0].ToLower()
    $Actual = (Get-FileHash -Path $ArchivePath -Algorithm SHA256).Hash.ToLower()
    if ($Actual -ne $Expected) { throw "SHA-256 mismatch for $Archive." }
    Write-Host "==> Checksum verified."

    Expand-Archive -Path $ArchivePath -DestinationPath $TmpDir -Force
    $Extracted = Join-Path $TmpDir "comfyui-ace-music-studio-$Tag-windows-x86_64"
    $DstNode = Join-Path $CustomNodes "comfyui-ace-music-studio"

    $BakCfg = $null
    $ExistingCfg = Join-Path $DstNode "config.json"
    if (Test-Path $ExistingCfg) {
        $BakCfg = Join-Path $TmpDir "config.json.bak"
        Copy-Item $ExistingCfg $BakCfg -Force
    }
    if (Test-Path $DstNode) { Remove-Item $DstNode -Recurse -Force }
    Move-Item $Extracted $DstNode
    if ($BakCfg) { Copy-Item $BakCfg (Join-Path $DstNode "config.json") -Force }

    $SwDir = Join-Path $CustomNodes "ComfyUI-JanRT-Songwriter"
    if (-not (Test-Path $SwDir)) {
        Write-Host "==> Installing companion ComfyUI-JanRT-Songwriter (v0.2.1)..."
        git clone --branch v0.2.1 --depth 1 https://github.com/JanRTstudio/ComfyUI-JanRT-Songwriter.git $SwDir
    } else {
        Write-Host "==> ComfyUI-JanRT-Songwriter already installed."
    }

    New-Item -ItemType Directory -Path $WorkflowsDir -Force | Out-Null
    foreach ($wf in @("ace_audio_to_score_native_stream.json", "ace_audio_to_score_pipeline.json")) {
        $src = Join-Path $DstNode "workflows\$wf"
        if (Test-Path $src) {
            Copy-Item $src (Join-Path $WorkflowsDir $wf) -Force
            Write-Host "==> Installed workflow: $wf"
        }
    }

    Write-Host ""
    Write-Host "==> All done! Restart ComfyUI, press Ctrl+R, and open Workflows -> ace_audio_to_score_native_stream.json"
    Write-Host "    (Enhanced Score Roll is bundled directly — no separate Score Roll install needed.)"
} finally {
    Remove-Item $TmpDir -Recurse -Force -ErrorAction SilentlyContinue
}
