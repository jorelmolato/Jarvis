$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$directory = Join-Path $PSScriptRoot 'models\kokoro'
New-Item -ItemType Directory -Path $directory -Force | Out-Null
$base = 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1'
$files = @(
    @{ Name = 'kokoro-v1.0.onnx'; Sha256 = 'beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a' },
    @{ Name = 'voices-v1.0.bin'; Sha256 = 'bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d' }
)
foreach ($file in $files) {
    $path = Join-Path $directory $file.Name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        $download = "$path.download"
        if (Test-Path -LiteralPath $download) {
            throw "Remove the incomplete download before retrying: $download"
        }
        try {
            & curl.exe --fail --location --retry 2 --output $download "$base/$($file.Name)"
            if ($LASTEXITCODE -ne 0) {
                throw "Download failed for $($file.Name) with exit code $LASTEXITCODE."
            }
            if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $file.Sha256) {
                throw "Checksum mismatch for $($file.Name)."
            }
            Move-Item -LiteralPath $download -Destination $path
        } finally {
            if (Test-Path -LiteralPath $download -PathType Leaf) {
                Remove-Item -LiteralPath $download
            }
        }
    }
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $file.Sha256) {
        throw "Existing voice model has an unexpected checksum: $path"
    }
}
Write-Host "Kokoro models are ready in $directory"
