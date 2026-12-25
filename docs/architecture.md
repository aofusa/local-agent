# 構成

ファイルの配置、ワークフローのノード、UI の変更点、ログ、開発の手順です。規則は [AGENTS.md](../AGENTS.md)、仕様の詳細は [specification.md](specification.md)、決めたことの経緯は [decisions.md](decisions.md)、各機能の設計はこのフォルダの設計書にあります。

## ファイル

```
AGENTS.md                             開発の規則と構成（最小限）
docs/specification.md / decisions.md  仕様と契約の詳細 / 実装時の決定と経緯
docs/*-design.md, *-work-instruction.md  機能ごとの設計と実装記録
langgraph.json                        graphs.agent（= image）-> graph.py:graph、graphs.chat -> chat_graph.py:graph、graphs.video -> video_graph.py:graph、http.app -> coder_app.py:app（/coder/turn、/models、/media/video）
src/furry_agent/video_graph.py        動画タブのグラフ（ingest → plan → submit → await_prompt → await_video）。開始画像 1 枚と指示から Wan 2.2 I2V の動画
src/furry_agent/video_plan.py         動画の大きさ（開始画像の縦横比、VIDEO_MAX_PIXELS）・長さ（4k+1 フレーム）・端末の設定（VIDEO_*）。純粋関数
src/furry_agent/media_api.py          GET /media/video/<UUID>.mp4（outputs/video の動画を配信。Range 対応、?download=1 で保存）と、チャットの音声の受け取りと配信（/media/audio）
workflows/wan22/i2v.api.json          Wan 2.2 I2V A14B のテンプレート。workflows/maps/wan22.json がスロット（1 つのスロットが High と Low の両方を指すことがある）
prompts/system_video_i2v.txt          動画の動きの説明（ケモノに特化。{"positive","negative"} の JSON）。system_vision_video.txt は開始画像の説明
scripts/setup-video-models.ps1        ComfyUI-GGUF、動画モデル（Wan 2.2 の GGUF、umT5、VAE、lightx2v の LoRA）の取得、ケモノ向け LoRA の取り込み
src/furry_agent/chat_graph.py         チャットタブのグラフ（ingest → route → chat | plan → search → filter → read → critique → synthesize）
src/furry_agent/chat_models.py        チャットタブの llama-server（reader、代理リーダー）の起動と停止、外部依存の差し替え口
src/furry_agent/claim_verify.py       主張の突き合わせ: EvidenceCard / Claim、門（字面・数値・固有名詞）、文の分割と削除。モデルなし
src/furry_agent/claim_nodes.py        主張の抽出 → 判定 → （統合）→ 監査 → 削除のノード
src/furry_agent/control_nodes.py      自律モード（controller → 道具の流れ → controller_record → finish）。判断の JSON、予算、重複の禁止
src/furry_agent/coder_gate.py         cirka 向けの POST /coder/turn（ルータの 27B の tool calling を SSE で返す。ツールは実行しない）。coder_app.py が langgraph.json の http.app
src/furry_agent/coder_audio.py        cirka 向けの POST /coder/audio（音声を文にして SSE で返す。処理の後に音声を消す）。coder_app.py が coder_gate の app に足す
prompts/chat/controller.txt           自律モードの判断の system prompt
client/                               クライアント側の CUI（Rust。実行ファイル名 cirka）。src/agent.rs（ループ）、tools/（ローカルのツールとホストの検索・画像）、host.rs、audio.rs（/audio）、policy.rs（許可と auto の確認一覧）、context.rs、session.rs、tui.rs（画面）、art.rs / art_data.rs（ロゴの絵）
docs/logo/                            cirka のロゴ（cirka-icon / cirka-logo / cirka-design の JPG と、icon / logo / image の SVG）
scripts/gen_cirka_art.py              docs/logo の JPG から cirka のロゴの絵（client/src/art_data.rs）を作る
scripts/build-cirka.ps1               cirka のリリースビルドと zip（dist/）
src/furry_agent/search_agent.py       検索のスキーマ（Pydantic）、ページの絞り込み、引用の照合、統合への入力
src/furry_agent/search_client.py      Tor（socks5h）経由の検索と本文取得、URL の許可判定
src/furry_agent/bonsai_select.py      タスクごとのモデル選択（順位、検証結果、空きメモリ）
src/furry_agent/bonsai_worker.py      llama-server の起動と停止（PID）、reader のツール呼び出し
src/furry_agent/bonsai_probe.py       検索モデルの検証（probe-bonsai.ps1）
src/furry_agent/llm_client.py         OpenAI 互換クライアント（チャットタブ専用）、ルータの状態確認と unload（LlamaRouter）、別ホストの LLM（RemoteLLM）
src/furry_agent/router.py, tor_service.py, html_text.py, job_lock.py   検索判定、Tor の自動起動、HTML のテキスト化、タブ共通のロック
config/search_models.json             検索モデル 8 つ（ファイル、メモリの目安、タスクごとの順）
config/llm_model.json                 27B の元ファイル（Hugging Face、SHA-256）、量子化、ルータのモデル名と既定値
src/furry_agent/graph.py              LangGraph のグラフ（ingest → plan → confirm → submit → await_tags → await_image）
src/furry_agent/planner.py            役割推定（ルール）、テンプレート選択、数値のクランプ。純粋関数
src/furry_agent/templates.py          テンプレートの読み込み、ノードマップ経由の注入、LoRA の挿入
src/furry_agent/comfy_client.py       ComfyUI HTTP / WebSocket クライアント
src/furry_agent/media.py              添付画像の取り出しと検証（役割・強度は block の metadata）
src/furry_agent/chat_media.py         チャットの添付（画像の縮小、音声の文の渡し方）
src/furry_agent/audio_input.py        音声を文にする（聞き分け → 文字起こし → まとめ）
src/furry_agent/audio_worker.py       1 回ごとに起動する子プロセス（PyAV で 16kHz に変換、CED-base）
src/furry_agent/audio_labels.py       音の種類 527 種の日本語名
scripts/setup-audio-models.ps1 / .sh  音声のモデルと Gemma 4 E4B の取得、プリセットへの追記
comfyui_nodes/furry_ja/               ComfyUI カスタムノード（eject / split / ckpt / Chroma 用 ckpt / image-after / release）。llm_state.py がルータの状態確認
src/furry_agent/families.py           モデル系統の名前（sdxl / flux / krea2 / anima）と系統ごとの参照画像の可否
src/furry_agent/model_catalog.py      config/host_models.json の読み込み・検証、id の解決、使えるかの判定
src/furry_agent/models_api.py         GET /models（/coder/turn と同じ http.app。ルータ、ComfyUI、別ホストの接続先に問い合わせて available / reason）
src/furry_agent/two_phase.py          思考は制限せず、出力だけ文字種を制限する 2 回の生成（mlx_router から使う）
src/furry_agent/mlx_router.py         macOS の MLX 優先のルータ（llama.cpp のルータと同じ API、子は mlx_lm.server か llama-server）
config/host_models.json               選べる推論モデル・画像モデルと、モデルごとのパラメータ
scripts/host_models.py                セットアップ用: 画像モデルのファイルの一覧と、ルータのプリセットの書き出し
scripts/*.sh, scripts/lib/common.sh   macOS のセットアップ・起動（Windows の *.ps1 に対応）
workflows/sdxl/<テンプレートID>.api.json  役割別のテンプレート 24 本。LangGraph が読む
workflows/maps/sdxl.json              テンプレートごとのスロット（node.inputs.field）とポーズ前処理の候補
workflows/flux/*.api.json             Chroma1-HD のテンプレート（t2i_basic / i2i_basic）
workflows/maps/flux.json         Chroma のスロット、モデルファイル、サンプラーの既定値、対応する役割
workflows/krea2/, workflows/anima/    Krea 2（Wulver）と Anima（Indigo Furry Mix Anima）のテンプレート。maps/krea2.json・anima.json
workflows/reference/                  公式 ComfyUI_Chroma1-HD_T2I-workflow.json（Chroma テンプレートの写し元）
workflows/furry_ja_api.json           フェーズ 1 の API 形式（t2i_basic / i2i_basic の元。ノード ID は設計書 §4.1）
workflows/furry_ja.json               UI 形式。ComfyUI で開ける（ノードのタイトル = ノード ID）
prompts/system_furry_tags.txt         タグ生成の system prompt（テキストのみ / 元画像 1 枚）
prompts/system_furry_tags_roles.txt   役割付き参照のタグ統合用 system prompt
prompts/system_vision_*.txt           参照画像タグ付けの system prompt（caption / style / pose / character）
prompts/system_chroma_prose.txt       Chroma 用。英語の説明文を返させる system prompt
prompts/system_chat.txt, system_search*.txt, system_bonsai_worker.txt   チャットタブの会話と検索の各段
prompts/system_claim_extract.txt, system_claim_verify.txt   主張の抽出と判定（監査も判定と同じ）
tools/tor/torrc                       Tor の設定（SOCKS 127.0.0.1:9050 のみ）
scripts/setup*.ps1                    セットアップ（scripts/lib/common.ps1 が共通処理）。setup-llm.ps1 が 27B とルータのプリセット、setup-comfyui.ps1 が tools/comfyui
scripts/gguf_info.py                  GGUF のヘッダから層数を読む（setup-llm.ps1 が GPU に置く層を決める）
scripts/start-*.ps1, stop-all.ps1, doctor.ps1  起動、停止、確認
scripts/open-firewall.ps1             ファイアウォール（管理者）
scripts/build_workflows.py            workflows/（テンプレートとマップを含む）を prompts/ から生成
scripts/convert_chroma_fp8.py         Chroma の BF16 拡散モデルを fp8 に変換（setup-comfyui-chroma.ps1 が呼ぶ）
agent-chat-ui/                        公式 UI（langchain-ai/agent-chat-ui@cf72cb0、画像表示と役割選択の変更あり）
tests/                                pytest（Python と PowerShell スクリプトの両方）
tools/llama-prism/, tools/llm/, tools/models/   llama.cpp、ルータのプリセット、モデル（git 管理外）
tools/comfyui/                        ComfyUI 本体と venv、custom_nodes、models（git 管理外）
outputs/  logs/  artifacts/           実行時に生成（git 管理外）
```

