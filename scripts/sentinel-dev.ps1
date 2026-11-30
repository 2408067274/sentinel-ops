param(
    [ValidateSet("start", "stop", "restart", "status")]
    [string]$Action = "start",
    [switch]$InstallFrontend,
    [switch]$OpenBrowser,
    [switch]$SkipDocker,
    [switch]$StopDocker
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$AgentDir = Join-Path $Root "agent-service"
$FrontendDir = Join-Path $Root "frontend"
$PythonExe = Join-Path $AgentDir ".venv\Scripts\python.exe"
$ViteCli = Join-Path $FrontendDir "node_modules\vite\bin\vite.js"

$RunDir = Join-Path $Root "logs\dev"
if (-not (Test-Path $RunDir)) {
    New-Item -ItemType Directory -Path $RunDir -Force | Out-Null
}

$BackendPort = 38000
$FrontendPort = 35173
$BackendUrl = "http://127.0.0.1:$BackendPort/health"
$FrontendUrl = "http://127.0.0.1:$FrontendPort"

$BackendPidFile = Join-Path $RunDir "backend.pid"
$FrontendPidFile = Join-Path $RunDir "frontend.pid"
$BackendOutLog = Join-Path $RunDir "backend.out.log"
$BackendErrLog = Join-Path $RunDir "backend.err.log"
$FrontendOutLog = Join-Path $RunDir "frontend.out.log"
$FrontendErrLog = Join-Path $RunDir "frontend.err.log"
$WslPidFile = Join-Path $RunDir "wsl-keepalive.pid"

$InfraPorts = @(
    @{ Name = "Postgres"; Port = 35432 },
    @{ Name = "Redis"; Port = 36379 },
    @{ Name = "OrderService"; Port = 38081 },
    @{ Name = "Prometheus"; Port = 39090 }
)

function Resolve-NodePaths {
    $nodePath = $null
    $npmPath = $null

    if ($env:SENTINEL_NODE_DIR) {
        $envNode = Join-Path $env:SENTINEL_NODE_DIR "node.exe"
        $envNpm = Join-Path $env:SENTINEL_NODE_DIR "npm.cmd"
        if (Test-Path $envNode) {
            $nodePath = $envNode
        }
        if (Test-Path $envNpm) {
            $npmPath = $envNpm
        }
    }

    if (-not $nodePath) {
        $nodeCmd = Get-Command node -ErrorAction SilentlyContinue
        if ($nodeCmd) {
            $nodePath = $nodeCmd.Source
        }
    }

    if (-not $npmPath) {
        $npmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
        if ($npmCmd) {
            $npmPath = $npmCmd.Source
        }
    }

    foreach ($fallbackDir in @("C:\Program Files\nodejs", "D:\SoftWare\NodeJs")) {
        if (-not $nodePath) {
            $cand = Join-Path $fallbackDir "node.exe"
            if (Test-Path $cand) { $nodePath = $cand }
        }
        if (-not $npmPath) {
            $candNpm = Join-Path $fallbackDir "npm.cmd"
            if (Test-Path $candNpm) { $npmPath = $candNpm }
        }
    }

    if (-not $nodePath) {
        throw "Node.js executable (node.exe) not found. Set SENTINEL_NODE_DIR or add Node.js to PATH."
    }

    $nodeDir = Split-Path -Parent $nodePath
    if ($env:PATH -notlike "*$nodeDir*") {
        $env:PATH = "$nodeDir;" + $env:PATH
    }

    return @{
        NodeExe = $nodePath
        NpmCmd = $npmPath
    }
}

function Test-TcpPort([string]$HostName, [int]$Port, [int]$TimeoutMs = 800) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($HostName, $Port, $null, $null)
        $connected = $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if (-not $connected) {
            return $false
        }
        $client.EndConnect($iar)
        return $true
    } catch {
        return $false
    } finally {
        $client.Dispose()
    }
}

function Convert-ToWslPath([string]$WinPath) {
    $resolved = (Resolve-Path $WinPath).Path
    if ($resolved -match '^([A-Za-z]):\\(.*)$') {
        $drive = $matches[1].ToLower()
        $rest = $matches[2] -replace '\\', '/'
        return "/mnt/$drive/$rest"
    }
    return ($resolved -replace '\\', '/')
}

