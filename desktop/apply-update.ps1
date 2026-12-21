$ErrorActionPreference = 'Stop'
# Single hand-off engine shared by in-app updates (updater.spawn_apply) and local
# deploys (updater.run_handoff): back up old EXE, replace, launch, verify the
# ready marker, then commit or roll back and relaunch the old version.
$source = $env:WB_UPDATE_SOURCE
$target = $env:WB_UPDATE_TARGET
$oldPath = if ($env:WB_UPDATE_OLD) { $env:WB_UPDATE_OLD } else { $target }
$sameFile = ($oldPath -eq $target)
$inPlace = $false
if ((Test-Path -LiteralPath $source -PathType Leaf) -and (Test-Path -LiteralPath $target -PathType Leaf)) {
    try { $inPlace = ((Resolve-Path -LiteralPath $source).Path -ieq (Resolve-Path -LiteralPath $target).Path) } catch { $inPlace = $false }
}
$backup = "$oldPath.previous"
$oldSha = "$oldPath.sha256"
$oldShaBackup = "$oldSha.previous"
$targetSha = "$target.sha256"
$shaSource = $env:WB_UPDATE_SHA_SOURCE
$sourceDir = if ($source) { Split-Path -Parent $source } else { '' }
$targetDir = Split-Path -Parent $target
$internalDir = Join-Path $targetDir '_internal'
$internalPrev = Join-Path $targetDir '_internal.previous'
$stagedInternal = if ($sourceDir) { Join-Path $sourceDir '_internal' } else { '' }
# Flat install: exe + one shared _internal directly in the install dir. The
# next release is staged in _update; after the old client exits we swap
# _internal atomically instead of keeping a folder per version.
$bundleSwap = [bool]($sourceDir -and ($sourceDir -ne $targetDir) -and
    (Test-Path -LiteralPath $stagedInternal -PathType Container))
$hadInternalSwapped = $false
$taskLog = $env:WB_UPDATE_LOG
$verify = $env:WB_UPDATE_VERIFY
$resultFile = $env:WB_UPDATE_RESULT
$waitSeconds = 90
if ($env:WB_UPDATE_TIMEOUT) {
    try { $waitSeconds = [double]$env:WB_UPDATE_TIMEOUT } catch { $waitSeconds = 90 }
}
$clientArgs = @()
if ($env:WB_UPDATE_ARGS) {
    try {
        # PS 5.1 returns an empty JSON array as one empty object; unroll it
        # before counting so "[]" never becomes an empty Start-Process argument.
        $parsedArgs = $env:WB_UPDATE_ARGS | ConvertFrom-Json
        if ($null -ne $parsedArgs) {
            $clientArgs = @($parsedArgs | ForEach-Object { [string]$_ } | Where-Object { $_ -ne '' })
        }
    } catch { $clientArgs = @() }
}

function Write-Result([string]$status, [string]$errorText = '', $extra = $null) {
    if (-not $resultFile) { return }
    $payload = @{ status = $status; time = (Get-Date).ToUniversalTime().ToString('o') }
    if ($errorText) { $payload.error = $errorText }
    if ($extra) { foreach ($key in $extra.Keys) { $payload[$key] = $extra[$key] } }
    try {
        $encoding = New-Object System.Text.UTF8Encoding($false)
        [IO.File]::WriteAllText($resultFile, ($payload | ConvertTo-Json -Compress), $encoding)
    } catch { }
}

function Write-Log([string]$line) {
    try {
        $encoding = New-Object System.Text.UTF8Encoding($false)
        [IO.File]::AppendAllText($taskLog, "$(Get-Date -Format o) $line`n", $encoding)
    } catch { }
}

function Write-Utf8([string]$path, [string]$text, [bool]$bom = $false) {
    [IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($bom)))
}

function Get-ArgumentLine {
    if ($clientArgs.Count -le 0) { return '' }
    $quoted = @($clientArgs | ForEach-Object {
        $value = [string]$_
        if ($value -match '[\s"]') { '"' + ($value -replace '"', '\"') + '"' } else { $value }
    })
    return ($quoted -join ' ')
}

