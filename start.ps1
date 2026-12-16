<#
  Запуск ассистента под Windows. Скрипт идемпотентный: уже работающее не трогает.

    .\start.ps1             собрать фронтенд при необходимости и поднять шлюз на :8080
    .\start.ps1 -Dev        режим разработки: Vite на :5173 с горячей перезагрузкой
    .\start.ps1 -Reindex    переиндексировать базу знаний перед запуском
    .\start.ps1 -NoBrowser  не открывать браузер

  Ctrl+C останавливает только то, что поднял сам скрипт.
  Контейнеры Docker (ollama, pgvector) продолжают работать.
#>
param(
    [switch]$Dev,
    [switch]$Reindex,
    [switch]$NoBrowser,
    [switch]$TextOnly
)

# 'Continue', а не 'Stop': в Windows PowerShell 5.1 перенаправление stderr
# у внешних команд при 'Stop' превращается в исключение. Ошибки проверяем сами.
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'

$Root = $PSScriptRoot
$Backend = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$VenvPy = Join-Path $Backend '.venv\Scripts\python.exe'

# --- единая конфигурация из Python ---------------------------------------
$configPy = if (Test-Path $VenvPy) { $VenvPy } elseif (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { 'python' }
$cfg = & $configPy (Join-Path $Backend 'config.py') | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $cfg) { throw 'Не удалось прочитать backend/config.py. Проверьте установку Python.' }
$Port = $cfg.GATEWAY_PORT

# --- вывод ----------------------------------------------------------------
function Step($text) { Write-Host ''; Write-Host $text -ForegroundColor White }
function Ok($text)   { Write-Host "   ok  $text" -ForegroundColor Green }
function Info($text) { Write-Host "   ..  $text" -ForegroundColor Cyan }
function Fail($text) {
    Write-Host ''
    Write-Host "   !!  $text" -ForegroundColor Red
    Write-Host ''
    exit 1
}

function Test-Url($url) {
    try {
        $request = [System.Net.WebRequest]::Create($url)
        $request.Proxy = $null
        $request.Timeout = 2000
        $response = $request.GetResponse()
        $response.Close()
        return $true
    } catch {
        return $false
    }
}

function Test-Listener($url) {
    $uri = [Uri]$url
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $connect = $client.ConnectAsync($uri.Host, $uri.Port)
        if (-not $connect.Wait(1000)) { return $false }
        return $client.Connected
    } catch { return $false } finally { $client.Dispose() }
}

