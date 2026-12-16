<# Одноразовая установка голосовых сервисов. Веса работают локально после скачивания. #>
$ErrorActionPreference = 'Stop'
$taskRoot = $PSScriptRoot
$gatewayPython = Join-Path $taskRoot 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $gatewayPython)) {
    throw 'Сначала запустите start.bat для подготовки окружения шлюза.'
}
$taskUv = Join-Path $taskRoot 'backend\.venv\Scripts\uv.exe'
if (-not (Test-Path $taskUv)) {
    & $gatewayPython -m pip install uv
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить uv' }
}
& $taskUv python install 3.12
if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить Python 3.12' }
& $taskUv venv --python 3.12 --allow-existing (Join-Path $taskRoot 'whisper\.venv')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать окружение Whisper' }
$whisperPython = Join-Path $taskRoot 'whisper\.venv\Scripts\python.exe'
& $taskUv pip install --python $whisperPython -r (Join-Path $taskRoot 'whisper\requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить Whisper' }
& $taskUv sync --locked --project (Join-Path $taskRoot 'f5-tts') --python 3.12
if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить F5-TTS' }
& $whisperPython (Join-Path $taskRoot 'whisper\prepare_models.py')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось скачать модели' }
Write-Host 'Готово. Проверьте ffmpeg в PATH и запустите start.bat.' -ForegroundColor Green
