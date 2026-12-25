<#
.SYNOPSIS
  Audio files in the chat tab (docs/audio-input-design.md): the sound tagger (CED-base) and the speech recogniser
  (Qwen3-ASR 1.7B), and by default Gemma 4 E4B as one more inference model (idempotent).

.DESCRIPTION
  1. Fetches the "downloads" of config\host_models.json through the Hugging Face cache (hf download) into
     BONSAI_MODELS_DIR (tools\models) and checks their SHA-256.
  2. Adds their sections to the router's preset (LLM_PRESET). Every other line of the preset stays as it is.
  audio + Gemma: about 7.8 GB, -Ids audio: about 2.6 GB. Restart the LLM router and LangGraph afterwards.

.EXAMPLE
  .\scripts\setup-audio-models.ps1
  .\scripts\setup-audio-models.ps1 -Ids audio
#>
param(
    [string[]]$Ids = @("audio", "gemma-4-e4b-heretic"),
    [double]$GpuOffload = 1.0
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "lib\common.ps1")
Initialize-DotEnv | Out-Null
$root = Get-RepoRoot
$idList = @($Ids | ForEach-Object { $_ -split '[,;]' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$modelsDir = Get-DotEnvValue "BONSAI_MODELS_DIR" (Join-Path $root "tools\models")
$preset = Get-DotEnvValue "LLM_PRESET" (Join-Path $root "tools\llm\models.ini")
if (-not (Test-Path $preset)) { throw "ルータのプリセットがありません: $preset（先に .\scripts\setup-llm.ps1 を実行してください）" }

Write-Step "upstream llama.cpp（Gemma 4 と Qwen3-ASR が使う）"
$server = Get-DotEnvValue "LLM_UPSTREAM_SERVER" ""
if (-not $server -or -not (Test-Path $server)) {
    & (Join-Path $PSScriptRoot "setup-llamacpp-upstream.ps1")
    $server = Get-DotEnvValue "LLM_UPSTREAM_SERVER" ""
}
Write-Ok $server

function Invoke-HostModels([string[]]$Arguments) {
    Push-Location $root
    try { $out = Invoke-Native uv run --quiet python scripts\host_models.py @Arguments } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "scripts\host_models.py $($Arguments[0]) に失敗しました: $($out -join ' ')" }
    ($out | Select-Object -Last 1) | ConvertFrom-Json
}

Write-Step "モデル（Hugging Face）"
foreach ($f in @(Invoke-HostModels @("model-files", "--ids", ($idList -join ",")))) {
    $dest = Join-Path $modelsDir "$($f.folder)\$($f.name)"
    New-Item -ItemType Directory -Force (Split-Path -Parent $dest) | Out-Null
    Get-HfFile $f.repo $f.file $dest $f.sha256 ([int64]$f.size)
    $actual = Get-FileSha256 $dest
    if ($actual -ne $f.sha256) { throw "SHA-256 が一致しません: $dest（期待 $($f.sha256) / 実際 $actual）" }
    Write-Ok $f.name
}

Write-Step "ルータのプリセット"
$asr = (Read-JsonFile (Join-Path $root "config\host_models.json")).audio.asr.id
$sleep = (Read-JsonFile (Join-Path $root "config\llm_model.json")).sleep_idle_s
$sections = @($idList | ForEach-Object { if ($_ -eq "audio") { $asr } else { $_ } }) -join ","
$added = @(Invoke-HostModels @("preset-add", "--out", $preset, "--ids", $sections, "--models-dir", $modelsDir,
                               "--offload", "$GpuOffload", "--sleep-idle", "$sleep"))
$skipped = @($added | Where-Object { $_.skipped })
if ($skipped.Count) { throw "プリセットに追加できません: $(($skipped | ForEach-Object { "$($_.skipped.id): $($_.skipped.reason)" }) -join ' / ')" }
Write-Ok "$preset（$sections）"
Write-Host ""
Write-Host "完了。LLM ルータと LangGraph を再起動すると使えます（.\scripts\stop-all.ps1 → .\scripts\start-all.ps1）。" -ForegroundColor Cyan
