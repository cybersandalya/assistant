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
    [switch]$NoBrowser
)

# 'Continue', а не 'Stop': в Windows PowerShell 5.1 перенаправление stderr
# у внешних команд при 'Stop' превращается в исключение. Ошибки проверяем сами.
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$Root = $PSScriptRoot
$Backend = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$VenvPy = Join-Path $Backend '.venv\Scripts\python.exe'

# --- настройки: дефолты, поверх них .env ---------------------------------
$cfg = @{
    CHAT_MODEL       = 'qwen3.5:2b'
    EMBED_MODEL      = 'nomic-embed-text'
    GATEWAY_PORT     = '8080'
    OLLAMA_CONTAINER = 'ollama'
    DB_CONTAINER     = 'pgvector'
    DB_USER          = 'raguser'
    DB_NAME          = 'ragdb'
}
$envFile = Join-Path $Root '.env'
if (Test-Path $envFile) {
    foreach ($line in Get-Content $envFile -Encoding UTF8) {
        $t = $line.Trim()
        if ($t -and -not $t.StartsWith('#') -and $t -match '^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
            $cfg[$Matches[1]] = $Matches[2].Trim().Trim('"').Trim("'")
        }
    }
}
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
        Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2 | Out-Null
        return $true
    } catch {
        return $false
    }
}

function Wait-Url($url, $seconds) {
    for ($i = 0; $i -lt $seconds; $i++) {
        if (Test-Url $url) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

Set-Location $Root
Write-Host ''
Write-Host '  Ассистент: запуск' -ForegroundColor White

# --- 1. Docker и контейнеры -------------------------------------------------
Step '1. Docker'
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Fail 'Docker не установлен. Поставьте Docker Desktop: https://www.docker.com/products/docker-desktop/'
}
docker version --format '{{.Server.Version}}' 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Fail 'Docker не запущен. Откройте Docker Desktop, дождитесь загрузки и запустите скрипт снова.'
}
Ok 'Docker работает'

foreach ($name in @($cfg.OLLAMA_CONTAINER, $cfg.DB_CONTAINER)) {
    $running = docker inspect -f '{{.State.Running}}' $name 2>$null
    if ($LASTEXITCODE -ne 0) {
        Fail "Контейнер $name не найден. Создайте его командами из README, раздел «Первый запуск»."
    }
    if ($running -eq 'true') {
        Ok "контейнер $name уже работает"
    } else {
        docker start $name | Out-Null
        Ok "контейнер $name запущен"
    }
}

Info 'жду Ollama'
if (-not (Wait-Url 'http://localhost:11434/api/tags' 60)) {
    Fail 'Ollama не ответила за минуту. Проверьте: docker logs ollama'
}
Ok 'Ollama отвечает'

Info 'жду PostgreSQL'
$dbReady = $false
for ($i = 0; $i -lt 60; $i++) {
    docker exec $cfg.DB_CONTAINER pg_isready -U $cfg.DB_USER -d $cfg.DB_NAME 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { $dbReady = $true; break }
    Start-Sleep -Seconds 1
}
if (-not $dbReady) { Fail 'PostgreSQL не ответил за минуту. Проверьте: docker logs pgvector' }
Ok 'PostgreSQL отвечает'

# --- 2. Модели Ollama -------------------------------------------------------
Step '2. Модели'
$installed = (docker exec $cfg.OLLAMA_CONTAINER ollama list 2>$null) -join "`n"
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

# --- 6. Шлюз и интерфейс ------------------------------------------------------
Step '6. Запуск'
$started = @()

if (Test-Url "http://127.0.0.1:$Port/api/health") {
    Ok "шлюз уже работает на :$Port"
} else {
    Info "запускаю шлюз на :$Port"
    $gateway = Start-Process -FilePath $VenvPy `
        -ArgumentList @('-m', 'uvicorn', 'server:app', '--host', '127.0.0.1', '--port', $Port) `
        -WorkingDirectory $Backend -NoNewWindow -PassThru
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
            -WorkingDirectory $Frontend -NoNewWindow -PassThru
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

try {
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
    Write-Host '  Остановлено.' -ForegroundColor DarkGray
}