## ワークフローのノード

| ID | クラス | 役割 |
|---|---|---|
| `llm_backend` | LMConnectLMStudioBackend | OpenAI 互換クライアントとして使う（名前は LM Connect のもの）。`http://127.0.0.1:8080/v1`、モデル `qwen3.8-27b-abliterated`、auto-eject off（LM Studio の API を叩くため。unload は `eject`）、thinking off |
| `llm_backend_vision` | LMConnectLMStudioBackend | Vision 用。同じルータとモデル（直後の `prompt_node` も同じ 27B を使う） |
| `user_prompt` | PrimitiveStringMultiline | 日本語指示（LangGraph が書き換え） |
| `ref_image` | LoadImage | 修正する元画像（参照なしの実行では削除） |
| `vision` | LMConnectVision | 元画像をタグ化。長辺 768 |
| `prompt_join` | StringConcatenate | 指示 + `[Reference image tags]` |
| `prompt_node` | LMConnectPromptWithSystem | JSON `{"positive","negative"}` を返させる |
| `eject` | FurryJaEjectLLM | ルータのモデルを `POST /models/unload` で外し、`GET /models` で外れたことを確かめてから、テキストを passthrough |
| `split` | FurryJaSplitTags | 最初の `{` から最後の `}` を `json.loads`（不正なバックスラッシュエスケープは除去）。失敗時はリトライせず生文字列を positive、固定の画質タグを negative。品質タグを先頭に付与。LM Connect がエラー文字列を返した場合は実行を失敗させる |
| `ckpt` | FurryJaCheckpointLoaderAfterEject | CheckpointLoaderSimple に `after`（eject の出力）を足したもの。ロード前にルータに常駐するモデルが 0 であることを API で確認し、残っていれば unload、消えなければ失敗 |
| `positive` / `negative` | CLIPTextEncode | |
| `ref_scale` | ImageScaleToTotalPixels | img2img 用に約 1MP（64 の倍数）へ |
| `latent` | EmptyLatentImage / VAEEncode | テキストのみは Empty Latent 832×1216、img2img は VAE Encode |
| `sampler` | KSampler | steps 28、cfg 5.5、euler_ancestral、normal、denoise 1.0 / 0.45 |
| `decode` / `save` | VAEDecode / SaveImage | `output/furry_ja/` に保存 |

