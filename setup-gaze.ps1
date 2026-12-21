$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$path = Join-Path $PSScriptRoot 'models\face_landmarker.task'
$sha256 = '64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff'
New-Item -ItemType Directory -Path (Split-Path $path) -Force | Out-Null
if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
    $download = "$path.download"
    if (Test-Path -LiteralPath $download) {
        throw "Remove the incomplete download before retrying: $download"
    }
    try {
        & curl.exe --fail --location --retry 2 --output $download 'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task'
        if ($LASTEXITCODE -ne 0) { throw "Face landmarker download failed with exit code $LASTEXITCODE." }
        if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $sha256) {
            throw 'Face landmarker checksum mismatch.'
        }
        Move-Item -LiteralPath $download -Destination $path
    } finally {
        if (Test-Path -LiteralPath $download -PathType Leaf) { Remove-Item -LiteralPath $download }
    }
}
if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $sha256) {
    throw "Existing face landmarker has an unexpected checksum: $path"
}
Write-Host "Face landmarker is ready: $path"

$source = Join-Path $PSScriptRoot 'models\eyegestures-4.0.0-source.zip'
$sourceSha256 = 'cb2f4bae31db6b9a2f6ea40613f374c966ea309f1a1621f06136c0c8a06ba4c6'
if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
    $download = "$source.download"
    if (Test-Path -LiteralPath $download) { throw "Remove the incomplete download before retrying: $download" }
    try {
        & curl.exe --fail --location --retry 2 --output $download 'https://codeload.github.com/NativeSensors/EyeGestures/zip/f2bd3cfc3cef41f0d9f4193bc6b44d884caf064e'
        if ($LASTEXITCODE -ne 0) { throw "EyeGestures source download failed with exit code $LASTEXITCODE." }
        if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $sourceSha256) {
            throw 'EyeGestures source checksum mismatch.'
        }
        Move-Item -LiteralPath $download -Destination $source
    } finally {
        if (Test-Path -LiteralPath $download -PathType Leaf) { Remove-Item -LiteralPath $download }
    }
}
if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ne $sourceSha256) {
    throw "Existing EyeGestures source has an unexpected checksum: $source"
}
Write-Host "EyeGestures source is ready: $source"
