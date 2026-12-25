# 設定（`.env`）

端末ごとの設定は `.env`（`.env.example` から作る。git に含めない）に書きます。全項目と説明は `.env.example` にあります。値を変えたら LangGraph を再起動します。

| キー | 既定 | 説明 |
|---|---|---|
| `COMFYUI_URL` | `http://127.0.0.1:8188` | LangGraph から見た ComfyUI |
| `AGENT_IDLE_TIMEOUT_S` | `1200` | 何も返ってこない時間の上限（秒）。画像タブ・チャットタブ・`/coder/turn` で共通（下の「タイムアウト」） |
| `HOST_MODELS_PATH` / `DEFAULT_INFERENCE_MODEL` / `DEFAULT_IMAGE_MODEL` / `HOST_MODELS_DISABLE` | 下の「モデルの一覧とパラメータ」 | 選べるモデルの一覧と、指定の無い実行のモデル |
| `CHROMA_TEXT_ENCODER` / `CHROMA_VAE` / `CHROMA_WEIGHT_DTYPE` | 空（マップの値） | この端末の Chroma のテキストエンコーダ・VAE・読み込み精度（[usage.md](usage.md) の「画像モデル」） |
| `CHROMA_MAX_PIXELS` / `CHROMA_STEPS` | 空（1048576 / 28） | Chroma の画素数の上限とステップ数（遅い GPU 向け） |
| `LLM_SERVER` / `LLM_PRESET` / `LLM_PORT` | セットアップが設定 / `tools\llm\models.ini` / `8080` | 27B を動かす llama-server とルータのプリセット、待受ポート（`start-llm.ps1` が使う。ループバックのみ） |
| `LLM_URL` / `LLM_MODEL` | `http://127.0.0.1:8080/v1` / `qwen3.8-27b-abliterated` | ルータの OpenAI 互換 URL と、画像のタグ生成（ワークフロー）が使うプリセットの節。推論モデルを選ばない実行のチャットタブと `/coder/turn` もこれを使う |
| `LLM_CONTEXT` | `32768` | `LLM_MODEL` の context。選んだ推論モデルは一覧の `context` を使う |
| `LLM_ENGINE` | `llamacpp` | macOS だけ: `mlx` なら `start-llm.sh` が MLX 優先のルータ（`furry_agent.mlx_router`）を起動する（`setup-llm.sh` が書く） |
| `COMFYUI_MAIN_DIR` ほか `COMFYUI_*` | セットアップが設定 | `start-comfyui.ps1` が使う ComfyUI（`tools\comfyui`）、その Python、モデルの置き場、`extra_model_paths.yaml` |
| `COMFYUI_EXTRA_ARGS` | 空 | ComfyUI の追加引数 |
| `COMFYUI_EXTRA_MODEL_PATHS` | 空 | ComfyUI に別のモデルフォルダを読ませる YAML（手で設定したときだけ使う。v0.11.0 からセットアップは書かず、モデルを `tools\comfyui\models` に取り込む） |
| `HF_HUB_CACHE` / `HF_HOME` / `HF_TOKEN` | 空（Hugging Face の既定） | セットアップが使う Hugging Face のキャッシュの場所と認証。`hf download` と同じ値を読むので、取得したモデルを共有する（[setup.md › モデルの探し方](setup.md#モデルの探し方指定は不要)）。`.env` ではなく環境変数で設定する |

27B の読み込み方（GPU に置く層、量子化、context）を変えるときは、`.\scripts\setup-llm.ps1 -GpuOffload 0.6` のように再実行し、ルータ（`start-llm.ps1`）を再起動します。

チャットタブの設定（画像タブは読みません。全項目と説明は `.env.example`）:

| キー | 既定 | 説明 |
|---|---|---|
| `TOR_SOCKS_URL` / `TOR_EXE` / `TOR_AUTOSTART` | `socks5h://127.0.0.1:9050` / セットアップが設定 / `1` | Tor。`socks5h` 以外は拒否（DNS 漏れ防止） |
| `SEARCH_FANOUT_WIDTH` / `SEARCH_MAX_RESULTS` | `3` / `5` | 検索意図と reader の数の上限（1〜7。この端末のメモリでは 3 まで）、1 検索の結果数（1〜30） |
| `SEARCH_TIMEOUT_S` / `SEARCH_TOTAL_TIMEOUT_S` | `30` / `0` | Tor 経由の HTTP リクエスト 1 回の上限（止まったページは飛ばして続ける）、reader 1 体の時間の予算（0 = なし） |
| `SEARCH_PLANNER` | `llm` | `local` にすると、計画も代理 27B が行う（ルータの 27B を検索で使わない）。v0.10 までの値 `lmstudio` は `llm` と同じ |
| `SEARCH_FILTER` / `SEARCH_CRITIQUE` / `SEARCH_AUTO_ROUTE` | `1` | フィルタ / 思考モードの批評と追加ラウンド / 決まらない文のルータ判定 |
| `SEARCH_MAX_ROUNDS` / `SEARCH_MAX_PAGES` / `SEARCH_WALL_CLOCK_S` | `4` / `12` / `0` | 思考モードの検索のラウンド（1〜50）、読むページ（1〜500）、全体の時間の予算（0 = なし） |
| `SEARCH_HITS_PER_INTENT` | `4` | 1 つの検索意図から reader に渡す結果数 |
| `CHAT_THINK_TOKENS` | `8192` | 思考モードで回答に足す思考トークンの上限（context の範囲内で使う） |
| `SANDBOX_DOCKER` / `SANDBOX_USER` / `SANDBOX_WAIT_S` | `docker` / `10001:10001` / 空 | コード実行の docker コマンド（無ければ実行も Docker Desktop の起動もしない）、コンテナ内の uid:gid（root は不可）、画像タブの生成が終わるのを待つ上限（空 = 生成が進んでいるあいだは待つ） |
| `BONSAI_LLAMA_SERVER` / `BONSAI_MODELS_DIR` | セットアップが設定 | 検索モデルを動かす llama-server.exe（PrismML fork。`LLM_SERVER` と同じ build）と、モデルの置き場 |
| `BONSAI_CTX` | `8192` | 検索用の小型モデル（reader・フィルタ・ルータ）の context |
| `BONSAI_MODEL` | 空（自動） | reader のモデルを固定する（`ternary-8b` など）。入らなければ断る |
| `BONSAI_RESERVE_MB` | `3072` | モデルを何体載せるか決めるときに残す空きメモリ |
| `JOB_LOCK_TIMEOUT_S` | 空 | もう片方のタブの実行が終わるのを待つ上限（空 = 相手が動いているあいだは待つ） |
| `CLAIM_VERIFY` / `CLAIM_VERIFY_FAIL_OPEN` | `1` / `0` | 主張の突き合わせ（`0` で旧来の統合） / 失敗時に無監査の回答を出すか |
| `CLAIM_MAX` / `CLAIM_QUOTE_CHARS` / `CLAIM_TIMEOUT_S` | `12` / `800` / `0` | 主張の上限（1〜200）、判定に見せる抜粋の長さ（80〜20000）、抽出 + 判定 + 監査の時間の予算（0 = なし） |
| `CONTROLLER_MAX_STEPS` | `3` | 自律モードで道具を使う回数の上限（1〜50） |
| `CONTROLLER_WALL_CLOCK_S` | 空（`SEARCH_WALL_CLOCK_S`） | 自律モード全体の時間の予算（どちらも 0 なら無し）。`SEARCH_WALL_CLOCK_S` を設定したときは、それを超えない |

## モデルの一覧とパラメータ（`config/host_models.json`、v0.12.0）

利用者が選べる推論モデルと画像モデル、その表示名・ファイル・パラメータは `config/host_models.json` にあります（git 管理。パスと秘密は書かない）。Web の画面とcirka はホストの `GET /models`（LangGraph の `:2024`）で一覧を取り、選んだモデルの `id` を送ります。送らなければ `.env` の既定を使います。ファイルが無いモデルや `HOST_MODELS_DISABLE` のモデルは一覧に残り、理由つきで「使えない」と表示されます（選んで送るとエラーになり、別のモデルに自動で替わりません）。

| キー（`.env`） | 既定 | 説明 |
|---|---|---|
| `HOST_MODELS_PATH` | `config/host_models.json` | モデルの一覧 |
| `DEFAULT_INFERENCE_MODEL` | 空 | 推論モデルを指定しない実行のモデル。空ならルータの `LLM_MODEL` と `LLM_CONTEXT`（v0.11 までと同じ） |
| `DEFAULT_IMAGE_MODEL` | 一覧の先頭（`yiffinhell-vantablack`） | 画像モデルを指定しない実行のモデル |
| `DEFAULT_VIDEO_MODEL` | 一覧の先頭（`wan22-i2v-a14b-q3`） | 動画モデルを指定しない実行のモデル（v0.14.0）。`setup-video-models` もこのモデルを用意する |
| `HOST_MODELS_DISABLE` | 空 | カンマ区切りの id を使えないものとして出す |

チェックポイント、系統、LoRA は画像モデルの項目です。以前の版の `.env` に残っている `CKPT_NAME`、`COMFY_MODEL_FAMILY`、`LORAS`、`CHROMA_LORAS`、`CHROMA_UNET_NAME`、`LMSTUDIO_*`、`LOCAL_DOC_ROOTS`、`DOC_EXTENSIONS` は削除してください（読みません）。`CHROMA_TEXT_ENCODER` / `CHROMA_VAE` / `CHROMA_WEIGHT_DTYPE` / `CHROMA_MAX_PIXELS` / `CHROMA_STEPS` はこの端末の Chroma の部品と速さの調整として残ります。

### 推論モデル

`params` は llama-server のオプション名（`--` なし）で、セットアップ（`setup-llm.ps1` / `setup-llm.sh` が `scripts/host_models.py preset` を呼ぶ）がルータのプリセット `tools/llm/models.ini` の各節に書きます。GGUF が無いモデルの節は書かれず、一覧で使えないと表示されます。変えたら `setup-llm` を再実行してルータを再起動します。

| id | 表示名 | ファイル | context | 思考 | パラメータ | 出典 |
|---|---|---|---|---|---|---|
| `qwen3.8-27b-abliterated` | Qwen 3.8 27B abliterated | `config/llm_model.json`（IQ3_M、mmproj あり）。macOS は MLX 4bit 版（`setup-mlx.sh`）も可 | 32768 | あり | temp 0.4、repeat-penalty 1.1（v0.11 と同じ。タグの JSON を閉じさせるため） | 公式の推奨（思考なし: temp 0.7、top-p 0.8、top-k 20、presence-penalty 1.5）より低い温度は、タグ生成の安定を優先して v0.11 の値を保った |
| `bonsai-2.5-27b-abliterated` | Bonsai 2.5 27B abliterated | `config/search_models.json` の同じ id（PTQ1_0、6.0GB。検索の代理リーダーと同じファイル） | 32768 | なし（思考モードでも本文だけ） | temp 0.7、top-p 0.8、top-k 20、min-p 0.0、presence-penalty 1.5、repeat-penalty 1.0、GPU にすべての層 | [Ternary Bonsai 2.5 27B の推奨](https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF)（思考なし: temperature 0.7、top_p 0.8、top_k 20、min_p 0.0、presence_penalty 1.5、repetition_penalty 1.0） |
| `gemma-4-e4b-heretic` | Gemma 4 E4B heretic | `downloads`（QAT UD-Q4_K_XL 4.3GB、mmproj BF16 1.0GB）。`setup-audio-models` が入れる | 32768 | あり | temp 1.0、top-p 0.95、top-k 64、GPU にすべての層 | Gemma 4 の公式の推奨値。選定は [audio-input-design.md](audio-input-design.md) §3.4 |

画像のタグ生成（ComfyUI のワークフロー）は、選んだ推論モデルによらずルータの `LLM_MODEL` を使います。

任意のキー `image_side`（既定 768）は、チャットタブの画像をモデルへ渡す前に縮める長辺のピクセル数です。`vision` が true のモデルだけで使います。

### 音声のモデル（`audio`）

チャットタブと cirka の音声ファイル（[audio-input-design.md](audio-input-design.md)）に使います。`scripts/setup-audio-models` がファイルを取得し、ルータのプリセットに節を足します（ほかの節は変えません）。`.env` の設定はありません。

| キー | 既定 | 内容 |
|---|---|---|
| `asr` の `id` | `qwen3-asr-1.7b` | 文字起こしのモデル。ルータの節になりますが、推論モデルとしては選べません |
| `tagger` の `file` / `labels` | `ced-base.int8.onnx` / `ced-labels.csv` | 聞き分けのモデルと種類の一覧（`BONSAI_MODELS_DIR` の `audio/`） |
| `asr` の `hints` | LangGraph、ComfyUI、cirka | 文字起こしに渡す固有名詞など |
| `speech_threshold` | 0.10 | この確率以上の区間を文字起こしに渡す |
| `window_seconds` | 10 | 聞き分けの単位（秒） |
| `max_seconds` / `max_mb` | 1200 / 100 | 1 ファイルの上限。超えたら断る |

### 別ホストの推論モデル（`endpoint`、v0.13.0）

ほかの PC で動いている llama.cpp（llama-server。ルータでも単体でもよい）や、OpenAI 互換の Chat Completions を話すサービス（vLLM、Ollama、LM Studio など）を推論モデルとして並べられます。項目に `gguf` の代わりに `endpoint` を書きます（設定は `config/host_models.json` だけで、`.env` には書きません）。設計と確認の記録は [remote-llm-design.md](remote-llm-design.md) にあります。

```json
{
  "id": "mac-bonsai-2.5-27b-abliterated",
  "label": "Bonsai 2.5 27B abliterated（Mac の llama.cpp）",
  "endpoint": {"kind": "llamacpp", "url": "http://127.0.0.1:18090/v1", "model": "bonsai-2.5-27b-abliterated"},
  "context": 32768,
  "thinking": "off",
  "vision": false
}
```

| キー | 内容 |
|---|---|
| `endpoint.kind` | `llamacpp`（思考の切り替え `chat_template_kwargs` を送る）か `openai`（汎用。llama.cpp 固有のフィールドを送らない） |
| `endpoint.url` | ベース URL（`http://` / `https://`。この下の `/chat/completions` と `/models` を使う） |
| `endpoint.model` | 接続先に送るモデル名（llama.cpp のルータならプリセットの節の名前） |
| `endpoint.api_key` | 任意。`Authorization: Bearer` に載せる。`GET /models` やログには出ません。git で管理するファイルなので、本物の鍵を書いたらコミットしないでください |
| `context` / `thinking` / `vision` | ローカルのモデルと同じ。`context` は接続先の文脈の大きさに合わせます |

- 一覧（`GET /models`）は接続先の `GET <url>/models` を聞き、つながらない・認証を拒否した・モデルが無いときは理由つきで使えないと出します。選んで送ると接続先が答え、つながらなければエラーになります（ローカルのモデルに替わりません）。
- 別ホストのモデルはこの端末のメモリを使わないので、unload しません。検索で計画を担当したときは、そのまま批評と統合も行い、代理リーダー（Ternary-Bonsai-2.5-27B）を起動しません。
- 画像タブのタグ生成は、このリストの選択によらず、この端末のルータ（`LLM_URL` / `LLM_MODEL`）です。
- ローカルのルータのプリセットには入りません（`setup-llm` は飛ばします）。一覧の先頭は `setup-llm.sh` が既定に使うため、別ホストの項目は後ろに置いてください。
- 同梱の `mac-bonsai-2.5-27b-abliterated`（`llamacpp`）と `mac-bonsai-2.5-27b-openai`（`openai`）は、開発時の確認機（macOS）のルータへ SSH のポート転送（`ssh -L 127.0.0.1:18090:127.0.0.1:8090 <mac>`）で届く URL です。確認の後にサーバと転送は止めたので、ふだんは「接続先に接続できません」と出るだけです（`HOST_MODELS_DISABLE` で隠せます）。

### 画像モデル

選定の理由と評価は [models.md](models.md)。`params` は `steps`、`cfg`、`sampler_name`、`scheduler`、`width`、`height`、`quality_prefix`、`negative`（`split` の既定の negative）だけで、系統のマップ（`workflows/maps/<family>.json` の `defaults`）の上に重ねます。`loras` は `"<ファイル>:<強度>"` の配列（0 より大きく 2 以下、CLIP も同じ強度）で、`ckpt` の直後に順に挿入します。

| id | 表示名 | 系統 | ファイル | steps / cfg / サンプラー / サイズ | LoRA | 出典 |
|---|---|---|---|---|---|---|
| `yiffinhell-vantablack` | yiffInHell VANTABLACK | sdxl | `yiffInHell_yihVANTABLACK.safetensors` | 28 / 5.5 / euler_ancestral normal / 832×1216 | novabeast xl v1 rank64 pony 1.0 | v0.11 の既定値のまま（ワークフローのテンプレートと同じ） |
| `yiffinhell-metallictetra` | yiffInHell METALLIC TETRA | sdxl | `yiffInHell_yihMETLLICTETR.safetensors` | 24 / 3.5 / euler_ancestral sgm_uniform / 832×1216 | 同上 | [Yiff in Hell の配布ページ](https://civarchive.com/models/1570986)（v4.0: 24 steps、CFG 2〜4、Euler A、Beta / SGM Uniform） |
| `yiffinhell-xxxtended-v2` | yiffInHell XXX-TENDED V2.0 | sdxl | `yiffInHell_yihxxxTENDEDV20.safetensors` | 24 / 3.0 / euler_ancestral sgm_uniform / 832×1216 | 同上 | 同上（XXX-TENDED: 24 steps、CFG 2〜4、Euler A） |
| `rekemono` | Rekemono v1.0 | sdxl | `rekemono_v100.safetensors` | 28 / 4.5 / euler_ancestral normal / 832×1216 | 同上 | 配布ページが見つからないため、同系統の kemono SDXL（[Nova Kemono XL](https://civitai.com/models/1641408)、Mol_Keun Mix など: Euler A、20〜30 steps、CFG 3〜5）の中央値 |
| `indigofurrymix-xl` | Indigo Furry Mix XL (Noob EPS 11) | sdxl | `indigoFurryMixXL_cknoobEPS11.safetensors`（NoobAI EPS 1.1 系） | 28 / 5.0 / euler_ancestral normal / 832×1216、quality prefix `masterpiece, best quality, very aesthetic` | novabeast xl v1 rank64 pony 1.0 | [配布ページ](https://civitai.com/models/579632/indigo-furry-mix-xl)（CFG 3〜7・推奨 5、Euler a）、NoobAI XL の一般的な推奨（20〜30 steps、832×1216、`masterpiece, best quality, very aesthetic`） |
| `indigofurrymix-anima` | Indigo Furry Mix Anima | anima | `indigoFurryMixAnima_v10.safetensors`（拡散モデルのみ）+ `qwen_3_06b_base` + `qwen_image_vae` | 28 / 4.0 / er_sde simple / 832×1216 | なし | [配布ページ](https://civitai.com/models/2787288)（Euler A か ER SDE、30 steps 未満、CFG 3〜6・作者は 4、1024px 前後、`furry` を入れる）、ComfyUI の Anima ブループリント |
| `chroma-hd` | Chroma1-HD | flux | `chroma_v10HD.safetensors` + T5-XXL fp8 + Flux VAE | 28 / 3.5 / euler beta / 1024×1024 | なし | v0.11 の既定値のまま（公式ワークフロー） |
| `wulver` | Wulver (Krea 2) | krea2 | `wulverKrea2_v05_fp8.safetensors`（拡散モデルのみ）+ `qwen3vl_4b_fp8_scaled` + `qwen_image_vae` | 8 / 1.0 / euler simple / 1024×1024 | なし | [配布ページ](https://civitai.com/models/2881657)（Turbo: 8 steps、CFG 1.0・1.0 より上は焼ける・negative は効かない、euler / simple、shift 1.15、1024 ネイティブ、自然文 60〜120 語） |

テキストエンコーダと VAE（`downloads`）は `setup-image-models.ps1` / `.sh` が Hugging Face から取得し、SHA-256 を照合します（Krea 2: [Comfy-Org/Krea-2](https://huggingface.co/Comfy-Org/Krea-2)、Anima: [circlestone-labs/Anima](https://huggingface.co/circlestone-labs/Anima)）。Civitai のチェックポイントは取得しません（利用者が置く）。

モデルを足すときは一覧に 1 件足すだけです（id は英小文字・数字・`.`・`-`）。系統は `sdxl` / `flux` / `krea2` / `anima` から選び、`prompt_style` は系統に合わせます（`sdxl`・`anima` は `danbooru`、`flux`・`krea2` は `prose`）。

### 動画モデル（`config/host_models.json` の `video`、v0.14.0）

動画タブ（[image-to-video-design.md](image-to-video-design.md)）のモデルです。選定の理由と評価は [models.md](models.md#動画モデルv0140)。

```json
{
  "id": "wan22-i2v-a14b-q3",
  "label": "Wan 2.2 I2V A14B（Q3_K_M・省メモリ）",
  "family": "wan22",
  "experts": {"high": "Wan2.2-I2V-A14B-HighNoise-Q3_K_M.gguf", "low": "Wan2.2-I2V-A14B-LowNoise-Q3_K_M.gguf"},
  "models": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "vae_name": "wan_2.1_vae.safetensors"},
  "distill_loras": {"high": ["wan2.2_i2v_A14b_high_noise_lora_rank64_lightx2v_4step_1022.safetensors:1.0"],
                    "low": ["wan2.2_i2v_A14b_low_noise_lora_rank64_lightx2v_4step_1022.safetensors:1.0"]},
  "loras": {"high": ["Furry Enhancer Wan2.2 V3 High Noise I2V.safetensors:1.0"],
            "low": ["Furry Enhancer Wan2.2 V3 Low Noise I2V .safetensors:1.0"]},
  "params": {"steps": 4, "split_step": 2, "cfg": 1.0, "shift": 5.0, "sampler_name": "euler", "scheduler": "simple",
             "fps": 16, "max_pixels": 399360, "frames": 81, "prompt_prefix": ""}
}
```

| キー | 内容 |
|---|---|
| `experts` | Wan 2.2 A14B の 2 つのモデル（High Noise が最初のステップ、Low Noise が残り）。`.gguf` は ComfyUI-GGUF、`.safetensors` は標準のローダーで読む |
| `models` | テキストエンコーダ（umT5）と VAE。省くと系統のマップ（`workflows/maps/wan22.json`）の値 |
| `distill_loras` | サンプリングの値と組の蒸留 LoRA（lightx2v の 4 ステップ）。使わないモデルは書かず、`params` を 20 ステップ・cfg 3.5 などにする |
| `loras` | ケモノ向けの LoRA。書き方は画像モデルの `loras` と同じ（`"<ファイル>:<強度>"` を書いた順に当てる。強度は 0 より大きく 2 以下。空の配列かキーを省くと当てない）。Wan 2.2 は High と Low の 2 つのモデルなので `high` と `low` に分けて書き、両方に当てるときは両方に書く。ComfyUI に無い LoRA を書いたモデルは、一覧で理由つきで使えない |
| `params` | `steps`、`split_step`（High が受け持つステップ数）、`cfg`、`shift`、`sampler_name`、`scheduler`、`fps`、`max_pixels`（モデルが扱える 1 フレームの画素数）、`frames`（扱える最長のフレーム数、4k+1）、`prompt_prefix`（LoRA のトリガー語。positive の先頭に足す）、`negative` |

| id | エキスパート | LoRA | 既定値 | 出典 |
|---|---|---|---|---|
| `wan22-i2v-a14b-q3` | Q3_K_M（1 本 7.2GB）。この端末の既定 | lightx2v 4 ステップ 1022 + Furry Enhancer Wan 2.2 V3 I2V（High / Low） | 4 steps（2 + 2）/ cfg 1 / shift 5 / euler simple / 16fps / 480p・81 フレームまで | [lightx2v/Wan2.2-Distill-Loras](https://huggingface.co/lightx2v/Wan2.2-Distill-Loras)（4 ステップ、CFG 1、shift 5、euler）、ComfyUI の Wan 2.2 14B I2V テンプレート（16fps、81 フレーム、832×480） |
| `wan22-i2v-a14b-q4` | Q4_K_M（1 本 9.7GB）。画質優先。この端末でも動く（GPU に載らず CPU 側から読む形になり、速さは Q3_K_M と同じくらいだが RAM を約 2.4GB 多く使う）。GPU のメモリが 10GB を超える環境なら既定にしてよい | 同上 | 同上 | 同上 |

モデルのファイル（エキスパート、umT5、VAE、lightx2v の LoRA）は `setup-video-models.ps1` が Hugging Face から取得し、SHA-256 を照合します（`downloads` の `wan22` と各 id）。ケモノ向けの LoRA は Civitai から利用者が入手して置きます（取得はしません）。動画モデルの id の付け方は画像モデルと同じで、系統は今は `wan22` だけです。

## 動画タブの調整（`VIDEO_*`、v0.14.0）

モデルの情報（ファイル、LoRA、モデル固有の値）は `config/host_models.json` に、この端末の性能に合わせる値は `.env` に置きます（`CHROMA_MAX_PIXELS` と同じ扱い）。空なら既定値（この端末に合わせた値）を使い、LangGraph の再起動で反映します。LoRA の有無と強度は `.env` では変えません。

| キー | 既定 | 説明 |
|---|---|---|
| `VIDEO_MAX_PIXELS` | 307200（480×640 相当） | 1 フレームの画素数の上限。開始画像の縦横比を保ち、16 の倍数に切り下げる（832×1216 の画像なら 448×656）。0 でモデルの上限（832×480 相当）だけ |
| `VIDEO_SECONDS` | 3 | 長さを選ばなかったときの秒数（16fps で 4k+1 フレームに丸める: 3 秒 = 49 フレーム） |
| `VIDEO_MAX_SECONDS` | 5 | 選べる長さの上限（UI の 2 / 3 / 5 秒のうち、これを超えるものは出ない。モデルの `frames` も上限） |
| `VIDEO_VAE_TILE` | 256 | VAE のタイルデコードの一辺（ピクセル。重なりは 1/4、最大 64）。0 でタイルなし |
| `VIDEO_VAE_TEMPORAL` | 16 | VAE が一度にデコードするフレーム数（重なり 4）。0 で分けない |
| `VIDEO_TEXT_ENCODER_DEVICE` | `default` | umT5 を動かす場所。`cpu` にすると GPU のメモリを使わない（遅くなる） |
| `VIDEO_CRF` | 20 | h264 の画質（小さいほど高画質でファイルが大きい） |

ほかに効く既存のキー: `COMFYUI_EXTRA_ARGS`（ComfyUI の起動引数）、`AGENT_IDLE_TIMEOUT_S`（ComfyUI の進捗が途切れたときの打ち切り。長い動画で 1 ステップがこれを超えるなら増やす）、`HOST_MODELS_DISABLE`。

ほかの環境の目安（未確認の推定。GPU のメモリ量で選ぶ）:

| 環境 | モデル | `VIDEO_MAX_PIXELS` | `VIDEO_SECONDS` / `VIDEO_MAX_SECONDS` |
|---|---|---|---|
| この端末（Radeon 890M、共有メモリ 24GB、PyTorch から見える GPU 9.2GB） | `wan22-i2v-a14b-q3` | 307200 | 3 / 5 |
| 10〜12GB の dGPU（RTX 3080 10GB、RTX 3060 12GB など） | `wan22-i2v-a14b-q4` | 0（832×480） | 5 / 5 |
| 16GB 以上の dGPU | `wan22-i2v-a14b-q4` | 0 | 5 / 5（`AGENT_IDLE_TIMEOUT_S` は既定のままでよい） |

## 量と長さの上限（v0.10.0）

以前はコードの定数だった上限も `.env` で変えられます。空なら既定値のままです。値を変えたら LangGraph を再起動します。キーの一覧と既定値は `.env.example` の末尾にあります。

| まとまり | キー |
|---|---|
| 検索 | `SEARCH_MAX_INTENTS`（1 ラウンドの検索意図、既定 3、1〜7）、`SEARCH_INTENT_TIMEOUT_S`（1 つの検索意図、空 = `SEARCH_TIMEOUT_S` の 3 倍）、`SEARCH_MAX_REDIRECTS`（3）、`SEARCH_PAGE_TEXT_CHARS`（取得したページから残す字数、8000）、`TOR_BOOTSTRAP_TIMEOUT_S`（Tor の起動、90 秒） |
| reader | `BONSAI_CTX`（reader 等の context、8192）、`BONSAI_MAX_TOOL_ROUNDS`（ページを開く回数、2）、`BONSAI_PAGE_TIMEOUT_S`（1 ページの取得、20 秒）、`BONSAI_PAGE_CHARS`（reader に見せる字数、2400）、`BONSAI_PAGE_KEEP_CHARS`（主張の検証用に残す字数、6000）、`BONSAI_LEADER_CTX`（代理 27B の context、32768） |
| トークン | `CHAT_TOKENS` / `CHAT_ANSWER_MIN`（4096 / 1024）、`SEARCH_PLAN_TOKENS` / `_THINK`（800 / 1500）、`SEARCH_CARD_TOKENS`（1400）、`SEARCH_CRITIQUE_TOKENS`（2000）、`SEARCH_SYNTH_TOKENS` / `_THINK` / `SEARCH_SYNTH_ANSWER_MIN`（3072 / 4096 / 1536）、`CLAIM_EXTRACT_TOKENS` / `CLAIM_VERIFY_TOKENS`（2400 / 4096）、`WRITE_OUTLINE_TOKENS` / `WRITE_DRAFT_TOKENS` / `WRITE_ANSWER_MIN` / `WRITE_REVISE_TOKENS`（3072 / 8192 / 2048 / 3072）、`CODE_TOKENS` / `CODE_ANSWER_MIN`（8192 / 2048）、`CONTROLLER_DECISION_TOKENS`（1024）、`CODER_MAX_TOKENS` / `CODER_MIN_ROOM`（4096 / 512） |
| 長さ・件数 | `CLAIM_AUDIT_MAX`（監査する文、48）、`CHAT_HISTORY_CHARS`（12000）、`CHAT_THINK_RESERVE`（512）、`WRITE_MAX_EDITS`（16）、`WRITE_TAIL_CHARS`（4000）、`WRITE_RESEARCH_CHARS`（6000）、`CODE_SHOW_TAIL_CHARS`（8000）、`CODE_FIX_STDOUT_CHARS` / `CODE_FIX_STDERR_CHARS`（3000 / 4000）、`CONTROLLER_SUMMARY_CHARS` / `CONTROLLER_PROMPT_SUMMARY_CHARS`（3000 / 1500） |
| コード実行 | `SANDBOX_TAIL_BYTES`（16384）、`SANDBOX_MAX_FILES`（20）、`SANDBOX_MAX_FILE_BYTES`（200000）、`SANDBOX_DESKTOP_START_S`（Docker Desktop の起動待ち、180 秒） |
| その他 | `JOB_LOCK_LEASE_S` / `JOB_LOCK_RENEW_S`（ロックの期限 900 秒 / 延長の間隔 60 秒）、`IMAGE_MAX_MB` / `IMAGE_MAX_SIDE`（添付画像 1 枚 10 MB / 4096 px） |

- トークンの値を上げても、1 回の呼び出しは context（`LLM_CONTEXT` 32768、`BONSAI_CTX` 8192）の範囲に収めます。context を超えて設定してもそれ以上増えません。
- コンテナ実行の上限（60 秒、2g、2 CPU、256 pids、ネットワークなし、実行 2 回）は安全のための規則なので、`.env` では変えません。参照画像の 4 枚、生成の既定値（832×1216、steps 28 など）、主張の検証の門（20 字の一致）も同じく固定です。

cirka 向けの `POST /coder/turn` は、`LLM_URL`、`LLM_MODEL`、`LLM_CONTEXT`、`AGENT_IDLE_TIMEOUT_S`、`JOB_LOCK_TIMEOUT_S` を使います。`POST /coder/audio` は、`LLM_URL`、後ろの 2 つと、カタログの `audio` を使います。

## タイムアウト

エージェントは「何も返ってこない時間」だけで打ち切ります。何かが返ってきている限り、全体にかかる時間では打ち切りません。この端末の上で 27B や拡散モデルを動かす都合上、時間がかかることはよくあるためです。上限は `.env` の `AGENT_IDLE_TIMEOUT_S`（既定 1200 秒 = 20 分）の 1 か所で変えます（変えたら LangGraph を再起動）。

| 待つもの | 「返ってきている」とみなすもの |
|---|---|
| ルータの 27B、検索用の llama-server の応答 | ストリームで届くトークン・思考トークン（応答はすべてストリームで受け取る） |
| llama-server の起動 | `/health` の応答（モデル読み込み中の 503 も含む） |
| ComfyUI の生成（タグ生成と画像生成） | その prompt の進捗イベント（ノードの実行、サンプラーの 1 ステップごとの進捗など）。ComfyUI の LM Connect ノードがルータを待つ時間（read timeout）も同じ値にする |
| ComfyUI のキューが空くのを待つ / もう片方のタブの処理を待つ | 相手の処理が続いていること（ComfyUI がキューに応答している、相手がロックの期限を延ばしている）。止まった相手のロックは 15 分の期限で外れる |
| cirka の `/coder/turn` | トークンと、待っているあいだ 5 秒ごとに送る状態通知 |
| cirka の `/coder/audio` | 進み具合と、処理のあいだ 5 秒ごとに送る通知 |

- 次のものは時間の上限を既定で持ちません（設定すれば掛かります）: 思考モードの検索全体（`SEARCH_WALL_CLOCK_S`）、主張の検証（`CLAIM_TIMEOUT_S`）、自律モード（`CONTROLLER_WALL_CLOCK_S`）、reader 1 体（`SEARCH_TOTAL_TIMEOUT_S`）、ほかのタブを待つ時間（`JOB_LOCK_TIMEOUT_S`、`SANDBOX_WAIT_S`）。量はラウンド・ページ・手数・主張の数で決まります。
- 次のものは短い上限を残しています。エージェント全体を止めるものではなく、その 1 件を諦めて先へ進むためのものです: Tor 経由の検索・ページ取得の HTTP リクエスト 1 回（`SEARCH_TIMEOUT_S`、30 秒。止まったページは飛ばします）、Tor の起動（`TOR_BOOTSTRAP_TIMEOUT_S`、90 秒）、reader の 1 ページの取得（`BONSAI_PAGE_TIMEOUT_S`、20 秒）、ComfyUI・ルータ・Docker への状態確認の HTTP リクエスト。
- チャットタブのコンテナ実行は 1 回 60 秒で止めます（モデルが書いたコードの安全のための固定の上限で、このリポジトリの規則で決めています）。
- 待ちの上限は `AGENT_IDLE_TIMEOUT_S` にまとめています（以前の `COMFYUI_TIMEOUT_S` などは削除してください）。LLM の設定は `LLM_URL` / `LLM_MODEL` / `LLM_CONTEXT` です（`setup-llm` が書きます）。
- cirka 側の上限は cirka の設定 `idle_timeout_s`（既定 1200 秒）です（[client/README.md](../client/README.md)）。