`ckpt` を素の CheckpointLoaderSimple にすると、入力が無いため ComfyUI が LLM より先に実行し得ます。`after` 入力で eject の後に固定しています。

## 役割別テンプレートで足すノード

上の表は `t2i_basic` / `i2i_basic` と同じです。役割付きのテンプレートは次を足します。重いモデルを読むノードはすべて `ckpt`（= eject の後）に依存させ、27B と同時に載らないようにしています（テストで全テンプレートを確認）。

| ID | クラス | 役割 |
|---|---|---|
| `character_image` / `pose_image` / `style_image` / `mask_image` | LoadImage | 役割ごとの参照画像（`ref_image` は修正する元画像） |
| `vision_character` / `vision_pose` / `vision_style` | LMConnectVision | 役割専用の system prompt でタグ化（ポーズは骨格とカメラだけ、画風は描き方だけ） |
| `prompt_join_*` | StringConcatenate | 指示 + `[Character reference tags]` などの節 |
| `ipa_loader` | IPAdapterUnifiedLoader | PLUS プリセット。`ckpt` の MODEL を入力にとる |
| `ipa_character` / `ipa_style` | IPAdapterAdvanced | weight = 強度 × 係数（キャラクター 0.5、画風 1.0。マップの `ipadapter_weight_scale`）。画風は `style transfer`（主題を写さない） |
| `pose_gate` | FurryJaImageAfter | ポーズ画像を `ckpt` の後まで止める（前処理が LLM と同時に走らないように） |
| `pose_preprocess` | DWPreprocessor / DepthAnythingV2Preprocessor / Canny | `openpose`（既定）/ `depth` / `canny` をマップの候補から差し替える |
| `pose_cn` / `pose_union` / `pose_apply` | DiffControlNetLoader / SetUnionControlNetType / ControlNetApplyAdvanced | strength = 強度 |
| `pose_preview` | PreviewImage | 抽出結果をチャットに返す |
| `mask_channel` / `latent_mask` | ImageToMask / SetLatentNoiseMask | inpaint |
| `release` | FurryJaReleaseEncoders | すべての条件付け（テキスト・IP-Adapter）ができた後、KSampler の直前でテキストエンコーダと CLIP-Vision を GPU から外す |
| `lora_1`… | LoraLoader | 画像モデルの `loras`（`config/host_models.json`）があるときだけ、実行時に `ckpt` の直後へ挿入 |