function Start-ClientDirect([string]$path, [string]$verifyFile) {
    $env:PYINSTALLER_RESET_ENVIRONMENT = '1'
    if ($verifyFile) { $env:WB_UPDATE_VERIFY = $verifyFile }
    else { Remove-Item Env:WB_UPDATE_VERIFY -ErrorAction SilentlyContinue }
    $params = @{
        FilePath = $path
        WorkingDirectory = (Split-Path -Parent $path)
        PassThru = $true
    }
    $argumentLine = Get-ArgumentLine
    if ($argumentLine) { $params.ArgumentList = $argumentLine }
    $proc = Start-Process @params
    return [int]$proc.Id
}

function Start-Client([string]$path, [string]$verifyFile = '') {
    $workDir = Split-Path -Parent $path
    if ($path -match '\.exe$') {
        try {
            $line = '"' + $path + '"'
            $argLine = Get-ArgumentLine
            if ($argLine) { $line += ' ' + $argLine }
            if ($verifyFile) { $line += ' --update-verify "' + $verifyFile + '"' }
            $direct = ([wmiclass]'Win32_Process').Create($line, $workDir, $null)
            if ($direct -and $direct.ReturnValue -eq 0 -and $direct.ProcessId -gt 0) {
                return [int]$direct.ProcessId
            }
            Write-Log "WMI 直启返回 $($direct.ReturnValue)，改用中转启动"
        } catch {
            Write-Log "WMI 直启不可用，改用中转启动：$($_.Exception.Message)"
        }
    }
    if (-not $workDir) { $workDir = $env:TEMP }
    $dir = if ($verify) { Split-Path -Parent $verify } else { $env:TEMP }
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    $launcher = Join-Path $dir 'launch-client.ps1'
    $launcherSource = @'
param([string]$ConfigPath)
$ErrorActionPreference = 'Stop'
$cfg = [IO.File]::ReadAllText($ConfigPath, [Text.Encoding]::UTF8) | ConvertFrom-Json
try {
    foreach ($item in $cfg.env.PSObject.Properties) {
        [Environment]::SetEnvironmentVariable($item.Name, [string]$item.Value, 'Process')
    }
    Remove-Item Env:WB_UPDATE_VERIFY -ErrorAction SilentlyContinue
    $env:PYINSTALLER_RESET_ENVIRONMENT = '1'
    if ($cfg.verify) { $env:WB_UPDATE_VERIFY = [string]$cfg.verify }
    $params = @{
        FilePath = [string]$cfg.exe
        WorkingDirectory = [string]$cfg.workdir
        PassThru = $true
    }
    if ($cfg.arguments) { $params.ArgumentList = [string]$cfg.arguments }
    $child = Start-Process @params
    [IO.File]::WriteAllText([string]$cfg.pidfile, [string]$child.Id)
} catch {
    try { [IO.File]::WriteAllText([string]$cfg.pidfile, 'ERR ' + $_.Exception.Message) } catch { }
    exit 1
}
'@
    Write-Utf8 -path $launcher -text $launcherSource -bom $true
    $stamp = [Guid]::NewGuid().ToString('N')
    $config = Join-Path $dir "launch-$stamp.json"
    $pidFile = Join-Path $dir "launch-$stamp.pid"
    $environment = @{}
    Get-ChildItem Env: | ForEach-Object {
        $key = $_.Name
        if ($key -match '^[A-Za-z_][A-Za-z0-9_()]*$' -and $key -notmatch '^(WB_UPDATE_|PYINSTALLER_|_PYI|_MEIPASS)') {
            $environment[$key] = [string]$_.Value
        }
    }
    $payload = @{
        exe = $path
        workdir = $workDir
        verify = $verifyFile
        arguments = (Get-ArgumentLine)
        pidfile = $pidFile
        env = $environment
    }
    # Spawn through WMI so the restarted client belongs to the desktop session,
    # not to the updating process's job/console (which dies when that exits).
    try {
        Write-Utf8 -path $config -text ($payload | ConvertTo-Json -Compress -Depth 4) -bom $false
        $commandLine = 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
            $launcher + '" -ConfigPath "' + $config + '"'
        $created = ([wmiclass]'Win32_Process').Create($commandLine, $workDir, $null)
        if ($created.ReturnValue -ne 0) { throw "WMI 返回 $($created.ReturnValue)" }
    } catch {
        Remove-Item -LiteralPath $config -Force -ErrorAction SilentlyContinue
        Write-Log "独立启动不可用，回退为普通启动：$($_.Exception.Message)"
        return Start-ClientDirect $path $verifyFile
    }
    try {
        $deadline = (Get-Date).AddSeconds(60)
        while (-not (Test-Path -LiteralPath $pidFile) -and (Get-Date) -lt $deadline) {
            Start-Sleep -Milliseconds 100
        }
        if (-not (Test-Path -LiteralPath $pidFile)) {
            # Slow antivirus/PowerShell startup can delay the PID file; accept a ready marker.
            if ($verifyFile -and (Test-Path -LiteralPath $verifyFile)) {
                try {
                    $marker = Get-Content -LiteralPath $verifyFile -Raw | ConvertFrom-Json
                    if ($marker -and $marker.pid) { return [int]$marker.pid }
                } catch { }
            }
            throw '启动客户端超时：未取得新进程号'
        }
        $text = ''
        for ($i = 0; $i -lt 10; $i++) {
            try { $text = [IO.File]::ReadAllText($pidFile, [Text.Encoding]::UTF8).Trim() } catch { $text = '' }
            if ($text) { break }
            Start-Sleep -Milliseconds 100
        }
        if (-not $text) { throw '启动客户端失败：进程号文件为空' }
        if ($text.StartsWith('ERR ')) { throw ('启动客户端失败：' + $text.Substring(4)) }
        $childId = 0
        if (-not [int]::TryParse($text, [ref]$childId) -or $childId -le 0) {
            throw "启动客户端失败：无效进程号 $text"
        }
        return $childId
    } finally {
        Remove-Item -LiteralPath $config, $pidFile -Force -ErrorAction SilentlyContinue
    }
}

