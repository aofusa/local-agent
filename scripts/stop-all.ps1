# Stop what scripts\start-all.ps1 started: the four console windows and their process trees
# (agent-chat-ui, LangGraph, ComfyUI, the LLM router), leftover search llama-server processes
# under tools\llama-prism, and Tor (scripts\start-tor.ps1 -Stop). Safe to run when nothing is up.
# A server that was already listening when start-all skipped it, or one started in the foreground
# in the user's own terminal, has no such window and is left running. The router still listening
# on LLM_PORT and the model process it spawned are also left running.
$ErrorActionPreference = "Stop"
if (Get-Variable -Name PSNativeCommandUseErrorActionPreference -ErrorAction SilentlyContinue) {
    $PSNativeCommandUseErrorActionPreference = $false
}
. (Join-Path $PSScriptRoot "lib\common.ps1")

function Test-CommandHasPath([string]$CommandLine, [string]$Path) {
    return [bool]$CommandLine -and ($CommandLine.IndexOf($Path, [StringComparison]::OrdinalIgnoreCase) -ge 0)
}

function Stop-ProcessTree([int]$ProcessId) {
    # taskkill /T /F is what the chat tab uses for a search llama-server (bonsai_worker.kill_pid).
    # Stop-Process on the window alone leaves uv, Python, Node and llama-server running.
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & "$env:SystemRoot\System32\taskkill.exe" /PID "$ProcessId" /T /F 2>&1 | Out-Null
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    $global:LASTEXITCODE = 0
    if ($null -eq $code) { return 0 }
    return [int]$code
}

$root = Get-RepoRoot
# Callers first, then the models they use. Names match scripts\stop-all.sh.
$targets = @(
    @{ Name = "ui"; Script = "start-ui.ps1" },
    @{ Name = "langgraph"; Script = "start-langgraph.ps1" },
    @{ Name = "comfyui"; Script = "start-comfyui.ps1" },
    @{ Name = "llm"; Script = "start-llm.ps1" }
)
$shells = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -match '^(pwsh|powershell)(\.exe)?$' -and $_.ProcessId -ne $PID -and $_.CommandLine
})

Write-Step "start-all のウィンドウ"
foreach ($target in $targets) {
    $path = Join-Path $PSScriptRoot $target.Script
    $hits = @($shells | Where-Object { Test-CommandHasPath $_.CommandLine $path })
    if (-not $hits) {
        Write-Ok "$($target.Name) は起動していません"
        continue
    }
    foreach ($hit in $hits) {
        $procId = [int]$hit.ProcessId
        $code = Stop-ProcessTree $procId
        $gone = -not (Get-Process -Id $procId -ErrorAction SilentlyContinue)
        if ($code -eq 0 -or $gone) { Write-Ok "$($target.Name) を停止しました（PID $procId）" }
        else { Write-Warn2 "$($target.Name) を停止できません（PID $procId、taskkill $code）" }
    }
}

Write-Step "検索用 llama-server"
# doctor.ps1's "no orphan llama-server": the router on LLM_PORT and its direct llama-server child
# are the in-use model, not a search worker. Limit the sweep to this repo's build.
$prism = (Join-Path $root "tools\llama-prism").TrimEnd('\') + '\'
$llmPort = [int](Get-DotEnvValue "LLM_PORT" "8080")
$router = @(Get-NetTCPConnection -State Listen -LocalPort $llmPort -ErrorAction SilentlyContinue |
    ForEach-Object { [int]$_.OwningProcess } | Select-Object -Unique)
$llama = @(Get-CimInstance Win32_Process -Filter "Name='llama-server.exe'" -ErrorAction SilentlyContinue)
$children = @($llama | Where-Object { $router -contains [int]$_.ParentProcessId } | ForEach-Object { [int]$_.ProcessId })
$keep = @($router + $children)
$orphans = @($llama | Where-Object {
    $procId = [int]$_.ProcessId
    if ($keep -contains $procId) { return $false }
    $exe = [string]$_.ExecutablePath
    $cmd = [string]$_.CommandLine
    $exe.StartsWith($prism, [StringComparison]::OrdinalIgnoreCase) -or
        ($cmd.IndexOf($prism, [StringComparison]::OrdinalIgnoreCase) -ge 0)
})
if (-not $orphans) {
    Write-Ok "残っている llama-server はありません"
} else {
    foreach ($orphan in $orphans) {
        $procId = [int]$orphan.ProcessId
        $code = Stop-ProcessTree $procId
        $gone = -not (Get-Process -Id $procId -ErrorAction SilentlyContinue)
        if ($code -eq 0 -or $gone) { Write-Ok "llama-server を停止しました（PID $procId）" }
        else { Write-Warn2 "llama-server を停止できません（PID $procId、taskkill $code）" }
    }
}

Write-Step "Tor"
& (Join-Path $PSScriptRoot "start-tor.ps1") -Stop
exit 0