`t2i_basic` / `i2i_basic` は、フェーズ 1 の `furry_ja_api.json` から作る投入 JSON と完全に同じです（テストで確認）。

## 動画のワークフローのノード（`wan22` / `i2v`、v0.14.0）

LLM の部分（`llm_backend`、`llm_backend_vision`、`user_prompt`、`ref_image`、`vision`、`prompt_join`、`prompt_node`、`eject`、`split`）は画像の i2i と同じノードです（`split` は prose、`ref_image` は開始画像）。その後の大きなモデルは 1 つずつ載せ、使い終えたら外します。設計は [image-to-video-design.md](image-to-video-design.md) §5。

| ID | クラス | 役割 |
|---|---|---|
| `te` | FurryJaTextEncoderAfter | `eject` の後に umT5 を読む（CLIPLoader の type `wan`）。読む前にルータが空かを確かめる |
| `positive` / `negative` | CLIPTextEncode | |
| `release_te` | FurryJaReleaseAfter | 両方の条件付けができたら umT5 を外す（GC で解放し、残ったモデルと空きメモリを UI の出力に残す） |
| `vae` | FurryJaVAELoaderAfter | `release_te` の後に Wan 2.1 VAE を読む |
| `i2v` | WanImageToVideo | 開始画像を latent に入れる（幅・高さ・フレーム数） |
| `unet_high` → `lora_high_*` → `shift_high` → `sampler_high` | FurryJaVideoModelAfter（GGUF は ComfyUI-GGUF の UnetLoaderGGUF）、LoraLoaderModelOnly、ModelSamplingSD3、KSamplerAdvanced | High Noise のエキスパート。`i2v` の後に読み、0〜split ステップ（ノイズあり、残りのノイズを返す）。LoRA は `distill_loras.high`（lightx2v）、`loras.high`（ケモノ向け）の順に挿入 |
| `release_high` | FurryJaReleaseAfter | High（と、その LoRA）を外す |
| `unet_low` → `lora_low_*` → `shift_low` → `sampler_low` | 同上 | Low Noise のエキスパート。`release_high` の後に読み、split〜最後 |
| `release_low` | FurryJaReleaseAfter | Low を外す |
| `decode` | VAEDecodeTiled | 空間と時間方向のタイル（`VIDEO_VAE_TILE`、`VIDEO_VAE_TEMPORAL`） |
| `video` / `save` | CreateVideo / SaveVideo | 16fps の mp4（h264、CRF は `VIDEO_CRF`）を `output/furry_ja/video/` に保存 |