function Test-ProcessAlive([int]$processId) {
    if ($processId -le 0) { return $false }
    return [bool](Get-Process -Id $processId -ErrorAction SilentlyContinue)
}

function Stop-Tree([int]$processId) {
    if ($processId -le 0) { return }
    try { & taskkill.exe /PID $processId /T /F 2>$null | Out-Null } catch { }
}

function Copy-WithRetry([string]$from, [string]$to) {
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try { Copy-Item -LiteralPath $from -Destination $to -Force; return $true }
        catch { Start-Sleep -Milliseconds 500 }
    }
    return $false
}

function Move-WithRetry([string]$from, [string]$to) {
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try { Move-Item -LiteralPath $from -Destination $to -Force; return $true }
        catch { Start-Sleep -Milliseconds 500 }
    }
    return $false
}

function Remove-WithRetry([string]$path) {
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if (-not (Test-Path -LiteralPath $path)) { return $true }
        try { Remove-Item -LiteralPath $path -Force; return $true }
        catch { Start-Sleep -Milliseconds 500 }
    }
    return -not (Test-Path -LiteralPath $path)
}

function Test-InstallFolder([string]$path) {
    if (-not $path) { return $false }
    return ((Split-Path -Leaf $path) -match '^WorkBuddy2API-.+-windows-x64$')
}

function Remove-TreeWithRetry([string]$path) {
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if (-not (Test-Path -LiteralPath $path)) { return $true }
        try { Remove-Item -LiteralPath $path -Recurse -Force -ErrorAction Stop; return $true }
        catch { Start-Sleep -Milliseconds 250 }
    }
    return -not (Test-Path -LiteralPath $path)
}

function Wait-Child([int]$processId, [double]$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        if ($verify -and (Test-Path -LiteralPath $verify)) {
            try {
                $raw = Get-Content -LiteralPath $verify -Raw
                if ($raw) {
                    $status = $raw | ConvertFrom-Json
                    if ($status) { return $status }
                }
            } catch { }
        }
        if ($processId -gt 0 -and -not (Test-ProcessAlive $processId)) { return $null }
        Start-Sleep -Milliseconds 100
    }
    return $null
}

$hadOld = Test-Path -LiteralPath $oldPath
$hadOldSha = $hadOld -and (Test-Path -LiteralPath $oldSha)
$replaced = $false
$newPid = 0
$oldFolder = if ($hadOld) { Split-Path -Parent $oldPath } else { '' }

