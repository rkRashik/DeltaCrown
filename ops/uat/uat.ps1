<#
 OwnLobby owner acceptance (UAT) launcher. Double-click UAT-Start.bat, UAT-Reset.bat or UAT-Stop.bat.
 Local only: a disposable database (ownlobby_uat_test on the local test Postgres), emails written to a folder,
 no production data, nothing paid. Real Google sign-in and real email delivery are not part of this.
#>
param([ValidateSet('start', 'reset', 'stop')][string]$Action = 'start', [switch]$NoBrowser)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$UatDir = Join-Path $Root 'Documents\CommunityLaunch\uat'
$Port = 8765
$Log = Join-Path $UatDir 'server.log'
New-Item -ItemType Directory -Force $UatDir | Out-Null
Set-Location $Root

function Stop-Uat {
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}

function Ensure-Database {
    docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'Starting Docker Desktop (this takes a minute)...'
        $exe = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
        if (-not (Test-Path $exe)) { throw 'Docker Desktop is not installed. Install it, then run this again.' }
        Start-Process $exe
        for ($i = 0; $i -lt 90; $i++) { Start-Sleep 3; docker info *> $null; if ($LASTEXITCODE -eq 0) { break } }
        if ($LASTEXITCODE -ne 0) { throw 'Docker did not start in time. Open Docker Desktop, wait until it is running, then retry.' }
    }
    docker compose -f ops/docker-compose.test.yml up -d | Out-Null
    for ($i = 0; $i -lt 40; $i++) {
        docker exec deltacrown_test_db pg_isready -U dcadmin *> $null
        if ($LASTEXITCODE -eq 0) { break }
        Start-Sleep 2
    }
    $exists = docker exec deltacrown_test_db psql -U dcadmin -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='ownlobby_uat_test'"
    if (-not $exists) { docker exec deltacrown_test_db createdb -U dcadmin ownlobby_uat_test | Out-Null }
}

function Set-UatEnvironment {
    $keyFile = Join-Path $UatDir 'access_key.txt'
    if (-not (Test-Path $keyFile)) {
        $chars = 'abcdefghjkmnpqrstuvwxyz23456789'.ToCharArray()
        (-join (1..8 | ForEach-Object { $chars | Get-Random })) | Set-Content -NoNewline $keyFile
    }
    $script:Key = (Get-Content $keyFile -Raw).Trim()
    $lan = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } | Select-Object -First 1
    $script:Lan = if ($lan) { $lan.IPv4Address.IPAddress } else { 'localhost' }
    $env:DATABASE_URL_TEST = 'postgresql://dcadmin:dcpass123@127.0.0.1:5433/ownlobby_uat_test'
    $env:UAT_ACCESS_KEY = $script:Key
    $env:UAT_PHONE_URL = "http://$($script:Lan):$Port"
    $env:GOOGLE_CLIENT_ID = 'uat-placeholder-client'
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8'
}

function Find-Python {
    # The project's own virtual environment first; a bare `python` on PATH usually lacks the dependencies.
    $needs = 'dotenv', 'django', 'psycopg2', 'channels', 'daphne', 'dj_database_url'
    $candidates = @((Join-Path $Root '.venv\Scripts\python.exe'), (Join-Path $Root 'venv\Scripts\python.exe'))
    $onPath = Get-Command python -ErrorAction SilentlyContinue
    if ($onPath) { $candidates += $onPath.Source }
    $report = @()
    foreach ($c in $candidates) {
        if (-not (Test-Path $c)) { continue }
        $missing = & $c -c "import importlib.util,sys; m=[x for x in $(('[' + (($needs | ForEach-Object { "'$_'" }) -join ',') + ']')) if importlib.util.find_spec(x) is None]; print(','.join(m)); sys.exit(1 if m else 0)"
        if ($LASTEXITCODE -eq 0) { return $c }
        $report += "  $c is missing: $missing"
    }
    throw ("No Python with the project's dependencies was found.`n" + ($report -join "`n") + "`nFix: in the project folder run  python -m venv .venv  then  .venv\Scripts\pip install -r requirements.txt")
}

function Run-Manage([string[]]$Rest) {
    & $script:Py manage.py @Rest --settings=deltacrown.settings_uat
    if ($LASTEXITCODE -ne 0) { throw "manage.py $($Rest -join ' ') failed" }
}

function Start-Server {
    Stop-Uat
    Start-Process -WindowStyle Minimized -FilePath $script:Py -RedirectStandardOutput $Log -RedirectStandardError "$Log.err" `
        -ArgumentList @('manage.py', 'runserver', "0.0.0.0:$Port", '--settings=deltacrown.settings_uat', '--noreload', '--insecure')
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep 1
        if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { return }
    }
    throw "The server did not start. See $Log.err"
}

function Find-Browser {
    $paths = @(
        "$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
        "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
        "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe")
    $paths | Where-Object { Test-Path $_ } | Select-Object -First 1
}

function Open-Profiles {
    $browser = Find-Browser
    if (-not $browser) { Write-Host 'No Chrome or Edge found. Open http://localhost:8765/__uat__/ yourself.'; return }
    $base = "http://uat:$($script:Key)@localhost:$Port"
    $sessions = @(@{ Name = 'organizer'; Url = "$base/__uat__/as/organizer/?next=/__uat__/" })
    1..8 | ForEach-Object { $sessions += @{ Name = "player$_"; Url = "$base/__uat__/join/uat-solo-cup/" } }
    $n = 0
    foreach ($s in $sessions) {
        $profile = Join-Path $UatDir "profiles\$($s.Name)"
        New-Item -ItemType Directory -Force $profile | Out-Null
        $x = 30 + ($n % 3) * 460; $y = 30 + [math]::Floor($n / 3) * 120
        Start-Process $browser -ArgumentList @("--user-data-dir=`"$profile`"", '--no-first-run', '--no-default-browser-check',
            "--window-position=$x,$y", '--window-size=430,820', "--new-window", $s.Url)
        $n++; Start-Sleep -Milliseconds 700
    }
}

switch ($Action) {
    'stop' { Stop-Uat; Write-Host 'UAT server stopped.'; break }
    default {
        Write-Host 'OwnLobby UAT: preparing the private rehearsal (local only)...'
        Stop-Uat
        $script:Py = Find-Python
        Write-Host "Using Python: $script:Py"
        Ensure-Database
        Set-UatEnvironment
        if ($Action -eq 'reset') {
            Remove-Item -Recurse -Force (Join-Path $UatDir 'profiles') -ErrorAction SilentlyContinue
        }
        Run-Manage @('migrate', '--noinput', '-v', '0')
        $seedArgs = @('seed_uat')
        if ($Action -eq 'reset') { $seedArgs += '--reset' }
        Run-Manage $seedArgs
        Start-Server
        Write-Host ''
        Write-Host '  UAT is running.' -ForegroundColor Green
        Write-Host "  Laptop console : http://localhost:$Port/__uat__/"
        Write-Host "  Phone console  : http://$($script:Lan):$Port/__uat__/   (same Wi-Fi; allow Windows Firewall 'Private' if asked)"
        Write-Host "  Access key     : $($script:Key)   (any user name)"
        Write-Host "  Guide + logins : $UatDir"
        Write-Host ''
        if (-not $NoBrowser) { Open-Profiles; Write-Host 'Opened the organizer and eight player windows.' }
        Write-Host 'Close this window any time; run UAT-Stop to stop the server.'
    }
}