function Ensure-WslKeepalive([string]$Distro) {
    if (Test-Path $WslPidFile) {
        $raw = (Get-Content $WslPidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        $parsedPid = 0
        if ($raw -and [int]::TryParse($raw.Trim(), [ref]$parsedPid) -and $parsedPid -gt 0) {
            if (Get-Process -Id $parsedPid -ErrorAction SilentlyContinue) {
                return
            }
        }
    }
    Write-Host "[Infra] Starting background WSL keepalive for $Distro..."
    $proc = Start-Process -FilePath "wsl.exe" `
        -ArgumentList @("-d", $Distro, "--", "sh", "-c", "while true; do sleep 3600; done") `
        -WindowStyle Hidden `
        -PassThru
    Set-Content -Path $WslPidFile -Value $proc.Id -Encoding Ascii
}

function Invoke-DockerCompose([string[]]$ComposeArgs) {
    $useNativeDocker = $false
    $dockerCmd = Get-Command docker -ErrorAction SilentlyContinue
    if ($dockerCmd) {
        try {
            $null = & docker info 2>$null
            if ($LASTEXITCODE -eq 0) {
                $useNativeDocker = $true
            }
        } catch {
        }
    }

    if ($useNativeDocker) {
        Push-Location $Root
        try {
            & docker compose @ComposeArgs
            if ($LASTEXITCODE -ne 0) {
                throw "docker compose $($ComposeArgs -join ' ') failed with exit code $LASTEXITCODE"
            }
        } finally {
            Pop-Location
        }
        return
    }

    $wslCmd = Get-Command wsl -ErrorAction SilentlyContinue
    if (-not $wslCmd) {
        throw "Neither Docker CLI nor WSL was found to run docker compose."
    }

    $distro = if ($env:SENTINEL_WSL_DISTRO) { $env:SENTINEL_WSL_DISTRO } else { "Ubuntu-24.04" }
    if ($ComposeArgs.Count -gt 0 -and $ComposeArgs[0] -eq "up") {
        Ensure-WslKeepalive -Distro $distro
    }
    $wslRoot = Convert-ToWslPath -WinPath $Root
    $argStr = $ComposeArgs -join " "
    $bashCmd = "cd '$wslRoot' && docker compose $argStr"
    & wsl -d $distro -- bash -lc $bashCmd
    if ($LASTEXITCODE -ne 0) {
        throw "WSL ($distro) docker compose $argStr failed with exit code $LASTEXITCODE"
    }
}

function Ensure-DockerInfra {
    $allReachable = $true
    foreach ($svc in $InfraPorts) {
        if (-not (Test-TcpPort -HostName "127.0.0.1" -Port $svc.Port)) {
            $allReachable = $false
            break
        }
    }

    if ($allReachable) {
        Write-Host "[Infra] Docker stack already reachable (35432/36379/38081/39090)."
        return
    }

    Write-Host "[Infra] Starting Docker lab stack (Postgres, Redis, order-service, Prometheus)..."
    Invoke-DockerCompose -ComposeArgs @("up", "-d", "--wait")

    $deadline = (Get-Date).AddSeconds(25)
    while ((Get-Date) -lt $deadline) {
        $pgOk = Test-TcpPort -HostName "127.0.0.1" -Port 35432
        $redisOk = Test-TcpPort -HostName "127.0.0.1" -Port 36379
        if ($pgOk -and $redisOk) {
            Write-Host "[Infra] Postgres (35432) and Redis (36379) are reachable."
            return
        }
        Start-Sleep -Milliseconds 500
    }

    throw "Docker stack started, but Postgres (35432) or Redis (36379) is still unreachable on 127.0.0.1."
}

function Get-ListeningPids([int]$Port) {
    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if (-not $conns) {
        return @()
    }
    return @($conns | Select-Object -ExpandProperty OwningProcess -Unique | Where-Object { $_ -gt 0 })
}

function Wait-HttpOk([string]$Url, [int]$TimeoutSec = 20) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400) {
                return $true
            }
        } catch {
        }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Stop-ServiceByPortAndPid([string]$Name, [int]$Port, [string]$PidFile) {
    $pidsToStop = New-Object System.Collections.Generic.HashSet[int]

    if (Test-Path $PidFile) {
        $raw = (Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        $parsedPid = 0
        if ($raw -and [int]::TryParse($raw.Trim(), [ref]$parsedPid) -and $parsedPid -gt 0) {
            [void]$pidsToStop.Add($parsedPid)
        }
    }

    foreach ($p in (Get-ListeningPids -Port $Port)) {
        [void]$pidsToStop.Add($p)
    }

    if ($pidsToStop.Count -eq 0) {
        Write-Host "[$Name] Not running (port $Port is free)."
    } else {
        foreach ($targetPid in $pidsToStop) {
            $proc = Get-Process -Id $targetPid -ErrorAction SilentlyContinue
            if ($proc) {
                Write-Host "[$Name] Stopping PID $targetPid ($($proc.ProcessName))..."
                Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
            }
        }
        $deadline = (Get-Date).AddSeconds(5)
        while ((Get-Date) -lt $deadline) {
            if ((Get-ListeningPids -Port $Port).Count -eq 0) {
                break
            }
            Start-Sleep -Milliseconds 250
        }
        if ((Get-ListeningPids -Port $Port).Count -gt 0) {
            Write-Warning "[$Name] Port $Port still has active listeners after stop."
        } else {
            Write-Host "[$Name] Stopped."
        }
    }

    if (Test-Path $PidFile) {
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }
}

function Start-Backend {
    if (-not (Test-Path $PythonExe)) {
        throw "Backend Python venv not found at $PythonExe"
    }
    $existing = Get-ListeningPids -Port $BackendPort
    if ($existing.Count -gt 0) {
        Write-Host "[Backend] Already running on port $BackendPort (PID: $($existing -join ', '))."
        Set-Content -Path $BackendPidFile -Value $existing[0] -Encoding Ascii
        return
    }

    Write-Host "[Backend] Starting uvicorn on http://127.0.0.1:$BackendPort ..."
    $proc = Start-Process -FilePath $PythonExe `
        -ArgumentList @("-m", "uvicorn", "sentinel_ops.api:create_app", "--factory", "--host", "127.0.0.1", "--port", "$BackendPort") `
        -WorkingDirectory $AgentDir `
        -RedirectStandardOutput $BackendOutLog `
        -RedirectStandardError $BackendErrLog `
        -WindowStyle Hidden `
        -PassThru
    Set-Content -Path $BackendPidFile -Value $proc.Id -Encoding Ascii
}

function Start-Frontend {
    $nodeInfo = Resolve-NodePaths
    if ($InstallFrontend -or -not (Test-Path $ViteCli)) {
        if (-not $nodeInfo.NpmCmd) {
            throw "npm.cmd not found; cannot install frontend dependencies."
        }
        Write-Host "[Frontend] Installing npm dependencies..."
        Push-Location $FrontendDir
        try {
            & $nodeInfo.NpmCmd install
            if ($LASTEXITCODE -ne 0) {
                throw "npm install failed with exit code $LASTEXITCODE"
            }
        } finally {
            Pop-Location
        }
    }

    $existing = Get-ListeningPids -Port $FrontendPort
    if ($existing.Count -gt 0) {
        Write-Host "[Frontend] Already running on port $FrontendPort (PID: $($existing -join ', '))."
        Set-Content -Path $FrontendPidFile -Value $existing[0] -Encoding Ascii
        return
    }

    Write-Host "[Frontend] Starting Vite dev server on http://127.0.0.1:$FrontendPort ..."
    $proc = Start-Process -FilePath $nodeInfo.NodeExe `
        -ArgumentList @($ViteCli, "--host", "127.0.0.1", "--port", "$FrontendPort") `
        -WorkingDirectory $FrontendDir `
        -RedirectStandardOutput $FrontendOutLog `
        -RedirectStandardError $FrontendErrLog `
        -WindowStyle Hidden `
        -PassThru
    Set-Content -Path $FrontendPidFile -Value $proc.Id -Encoding Ascii
}

function Start-All {
    if (-not $SkipDocker) {
        Ensure-DockerInfra
    }

    Start-Backend
    Start-Frontend

    $backendOk = Wait-HttpOk -Url $BackendUrl -TimeoutSec 35
    $frontendOk = Wait-HttpOk -Url $FrontendUrl -TimeoutSec 20

    if (-not $backendOk) {
        Write-Warning "[Backend] Health check timed out ($BackendUrl). Stopping failed process. Recent stderr:"
        Stop-ServiceByPortAndPid -Name "Backend" -Port $BackendPort -PidFile $BackendPidFile
        if (Test-Path $BackendErrLog) {
            Get-Content $BackendErrLog -Tail 25
        }
    }
    if (-not $frontendOk) {
        Write-Warning "[Frontend] Health check timed out ($FrontendUrl). Stopping failed process. Recent stderr:"
        Stop-ServiceByPortAndPid -Name "Frontend" -Port $FrontendPort -PidFile $FrontendPidFile
        if (Test-Path $FrontendErrLog) {
            Get-Content $FrontendErrLog -Tail 25
        }
    }
    if (-not ($backendOk -and $frontendOk)) {
        exit 1
    }

    $bPids = (Get-ListeningPids -Port $BackendPort) -join ", "
    $fPids = (Get-ListeningPids -Port $FrontendPort) -join ", "
    Write-Host ""
    Write-Host "SentinelOps Dev Services Ready:"
    Write-Host "  Backend : http://127.0.0.1:$BackendPort/health (PID: $bPids)"
    Write-Host "  Frontend: http://127.0.0.1:$FrontendPort (PID: $fPids)"
    Write-Host "  Logs    : $RunDir"

    if ($OpenBrowser) {
        Start-Process $FrontendUrl | Out-Null
    }
}

function Stop-All {
    Stop-ServiceByPortAndPid -Name "Frontend" -Port $FrontendPort -PidFile $FrontendPidFile
    Stop-ServiceByPortAndPid -Name "Backend" -Port $BackendPort -PidFile $BackendPidFile
    if ($StopDocker) {
        Write-Host "[Infra] Stopping Docker lab stack..."
        Invoke-DockerCompose -ComposeArgs @("down")
        if (Test-Path $WslPidFile) {
            $raw = (Get-Content $WslPidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
            $parsedPid = 0
            if ($raw -and [int]::TryParse($raw.Trim(), [ref]$parsedPid) -and $parsedPid -gt 0) {
                Stop-Process -Id $parsedPid -Force -ErrorAction SilentlyContinue
            }
            Remove-Item $WslPidFile -Force -ErrorAction SilentlyContinue
        }
    }
}

function Show-Status {
    Write-Host "SentinelOps Infrastructure Status:"
    foreach ($svc in $InfraPorts) {
        $up = Test-TcpPort -HostName "127.0.0.1" -Port $svc.Port -TimeoutMs 500
        $state = if ($up) { "REACHABLE" } else { "STOPPED" }
        Write-Host ("  {0,-12} (127.0.0.1:{1}): {2}" -f $svc.Name, $svc.Port, $state)
    }

    $bPids = Get-ListeningPids -Port $BackendPort
    $fPids = Get-ListeningPids -Port $FrontendPort
    $bHttp = Wait-HttpOk -Url $BackendUrl -TimeoutSec 2
    $fHttp = Wait-HttpOk -Url $FrontendUrl -TimeoutSec 2

    $bState = if ($bPids.Count -gt 0 -and $bHttp) { "RUNNING (healthy)" } elseif ($bPids.Count -gt 0) { "LISTENING (unhealthy)" } else { "STOPPED" }
    $fState = if ($fPids.Count -gt 0 -and $fHttp) { "RUNNING (healthy)" } elseif ($fPids.Count -gt 0) { "LISTENING (unhealthy)" } else { "STOPPED" }

    Write-Host "SentinelOps Service Status:"
    Write-Host ("  Backend      (127.0.0.1:{0}): {1} | PID: {2}" -f $BackendPort, $bState, $(if ($bPids.Count -gt 0) { $bPids -join ", " } else { "-" }))
    Write-Host ("  Frontend     (127.0.0.1:{0}): {1} | PID: {2}" -f $FrontendPort, $fState, $(if ($fPids.Count -gt 0) { $fPids -join ", " } else { "-" }))
    Write-Host "  Logs dir: $RunDir"
}

switch ($Action) {
    "start" { Start-All }
    "stop" { Stop-All }
    "restart" { Stop-All; Start-All }
    "status" { Show-Status }
}