function Wait-Url($url, $seconds) {
    for ($i = 0; $i -lt $seconds; $i++) {
        if (Test-Url $url) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

function Invoke-Docker([string[]]$Arguments, [int]$TimeoutSeconds) {
    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.FileName = $dockerCommand.Source
    # Windows PowerShell 5.1 передаёт аргументы одной строкой. Экранируем
    # кавычки и обратные косые черты перед закрывающей кавычкой.
    $startInfo.Arguments = ($Arguments | ForEach-Object {
        '"' + ($_ -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
    }) -join ' '
    $startInfo.UseShellExecute = $false
    $startInfo.CreateNoWindow = $true
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true
    $startInfo.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $startInfo.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    $process = [System.Diagnostics.Process]::Start($startInfo)
    try {
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
            try { $process.Kill() } catch [System.InvalidOperationException] {}
            return @{ Code = 124; Output = ''; Error = "Docker не ответил за $TimeoutSeconds с." }
        }
        return @{ Code = $process.ExitCode; Output = $stdout.Result.Trim(); Error = $stderr.Result.Trim() }
    } finally { $process.Dispose() }
}

Set-Location $Root
Write-Host ''
Write-Host '  Ассистент: запуск' -ForegroundColor White

# --- 1. Docker и контейнеры -------------------------------------------------
Step '1. Docker'
$dockerCommand = Get-Command docker.exe -CommandType Application -ErrorAction SilentlyContinue
if (-not $dockerCommand) {
    Fail 'Docker не установлен. Поставьте Docker Desktop: https://www.docker.com/products/docker-desktop/'
}
Info 'проверяю Docker Engine, ожидание до 45 секунд'
$engineDeadline = [System.Diagnostics.Stopwatch]::StartNew()
do {
    $engine = Invoke-Docker -Arguments @('version', '--format', '{{.Server.Version}}') -TimeoutSeconds 5
    if ($engine.Code -eq 0) { break }
    Start-Sleep -Seconds 1
} while ($engineDeadline.Elapsed.TotalSeconds -lt 40)
if ($engine.Code -ne 0) {
    Fail "Docker Engine недоступен. Проверьте Docker Desktop → Troubleshoot → Restart Docker Desktop. Последняя проверка: $($engine.Error)"
}
Ok 'Docker работает'

foreach ($name in @($cfg.OLLAMA_CONTAINER, $cfg.DB_CONTAINER)) {
    $container = Invoke-Docker -Arguments @('container', 'inspect', '-f', '{{.State.Running}}', $name) -TimeoutSeconds 10
    if ($container.Code -ne 0) {
        if ($container.Error -match 'No such (object|container)') {
            Fail "Контейнер $name не найден. Создайте его командами из README, раздел «Первый запуск»."
        }
        Fail "Не удалось проверить контейнер ${name}. $($container.Error)"
    }
    if ($container.Output -eq 'true') {
        Ok "контейнер $name уже работает"
    } else {
        $startResult = Invoke-Docker -Arguments @('start', $name) -TimeoutSeconds 30
        if ($startResult.Code -ne 0) { Fail "Не удалось запустить контейнер ${name}. $($startResult.Error)" }
        Ok "контейнер $name запущен"
    }
}

Info 'жду Ollama'
if (-not (Wait-Url "$($cfg.OLLAMA_URL)/api/tags" 60)) {
    Fail 'Ollama не ответила за минуту. Проверьте: docker logs ollama'
}
Ok 'Ollama отвечает'

Info 'жду PostgreSQL'
$dbDeadline = [System.Diagnostics.Stopwatch]::StartNew()
do {
    $dbProbe = Invoke-Docker -Arguments @('exec', $cfg.DB_CONTAINER, 'pg_isready', '-U', $cfg.DB_USER, '-d', $cfg.DB_NAME) -TimeoutSeconds 5
    if ($dbProbe.Code -eq 0) { break }
    Start-Sleep -Seconds 1
} while ($dbDeadline.Elapsed.TotalSeconds -lt 55)
if ($dbProbe.Code -ne 0) { Fail "PostgreSQL не ответил. $($dbProbe.Error) $($dbProbe.Output) Проверьте: docker logs $($cfg.DB_CONTAINER)" }
Ok 'PostgreSQL отвечает'

# --- 2. Модели Ollama -------------------------------------------------------
Step '2. Модели'
$modelList = Invoke-Docker -Arguments @('exec', $cfg.OLLAMA_CONTAINER, 'ollama', 'list') -TimeoutSeconds 15
if ($modelList.Code -ne 0) { Fail "Не удалось получить список моделей Ollama. $($modelList.Error)" }
$installed = $modelList.Output
foreach ($model in @($cfg.CHAT_MODEL, $cfg.EMBED_MODEL)) {
    $pattern = [regex]::Escape($model)
    if (-not $model.Contains(':')) { $pattern += ':' }
    if ($installed -match "(?m)^$pattern") {
        Ok "$model"
    } else {
        Info "скачиваю $model"
        docker exec $cfg.OLLAMA_CONTAINER ollama pull $model
        if ($LASTEXITCODE -ne 0) { Fail "Не удалось скачать модель $model" }
        Ok "$model скачана"
    }
}

# --- 3. Python-окружение шлюза ----------------------------------------------
Step '3. Python'
if (-not (Test-Path $VenvPy)) {
    Info 'создаю окружение backend\.venv'
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -m venv (Join-Path $Backend '.venv')
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        & python -m venv (Join-Path $Backend '.venv')
    } else {
        Fail 'Python не найден. Установите Python 3.11+ с python.org, отметив «Add python.exe to PATH».'
    }
    if (-not (Test-Path $VenvPy)) { Fail 'Не удалось создать виртуальное окружение.' }
}

$requirements = Join-Path $Backend 'requirements.txt'
$marker = Join-Path $Backend '.venv\.requirements.sha256'
$hash = (Get-FileHash $requirements -Algorithm SHA256).Hash
$oldHash = ''
if (Test-Path $marker) { $oldHash = (Get-Content $marker -Raw).Trim() }
if ($hash -ne $oldHash) {
    Info 'ставлю зависимости (первый раз это пара минут)'
    & $VenvPy -m pip install --disable-pip-version-check -q -r $requirements
    if ($LASTEXITCODE -ne 0) { Fail 'Не удалось поставить зависимости Python.' }
    Set-Content -Path $marker -Value $hash -Encoding ASCII
    Ok 'зависимости установлены'
} else {
    Ok 'зависимости на месте'
}

if ($cfg.VISION_ENABLED -and -not (Test-Path $cfg.YOLO_MODEL_PATH)) {
    & $VenvPy (Join-Path $Backend 'prepare_vision.py')
    if ($LASTEXITCODE -ne 0) { Fail 'Не удалось скачать веса YOLO' }
}

# --- 4. Фронтенд --------------------------------------------------------------
Step '4. Фронтенд'
$distIndex = Join-Path $Frontend 'dist\index.html'
$needBuild = $false
if (-not $Dev) {
    if (-not (Test-Path $distIndex)) {
        $needBuild = $true
    } else {
        $builtAt = (Get-Item $distIndex).LastWriteTime
        $extra = @('index.html', 'package.json', 'vite.config.js') |
            ForEach-Object { Get-Item (Join-Path $Frontend $_) }
        $sources = @(Get-ChildItem (Join-Path $Frontend 'src') -Recurse -File) + @($extra)
        # Measure-Object -Maximum в PowerShell 5.1 не умеет даты, поэтому сортировка
        $newest = ($sources | Sort-Object LastWriteTime -Descending | Select-Object -First 1).LastWriteTime
        if ($newest -gt $builtAt) { $needBuild = $true }
    }
}

if ($Dev -or $needBuild) {
    if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
        Fail 'Нужен Node.js 20+. Установите: winget install OpenJS.NodeJS.LTS, затем перезапустите терминал.'
    }
    if (-not (Test-Path (Join-Path $Frontend 'node_modules'))) {
        Info 'ставлю зависимости фронтенда'
        Push-Location $Frontend
        if (Test-Path 'package-lock.json') { & npm.cmd ci --no-audit --no-fund } else { & npm.cmd install --no-audit --no-fund }
        $code = $LASTEXITCODE
        Pop-Location
        if ($code -ne 0) { Fail 'npm install завершился с ошибкой.' }
    }
}

