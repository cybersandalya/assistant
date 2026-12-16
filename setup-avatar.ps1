$ErrorActionPreference = 'Stop'
$taskRoot = $PSScriptRoot
$taskUv = Join-Path $taskRoot 'backend\.venv\Scripts\uv.exe'
if (-not (Test-Path $taskUv)) { throw 'Сначала запустите setup-voice.ps1.' }
$repo = Join-Path $taskRoot 'wav2lip'
$revision = 'ebe4687d9ecc5a1e255793d149e2738f9f927d09'
if (-not (Test-Path (Join-Path $repo 'inference.py'))) {
    git clone https://github.com/justinjohn0306/Wav2Lip.git $repo
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось скачать Wav2Lip' }
    git -C $repo checkout $revision
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось выбрать версию Wav2Lip' }
}
& $taskUv venv --python 3.12 --allow-existing (Join-Path $repo '.venv')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать окружение Wav2Lip' }
$python = Join-Path $repo '.venv\Scripts\python.exe'
& $taskUv pip install --python $python 'torch==2.5.1' 'torchvision==0.20.1' --index-url https://download.pytorch.org/whl/cpu
if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить CPU PyTorch' }
& $taskUv pip install --python $python 'numpy==1.26.4' 'librosa==0.10.2.post1' 'opencv-python-headless==4.10.0.84' scipy tqdm 'batch-face @ git+https://github.com/elliottzheng/batch-face.git@99dadbf808a4ccba3f0244a19adf0db2406eb42e'
if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить зависимости Wav2Lip' }
New-Item -ItemType Directory -Force (Join-Path $repo 'checkpoints') | Out-Null
foreach ($name in @('wav2lip.pth', 'mobilenet.pth')) {
    $target = Join-Path $repo "checkpoints\$name"
    if (-not (Test-Path $target)) {
        $partial = "$target.download"
        curl.exe -L --fail --retry 2 -o $partial "https://github.com/justinjohn0306/Wav2Lip/releases/download/models/$name"
        if ($LASTEXITCODE -ne 0) { throw "Не удалось скачать $name" }
        Move-Item -LiteralPath $partial -Destination $target
    }
}
New-Item -ItemType Directory -Force (Join-Path $taskRoot 'avatar') | Out-Null
Write-Host 'Wav2Lip готов. Добавьте лицо в avatar и перезапустите шлюз.'