ローダはすべて `after` の入力で前の段に依存させています（ComfyUI は入力の無いローダを先に実行しうるため）。ComfyUI は `--cache-none` で、ノードの出力を使い終えた時点で手放し、モデル管理は弱参照なので、使い終えたエキスパートは release ノードの GC で解放されます（CPU への退避コピーをしない）。

## UI の変更点

- 画像表示: agent-chat-ui は AI メッセージのテキスト部分しか描画しないため、グラフが返す画像ブロック
  `{"type": "image", "mimeType": "image/png", "data": <base64>}` を描画する最小限の変更を
  `agent-chat-ui/src/components/thread/messages/ai.tsx` に加えています。
- 役割選択: 添付した画像ごとに役割のセレクトと強度の欄を出し、画像ブロックの `metadata.role` / `metadata.strength` として送ります
  （`ContentBlocksPreview.tsx`、`lib/image-roles.ts`、`hooks/use-file-upload.tsx`）。送信済みのメッセージには役割のラベルを表示します（`MultimodalPreview.tsx`）。
  添付は画像 4 枚までに制限します。metadata を送れないクライアントは、run の `configurable.references = [{"index": 1, "role": "style", "strength": 0.6}]` でも指定できます。
- 確認カード: 役割の確認は agent-chat-ui 在庫の HITL 表示（承認 / 編集 / 却下）をそのまま使います。
- タブ: 画面上部の「画像」「チャット」で、接続するグラフ（`agent` / `chat`）を切り替えます（`components/thread/mode-tabs.tsx`、配置は `thread/index.tsx`）。
  履歴はグラフごとに分かれ、タブごとに最後のスレッドを覚えます。チャットタブの添付は音声 1 本と、選択中のモデルが画像に対応していれば画像 4 枚までです（音声は選んだ時点で `POST /media/audio` へ送り、メッセージには URL を載せます。聞き取った内容は `additional_kwargs.audio_trace` を `messages/audio-trace.tsx` が表示します）。
- 検索痕跡: チャットタブの応答の `additional_kwargs.search_trace` を、折りたたみの一覧として描画します（`messages/search-trace.tsx`、`ai.tsx`）。
  思考モードではラウンド、下位問いと状態、採用 / 不採用のカードと理由、停止理由、読んだページ数と経過秒も出します。
- 応答モード: チャットタブの入力欄に「自動 / 速い / 思考」を置き、送信ごとに `config.configurable.mode`（`auto` / `fast` / `think`）として送ります（`mode-tabs.tsx` の `ChatModeSwitch`、配置は `thread/index.tsx`）。選択はブラウザの localStorage に覚えます。
- 思考と手順: `additional_kwargs.thinking`（思考トークン、既定で閉じた折りたたみ）、`task_trace`（執筆とコードの手順）、`chat_mode`（選ばれたモードと自動の理由）を描画します（`search-trace.tsx`、`ai.tsx`）。思考は回答本文に混ぜません。
- 主張の突き合わせ: `additional_kwargs.claim_trace`（主張ごとの判定、出典番号、監査で削除した文）を折りたたみで描画します（`search-trace.tsx` の `ClaimTraceView`、`ai.tsx`）。
- モデルのピッカー（v0.12.0）: 送信ボタンの左に、いまのモデル名と一覧（`GET <LangGraph の URL>/models`）を出し、チャットタブは `config.configurable.inference_model`、画像タブは `config.configurable.image_model` を送ります（`components/thread/model-picker.tsx`、送信設定は `thread/index.tsx`）。使えないモデルは理由つきで無効にします。選択はスレッドごとに sessionStorage（`cirka.thread.<threadId>.inference_model` / `image_model`、新規画面は `cirka.draft.*`）に覚え、新しいチャットは既定から始めます。応答の `additional_kwargs.model_info` を、応答の下に表示名で出します（`ai.tsx`）。`chat_mode.note`（思考を表示しないモデル）もモードの横に出します（`search-trace.tsx`）。
- 表示崩れの修正（v0.13.0、表示だけ）: 本体のグリッドを `minmax(0, …)` の列にし（素の `1fr` は中身の最小幅まで広がり、スマートフォンで右側の送信ボタンやモデル名が切れていた）、入力欄の操作の行を折り返す（モデルと送信は右にまとめる）。開始画面のヘッダは 3 列のグリッド（タブが GitHub のリンクに重なっていた）、会話中のヘッダは `lg` 未満でタブを題名の下の行に出す（以前は `md` 未満で隠れていた）。表・ツール呼び出しの表は横スクロール、コードはメッセージの幅まで、長い URL は折り返し、ラベルとスイッチは文字ごとに折り返さない。モデルの一覧は画面の中に収める。タッチ画面ではコピー / 再生成を常に出す。高さは `100dvh`（`thread/index.tsx`、`markdown-text.tsx`、`messages/human.tsx`、`messages/tool-calls.tsx`、`messages/search-trace.tsx`、`mode-tabs.tsx`、`model-picker.tsx`）。別ホストのモデルはピッカーの副行に「リモート（種類）ホスト」を出す。
- 応答時間（v0.13.0）: チャットタブの応答の `additional_kwargs.response_time`（`{"seconds"}`。ホストが計る）を、モデル名とモードの横に「応答時間 1 分 08 秒」の形で出します（`messages/response-time.tsx`、`ai.tsx`）。
- 自律の手順: 自律モードのメッセージの `task_trace`（`kind: "control"`。選んだ道具、理由、依頼文、結果の要約、終了理由）を、執筆・コードの手順と同じ折りたたみで描画します（`search-trace.tsx` の `TaskTraceView`）。
- 動画タブ（v0.14.0）: 画面上部の 3 つ目のタブ「動画」（graph `video`、`mode-tabs.tsx`）。添付は画像 1 枚だけ（PDF と役割の指定は無し。`use-file-upload.tsx` のタブごとの上限）、入力欄に長さの選択（`GET /models` の `video_options`、`configurable.video_seconds`）、モデルのピッカーは動画モデル（`configurable.video_model`）。応答の `{"type": "video", "url": "/media/video/<UUID>.mp4"}` を LangGraph の URL と結合して `<video>` で再生し、保存のリンクは `?download=1`（`ai.tsx`、`lib/multimodal-utils.ts`）。画像タブの生成画像の下の「この画像を動画にする」は、新しい動画タブのスレッドを開いてその画像を添付します（`video-handoff.ts`、`thread/index.tsx`）。タブを切り替えると添付は消えます（受け渡しの画像を除く）。