if ($needBuild) {
    Info 'собираю фронтенд'
    Push-Location $Frontend
    & npm.cmd run build
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) { Fail 'Сборка фронтенда не удалась.' }
    Ok 'фронтенд собран'
} elseif (-not $Dev) {
    Ok 'сборка актуальна'
}

# --- 5. База знаний -----------------------------------------------------------
Step '5. База знаний'
Push-Location $Backend
if ($Reindex) {
    & $VenvPy indexer.py
} else {
    & $VenvPy indexer.py --if-empty
}
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { Fail 'Индексация не удалась, подробности выше.' }

# --- 6. Голос, шлюз и интерфейс ----------------------------------------------
Step '6. Запуск'
$started = @()
$logDir = Join-Path $Backend 'data\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

try {
if (-not $TextOnly -and ($cfg.WHISPER_URL -or $cfg.TTS_URL)) {
    $voicePython = Join-Path $Root 'whisper\.venv\Scripts\python.exe'
    $ttsPython = Join-Path $Root 'f5-tts\.venv\Scripts\python.exe'
    $hasVoiceSample = @(Get-ChildItem $cfg.TTS_VOICES_DIR -Filter '*.wav' -ErrorAction SilentlyContinue |
        Where-Object { Test-Path ([System.IO.Path]::ChangeExtension($_.FullName, '.txt')) }).Count -gt 0
    if (-not (Test-Path $voicePython) -or -not (Test-Path $ttsPython) -or -not $hasVoiceSample `
        -or -not (Test-Path (Join-Path $cfg.WHISPER_MODEL_PATH 'model.bin'))) {
        Info 'готовлю голосовые окружения и скачиваю модели (один раз)'
        & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root 'setup-voice.ps1')
        if ($LASTEXITCODE -ne 0) { Fail 'Подготовка голоса не удалась. Для текстового чата: start.bat -TextOnly' }
        $cfg = & $VenvPy (Join-Path $Backend 'config.py') | ConvertFrom-Json
    }
    # winget создаёт ссылки здесь; текущий терминал мог быть открыт до установки.
    $wingetLinks = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links'
    $env:PATH = "$wingetLinks;$env:PATH"
    if (-not (Get-Command $cfg.FFMPEG_BIN -ErrorAction SilentlyContinue)) {
        Fail 'Не найден ffmpeg. Установите: winget install --id Gyan.FFmpeg --exact. Или задайте FFMPEG_BIN в .env.'
    }
    $services = @(
        @{ Name='whisper'; Url=$cfg.WHISPER_URL; Health='/v1/models'; Python=$voicePython; Script='whisper\whisper_api.py' },
        @{ Name='tts'; Url=$cfg.TTS_URL; Health='/health'; Python=$ttsPython; Script='f5-tts\tts_api.py' }
    )
    foreach ($service in $services) {
        if (-not $service.Url) { continue }
        if ((Test-Url ($service.Url + $service.Health)) -or (Test-Listener $service.Url)) {
            Ok "$($service.Name) уже запущен"
            continue
        }
        Info "запускаю $($service.Name), загрузка модели может занять несколько минут"
        $process = Start-Process -FilePath $service.Python `
            -ArgumentList @(('"' + (Join-Path $Root $service.Script) + '"')) `
            -WorkingDirectory $Root -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $logDir "$($service.Name).log") `
            -RedirectStandardError (Join-Path $logDir "$($service.Name).error.log")
        $started += $process
        $ready = $false
        for ($attempt = 0; $attempt -lt 600; $attempt++) {
            if ($process.HasExited) { break }
            if (Test-Url ($service.Url + $service.Health)) { $ready = $true; break }
            Start-Sleep -Seconds 1
        }
        if (-not $ready) { Fail "$($service.Name) не поднялся. Логи: $logDir" }
        Ok "$($service.Name) готов"
    }
}

if (Test-Url "http://127.0.0.1:$Port/api/health") {
    Ok "шлюз уже работает на :$Port"
} else {
    Info "запускаю шлюз на :$Port"
    $oldVoiceEnabled = $env:VOICE_ENABLED
    if ($TextOnly) { $env:VOICE_ENABLED = '0' }
    try {
    $gateway = Start-Process -FilePath $VenvPy `
        -ArgumentList @('-m', 'uvicorn', 'server:app', '--host', '127.0.0.1', '--port', $Port) `
        -WorkingDirectory $Backend -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logDir 'gateway.log') `
        -RedirectStandardError (Join-Path $logDir 'gateway.error.log')
    } finally { $env:VOICE_ENABLED = $oldVoiceEnabled }
    $started += $gateway
    if (-not (Wait-Url "http://127.0.0.1:$Port/api/health" 40)) {
        Fail 'Шлюз не поднялся за 40 секунд, смотрите вывод выше.'
    }
    Ok 'шлюз запущен'
}

$url = "http://localhost:$Port"
if ($Dev) {
    $url = 'http://localhost:5173'
    if (Test-Url $url) {
        Ok 'Vite уже работает'
    } else {
        Info 'запускаю Vite'
        $vite = Start-Process -FilePath 'npm.cmd' -ArgumentList @('run', 'dev') `
            -WorkingDirectory $Frontend -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $logDir 'vite.log') `
            -RedirectStandardError (Join-Path $logDir 'vite.error.log')
        $started += $vite
        if (-not (Wait-Url $url 40)) { Fail 'Vite не поднялся за 40 секунд.' }
        Ok 'Vite запущен'
    }
}

Write-Host ''
if ($started.Count -eq 0) {
    Write-Host "  Всё уже запущено: $url" -ForegroundColor Green
    if (-not $NoBrowser) { Start-Process $url }
    exit 0
}

Write-Host "  Интерфейс: $url" -ForegroundColor Green
Write-Host '  Ctrl+C остановит только то, что поднял этот скрипт.' -ForegroundColor DarkGray
Write-Host '  Контейнеры Docker продолжат работать.' -ForegroundColor DarkGray
Write-Host ''
if (-not $NoBrowser) { Start-Process $url }

    while ($true) {
        Start-Sleep -Seconds 1
        $alive = @($started | Where-Object { -not $_.HasExited })
        if ($alive.Count -eq 0) {
            Write-Host '  Процессы завершились.' -ForegroundColor Yellow
            break
        }
    }
} finally {
    foreach ($p in $started) {
        if (-not $p.HasExited) { taskkill /PID $p.Id /T /F 2>$null | Out-Null }
    }
    if ($started.Count -gt 0) { Write-Host '  Остановлено.' -ForegroundColor DarkGray }
}
