param(
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]*$')]
    [string]$Name = 'Jarvis',
    [string]$PythonPath = '.venv\Scripts\python.exe',
    [string]$GazePythonPath = '.venv-eyetrax\Scripts\python.exe'
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$python = if ([System.IO.Path]::IsPathRooted($PythonPath)) { $PythonPath } else { Join-Path $PSScriptRoot $PythonPath }
$gazePython = if ([System.IO.Path]::IsPathRooted($GazePythonPath)) { $GazePythonPath } else { Join-Path $PSScriptRoot $GazePythonPath }
$output = Join-Path (Join-Path $PSScriptRoot 'dist') $Name
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Create the Python environment and install requirements-build.txt first.'
}
if (-not (Test-Path -LiteralPath $gazePython -PathType Leaf)) {
    throw 'Create the Python 3.12 EyeTrax environment and install requirements-eyetrax.txt first.'
}
if (Test-Path -LiteralPath $output) {
    throw "Output already exists: $output. Move or remove that specific folder before rebuilding."
}
foreach ($required in @('runtime\ollama\ollama.exe', 'models\vosk-model-small-en-us-0.15',
                         'models\faster-whisper-small.en\model.bin', 'models\faster-whisper-small.en\config.json',
                         'models\faster-whisper-small.en\tokenizer.json', 'models\faster-whisper-small.en\vocabulary.txt',
                         'models\kokoro\kokoro-v1.0.onnx', 'models\kokoro\voices-v1.0.bin', 'models\face_landmarker.task',
                         'models\ollama\manifests\registry.ollama.ai\library\qwen2.5\3b')) {
    if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot $required))) {
        throw "Required local runtime or model not found: $required"
    }
}
$example = Get-Content -LiteralPath 'config.example.json' -Raw | ConvertFrom-Json
if ($example.ollama_model -ne 'qwen2.5:3b' -or
    $example.speech_model -ne 'models/vosk-model-small-en-us-0.15') {
    throw 'The portable build expects the default Qwen 2.5 3B and Vosk English models.'
}
$manifestPath = 'models\ollama\manifests\registry.ollama.ai\library\qwen2.5\3b'
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
$digests = @($manifest.config.digest) + @($manifest.layers | ForEach-Object { $_.digest })
foreach ($digest in $digests) {
    if ($digest -notmatch '^sha256:([a-f0-9]{64})$' -or
        -not (Test-Path -LiteralPath (Join-Path 'models\ollama\blobs' ("sha256-" + $Matches[1])) -PathType Leaf)) {
        throw "The local model manifest refers to an invalid or missing blob: $digest"
    }
}

& $python -m PyInstaller --noconfirm --windowed --name $Name --distpath dist --workpath build\work `
    --specpath build --collect-all vosk --collect-all kokoro_onnx --collect-all espeakng_loader `
    --collect-all phonemizer --collect-all faster_whisper --collect-all ctranslate2 `
    jarvis_entry.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE." }

New-Item -ItemType Directory -Path (Join-Path $output 'models') | Out-Null
New-Item -ItemType Directory -Path (Join-Path $output 'runtime') | Out-Null
& $gazePython -m PyInstaller --noconfirm --console --name eyetrax --distpath (Join-Path $output 'runtime') `
    --workpath build\eyetrax-work --specpath build --collect-all mediapipe --hidden-import eyetrax.gaze eyetrax_worker.py
if ($LASTEXITCODE -ne 0) { throw "EyeTrax PyInstaller failed with exit code $LASTEXITCODE." }
Copy-Item -LiteralPath 'models\vosk-model-small-en-us-0.15' -Destination (Join-Path $output 'models') -Recurse
Copy-Item -LiteralPath 'models\faster-whisper-small.en' -Destination (Join-Path $output 'models') -Recurse
Copy-Item -LiteralPath 'models\kokoro' -Destination (Join-Path $output 'models') -Recurse
Copy-Item -LiteralPath 'models\face_landmarker.task' -Destination (Join-Path $output 'models')
$modelDir = Join-Path $output 'models\ollama'
$manifestDir = Join-Path $modelDir 'manifests\registry.ollama.ai\library\qwen2.5'
$blobsDir = Join-Path $modelDir 'blobs'
New-Item -ItemType Directory -Path $manifestDir, $blobsDir -Force | Out-Null
Copy-Item -LiteralPath $manifestPath -Destination $manifestDir
foreach ($digest in $digests | Select-Object -Unique) {
    $blob = 'sha256-' + $digest.Substring(7)
    Copy-Item -LiteralPath (Join-Path 'models\ollama\blobs' $blob) -Destination $blobsDir
}
Copy-Item -LiteralPath 'runtime\ollama' -Destination (Join-Path $output 'runtime') -Recurse
Copy-Item -LiteralPath 'config.example.json','README.md' -Destination $output
Copy-Item -LiteralPath 'licenses' -Destination $output -Recurse
& $python build_licenses.py (Join-Path $output 'licenses\python-packages')
if ($LASTEXITCODE -ne 0) { throw "Copying dependency notices failed with exit code $LASTEXITCODE." }
& $gazePython build_licenses.py (Join-Path $output 'licenses\eyetrax-packages')
if ($LASTEXITCODE -ne 0) { throw "Copying EyeTrax dependency notices failed with exit code $LASTEXITCODE." }

$license = @($manifest.layers | Where-Object { $_.mediaType -eq 'application/vnd.ollama.image.license' })
if ($license.Count -ne 1 -or $license[0].digest -notmatch '^sha256:([a-f0-9]{64})$') {
    throw 'Could not identify the bundled model license.'
}
Copy-Item -LiteralPath (Join-Path 'models\ollama\blobs' ("sha256-" + $Matches[1])) `
    -Destination (Join-Path $output 'QWEN-MODEL-LICENSE.txt')
Write-Host "Portable application created: $output"
