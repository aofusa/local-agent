<#
.SYNOPSIS
  Install upstream ggml-org/llama.cpp (Vulkan) for Qwen4-35B-A3B and Muse-Glimmer-1.5-30B (idempotent).

.DESCRIPTION
  Upstream llama.cpp (b13525+) provides native support for qwen4exp (--lazy-mode on SSD n-gram streaming,
  --moe-cache-fit) and muse-glimmer (--spec-type draft-dflash2). It coexists with the PrismML fork
  (tools\llama-prism, required for Bonsai PTQ1_0/PQ2_0/Q1_0) and is saved to .env as LLM_UPSTREAM_SERVER.
#>
param(
    [string]$Tag = "b13525",
    [string]$ExpectedSha256 = "9329b384c20ee3f1ca38d7e7fef63ea0da37105cc6bbf2539d62e9001e9b4750",
    [switch]$Force
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "lib\common.ps1")
Initialize-DotEnv | Out-Null
$root = Get-RepoRoot
$base = Join-Path $root "tools\llama-upstream"
$dir = Join-Path $base $Tag
$server = Join-Path $dir "llama-server.exe"
$asset = "llama-$Tag-bin-win-vulkan-x64.zip"
$url = "https://github.com/ggml-org/llama.cpp/releases/download/$Tag/$asset"

New-Item -ItemType Directory -Force $base | Out-Null
Write-Step "upstream llama.cpp（$Tag、Vulkan）"
if ($Force -or -not (Test-Path $server)) {
    $zip = Join-Path $base $asset
    Invoke-Native curl.exe -4 -L --fail --retry 3 -o $zip $url | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "ダウンロードに失敗しました: $url" }
    $actual = Get-FileSha256 $zip
    if ($ExpectedSha256 -and $actual -ne $ExpectedSha256) {
        Remove-Item $zip -Force
        throw "SHA-256 が一致しません（期待 $ExpectedSha256 / 実際 $actual）"
    }
    Write-Ok "sha256 $actual"
    if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
    Expand-Archive -Path $zip -DestinationPath $dir
    Remove-Item $zip
    $found = Get-ChildItem $dir -Recurse -Filter "llama-server.exe" | Select-Object -First 1
    if (-not $found) { throw "zip に llama-server.exe がありません: $asset" }
    $server = $found.FullName
}
Write-Ok $server
Set-DotEnvValue "LLM_UPSTREAM_SERVER" $server
Write-Ok "LLM_UPSTREAM_SERVER を .env に保存しました"