try {
    $pidToWait = 0
    if ($env:WB_UPDATE_PID) { try { $pidToWait = [int]$env:WB_UPDATE_PID } catch { $pidToWait = 0 } }
    if ($pidToWait -gt 0) {
        $oldProc = Get-Process -Id $pidToWait -ErrorAction SilentlyContinue
        if ($oldProc -and -not $oldProc.WaitForExit(60000)) { throw '等待旧进程退出超时，已取消更新。' }
    }
    if ($bundleSwap) {
        if (Test-Path -LiteralPath $internalPrev) { [void](Remove-TreeWithRetry $internalPrev) }
        if (($oldPath -eq $target) -and $hadOld) {
            [void](Remove-WithRetry $backup)
            if (-not (Copy-WithRetry $oldPath $backup)) { throw '无法备份当前版本，已取消更新。' }
            if ($hadOldSha) { [void](Copy-WithRetry $oldSha $oldShaBackup) }
        }
        if (Test-Path -LiteralPath $internalDir) {
            if (-not (Move-WithRetry $internalDir $internalPrev)) { throw '无法备份当前依赖目录，已取消更新。' }
            $hadInternalSwapped = $true
        }
        if (-not (Move-WithRetry $stagedInternal $internalDir)) { throw '无法写入新版本依赖目录，已取消更新。' }
        if (-not (Copy-WithRetry $source "$target.new")) { throw '无法写入新版本文件，已保留当前版本。' }
        if (-not (Move-WithRetry "$target.new" $target)) {
            [void](Remove-WithRetry "$target.new")
            throw '无法替换 EXE，已保留当前版本。'
        }
        $replaced = $true
        if ($shaSource -and (Test-Path -LiteralPath $shaSource)) { [void](Copy-WithRetry $shaSource $targetSha) }
    } elseif (-not $inPlace) {
        if ($hadOld) {
            if (-not (Copy-WithRetry $oldPath $backup)) { throw '无法备份当前版本，已取消更新。' }
            if ($hadOldSha) { [void](Copy-WithRetry $oldSha $oldShaBackup) }
        }
        # Stage then move into place so a failed copy never destroys the installed EXE.
        if (-not (Copy-WithRetry $source "$target.new")) { throw '无法写入新版本文件，已保留当前版本。' }
        if (-not (Move-WithRetry "$target.new" $target)) {
            [void](Remove-WithRetry "$target.new")
            throw '无法替换 EXE，已保留当前版本。'
        }
        $replaced = $true
        if ($shaSource -and ($shaSource -ne $targetSha) -and (Test-Path -LiteralPath $shaSource)) {
            [void](Copy-WithRetry $shaSource $targetSha)
        }
    }
    if ($verify) { Remove-Item -LiteralPath $verify -Force -ErrorAction SilentlyContinue }
    $newPid = [int](Start-Client $target $verify)
    if ($newPid -le 0) { throw '未取得新版本进程号' }
    $state = Wait-Child $newPid $waitSeconds
    if ($state -and $state.ok -eq $true) {
        if ($bundleSwap) {
            if ($hadOld -and ($oldPath -ne $target)) {
                [void](Remove-WithRetry $oldPath)
                if ($hadOldSha) { [void](Remove-WithRetry $oldSha) }
                if ($oldFolder -and ($oldFolder -ne $targetDir) -and (Test-InstallFolder $oldFolder)) {
                    if (-not (Remove-TreeWithRetry $oldFolder)) { Write-Log '旧版本目录清理失败（可稍后手动删除）' }
                }
            }
            [void](Remove-WithRetry $backup)
            [void](Remove-WithRetry $oldShaBackup)
            if (-not (Remove-TreeWithRetry $internalPrev)) { Write-Log '旧依赖目录清理失败（可稍后手动删除）' }
            if (($sourceDir -ne $targetDir) -and ((Split-Path -Leaf $sourceDir) -eq '_update')) {
                [void](Remove-TreeWithRetry $sourceDir)
            }
        } elseif (-not $sameFile -and $hadOld) {
            $newFolder = Split-Path -Parent $target
            if ($inPlace -and (Test-InstallFolder $oldFolder) -and ($oldFolder -ne $newFolder)) {
                if (-not (Remove-TreeWithRetry $oldFolder)) { Write-Log '旧版本目录清理失败（可稍后手动删除）' }
            } else {
                [void](Remove-WithRetry $oldPath)
                if ($hadOldSha) { Remove-Item -LiteralPath $oldSha -Force -ErrorAction SilentlyContinue }
            }
        }
        Write-Result 'applied' '' @{ version = [string]$state.version; port = $state.port; pid = $newPid; app_pid = [int]$state.pid }
        Write-Log "更新成功，已重启并校验就绪（v$($state.version)）"
        exit 0
    }
    if ($state -and $state.error) { $reason = [string]$state.error }
    elseif (-not (Test-ProcessAlive $newPid)) { $reason = '新版本启动后立即退出' }
    else { $reason = '等待新版本就绪超时' }
    throw $reason
} catch {
    $message = $_.Exception.Message
    Write-Log "更新失败：$message"
    if ($replaced -or $inPlace -or $bundleSwap -or $hadInternalSwapped) {
        if ($newPid -gt 0) { Stop-Tree $newPid }
        Start-Sleep -Milliseconds 800
        if ($bundleSwap -or $hadInternalSwapped) {
            [void](Remove-WithRetry $target)
            [void](Remove-WithRetry $targetSha)
            if (Test-Path -LiteralPath $internalDir) { [void](Remove-TreeWithRetry $internalDir) }
            if ($hadInternalSwapped -and (Test-Path -LiteralPath $internalPrev)) {
                if (-not (Move-WithRetry $internalPrev $internalDir)) { Write-Log '旧依赖目录恢复失败' }
            }
            if (($oldPath -eq $target) -and $hadOld -and (Test-Path -LiteralPath $backup)) {
                [void](Remove-WithRetry $target)
                if (-not (Copy-WithRetry $backup $oldPath)) { Write-Log '旧版本文件恢复失败' }
                if ($hadOldSha) { [void](Copy-WithRetry $oldShaBackup $oldSha) }
                [void](Remove-WithRetry $backup)
                [void](Remove-WithRetry $oldShaBackup)
            }
            if (($sourceDir -ne $targetDir) -and ((Split-Path -Leaf $sourceDir) -eq '_update')) {
                [void](Remove-TreeWithRetry $sourceDir)
            }
        } elseif ($inPlace) {
            # onedir：旧目录从未改动，只清理刚解压的新版本目录
            $newFolder = Split-Path -Parent $target
            if ((Test-InstallFolder $newFolder) -and ($newFolder -ne $oldFolder)) {
                if (-not (Remove-TreeWithRetry $newFolder)) { Write-Log '新版本目录清理失败' }
            } else {
                [void](Remove-WithRetry $target)
            }
            [void](Remove-WithRetry $targetSha)
        } else {
            if (-not $sameFile) {
                [void](Remove-WithRetry $target)
                [void](Remove-WithRetry $targetSha)
            }
            if ($hadOld) {
                if (-not (Copy-WithRetry $backup $oldPath)) { Write-Log '旧版本文件恢复失败' }
                if ($hadOldSha) { [void](Copy-WithRetry $oldShaBackup $oldSha) }
                elseif ($shaSource) { [void](Remove-WithRetry $targetSha) }
            }
        }
        $oldReady = $false
        $oldDetail = ''
        if ($hadOld) {
            if ($verify) { Remove-Item -LiteralPath $verify -Force -ErrorAction SilentlyContinue }
            try {
                $oldPid = [int](Start-Client $oldPath $verify)
                $oldState = Wait-Child $oldPid $waitSeconds
                if ($oldState -and $oldState.ok -eq $true) {
                    $oldReady = $true
                    Write-Log '已恢复旧版本并自动重新启动'
                } else {
                    $oldDetail = if ($oldState -and $oldState.error) { [string]$oldState.error } else { '旧版本启动后未就绪' }
                    Write-Log "旧版本重启失败：$oldDetail"
                }
            } catch {
                $oldDetail = $_.Exception.Message
                Write-Log "旧版本重启失败：$oldDetail"
            }
        }
        Write-Result 'rolled-back' $message @{ restored = [string]$oldPath; rollback_ready = $oldReady; rollback_detail = $oldDetail }
    } else {
        Write-Result 'failed' $message
        try {
            $restartPath = if (Test-Path -LiteralPath $oldPath) { $oldPath } else { $target }
            if (Test-Path -LiteralPath $restartPath) { [void](Start-Client $restartPath) }
        } catch { }
    }
    exit 1
}
