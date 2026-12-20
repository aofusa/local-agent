# Start llama-server in router mode on 127.0.0.1 (loopback only) with the preset from scripts\setup-llm.ps1.
# The router holds no model at start: the first request (ComfyUI's prompt node, the chat tab, /coder/turn) loads the
# 27B, POST /models/unload (the workflow's eject, the chat tab) or the idle sleep frees it again.
param(
    [int]$Port = 0
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "lib\common.ps1")

if (-not $Port) { $Port = [int](Get-DotEnvValue "LLM_PORT" "8080") }
if (Test-Listening $Port) { Write-Host "LLM router is already listening on $Port"; return }
$server = Get-LlamaServer
$upstream = Get-DotEnvValue "LLM_UPSTREAM_SERVER" ""
$preset = Get-DotEnvValue "LLM_PRESET" (Join-Path (Get-RepoRoot) "tools\llm\models.ini")
if (-not $server) { throw "llama-server が見つかりません。先に .\scripts\setup-llamacpp.ps1 を実行してください。" }
if (-not (Test-Path $preset)) { throw "プリセットがありません（$preset）。先に .\scripts\setup-llm.ps1 を実行してください。" }
$presetText = Get-Content $preset -Raw -Encoding UTF8
if ($presetText -match '(?m)^engine\s*=\s*llamacpp-upstream\b') {
    if (-not $upstream -or -not (Test-Path $upstream)) {
        throw "LLM_UPSTREAM_SERVER が見つかりません。先に .\scripts\setup-llamacpp-upstream.ps1 を実行してください。"
    }
    $logs = Join-Path (Get-RepoRoot) "logs"
    New-Item -ItemType Directory -Force $logs | Out-Null
    Write-Host "LLM router (multi-engine): $preset on 127.0.0.1:$Port"
    Push-Location (Get-RepoRoot)
    try {
        & uv run --quiet python -m furry_agent.mlx_router --preset $preset --port $Port --llama-server $server --llama-upstream-server $upstream --logs $logs
    } finally {
        Pop-Location
    }
    return
}
$arguments = Get-LlmServerArgs $preset $Port
Write-Host "LLM router: $server $($arguments -join ' ')"
& $server @arguments
