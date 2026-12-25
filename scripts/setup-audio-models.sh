#!/bin/bash
# Audio files in the chat tab, for macOS (docs/audio-input-design.md): the sound tagger (CED-base) and the speech
# recogniser (Qwen3-ASR 1.7B), and by default Gemma 4 E4B as one more inference model. The files are the "downloads" of
# config/host_models.json, linked from the Hugging Face cache into tools/models (BONSAI_MODELS_DIR) and checked against
# their SHA-256. Their sections are added to the router's preset; its other lines stay as they are. Idempotent.
#   scripts/setup-audio-models.sh                     audio + Gemma 4 E4B (about 7.8 GB)
#   scripts/setup-audio-models.sh --ids audio         only the audio models (about 2.6 GB)
. "$(dirname "$0")/lib/common.sh"
init_env
ids="audio,gemma-4-e4b-heretic"
while [ $# -gt 0 ]; do
  case "$1" in
    --ids) [ $# -ge 2 ] || die "--ids に値がありません"; ids="$2"; shift 2 ;;
    *) die "不明な引数: $1" ;;
  esac
done
dir="$(env_get BONSAI_MODELS_DIR "$REPO_ROOT/tools/models")"
preset="$(env_get LLM_PRESET "$REPO_ROOT/tools/llm/models.ini")"
[ -f "$preset" ] || die "ルータのプリセットがありません: $preset（先に scripts/setup-llm.sh を実行してください）"

step "upstream llama.cpp（Gemma 4 と Qwen3-ASR が使う）"
server="$(env_get LLM_UPSTREAM_SERVER)"
[ -x "$server" ] || { "$REPO_ROOT/scripts/setup-llamacpp-upstream.sh"; server="$(env_get LLM_UPSTREAM_SERVER)"; }
ok "$server"

step "モデル（Hugging Face）"
json="$(uv_python scripts/host_models.py model-files --ids "$ids" | tail -n 1)"
list="$(printf '%s' "$json" | python3 -c '
import json, sys
for f in json.load(sys.stdin):
    print(f["folder"], f["repo"], f["file"], f["name"], f["size"], f["sha256"])')"
[ -n "$list" ] || die "取得するファイルを config/host_models.json から読めません"
while read -r folder repo file name size sha; do
  hf_file "$repo" "$file" "$dir/$folder/$name" "$sha" "$size"
  check_sha "$dir/$folder/$name" "$sha"
done <<<"$list"

step "ルータのプリセット"
sections="$(printf '%s' "$ids" | python3 -c '
import json, sys
asr = json.load(open(sys.argv[1], encoding="utf-8"))["audio"]["asr"]["id"]
print(",".join(asr if x == "audio" else x for x in sys.stdin.read().replace(" ", "").split(",") if x))' "$REPO_ROOT/config/host_models.json")"
out="$(uv_python scripts/host_models.py preset-add --out "$preset" --ids "$sections" --models-dir "$dir" --offload 1.0 \
  --sleep-idle "$(json_get "$REPO_ROOT/config/llm_model.json" "d['sleep_idle_s']")" | tail -n 1)"
printf '%s' "$out" | python3 -c '
import json, sys
skipped = [s["skipped"] for s in json.load(sys.stdin) if "skipped" in s]
for s in skipped: print(s["id"] + ": " + s["reason"], file=sys.stderr)
sys.exit(1 if skipped else 0)' || die "プリセットに追加できないモデルがあります"
ok "$preset（$sections）"
echo
echo "完了。LLM ルータと LangGraph を再起動すると使えます（scripts/stop-all.sh → scripts/start-all.sh）。"