## ログ

- `logs\furry_agent.log`（LangGraph 側）: チャットタブの経路・モデル・reader の所要時間・結果 URL（検索語の全文は残しません）、画像タブの投入（prompt_id / seed）、タグ、`ckpt gate: LLM router unloaded=[True]`、
  `KSampler started ... LLM router unloaded at checkpoint load=[True]`、`eject verified`、保存先。
- ComfyUI のコンソール: `[furry_ja] eject: LLM router unloaded [...]`、`[furry_ja] split mode=json|fallback`、
  `[furry_ja] LLM router verified unloaded before checkpoint/KSampler`。
- 動画タブ: `logs\furry_agent.log` に `video request`（モデル、開始画像の大きさ、指示の字数。指示の本文は残しません）、`video submitted`（prompt_id、大きさ、フレーム数、seed、LoRA）、`video prompt`（positive）、`video te / unet_high / unet_low loaded ... LLM router unloaded=[True]`、`video release_* alive_before=… diffusion_before=… free_vram=… free_ram=…`、`video saved`。ComfyUI のコンソールに `[furry_ja] video model … loaded after the previous stage`、`[furry_ja] release …: alive before=… after=…`。
- `/coder/turn`（cirka）: LangGraph のコンソールに `coder turn mode=… messages=… tools=… calls=… finish=… tokens=… seconds=…` だけを出します（会話やファイルの中身は残しません）。
- `/coder/audio`（cirka）: 同じく `coder audio seconds=… stretches=… chars=… sounds=… took=…` だけを出します（ファイル名と文字起こしは残しません）。
- cirka: 利用者の PC の `%LOCALAPPDATA%\cirka\sessions`（macOS / Linux は `~/.local/share/cirka/sessions`）にセッションを JSON Lines で残します（ツールの結果を含む。`/forget` で削除）。

## 開発

```powershell
uv sync
uv run pytest                                  # Python と PowerShell スクリプトのテスト（Docker 実機のテストは Docker 起動中だけ）
uv run python scripts\build_workflows.py       # prompts\ を変えたら workflows\ を再生成
cd client; cargo test                          # cirka（CUI）のテスト。ホストは立てない
uv run python scripts\gen_cirka_art.py         # docs\logo を変えたら cirka のロゴの絵を再生成
```

`.ps1` は UTF-8（BOM 付き）で保存してください。Windows PowerShell 5.1 は BOM の無いファイルを ANSI として読み、日本語を含む行で構文エラーになります（テストで確認しています）。
