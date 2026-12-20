#!/bin/bash
# Install upstream ggml-org/llama.cpp (Metal, arm64) for Qwen4-35B-A3B and Muse-Glimmer-1.5-30B (idempotent).
# Coexists with tools/llama-prism (required for Bonsai PTQ1_0/PQ2_0/Q1_0) and writes LLM_UPSTREAM_SERVER to .env.
. "$(dirname "$0")/lib/common.sh"
require_macos
init_env

tag="${1:-b13525}"
expected_sha="350bab8000f30b204214ea9121a5b5c8b380ee8f31f18df555b4807cb5f93f8b"
base="$REPO_ROOT/tools/llama-upstream"
dir="$base/$tag"
asset="llama-$tag-bin-macos-arm64.tar.gz"
url="https://github.com/ggml-org/llama.cpp/releases/download/$tag/$asset"

mkdir -p "$base"
step "upstream llama.cpp（$tag、Metal）"
server="$(find "$dir" -name llama-server -type f 2>/dev/null | head -n 1 || true)"
if [ ! -x "$server" ]; then
  tgz="$base/$asset"
  curl -4 -sSL --fail --retry 3 -o "$tgz" "$url" || die "ダウンロードに失敗しました: $url"
  actual="$(shasum -a 256 "$tgz" | awk '{print $1}')"
  if [ "$tag" = "b13525" ] && [ "$actual" != "$expected_sha" ]; then
    rm -f "$tgz"
    die "SHA-256 が一致しません（期待 $expected_sha / 実際 $actual）"
  fi
  ok "sha256 $actual"
  rm -rf "$dir" && mkdir -p "$dir"
  tar -xzf "$tgz" -C "$dir"
  rm -f "$tgz"
  server="$(find "$dir" -name llama-server -type f | head -n 1)"
  [ -x "$server" ] || die "tar.gz に llama-server がありません: $asset"
fi
ok "$server"
env_set LLM_UPSTREAM_SERVER "$server"
ok "LLM_UPSTREAM_SERVER を .env に保存しました"
