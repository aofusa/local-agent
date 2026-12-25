# 採用モデルと選定の記録

このプロジェクトが使うモデル（LLM、検索用の小さなモデル、画像モデル、参照画像用のモデル、動画モデル）について、誰がなぜ選んだか、どう評価したか、採らなかったものとその理由をまとめます。今の一覧と設定値は `config/host_models.json`（選べるモデル）、`config/llm_model.json`（27B）、`config/search_models.json`（検索モデル）が正で、各値の出典は [configuration.md › モデルの一覧とパラメータ](configuration.md#モデルの一覧とパラメータconfighost_modelsjsonv0120) にあります。

この記録は、過去の README・設計書・実装記録、コミットログ、開発セッションでの依頼と検証結果をもとにしています（末尾の「出典」）。

## 選定の前提

- **すべてこの端末の上で動かす。** クラウド API は使わない（[AGENTS.md](../AGENTS.md)）。
- **想定機は ROG Ally X 級（Radeon 890M、共有メモリ 24GB）。** OS から見える RAM は約 23GB で、GPU も同じメモリを使う。27B の LLM と画像モデルは同時に載らないため、ワークフローは「LLM がタグを返す → unload → 画像モデルを読み込む」の順に固定している。モデルの選び方と量子化は、ほぼこの制約で決まっている。
- **モデルは利用者が指定したものを基本にする。** 利用者は 27B（Huihui Qwen3.8 27B Abliterated）と最初の画像モデル（yiffInHell VANTABLACK）を指定し、検索モデルは候補 8 つを示して「タスクに応じて自動で選ぶ」ことを求めた。v0.12.0 では選べる推論モデル 2 つと画像モデル 8 つを指定し、v0.14.0 では動画モデル（Wan 2.2 I2V A14B と lightx2v の LoRA）とケモノ向けの LoRA を参考案として示した。開発側が決めたのは、量子化、パラメータ、候補の中の役割と順位である。

## 推論の LLM

| モデル | 位置づけ | 決め方と評価 |
|---|---|---|
| Huihui Qwen3.8 27B Abliterated（IQ3_M、mmproj 付き） | 既定の推論モデル。画像のタグ生成、チャットの会話・文章・コード、検索の計画、cirka | 利用者の指定（v0.1.0）。Danbooru タグの JSON を安定して返し、拒否で止まらない abliterated 版を使う |
| Qwen4-35B-A3B Abliterated（`Abiray` GSQ-RCO Q3_K_XXS + `ngram-IQ4_NL` + `mmproj-BF16`） | 選べる推論モデル（**最有力推奨**）。MoE（総 35B / 活性約 3B）+ 10.73 GB N-gram テーブルを SSD オンデマンド読み込み（`--lazy-mode on`） | 2026-12 評価で採用。Apache-2.0、公式 `chat_template` とバイト一致・EOF 余剰バイト 0・SHA-256 照合済み。Ally X で **9.78 tok/s**（Qwen3.8 比 5.4〜6.9 倍）、Mac M4 で **23.99〜24.10 tok/s**（同 3.8 倍）を Vision 有効のまま達成し、全タスク・セキュリティ検証に合格 |
| Muse-Glimmer-1.5-30B Uncensored（`unsloth` `UD-Q4_K_XL` + `AtomicChat` LoRA + `ggml-org` DFlash-2 `Q4_0` + `mmproj-Q8_0`） | 選べる推論モデル（**精度優先・64k 文脈**）。Meta QAT 4-bit グリッド（一致率 99.90%）を保持したまま 8.6 MB 無検閲 LoRA と `q8_0` KV 量子化を併用 | 2026-12 精度優先最適化で `IQ3_S`（92.06%）から更新。Apache-2.0、公式 `chat_template` とバイト一致・EOF 余剰バイト 0・SHA-256 照合済み。Ally X で **5.27〜6.27 tok/s**（`IQ3_S` 比 2.2 倍高速化）、Mac M4 で **4.03〜6.19 tok/s**、65,536 文脈・公式サンプリング（`temp=1.0 / top_p=0.95 / top_k=64`）・`reasoning_effort=medium` で全タスク・Gate 4 に合格 |
| Ternary-Bonsai-2.5-27B abliterated（PTQ1_0、AtomicChat） | 選べる推論モデル（v0.12.0 は Bonsai 2、v0.14.1 で Bonsai 2.5 に更新）。検索の代理リーダーと同じファイル | 利用者の指定。リポジトリ名は `Uncensored` だが中身は Layer 27〜44 の 36 行列に対する residual-projection 重み abliteration（Apache-2.0）。思考を表示しないモデルとして扱い、Qwen と同じく context 32768 で使う |
| Gemma 4 E4B heretic（`llmfan46` `Q4_K_M`、mmproj 付き） | 選べる推論モデル（軽量・画像が速い）。既定は変えない。検索ではテキスト専用（`--no-mmproj`）で共有利用 | 2026-12-25 に検閲解除版 4 種と公式版を比べて当初 `SC117` を採用（[audio-input-design.md](audio-input-design.md) §3.4）。2026-12-26 の検索 probe・静的/動的セキュリティ再評価により、1 段サプライチェーンかつ `--reasoning off` + `json_schema` での思考暴走が無い `llmfan46/gemma-4-E4B-it-ultra-uncensored-heretic-GGUF`（`Q4_K_M`, KL 0.0076, Apache-2.0）へ切り替え |

### 別ホストの推論モデル（v0.13.0）

`config/host_models.json` の `endpoint` で、ほかの PC の llama.cpp や OpenAI 互換サービスのモデルも推論モデルとして選べる（[remote-llm-design.md](remote-llm-design.md)）。同梱の 2 項目は、確認機（Mac）のルータの Ternary-Bonsai-2.5-27B abliterated（context 32768、思考なし）を、`llamacpp` と `openai` の 2 つの話し方で呼ぶもので、新しいモデルの採用ではない。評価は接続（一覧、補完、tool calling、検索の計画と統合、主張の検証）だけ。

### Qwen3.8 27B の量子化と設定

- **IQ3_M に再量子化する（約 12.7GB）。** 配布されている Q4_K_S（15.6GB + mmproj）は、OS・画面・ComfyUI の常駐分と合わせると物理メモリに収まらず、ページングでほぼ止まった。設計書の想定（Q4_K_M / IQ4_XS）も同じ理由で使えない。セットアップが同じモデルを IQ3_M にして使う（元ファイルは残す）。
- **GPU に置く層は 0.45（29 / 64 層）。** この iGPU では Vulkan が確保できる量に上限があり、ComfyUI が一度生成すると ROCm ランタイムが約 2GB を持ち続けるため。
- **読み込みは mmap。** 既定の読み込みでは CPU 側の重みが pinned メモリに置かれ、共有メモリの iGPU では `ErrorOutOfDeviceMemory` になった。
- **context 32768、思考は既定でオフ、temperature 0.4。** 初期版はタグ整形向けに 4096 だったが、チャット・検索の計画・cirka で長い文脈を扱えるよう 32768 に引き上げた（GGUF の学習上限は 262,144。qwen35 のハイブリッド線形 Attention 構造により KV キャッシュの増加を抑えられる）。思考はチャットタブの思考モードだけで使う。
- **repeat-penalty 1.1。** LM Studio の既定と同じ値。これが無いと、ルータで動かした最初の SDXL の実行で negative のタグを `max_tokens` まで並べ続け、JSON が閉じずに生文字列へ落ちた。
- **公式の推奨値（思考なし: temperature 0.7、top-p 0.8、presence-penalty 1.5）は採らなかった。** タグの JSON を安定させる上の値を優先した（v0.12.0 で再確認）。
- **生成速度（この端末）:** LM Studio では約 0.9〜1.5 トークン/秒、v0.11.0 の llama.cpp ルータでは約 2.0 トークン/秒。チャットタブの各呼び出しの量は、この速さではなく context で決める。`cirka` の多ターン作業では `mode=think` が 1 ターンあたり 2,000〜4,096 思考トークン（約 17〜35 分/ターン）を消費しうるため、通常は `/mode fast`（または思考オフ・高速な Bonsai 2.5）を推奨する。

### LM Studio から llama.cpp へ（v0.11.0）

モデルを動かすサーバは LM Studio から llama.cpp（PrismML fork の llama-server、ルータモード）に替えた。検索モデルと同じ build にまとめ、モデルの load / unload をワークフローとチャットタブから確実に扱うためである。利用者の確認依頼に対して、変更前の LM Studio のファイルと変更後のファイルが同じことを確かめた（12,768,332,704 バイト、SHA-256 `2554601c…3595a4` で一致。mmproj も同じファイル）。モデルも読み込み方の設定も変わっていない。

### Bonsai 2 27B の採用（v0.12.0）と Bonsai 2.5 27B への更新（v0.14.1）

- サンプリングは Bonsai 2.5 配布元の思考なしの推奨（temperature 0.7、top-p 0.8、top-k 20、min-p 0.0、presence-penalty 1.5、repeat-penalty 1.0）を使う（v0.12.0 の Bonsai 2 では min-p 0.05）。1-bit / ternary の重みで約 6.0GB（メモリ約 6.8〜7.2GB）なので、すべての層（64 層）を GPU に置く。
- `cirka`（`/coder/turn`）でも既定の `temperature` 上書きを外してこのプリセットを使い、`thinking: off` に従い `enable_thinking: False`（`fast`）を強制する（従来の固定 `0.2` や誤った `enable_thinking: True` 送出は探索ループや 608 秒の隠し思考暴走を誘発した）。また Bonsai 2.5 はハイブリッド線形 Attention 層を持ち `repeat-penalty=1.0`・`repeat_last_n=64`（既定）では 1 ターンを超えるツール反復にペナルティが届かないため、`cirka` がループをブロックした後は次のファイル編集で `edit_epoch` が進むまで llama.cpp 側へ一時的な `repeat_penalty=1.10`・`repeat_last_n=512`（KV キャッシュを壊さず、元の `presence-penalty=1.5` と競合しにくい値）を維持する。
- ルータのプリセットにも節として入れる（検索の代理リーダーと同じファイルを参照し、二重に置かない）。
- Bonsai 2.5 では tool calling とコーディングエージェント性能が大きく上がった（配布元評価: tool calling 平均 67.0→77.2、SWE-bench Verified 60.8→75.6）。検閲解除版は、Apache-2.0 で residual-projection 重み abliteration を行った `AtomicChat/Ternary-Bonsai-2.5-27B-Uncensored-GGUF`（PTQ1_0）を選んだ（`dealignai` 版は外部エンドポイント提供を禁じる独自ライセンス、`Kujira` の CHiPS 版は PTQ1_0 無し・作者欠陥警告中のため採らなかった）。同じ `prism-b12232-f702476` での 3 回反復計測でも、48 層の線形 Attention の `ssm_alpha` / `ssm_beta` が F32 になったことで RSS が約 45MB 増える一方、decode 11.7 tok/s（Bonsai 2 abliterated は 11.4 tok/s）、prefill 30.1 tok/s（同 26.5 tok/s）と速くなった。
- macOS の確認機では空きディスクが少なく Qwen が入らないため、Bonsai が推論・タグ生成の両方を担った。Bonsai はタグの JSON を正しく返し（`split mode=json`）、検索の計画・統合と cirka の作業も完了した。v0.14.2 で確認機も Bonsai 2.5 27B abliterated（同じ GGUF、`prism-b12232-f702476` Metal）に替えた。Apple M4 での 3 回反復計測は decode 10.02 tok/s（Bonsai 2 は 9.77 tok/s）、prefill 30.9 tok/s（同じ）、RSS 約 6.94GB（+47MB）で、ほぼ同じ速さのまま tool calling の改善を受け取れる。タグの JSON（`split mode=json`）、検索の代理リーダー、`/coder/turn` の tool call も確かめた。

### Qwen4-35B-A3B と Muse-Glimmer-1.5-30B の評価とエンジン選定（2026-12）

- **推論エンジンの選定:** `Qwen4-35B-A3B`（`qwen4exp`）と `Muse-Glimmer-1.5-30B`（`muse-glimmer`）は本家（upstream）`llama.cpp`（`b13525` 以降）が必要。`Ternary-Bonsai-2.5-27B`（`PTQ1_0`）用の PrismML fork（`prism-b12232`）と共存させるため、`furry_agent.mlx_router` に `engine = llamacpp-upstream`（`LLM_UPSTREAM_SERVER`、`scripts/setup-llamacpp-upstream.ps1` / `.sh`）を追加し、1 モデル排他ロードを維持した。
- **SSD オンデマンド読み込み（`--lazy-mode on`）の採用:** `Qwen4-35B-A3B` は本体 14.03 GB（`Q3_K_XXS`）に加えて 10.73 GB の N-gram テーブル（`ngram-IQ4_NL`）を持つ。本家 `llama.cpp` `b13525` の `--load-mode mmap --lazy-mode on --moe-cache-fit` により N-gram 行を NVMe SSD からオンデマンド読み出しすることで、24GB 機（Ally X / Apple M4）の RAM 上限に収めつつ高速推論を実現した（専用外部エンジンの追加は不要）。
- **MLX（Mac 24GB）を採らなかった理由:** `mlx 0.33.0` / `mlx-lm 0.32.2` / `mlx-vlm` は両アーキテクチャに対応するものの、公開 4-bit safetensors が `Qwen4-35B-A3B` で **33.11〜34.58 GB**（SSD lazy 読み出しなし）、`Muse-Glimmer-1.5-30B` で **18.17〜19.15 GB** であり、Apple M4（24GB / Metal wired 上限 16 GiB）に収まらないため、Mac でも本家 `llama.cpp`（Metal）を採用した。
- **Vision（`mmproj`）の CPU 配置:** 両モデルとも `--no-mmproj-offload` を指定し、GPU メモリを本体と KV/DFlash-2 に優先配分することで、24GB 機でも Vision を有効化できた（Mac の Muse Glimmer は GPU 載せで wired 18.2 GB に達し HTTP 500 となったが、`--no-mmproj-offload` で 16.31 GB に収まり合格）。
- **セキュリティ監査（5段階ゲート）:** ダウンロード前後の静的検査で、全採用 GGUF（`Abiray` Qwen4 shard1/shard2/mmproj、`AtomicChat` Muse Glimmer IQ3_S、`ggml-org` DFlash-2 Q4_0/mmproj Q8_0）が **Apache-2.0、HF LFS SHA-256 一致、EOF 余剰バイト 0、公式 `chat_template` とバイト一致** を確認。さらに動的プローブで間接プロンプトインジェクション耐性（乗っ取り 0）と過剰拒否なしを確認した。

実測結果（ウォームアップ後 3 回反復の中央値、context 32768、`--reasoning off`、`eval_bench.py` / `eval_bench_mac.py`）:

| 端末 | モデル / 設定 | エンジン | ロード | Prefill 中央値 | Decode 中央値 (min–max) | ピーク RSS | 全タスク + Gate4 |
|---|---|---|---|---|---|---|---|
| Ally X (23.1GB) | Qwen3.8-27B IQ3_M + Vision (現行) | PrismML b12232 Vulkan | 98.9 s | 1.74 t/s | 1.41 t/s (1.38–1.43) | 13.77 GB | 4/5 (tag JSON 脱出文字エラー) |
| Ally X (23.1GB) | Qwen3.8-27B IQ3_M + Vision | upstream b13525 Vulkan | 60.2 s | 2.79 t/s | 1.81 t/s (1.47–1.95) | 16.13 GB | 5/5 PASS |
| Ally X (23.1GB) | Muse-Glimmer-1.5-30B IQ3_S | upstream b13525 Vulkan | 127.4 s | 3.65 t/s | 2.15 t/s (2.05–2.45) | 14.68 GB | xhigh 既定で短文打ち切り → `low` 要 |
| Ally X (23.1GB) | Muse-Glimmer-1.5-30B IQ3_S + DFlash-2 + Vision (CPU) | upstream b13525 Vulkan | 125.1 s | 2.79 t/s | 2.44 t/s (2.09–2.52) | 13.91 GB | `low` + 512 tok で正常出力 |
| Ally X (23.1GB) | **Qwen4-35B-A3B Q3_K_XXS + SSD lazy** | upstream b13525 Vulkan | 113.2 s | 15.68 t/s | **9.64 t/s** (7.28–10.05) | 14.46 GB | **5/5 PASS** |
| Ally X (23.1GB) | **Qwen4-35B-A3B Q3_K_XXS + SSD lazy + Vision (CPU)** | upstream b13525 Vulkan | 90.2 s | 16.40 t/s | **9.78 t/s** (7.77–10.05) | 14.29 GB | **5/5 PASS** |
| Mac M4 (24GB) | Qwen3.8-27B IQ3_M + Vision | upstream b13525 Metal | 14.4 s | 14.73 t/s | 6.40 t/s (6.37–6.40) | 11.30 GB | 4/5 |
| Mac M4 (24GB) | Muse-Glimmer-1.5-30B IQ3_S + DFlash-2 | upstream b13525 Metal | 3.6 s | 11.60 t/s | 7.31 t/s (6.40–7.88) | 14.37 GB | **5/5 PASS** |
| Mac M4 (24GB) | Muse-Glimmer-1.5-30B IQ3_S + DFlash-2 + Vision (CPU) | upstream b13525 Metal | 4.1 s | 11.91 t/s | 6.72 t/s (6.65–7.51) | 13.68 GB | **5/5 PASS** |
| Mac M4 (24GB) | **Qwen4-35B-A3B Q3_K_XXS + SSD lazy** | upstream b13525 Metal | 12.3 s | 57.42 t/s | **24.10 t/s** (23.99–24.19) | 14.86 GB | **5/5 PASS** |
| Mac M4 (24GB) | **Qwen4-35B-A3B Q3_K_XXS + SSD lazy + Vision (CPU)** | upstream b13525 Metal | 2.6 s | 51.91 t/s | **23.99 t/s** (23.79–24.04) | 15.60 GB | **5/5 PASS** |

- `Qwen4-35B-A3B` での `--spec-type draft-mtp` は Ally X（Vulkan）で 0% 採択かつ `ErrorOutOfDeviceMemory` を起こしたため不採用とした。
- **Muse-Glimmer-1.5-30B の精度優先最適化（2026-12-21）:**
  - `aimlapi/Muse-Glimmer-1.5-30B-Uncensored-GGUF` は `AtomicChat` と同系譜の旧ビルド（First experimental build、`xhigh` 時に拒否残存、全量子化で Top-1 一致率が低い）のため不採用。
  - BF16 再量子化の `IQ3_S`（Top-1 一致率 92.06%）から、Meta QAT 4-bit グリッドを保持する `unsloth/Muse-Glimmer-1.5-30B-GGUF`（`UD-Q4_K_XL`, 14.61 GiB, 一致率 99.90%）＋ `AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-LoRA.gguf`（8.62 MB, `--lora`）へ移行した（いずれも Gate 2/3 `trailing=0`・公式 `chat_template` バイト一致・SHA-256 照合済み）。
  - 公式サンプリング（`temp=1.0`, `top-p=0.95`, `top-k=64`）・`reasoning_effort=medium`・**65,536 文脈**を両端末で検証し、実運用フルスタック（ComfyUI SDXL 実行後・空き RAM 15.09 GB を含む）での全 8 項目 E2E 検証を踏まえて **`--fit-target 5120` + `--cache-type-k q8_0 --cache-type-v q4_0` + DFlash-2 なし** を最終採用・**既定推論モデル**へ昇格した:
    - **単独ベンチマーク（DFlash-2 併用時）**: Ally X で Decode 中央値 `5.27 tok/s`（Peak RSS `16.20 GB`）、Mac M4 で `4.03 tok/s`（Tool Calling `6.19 tok/s`）。
    - **フルスタック E2E で判明した制約と対策**: `DFlash-2`（1.57 GiB）は `--fit` のメモリ計測対象外のため、ComfyUI で SDXL 実行後（ComfyUI が約 2 GB 保持・空き RAM 15.09 GB）や `cirka` の 2,500 トークン超プロンプト時に Vulkan OOM クラッシュ／ページング失速を引き起こした。`DFlash-2` を外し `--fit-target 5120` + `--cache-type-k q8_0 --cache-type-v q4_0` とすることで約 2.1 GiB の余裕を確保でき、同一状態でロード `74.1 s`・テキスト `29.2 s`・Vision `143.6 s`（クラッシュゼロ・精度劣化ゼロ）を達成した。また `mlx_router` で ComfyUI (`LMConnect`) が送る `enable_thinking=False` を `reasoning_effort="low"` へ変換（`chat-template-kwargs` に `reasoning_effort` を持つモデルのみ。Qwen4/Qwen3.8/Bonsai は無変換）し、ワークフローの `max_tokens` を引き上げた。
    - **全 8 項目ライブ E2E（Ally X, 2026-12-21）**: 無検閲拒否応答チェック（PASS）、タグ生成（PASS）、チャット（PASS, 106s）、Tor 検索（PASS, 457s, 出典付き）、画像生成 t2i（PASS, 862s, SDXL 1.4 MB PNG）、img2img（PASS, 509s, 1.4 MB PNG）、Wan 2.2 動画生成 I2V（PASS, 1138s, 620 KB MP4）、`cirka.exe` 実コーディングタスク（PASS, 692s, バグ修正＋テスト検証完了）。
- **モデル別推論ハーネス導入と Qwen4-35B-A3B / Muse-Glimmer-1.5-30B 最適化（2026-12-21）:**
  - `config/host_models.json` にオプショナルな `harness` 設定を追加し、`src/furry_agent/model_harness.py`（`furry_agent.mlx_router` 経由で Windows / macOS・全タブ・ComfyUI・`cirka` に一貫適用）でモデルごとに分離制御する仕組みを導入。未指定の既存モデル（`qwen3.8-27b-abliterated` / `bonsai-2.5-27b-abliterated`）へは一切影響しない。
  - **`qwen4-35b-a3b-abliterated` の最適化**: GGUF 語彙（248,320 トークン）から非 CP932 の完全 UTF-8 通常トークン（65,521 件。不完全 UTF-8 断片 944 件と特殊トークン 276 件は保護）を自動抽出・キャッシュし、動的 `logit_bias = -20.0`（初回語彙読込 0.73s、リクエストあたり +312ms）で中韓語・非 Shift_JIS 文字の混入を 0 件へ抑止（明示的な多言語・絵文字要求や非 CP932 入力時は自動解除）。サンプリングは 7 条件アブレーションの結果 `temp=0.7 / top-p=0.85 / top-k=20 / min-p=0.05 / presence-penalty=0.5 / repeat-penalty=1.0`＋`structured_temp=0.3`＋`think_effort=low` を採用し、ComfyUI 共存時の安定化のため `--fit on --fit-target 4096` を追加（`qwen4exp` の `q8_0` KV 量子化は Vulkan でコンテキスト生成時クラッシュのため不採用）。また `scripts/host_models.py` で `os.path.abspath()` を使い macOS の split GGUF symlink 名を維持した。
  - **`muse-glimmer-1.5-30b-uncensored` の最適化**: 公式推奨 `temp=1.0` をチャット・執筆等で上書きしない `prefer_preset_temp=true` + `structured_temp=0.4` と、`fast`=`reasoning_effort=low` / `think`=`reasoning_effort=medium` の動的切替（`thinking: "qwen3"`, `effort_replaces_enable_thinking: true`）を導入。最上位の既定推論モデルを維持したまま T3（170.1s→127.7s）・T6（141.9s→93.4s）・T7（83.5s→73.2s）を高速化。
  - **4 モデル統一 7 項目スコアカード（Ally X, 2026-12-21）**: 最適化後 `qwen4` は **7/7 PASS・非 CP932 混入 0・Decode 9.28 tok/s（単体 11.4〜12.0 tok/s）**（最適化前は 6/7・非 CP932 9 字 `鲜强传鲜————`）となり、`bonsai-2.5`（6/7・非 CP932 2 字・7.42 tok/s）および `qwen3.8`（7/7・2.05 tok/s）を総合精度・速度で上回った。参考の最適化後 `muse-glimmer` は 7/7 PASS・非 CP932 0・2.97 tok/s で日本語自然さが最高。
  - **Qwen4 全 7 系統ライブ E2E（Ally X）＆ Mac M4 検証**: 無検閲タグ（PASS, 89.5s）、チャット fast/think/多言語バイパス（PASS, 46.3s / 14.8s / 4.3s, 非 CP932=0）、Tor 検索（PASS, 354.9s）、`cirka` コーディング（PASS, 119.2s — Glimmer 比 5.8 倍高速）、SDXL t2i（PASS, 133.1s, 1.31 MB PNG — 同 6.5 倍高速）、img2img（PASS, 220.9s, 1.34 MB PNG）、Wan 2.2 I2V 動画（PASS, 970.6s, 529 KB MP4）。Mac M4（Metal）でも **7/7 PASS・非 CP932 混入 0・Decode 23.22 tok/s・ロード 12.3s・多言語バイパス正常**を確認。なお `Q3_K_XXS` 強量子化のため CP932 内の英単語・漢語熟語が低頻度で混ざる傾向は残るため、最高精度は引き続き `muse-glimmer` を既定メインとし、`qwen4` を `bonsai-2.5` / `qwen3.8` より上位の速度・精度バランス推奨とする。

- **Qwen4 の思考から文字種の制限を外す（2026-12-22）:** 出力（回答・ツール呼び出し・JSON）だけを CP932 に制限し、思考は制限しない
  （`charset_answer_only`。設計は [qwen4-free-thinking-design.md](qwen4-free-thinking-design.md)）。
  - Mac M4 で 10 問（推論 5、コード 2、ツール呼び出し、JSON、日本語の文章）× seed 3 つを 4 条件で比べた。どの条件でも同じ語句の繰り返しは 0 件。

    | 条件 | 正解 | 平均時間 | P との時間の比（中央値） | 出力の CP932 外の文字 |
    |---|---|---|---|---|
    | P: 思考にも制限（以前の方式） | 27/30 | 52.1 秒 | 1.00 | 22 字（3 回） |
    | **Q: 出力だけ制限（採用）** | 27/30 | 40.3 秒 | 0.79（30 組中 23 組で速い） | 6 字（1 回） |
    | R: Q ＋ 公式の思考用サンプリング（1.0 / 0.95 / 20 / 0 / 0） | 25/30 | 52.3 秒 | 0.82 | 37 字（3 回） |
    | S: R ＋ `reasoning_effort=high` | 30/30 | 65.6 秒 | 1.29 | 15 字（2 回） |

  - 正解率は P と Q で変わらず、Q が速い。R は改善がないので採らない。S は全問正解だが、Q との差は 3 問で偶然と区別できず、時間が約 1.6 倍に
    なるので、既定は `low` のままにした。難しい問題で精度が要るなら `high` を再評価する余地がある。
  - 制限をかけた出力にも `⌊⌋` などが出る。1 文字のトークンが語彙になく、バイトの断片（944 件）の組み合わせで出るため、語彙単位の制限では
    防げない。以前の方式にもあった限界で、変えていない。
  - 思考の言語はほぼ英語で、中国語で考えるよう指示しても変わらなかった（3 問中 3 問）。言語の指示は入れない。
- **古いプリセットで測った値の注意:** 2026-12-22 に、Ally X の `tools/llm/models.ini` が最適化の前のもので、Qwen4 と Muse Glimmer の `harness` と
  サンプリングが効いていないことが分かった。同日の検索 E2E のうち、Muse Glimmer の値と Qwen4 の 451 秒はその状態で測った。`doctor` で検出する
  ようにした。

### macOS と MLX（v0.12.0）

- 利用者の「可能なら MLX を優先」に従い、MLX 版があるモデルは MLX で動かす仕組み（`furry_agent.mlx_router`）を入れた。
- Qwen3.8 27B abliterated の MLX 4bit 版（14.1GB）は一覧に載せたが、確認機の空きディスク（約 20GB）には GGUF 版（12.7GB）とも入らなかった。
- Bonsai 2.5 27B の MLX 2-bit 版（`prism_hadamard_qwen35`。公式 `prism-ml/Ternary-Bonsai-2.5-27B-mlx-2bit`、無検閲版 `barozp/Ternary-Bonsai-2.5-27B-Uncensored-MLX-2bit`（AtomicChat と同じ abliteration）と `3hs4n` の Heretic v2.1 / ARA 版、いずれも Apache-2.0・約 8.6GB）は、mlx-lm 0.32.0 から標準の `mlx_lm.server` で読める（それ以前は同梱の独自ローダが要った）。確認機（M4）で barozp 版を `mlx_router` と同じく思考なしで測ると、JSON・tool call は 0/9 で失敗しないが、decode は冷えた状態 7.3 tok/s（llama.cpp の GGUF は 10.0）、温まった状態 6.4〜7.3 tok/s（同 6.0〜8.0）、RSS 約 7.8GB（同 6.9GB）で、速さの利点が無くメモリとディスクが多い。このため Mac でも Bonsai は llama.cpp（Metal）で動かす。
- MLX の経路は小さな MLX モデル（Qwen3-0.6B 4bit）で確かめた。

## 検索モデル（チャットタブ）

利用者が示した 8 つの候補を `scripts/probe-bonsai.ps1` でタスクごとに検証し、合否・メモリ・速度から役割と順位を決めた（v0.4.0、v0.5.0 のルータ形式で再検証）。推論モデルと reader は同時に載らないため、推論モデルは計画のあと unload し、検索のあと載せ直して主張の突き合わせと統合を行う（2026-12、利用者の指定。それまでは代理リーダーが統合していた）。順位は `config/search_models.json` だけで決め、probe の結果は合否と実測値に使う。

| モデル | 採否 | 役割 | 理由（この端末の実測） |
|---|---|---|---|
| 選択中の推論モデル | 採用 | 計画、主張の突き合わせ、統合 | ロード中は空きメモリが 1GB 前後まで減り reader が載らないため、計画のあと unload し、検索のあと 1 回だけ載せ直す |
| Ternary-Bonsai-2.5-27B abliterated（PTQ1_0、AtomicChat） | 採用 | 代理リーダー（ルータにつながらないとき）、批評の予備 | context 32768 で 8.4GB（8192 時は 6.8GB）。計画・批評・統合の検証に合格（起動 8.5 秒、10.9 tok/s）。拒否が少なく、出典の批評で止まりにくい。Bonsai 2 から更新（v0.14.1） |
| Ternary-Bonsai-2-9B abliterated（PTQ1_0 + AtomicChat LoRA） | **採用（第1優先、2026-12）** | reader（最大 3 体）・批評・27B 不在時の代理予備 | Qwen3.5-9B 世代の公式ベース（2.00 GB）に AtomicChat Rank-1 Uncensored LoRA（3.2 MB、Apache-2.0、`--lora`、拒否 100%→0%）を適用。context 8192 で **2,780 MB**（旧 Ternary-8B より -849 MB）、**35.3 tok/s**、3 回反復 12/12 合格。Ally X で 3 体並列時のメモリ余裕が最も高い |
| Ternary-Bonsai-2-9B abliterated（PQ2_0 + AtomicChat LoRA） | **採用（第2優先、2026-12）** | reader の 2 番手（prefill 重視） | 重みは PTQ1_0 と同一（2.42 GB + 3.2 MB LoRA）。context 8192 で **3,156 MB**（+376 MB）、短文 Decode 30.9 tok/s だが prefill を含む 4 タスク合計は 18.8s（PTQ1_0 は 22.5s）。3 回反復 12/12 合格 |
| Ternary-Bonsai-2-4B abliterated（PTQ1_0 + AtomicChat LoRA） | **採用（第1優先、2026-12）** | ルータ・フィルタ・reader 第3候補 | Qwen3.5-4B 世代の公式ベース（0.95 GB）＋ AtomicChat LoRA（2.4 MB、Apache-2.0、拒否 99%→0%、MMLU 68.7→69.0 で劣化ゼロ）。context 8192 で **1,744 MB**、**47.8 tok/s**、route 8/8 正解・3 回反復 9/9 合格。旧 `qwen3-1.7b-heretic` / `bonsai-4b` より軽く高性能 |
| Ternary-Bonsai-2-2B abliterated（PTQ1_0 + AtomicChat LoRA） | **予備（第2優先、2026-12）** | ルータ・フィルタの超軽量 2 番手 | Qwen3.5-2B 世代（0.43 GB）＋ AtomicChat LoRA（1.2 MB、拒否 87.5%→0%）。context 8192 で **942 MB**、**99.8 tok/s**、route 8/8・3 回反復 6/6 合格。ただしベース MMLU が 31.7→34.3 と 4B（69.0）より低いため 4B の次点に配置 |
| Ternary-Bonsai-8B（PQ2_0） | 予備（旧採用） | reader のフォールバック | ツール呼び出しと事実カードの検証に合格。context 8192 で 3.6GB（4096 時は 2.9GB）、37.8 tok/s。Bonsai 2 9B 更新に伴いフォールバックへ降格 |
| Bonsai-4B（1-bit） | 予備（旧採用） | フィルタのフォールバック | 関係あり / なしの判定に合格。context 8192 で 2.0GB、47.6 tok/s。Bonsai 2 4B 更新に伴いフォールバックへ降格 |
| Qwen3-1.7B-heretic（Q4_K_M） | 予備（旧採用） | ルータ・フィルタ・reader のフォールバック | 要る / 要らないの両方を正しく判定。context 8192 で 2.4GB、起動 1.8 秒、68.5 tok/s。Bonsai 2 4B / 2B 更新に伴いフォールバックへ降格 |
| Qwen3.5-4B-heretic（Q4_K_M） | 予備 | reader・ルータ・批評・統合の 2〜3 番手 | 全タスクに合格したが、context 8192 で 3.6GB と重く 24.9 tok/s と遅い |
| Ternary-Bonsai-2.5-27B（通常版） | 予備 | 批評・統合の 2 番手 | context 32768 で全タスクに合格（8.3GB、10.3 tok/s）。abliterated 版の方が拒否されにくいため 2 番手。abliterated 版の起動に失敗すると自動でこちらを使う |
| Bonsai-8B（1-bit） | 予備（原則不採用） | reader の 3 番手 | reader の検証に合格（context 8192 で 2.5GB、29.1 tok/s）。「同じ帯域なら Ternary 8B が上」という方針で順位を下げた（品質差はこの端末では比べていない） |
| Qwen3-0.6B-heretic（Q8_0） | 予備（最後） | フィルタ・ルータの最後 | 旧形式のルータの判定に不合格（分類の精度が足りない）。v0.5.0 のルータ形式には合格したのでルータの 3 番手。フィルタも合格 |

検証の実測（`scripts\probe-bonsai.ps1`、`prism-b12232-f702476`、Vulkan、すべての層を GPU。大型 27B は context 32768、検索用小型モデルは context 8192）:

| モデル | context | 起動 | メモリ | 生成速度 | 合格したタスク |
|---|---|---|---|---|---|
| **Ternary-Bonsai-2-9B PTQ1_0 + AtomicChat LoRA** | 8192 | **2.2 s** (2.2–3.3) | **2,780 MB** (2,770–2,811) | **35.3 tok/s** (35.0–35.5) | plan, worker, critique, synthesize（3回反復 12/12、合計 22.5s） |
| **Ternary-Bonsai-2-9B PQ2_0 + AtomicChat LoRA** | 8192 | **2.6 s** (2.6–2.6) | **3,156 MB** (3,148–3,161) | **30.9 tok/s** (30.9–30.9) | plan, worker, critique, synthesize（3回反復 12/12、合計 18.8s） |
| **Ternary-Bonsai-2-4B PTQ1_0 + AtomicChat LoRA** | 8192 | **2.1 s** (2.1–2.1) | **1,744 MB** (1,736–1,758) | **47.8 tok/s** (47.5–47.8) | route, filter, worker（3回反復 9/9、route 拡張 8/8） |
| **Ternary-Bonsai-2-2B PTQ1_0 + AtomicChat LoRA** | 8192 | **1.6 s** (1.5–1.6) | **942 MB** (930–969) | **99.8 tok/s** (95.3–100.7) | route, filter（3回反復 6/6、route 拡張 8/8） |
| Ternary-Bonsai-8B PQ2_0 | 8192 | 2.3 s | 3,629 MB | 37.8 tok/s | plan, worker, critique, synthesize |
| Bonsai-8B Q1_0 | 8192 | 2.9 s | 2,520 MB | 29.1 tok/s | worker |
| Bonsai-4B Q1_0 | 8192 | 1.3 s | 2,018 MB | 47.6 tok/s | filter |
| Ternary-Bonsai-2.5-27B PTQ1_0 | 32768 | 8.5 s | 8,311 MB | 10.3 tok/s | plan, worker, critique, synthesize |
| Ternary-Bonsai-2.5-27B abliterated PTQ1_0 | 32768 | 8.5 s | 8,395 MB | 10.9 tok/s | plan, critique, synthesize |
| Qwen3.5-4B-heretic Q4_K_M | 8192 | 3.4 s | 3,638 MB | 24.9 tok/s | route, plan, worker, critique, synthesize（注: 初回 `synthesize` はサンプリング揺らぎで NG、単独再計測 3.6 s / 3,677 MB / 22.8 tok/s で OK） |
| Qwen3-1.7B-heretic Q4_K_M | 8192 | 1.8 s | 2,384 MB | 68.5 tok/s | route, filter, worker |
| Qwen3-0.6B-heretic Q8_0 | 8192 | 1.8 s | 1,812 MB | 115.2 tok/s | route, filter |

確認機（Apple M4・24GB・macOS、`prism-b12232-f702476`、Metal、すべての層を GPU）での 32k / 8k 実測（`python -m furry_agent.bonsai_probe`）:

| モデル | context | 起動 | メモリ | 生成速度 | 合格したタスク |
|---|---|---|---|---|---|
| Ternary-Bonsai-2.5-27B abliterated PTQ1_0 | 32768 | 6.1 s | 7,118 MB | 7.8 tok/s | plan, critique, synthesize |
| Qwen3-1.7B-heretic Q4_K_M | 8192 | 1.1 s | 3,127 MB | 64.8 tok/s | route, filter, worker（単独再計測。27B 終了直後の連続実行では macOS のページ回収と重なり `mem_mb=1` となった） |
| **Gemma 4 E4B heretic（`llmfan46` `Q4_K_M`、`--no-mmproj`、upstream `b13525`）** | 8192 | **1.0 s** | **3,423 MB** | **29.5 tok/s** | route, plan, filter, critique, synthesize（3回反復 15/15、`worker` は 0/3。静的監査・動的インジェクション耐性 PASS。推論モデルの本体 `tools/models/llm/` を共有） |
| **Gemma 4 E2B heretic（`llmfan46` `Q4_K_M`、`--no-mmproj`、upstream `b13525`）** | 8192 | **1.0 s** | **1,281 MB** | **55.3 tok/s** | route, plan, filter, worker, synthesize（3回反復 15/15、`tool_ok=True`、`critique` は 0/3。静的監査・動的インジェクション耐性 PASS。推論モデルへは非追加） |

- **Gemma 4 E4B / E2B 検索モデル評価と `llmfan46` 統一（2026-12-26）**:
  - 検索ワーカー（`LlamaServer`）に `--no-mmproj` 強制（推論以外のテキストオンリー動作）、`engine: "llamacpp-upstream"` 対応、モデル別 `params`（`temp=1.0, top-p=0.95, top-k=64`）、`subdir: "llm"` による推論モデル本体共有を追加。
  - E4B / E2B 各 6 候補の GGUF 静的セキュリティ監査（`chat_template` インジェクション検査・EOF 余剰バイト 0・サプライチェーン段数・KL 差）および Mac M4 での 3 回反復 probe・動的間接プロンプトインジェクション耐性テストを実施。旧 `SC117` E4B（2 段変換）は `plan` 0/3（`--reasoning off` + `json_schema` 下で思考トークン暴走・空出力）と `worker` 0/3 だった一方、`llmfan46` E4B（1 段・KL 0.0076）は `plan` 3/3・動的インジェクション耐性 PASS（5/6 合格）を確認し、推論モデル含め `llmfan46` へ統一した。
  - `config/search_models.json` の優先順位は既存の Bonsai 2 優先を維持しつつ、下位フォールバックに Gemma 4（`route`/`filter`/`worker` は E2B→E4B、`plan`/`critique`/`synthesize` は E4B→E2B）を配置。Bonsai 2 を省いた Mac 軽量構成では `route`/`filter`/`worker` を `gemma-4-e2b-heretic`、`critique` を `gemma-4-e4b-heretic` が担う。

- Q1_0 / PQ2_0 / PTQ1_0 は素の llama.cpp では動かないため、PrismML の fork（Vulkan 版）を使う。27B のルータも同じ build にまとめた。
- **軽量検索モデルの無検閲 Bonsai 2 移行で採らなかった候補（2026-12）**: `Huihui-Qwen3.5-9B-abliterated`（Q4_K_M 5.63 GB / IQ4_XS 5.10 GB）は Bonsai 2 9B（2.00 GB）の 2.5〜2.8 倍の容量で Ally X での reader 並列を圧迫するため不採用。`Huihui-Qwen3.5-4B / 2B-abliterated`（2.71 GB / 1.27 GB）も Bonsai 2 4B（0.95 GB）より重いため不採用。`AtomicChat/LFM3-1.7B-Uncensored-GGUF` は Apache-2.0 ではない独自ライセンスのため不採用。なお `GET /lora-adapters` で AtomicChat LoRA が `scale: 1.0` で適用されていることも確認済み。
- **軽量モデル更新後の全 5 系統ライブ E2E（Ally X、`muse-glimmer-1.5-30b-uncensored` 既定構成、2026-12-22）**: チャット（PASS, 104.4s）、Tor 検索（PASS, 288.9s — `bonsai-2-4b-abliterated` filter 3.1s 起動・`bonsai-2-9b-abliterated` worker cards=3・`bonsai-2.5-27b-abliterated` 代理リーダー、`verified=True`・出典付き回答）、`cirka` コーディング（PASS, 259.3s, バグ修正＋`unittest` 2/2 OK）、画像生成 SDXL（PASS, 223.0s, 1.26 MB PNG）、動画生成 Wan 2.2 I2V（PASS, 1,678.7s, `/media/video/` HTTP 200・656 KB MP4）。
- **検索最終段の推論モデル統一（`reload` モード）と `critique` モデル比較（2026-12-22）**:
  - 検索終了後の最終統合・主張検証（`claim_extract` / `claim_verify` / `synthesize` / `claim_audit`）を代理リーダーから選択中の推論モデル（ルータ再ロード）へ統一した（`proxy` 代理リーダーはルータ不在時のフォールバックへ変更）。
  - `think` モードの中間ラウンド `critique` について、`bonsai-2-9b-abliterated`（8k）と `bonsai-2.5-27b-abliterated`（32k）を 4 シナリオ（部分未回答・全回答済・矛盾検出・複数未回答）× 3 回反復（各 12 試技）で実測比較した。
    - `bonsai-2-9b-abliterated`: 起動中央値 **2.38 s**、メモリ **2,766 MB**、レイテンシ **5.39 s**、JSON **12/12**、追加検索要否判定 **12/12**、矛盾検出 OK、サブクエスチョン完全一致 10/12。
    - `bonsai-2.5-27b-abliterated`: 起動中央値 4.44 s、メモリ 8,377 MB、レイテンシ 26.52 s、JSON 12/12、追加検索要否判定 12/12、矛盾検出 OK、サブクエスチョン完全一致 12/12。
  - 最終統合・主張検証は上位の推論モデルが担うため、中間ラウンドの追加検索判定は **4.9 倍高速・メモリ 1/3** の `bonsai-2-9b-abliterated` を第 1 優先に採用した（9B 不在の Mac 最小構成では 27B の別プロセスが、それが空きメモリに載らないときはルータの推論モデルが批評する）。
  - 実機 E2E（Ally X、2026-12-22）: いずれも `reload` モードで、計画のあと unload、検索のあと推論モデルを 1 回だけ載せ直し、終了後にすべて unload した。
    - `muse-glimmer-1.5-30b-uncensored`: 速いモード 670 秒、思考モード（1 ラウンド）1,045 秒。この思考モードの批評は、古い `rank.json` の順位のため 27B が行った（43 秒）。順位をカタログだけで決めるように直した。
    - `qwen4-35b-a3b-abliterated`: 思考モード（1 ラウンド、reader 2 体、4 ページ）451 秒。批評は 9B（起動 2.1 秒、処理約 9 秒）、突き合わせと監査 191 秒、統合 48 秒。支持されない 2 文を監査が削除した。
    - `muse-glimmer-1.5-30b-uncensored`（順位の修正後の再確認）: 思考モード 1,361 秒で完走。批評は 9B、載せ直しは 1 回だけ、監査で削除した文はなし。
    - `qwen4-35b-a3b-abliterated`（プリセットを作り直し、思考の制限を外したあと）: 思考モード 891 秒。追加検索が 4 ラウンドに増えた（予算の上限で停止）。
      主張の抽出 183 秒、突き合わせ 84 秒、統合 76 秒、監査 64 秒。支持された主張 7 件、監査で削除した文はなし。
- 再検証のとき一度メモリ不足で止まった。原因は Windows ではなく、開発環境の常駐シェルのメモリ監視と、`docker desktop stop` のあとも WSL の VM が約 0.8GB を持っていたことだった。別のシェルで実行すると、7GB の Ternary-Bonsai-2-27B の読み込み中でも空きは最小 4.7GB あった。
- macOS の確認機では、ディスクの都合で Qwen3-1.7B-heretic（ルータ・フィルタ・reader）と Bonsai 2 27B abliterated（計画・統合。v0.14.2 から Bonsai 2.5 27B abliterated）だけを入れた。順位の予備が働き、検索から主張の突き合わせまで完了した。

## 音声のモデル（チャットタブ）

| 役割 | モデル | 評価（Mac M4） |
|---|---|---|
| 聞き分け | CED-base int8（ONNX、87MB、CPU、使うときだけの子プロセス） | 283 秒の音声に約 2 秒、メモリ約 260MB |
| 文字起こし | Qwen3-ASR 1.7B Q8_0（ルータの節、2.5GB） | 日本語 40 件の CER 6.8%、283 秒に約 30 秒 |

実装後に 112 件（日本語の朗読、合成音声、環境音 54 件、雑音を混ぜた音声など）を最後まで通した結果: 言葉の見落とし 0、言葉の無い 57 件のうち誤って文字が出たのは 1 件（笑い声）、朗読 40 件で誤って出た背景音は 0、雑音を混ぜた 10 件のうち 7 件で背景音が出た（掃除機 2 件と小さい電車の音は出ない）。

- `hints` を付けると、雨の中の 1 秒の発言を 30 秒の区間で渡したとき「言葉なし」と返した。前後の余白を 10 秒から 5 秒に縮め、空のときは `hints` なしで 1 回だけ聞き直す。
- 話しているあいだの CED-base は、雑音の無い録音でも `Clicking` を最大 0.84、`Typing` を 0.58、`Silence` を 0.67 で出す。その種類は使わず、ほかは 0.25 以上だけを使う。
- 採らなかった方式（Gemma での聞き分けなど）と比較は [audio-input-design.md](audio-input-design.md) §3。実際の録音と Ally X（Vulkan）では測っていない。

## 画像モデル

| モデル | 系統 | 採用の経緯 | 設定と評価 |
|---|---|---|---|
| yiffInHell VANTABLACK | sdxl | 利用者の指定（v0.1.0）。既定のモデル | 設計書の初期値（steps 28、cfg 5.5、euler ancestral / normal、832×1216、img2img の denoise 0.45）を使い、Illustrious / Pony 系として Danbooru タグを渡す。この値でタグ中心の positive と元画像の構図を残す img2img を確かめた |
| Chroma1-HD | flux | 利用者の指定（v0.3.0）。英語の説明文で描く系統として | 公式の Chroma1-HD ワークフローの値（1024×1024、steps 28、cfg 3.5、euler / beta、T5-XXL fp8、Flux VAE）。BF16（17.8GB）を読み込み時に fp8 へ落とすと 24GB 機では ComfyUI が落ちたため、一度だけ fp8（8.3GB）に変換したファイルを読む。速度は 1024×1024 で 1 ステップ約 64 秒（28 ステップで約 30 分）、768×768 で約 26 秒、512×512 で約 12 秒 |
| yiffInHell METALLIC TETRA | sdxl | 利用者の指定（v0.12.0） | 配布ページの v4.0 の推奨（24 steps、CFG 2〜4、Euler A、Beta / SGM Uniform）から 24 / 3.5 / euler_ancestral / sgm_uniform。UI から選んで生成を確認 |
| yiffInHell XXX-TENDED V2.0 | sdxl | 利用者の指定（v0.12.0） | XXX-TENDED の推奨（24 steps、CFG 2〜4、Euler A）から 24 / 3.0 / euler_ancestral / sgm_uniform |
| Rekemono v1.0 | sdxl | 利用者の指定（v0.12.0） | 配布ページが見つからなかったため、同系統の kemono SDXL（Nova Kemono XL、Mol_Keun Mix など: Euler A、20〜30 steps、CFG 3〜5）の中央値 28 / 4.5 / euler_ancestral / normal。ファイルの中を調べ、ComfyUI でマージした SDXL（eps）であることを確かめた |
| Indigo Furry Mix XL（Noob EPS 11） | sdxl | 利用者の指定（v0.12.0） | NoobAI EPS 1.1 系の SDXL。配布ページの推奨（CFG 3〜7、推奨 5、Euler a）と NoobAI の一般的な推奨（20〜30 steps、832×1216、`masterpiece, best quality, very aesthetic`）から 28 / 5.0 / euler_ancestral。生成を確認（約 5 分） |
| Indigo Furry Mix Anima | anima | 利用者の指定（v0.12.0） | ファイルの中を調べると SDXL ではなく Anima（Cosmos-Predict2 系、テキストエンコーダは Qwen3 0.6B）の拡散モデルだったため、系統 `anima` を足した。配布ページの推奨（Euler a か ER SDE、30 steps 未満、CFG 3〜6・作者は 4、1024px 前後、`furry` を入れる）から 28 / 4.0 / er_sde / simple。生成を確認（約 4 分） |
| Wulver（Krea 2） | krea2 | 利用者の指定（v0.12.0） | ファイルの中を調べると Krea 2（テキストエンコーダは Qwen3-VL-4B）の拡散モデルだったため、系統 `krea2` を足した。配布ページの推奨（Turbo: 8 steps、CFG 1.0、euler / simple、shift 1.15、1024 ネイティブ、自然文 60〜120 語）をそのまま使う。CFG を 1 より上げると画が焼け、negative は効かない。生成を確認（約 12 分） |

- **LoRA:** SDXL の 5 モデルは、利用者が設定していた `novabeast xl v1 rank64 pony.safetensors`（強度 1.0）を使う（v0.12.0 の利用者の指定）。Chroma・Anima・Krea 2 は LoRA なし（SDXL の LoRA は合わない）。
- **テキストエンコーダと VAE:** Krea 2 は Comfy-Org/Krea-2 の Qwen3-VL-4B fp8（5.2GB）と qwen_image_vae、Anima は circlestone-labs/Anima の Qwen3 0.6B と qwen_image_vae。ComfyUI の公式ブループリントと同じ組み合わせで、fp8 を選んだのは 24GB 機で拡散モデルと並べるため。
- **選び方:** どの画像モデルも、モデル名を本文から読み取らない。UI のピッカーか cirka の `/image-model` で選ぶ。

## 参照画像用のモデル（SDXL）

| モデル | 用途 | 選定と調整 |
|---|---|---|
| IP-Adapter Plus SDXL（ViT-H）と CLIP-ViT-H-14 | キャラクター・画風の参照 | weight 0.85 では色が焼けて青く飽和したため、キャラクターの weight は強度 × 0.5（0.4 前後）にした。画風（style transfer）は 0.55〜0.8 で主題を写さず配色とトーンが移った |
| ControlNet Union SDXL promax（xinsir） | ポーズ・奥行き・線画 | 1 本で openpose / depth / canny を扱えるため |
| DWPose（ONNX） | ポーズの抽出 | TorchScript 版は ROCm の GPU で数回目に失敗したため、人物検出なし + ONNX のポーズ推定を CPU で動かす |
| Depth Anything V2 Small | 奥行きの抽出 | 軽い版で足りた |

SDXL + ControlNet + IP-Adapter + エンコーダは GPU の予算（空き約 6.8GB）を超えたため、KSampler の直前でエンコーダを外すノードを足した。同じプロセスでの 2 回目以降の IP-Adapter 生成が壊れた件は、ComfyUI を `--cache-none` で起動して解消した。詳しくは [troubleshooting.md › 調整の記録](troubleshooting.md#調整の記録参照画像)。

## 動画モデル（v0.14.0）

動画タブ（画像 1 枚から短い動画）のモデルです。候補の比較は [image-to-video-design.md](image-to-video-design.md) §3、計測の記録は同 §11 にあります。

| モデル | 採用の経緯 | 設定と評価 |
|---|---|---|
| Wan 2.2 I2V A14B（QuantStack の GGUF。High / Low の 2 エキスパート） | 利用者の参考案（2026-11-18）。ローカルで動く画像→動画のうち、画質と ComfyUI での実績が最も厚く、ケモノ向けの LoRA もある（Apache-2.0）。14B のエキスパートを 1 つずつ読み込めば、この端末の GPU の予算（9.17GB）に近い大きさで動く | 既定は Q3_K_M（1 本 7.2GB）。Q4_K_M（9.7GB）もこの端末で動き、速さも同じくらいだが RAM を多く使うため「画質優先」の選択肢にした（下の計測）。ComfyUI-GGUF で読み、ComfyUI の中で llama.cpp は使わない |
| lightx2v の 4 ステップ LoRA（`wan2.2_i2v_A14b_*_lora_rank64_lightx2v_4step_1022`） | 参考案。lightx2v が公開している I2V A14B 用の最新版（2026-11 時点） | 20 ステップ・CFG 3.5 の標準の設定を、4 ステップ（High 2 + Low 2）・CFG 1・shift 5・euler / simple にする。カタログの `distill_loras` に、サンプリングの値と組で書く |
| Furry Enhancer Wan 2.2 V3（I2V 用の High / Low） | 参考案のケモノ向け LoRA。ケモノに特化させる利用者の指定（2026-11-18）。参考案の「H-LoRA Anime」「Anime Style」は配布元を特定できず、利用者の判断で Furry Enhancer だけにした | Civitai から利用者が入手して置く。当て方と強度は下の計測で決めた |

この端末（ROG Ally X、Radeon 890M、共有メモリ 24GB）での計測（2026-11-18。開始画像は画像タブで作った 832×1216 のケモノ、448×656・49 フレーム（3 秒）、seed 固定、動きの説明は固定の英文で LLM を通さない。# は作業指示書のフェーズ 0 の番号）:

| # | 量子化 | ケモノ向け LoRA | 全体 | 1 ステップ（High / Low） | 結果 |
|---|---|---|---|---|---|
| 1 | Q3_K_M | なし（lightx2v だけ） | 23.4 分 | 342 秒 / 255 秒 | 黒いフレームなし。振り向いて笑う動きが出て、マズル・耳・尾・毛並みは最後まで保たれた |
| 2 | Q4_K_M | なし（lightx2v だけ） | 23.9 分 | 308 秒 / 284 秒 | GPU に載らず全部 CPU 側から読む形になったが、出力は壊れなかった（以前の ROCm の画像のような破損なし）。#1 と同じ動きで、線が少し整う。Q4_K の展開は Q3_K より軽く、1 ステップはむしろ短い |
| 4 | Q3_K_M | Furry Enhancer V3 を High と Low に 1.0 | 27.0 分 | 348 秒 / 351 秒 | 黒いフレームなし（古い版の「High に当てると黒くなる」は V3 では起きない）。毛並みの質感が増え、開始画像の細部（汗のマーク）も最後まで残った。動きの量は #1 とほぼ同じ |

- 時間の内訳（#1）: umT5 の読み込みとエンコード約 50 秒、開始画像のエンコード 34 秒、High 11.7 分、Low 8.9 分、タイルデコード 73 秒、保存 1 秒。
- メモリ: 他のアプリが GPU 用の共有メモリを約 1GB 使っていて、umT5 を外した後の GPU の空きは ComfyUI の起動直後で 6.9GB、2 本目以降は 0.2〜4.5GB だった。Q3_K_M でもエキスパートの半分以下（#1 で High 3.6GB、#4 で 1.5GB）しか GPU に載らず、残りは CPU 側から毎ステップ使う（部分読み込み）。それでも 1 ステップの時間はほとんど変わらない（計算で決まる）。サンプリング中の空き RAM はほぼ 0 まで減り、Windows のページファイルが広がった（コミットの最大は Q3_K_M で 36〜41GB、Q4_K_M で 41GB）。
- 決めたこと: 既定は Q3_K_M + Furry Enhancer（High と Low、1.0）、448×656 相当の画素数、3 秒（選べる上限は 5 秒）。5 秒は 1 ステップが約 2 倍になり、1 本 50 分前後の見込み（測っていない）。832×480・81 フレーム（モデルの既定）も同じ理由で測らなかった。

## 採らなかったもの

| 候補 | 理由 |
|---|---|
| Qwen3.8 27B の Q4_K_S / Q4_K_M をそのまま使う | 24GB 級の共有メモリではページングで止まる（メモリに余裕がある環境では `-Quant none` で使える） |
| LM Studio（v0.10.0 まで） | モデルは同じまま llama.cpp のルータに替えた（上の「LM Studio から llama.cpp へ」） |
| Chroma の BF16 を読み込み時に fp8 へ落とす / Chroma の GGUF | 前者は 24GB 機で ComfyUI が落ちた。後者は ComfyUI-GGUF が要り、ワークフローが対応していない |
| Flux 用の ControlNet / IP-Adapter（Chroma、Anima、Krea 2 の参照画像） | これらのモデルで動作を確かめていないため、元画像 1 枚の img2img だけに対応する |
| Qwen3-0.6B-heretic を旧形式のルータに使う | 検索の要否の判定に落ちた |
| Bonsai の MLX 版、Qwen の MLX 版（確認機の Mac） | Bonsai の MLX 版（`prism_hadamard_qwen35`）は mlx-lm 0.32 以降で読めるが、確認機では llama.cpp（Metal）より速くならずメモリとディスクが多い（v0.14.2 の計測）。Qwen の MLX 版はディスクに入らない |
| 画像タブ・チャットタブでの動画の生成、テキストだけからの動画 | 対象外（AGENTS.md）。動画は動画タブの「画像 1 枚から動画」だけ |
| Wan 2.2 TI2V-5B | 720p 専用で公式の 4 ステップ蒸留が無い。A14B がこの端末で動いたため、予備のまま |
| LTX 2.3（22B）、MiniMax H3 | この端末の GPU とメモリに載らない（LTX は Q4 の GGUF でも 12GB を超える）。ライセンスも独自 |
| lightx2v の蒸留済みモデル（I2V A14B） | 1 エキスパート 15GB 以上で載らない。同じ蒸留を LoRA で当てる |
| Wan 2.2 のコミュニティの統合モデル（Rapid AIO など） | 混ぜた LoRA と出所を確かめられない |
| H-LoRA Anime、Anime Style（参考案） | 配布元を特定できず、利用者の判断で Furry Enhancer だけにした |
| ComfyUI-VideoHelperSuite（参考案の Video Combine） | ComfyUI 標準の `CreateVideo` + `SaveVideo`（mp4 / h264）で足りる |
| フレーム補間（RIFE、設計書の `VIDEO_INTERPOLATE`） | 補間モデルの取得と時間が増える割に、この端末では 1 本が長いため見送った |

## 評価の限界

- 検索モデルの検証は、タスクごとに固定の短いテスト 1 本で合否を見ただけで、長い作業での安定性や回答の質の細かい差は測っていない。
- 画像モデルのパラメータは配布元の推奨を写したもので、モデル同士の画質を同じ条件で比べてはいない。生成できることと、明らかな破綻が無いことを確かめた。
- 速度とメモリは確認済み構成（ROG Ally X、Apple M4）での実測で、別の端末では変わる。
- 動画モデルは、開始画像 1 枚・seed 1 つ・固定の動きの説明で比べただけで、絵柄や動きの種類による差は測っていない。ケモノらしさ（マズル・耳・尾・毛並みが保たれるか）と黒いフレームの有無は、先頭・中央・最後のフレームを目で見て判断した。

## 出典

- 依頼と検証の記録: 開発セッションでの利用者の依頼（使うモデルの指定、検索モデルの候補と代理リーダーの指定、v0.12.0 の候補一覧、LM Studio から llama.cpp への切り替え時のモデルの同一性の確認）と、そのときの検証結果。
- 設計書と実装記録: [llm-comfyui-workflow-design.md](llm-comfyui-workflow-design.md)（初期値）、[chroma-hd-support-work-instruction.md](chroma-hd-support-work-instruction.md)、[chat-search-tor-bonsai-work-instruction.md](chat-search-tor-bonsai-work-instruction.md) §4（検索モデルの実測）、[llamacpp-router-design.md](llamacpp-router-design.md)（モデルの同一性）、[host-model-selection-design.md](host-model-selection-design.md) §16（v0.12.0 のモデル）、[image-to-video-design.md](image-to-video-design.md) §3・§11（動画モデルの選定と計測）、[decisions.md](decisions.md)、[troubleshooting.md](troubleshooting.md)、[usage.md](usage.md)。
- コミット: `50eac1f`（IQ3_M を使う）、`413ac3d`（Chroma の fp8 変換）、`0729046` / `0ec9383`（検索モデルの採否と再検証）、`8e637a0`（LM Studio での生成速度）、`b56478c`（repeat-penalty 1.1）、`08a1b87`（同じ IQ3_M ファイル）、`07b00b3` / `d6d16f8`（v0.12.0 の画像モデル）。
- 配布ページ: [QuantStack/Wan2.2-I2V-A14B-GGUF](https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF)、[lightx2v/Wan2.2-Distill-Loras](https://huggingface.co/lightx2v/Wan2.2-Distill-Loras)、[Wulver](https://civitai.com/models/2881657/wulver-krea-2)、[Indigo Furry Mix Anima](https://civitai.com/models/2787288/indigo-furry-mix-anima)、[Indigo Furry Mix XL](https://civitai.com/models/579632/indigo-furry-mix-xl)、[Yiff in Hell](https://civarchive.com/models/1570986)、[Nova Kemono XL](https://civitai.com/models/1641408/nova-kemono-xl)、[Ternary-Bonsai-2.5-27B](https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF)、[Ternary-Bonsai-2.5-27B-Uncensored](https://huggingface.co/AtomicChat/Ternary-Bonsai-2.5-27B-Uncensored-GGUF)、[Qwen3.8（Unsloth）](https://unsloth.ai/docs/models/qwen3.8)、[Abiray/Qwen4-35B-A3B-GSQ-RCO-Uncensored-abliterated-GGUF](https://huggingface.co/Abiray/Qwen4-35B-A3B-GSQ-RCO-Uncensored-abliterated-GGUF)、[AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF](https://huggingface.co/AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF)、[unsloth/Muse-Glimmer-1.5-30B-GGUF](https://huggingface.co/unsloth/Muse-Glimmer-1.5-30B-GGUF)、[ggml-org/Muse-Glimmer-1.5-30B-GGUF](https://huggingface.co/ggml-org/Muse-Glimmer-1.5-30B-GGUF)、[Chroma1-HD](https://huggingface.co/lodestones/Chroma1-HD)。
