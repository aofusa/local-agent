# Changelog

## Unreleased — 推論 32k / 検索 reader 8k へのコンテキスト拡大と cirka 0.5.0（ターン数無制限化）

- 検索機能の抜本改善（`single_leader` 標準化・軽量リランカー・あいまい検索/動的ピボット・CP932 統一・v3 `.onion` 対応、2026-12-26）:
  - **単一推論モデル常駐型（`single_leader`）を新標準化**: 選択中の推論モデルを unload せず計画・読解・批評・主張検証・統合まで一貫実行（再ロード 0 回・小型 `llama-server` 起動 0 回）。従来の複数小型モデル構成は `multi_small` 互換モードとして維持。優先順位は `configurable.search_engine_mode`（Web UI 明示指定）> `.env` の `SEARCH_ENGINE_MODE` > 既定 `single_leader`。`GET /models` に `search_options` を追加し、`agent-chat-ui` に検索方式切替（既定 / 単一推論 / 小型並列）を配置。
  - **軽量セマンティックリランカー統合（`src/furry_agent/reranker.py`）**: `tools/llama-upstream/.../llama-server --reranking`（`/v1/rerank`）と `bge-reranker-v2-m3-Q8_0.gguf`（約 606 MB、CPU `-ngl 0`）を短命プロセスとして統合し、スニペット選別および取得ページの段落チャンク抽出をセマンティック順位付けへ強化（Apple M4 実測: 起動 0.83 秒・4 文書推論中央値 133.7 ms、日英クロスリンガル・言い換え文書を上位分離）。未配置時は拡張 `focus_text` へ自動フォールバック。
  - **あいまい検索・意図深掘り・動的ピボット強化**: `route`/`plan`/`critique`/`synthesize` への会話履歴注入、プランナの拡張キーワード（類義語・英語訳・関連概念）生成、`focus_text` の前後 ±2 行文脈ウィンドウ＋リード文保持、`critique` での新論点追加（`new_subquestions` 最大 2 件）と `single_leader` での 0 件時 1 回リトライ、`think` モードの統合回答の構造化・文字数緩和。
  - **CP932 / Shift_JIS 日本語判定の統一（`src/furry_agent/ja_text.py`）**: `claim_verify.names` へ CP932 漢字 2 文字以上アンカーを追加、DDG `kl` パラメータを CP932 日本語判定で `jp-jp` / `wt-wt` へ動的切替。
  - **v3 `.onion` 検索対応と Web UI 切替（`AUTO` / `ON` / `OFF`）**: v3 `.onion`（56 文字 base32）を Tor `socks5h://` 経由で許可（v2・IP・ローカル網は拒否継続）、Haystak / Ahmia パーサと安全なフォールバックを実装し、`agent-chat-ui` に `.onion` 切替（既定 `AUTO`）を追加。
  - **バグ修正**: `tor_service.py` の `timeout_s=None` タイムアウト時 `TypeError` 修正、`claim_verify.py` の到達不能分岐除去、`search_agent.py` の `apply_filter` 非効率修正、DDG CAPTCHA 検出ログ追加。

- 検索ワーカーのテキスト専用 upstream Gemma 4 E4B / E2B 対応と `gemma-4-e4b-heretic` の `llmfan46` 統一（2026-12-26）:
  - `src/furry_agent/bonsai_worker.py` / `bonsai_select.py` / `chat_models.py` / `bonsai_probe.py` / `config.py` に `--no-mmproj` 強制（推論以外のテキストオンリー動作）、`engine: "llamacpp-upstream"` 選択、モデル別 CLI `params`、`subdir`（`tools/models/llm/` 本体共有）を追加。
  - `config/search_models.json` に `gemma-4-e4b-heretic` と `gemma-4-e2b-heretic`（`llmfan46` `Q4_K_M`、推論モデルへは非追加）を Bonsai 2 の下位フォールバックとして追加（`route`/`filter`/`worker` は E2B→E4B、`plan`/`critique`/`synthesize` は E4B→E2B）。
  - 静的/動的セキュリティ監査および Mac M4 の 3 回反復 probe（`SC117` の `plan` 思考暴走を `llmfan46` で解消、`llmfan46` E4B 5/6 合格・E2B 5/6 合格・動的インジェクション耐性 PASS）を受け、`config/host_models.json` の `gemma-4-e4b-heretic` も `llmfan46/gemma-4-E4B-it-ultra-uncensored-heretic-GGUF`（`Q4_K_M` + 付属 `mmproj-BF16`）へ更新。

- チャットタブの音声ファイルと画像の添付、Gemma 4 E4B（2026-12-25）:
  - 音声ファイルを送ると、CED-base が音を聞き分け、話し声があれば Qwen3-ASR 1.7B が文字起こしして、選択中の推論モデルが答える。言葉が無ければ何の音かを答える。載せるモデルは常に 1 つ。音声の無いメッセージの流れは変わらない。
  - 画像に対応する推論モデル（Muse Glimmer、Qwen4、Qwen3.8、Gemma 4 E4B）で、チャットに画像を 4 枚まで添付できる。
  - 推論モデルに `gemma-4-e4b-heretic` を追加（既定は変わらない）。
  - 導入は `setup-audio-models`（約 7.8GB。音声だけなら `-Ids audio` / `--ids audio` で約 2.6GB）。プリセットにはこの節だけを足す。LangGraph の環境は `uv sync` で更新する（`av`、`sherpa-onnx`、`numpy` を追加）。
  - cirka に `/audio <パス> [指示]` と `--audio <パス>` を追加。ホストの `POST /coder/audio` が文にし、次の依頼の資料にする（指示が無ければモデルに送らない）。送った音声は処理の後にホストから消す。
  - cirka: 検索の答えなどで、受信データが日本語の文字の途中で分かれると文字化けする不具合を修正。
  - macOS: 別ボリュームのモデルへのリンクを、大きさの違うファイルとみなして取得し直す不具合を修正。

- LLM ルータの HTTP 500、再開した検索、動画の時間切れの修正（2026-12-23）:
  - ルータの全モデル（llama.cpp）を `cache-ram = 0` で動かす。cirka が文脈を詰めた直後に、llama-server が古い状態の退避に使う GPU メモリを確保できずに落ち、「HTTP 500: Internal Server Error」になっていた。**既存の環境では `setup-llm` でプリセットを作り直し、ルータを再起動する**（古いままなら `doctor` が知らせる）。
  - llama-server が応答の前に落ちたとき、ルータが起動し直して 1 回だけ送り直す。それでも落ちたら理由を返す。
  - LangGraph の再起動後に再開した検索が、ジョブのロックを取り直してから進む。以前はロックなしで進み、cirka と同時にモデルを載せて片方が失敗していた。
  - 動画の投入前に、ComfyUI が `/free` の後も 1GB を超える GPU メモリを持っていれば、ComfyUI を起動し直す（`start-comfyui.ps1` で起動したときだけ）。画像の直後の動画で、開始画像の読み取りが時間切れになることがあった。
- `qwen4-35b-a3b-abliterated` の思考から文字種の制限を外した（2026-12-22）:
  - `src/furry_agent/two_phase.py` を追加し、ルータが思考（制限なし）と出力（CP932 に制限）を分けて生成して 1 つの応答で返す。`config/host_models.json` の `harness.charset_answer_only` で有効にする。思考だけのサンプリング（`think_temp` など）も指定できる。高速モードと他のモデルは変わらない。
  - Mac M4 の比較（10 問 × 3 回）で、正解は同じ 27/30、時間は中央値で約 21% 短縮。
  - `doctor` が、カタログより古いルータのプリセット（`tools/llm/models.ini`）と空のプリセットを検出する。カタログを変えたら `setup-llm` で作り直す。
- 検索最終段（主張検証・統合）の推論モデル統一（`reload` モード）と `read()` LoRA 引き継ぎ修正（2026-12-22）:
  - `src/furry_agent/chat_graph.py` の `read()` で `Selection` 再構築時に `reader_lora_path` / `reader_lora_scale` が欠落していた問題を修正し、worker でも AtomicChat Uncensored LoRA が確実に適用されるようにした。
  - ルータの推論モデルが reader と同居できない場合を `reload` モードとし、検索ラウンド中のみ一時 unload → `think` モード中間ラウンドの `critique` は軽量モデル（4 シナリオ × 3 回比較で 4.9 倍高速・メモリ 1/3・追加検索要否 12/12 の `bonsai-2-9b-abliterated` を第 1 優先）を都度起動・即停止 → 全ラウンド終了後に選択中の推論モデルを 1 回だけ再ロードして `claim_extract` / `claim_verify` / `synthesize` / `claim_audit` を一貫実行する方式へ更新（代理リーダーはルータ不在時のフォールバックに変更）。
  - モデルの順位を `config/search_models.json` だけで決めるようにした。以前の `tools/bonsai/rank.json` に残った順位が優先され、批評に 9B が使われていなかった（`rank.json` は合否と実測値だけに使う）。
  - 空きメモリに載る批評モデルが無いとき（9B の無い Mac の最小構成で起きた）は、ルータの推論モデルが批評するようにした。以前は批評に失敗し、追加検索をせずに終わっていた。
  - 代理リーダー（ルータにつながらないとき）は統合の順位（27B）で選び、ルータの推論モデルを載せ直す前には必ず止めるようにした。
- 検索パイプラインの軽量モデルを無検閲 Ternary-Bonsai-2（9B / 4B / 2B + AtomicChat Uncensored LoRA）へ更新（2026-12-22）:
  - `config/search_models.json`、`src/furry_agent/bonsai_select.py`、`bonsai_worker.py`、`chat_models.py`、`bonsai_probe.py`、`scripts/setup-search-models.ps1/.sh` に任意 `lora`（`--lora` / `--lora-scaled`）サポートを追加し、ベース GGUF の ternary 重みを無劣化のまま無検閲化できるようにした。
  - `bonsai-2-9b-abliterated`（PTQ1_0 + AtomicChat LoRA、worker 第1優先）、`bonsai-2-9b-pq2-abliterated`（PQ2_0 + AtomicChat LoRA、worker 第2優先）、`bonsai-2-4b-abliterated`（PTQ1_0 + AtomicChat LoRA、route / filter 第1優先）、`bonsai-2-2b-abliterated`（PTQ1_0 + AtomicChat LoRA、route / filter 第2優先）を追加（旧軽量モデルはフォールバックとして残置）。
  - Ally X（Vulkan、`prism-b12232-f702476`、8k）での 3 回反復 probe で全 4 モデル 100% 合格を確認（9B PTQ1_0: 2,780 MB / 35.3 tok/s、9B PQ2_0: 3,156 MB / 30.9 tok/s・タスク合計 18.8s、4B PTQ1_0: 1,744 MB / 47.8 tok/s、2B PTQ1_0: 942 MB / 99.8 tok/s；route 8 問テストは 4B / 2B とも 8/8、`GET /lora-adapters` で `scale: 1.0` 適用を確認）。
  - 全 5 系統ライブ E2E（Ally X）合格: チャット（104.4s）、Tor 検索（288.9s、新 4B filter / 9B worker 実稼働＋出典・主張検証）、`cirka` コーディング（259.3s、バグ修正＋`unittest` 2/2 OK）、画像生成 SDXL（223.0s、1.26 MB PNG）、動画生成 Wan 2.2 I2V（1,678.7s、656 KB MP4 配信 HTTP 200）。テスト: `uv run pytest` 793 passed / 2 skipped。
- モデル別推論ハーネス（`src/furry_agent/model_harness.py`）と `qwen4-35b-a3b-abliterated` / `muse-glimmer-1.5-30b-uncensored` 最適化（2026-12-21）:
  - `config/host_models.json` の `harness` 設定と `furry_agent.mlx_router` 連携を追加し、既存モデル（Qwen3.8 / Bonsai 2.5）へ影響せずモデルごとの文字種制御・サンプリング・思考強度を分離適用できるようにした。
  - `qwen4-35b-a3b-abliterated`: GGUF 語彙ベース動的 CP932 `logit_bias=-20.0`（明示的多言語指示・非 CP932 入力時は自動解除）、サンプリング最適化（`temp=0.7 / top-p=0.85 / top-k=20 / min-p=0.05 / presence-penalty=0.5 / repeat-penalty=1.0`、`structured_temp=0.3`、`think_effort=low`）、ComfyUI 共存向け `--fit on --fit-target 4096` を導入。Ally X で 7/7 スコアカード合格（非 CP932=0、9.28 tok/s）および全 7 系統ライブ E2E（無検閲・チャット・Tor 検索・cirka 119.2s・SDXL t2i 133.1s・img2img 220.9s・Wan 2.2 I2V 970.6s）合格、Mac M4 でも 7/7 合格（非 CP932=0、23.22 tok/s）を確認。
  - `muse-glimmer-1.5-30b-uncensored`: 公式 `temp=1.0` 尊重（`prefer_preset_temp=true`, `structured_temp=0.4`）と `fast=low` / `think=medium` 切替を導入し、既定メインモデルを維持しつつ応答速度を改善。`scripts/host_models.py` の split GGUF symlink 保持も修正。
- コンテキストサイズの拡大:
  - 推論モデル（`config/host_models.json` の `qwen3.8-27b-abliterated`、`bonsai-2.5-27b-abliterated`、`mac-bonsai-2.5-27b-abliterated`、`mac-bonsai-2.5-27b-openai`、`config/llm_model.json`、`LLM_CONTEXT`、`BONSAI_LEADER_CTX`）の既定コンテキストを `32768` に引き上げた（旧 Qwen `4096` / Bonsai `8192`）。
  - 検索用の小型モデル（reader・フィルタ・ルータの `BONSAI_CTX`、`LlamaServer.ctx`）の既定コンテキストを `8192` に引き上げた（旧 `4096`）。
  - `bonsai_probe` の大型モデルの検証も `max(settings.ctx, LEADER_CTX)` で `32768` を使うようにした。
- 32k / 8k に合わせた派生トークン・文字数予算の引き上げ:
  - ホスト側（`.env.example` / `src/furry_agent/`）: `CHAT_THINK_TOKENS` (`8192`)、`CHAT_TOKENS` / `CHAT_ANSWER_MIN` (`4096 / 1024`)、`CHAT_HISTORY_CHARS` (`12000`)、`CHAT_THINK_RESERVE` (`512`)、`SEARCH_PAGE_TEXT_CHARS` (`8000`)、`BONSAI_PAGE_CHARS` (`2400`)、`BONSAI_PAGE_KEEP_CHARS` (`6000`)、`SEARCH_PLAN_TOKENS` / `_THINK` (`800 / 1500`)、`SEARCH_CARD_TOKENS` (`1400`)、`SEARCH_CRITIQUE_TOKENS` (`2000`)、`SEARCH_SYNTH_TOKENS` / `_THINK` / `SEARCH_SYNTH_ANSWER_MIN` (`3072 / 4096 / 1536`)、`CLAIM_QUOTE_CHARS` (`800`)、`CLAIM_EXTRACT_TOKENS` / `CLAIM_VERIFY_TOKENS` (`2400 / 4096`)、`CLAIM_AUDIT_MAX` (`48`)、`WRITE_*` (`3072 / 8192 / 2048 / 3072`, `16 / 4000 / 6000`)、`CODE_*` (`8192 / 2048`, `8000 / 3000 / 4000`)、`SANDBOX_TAIL_BYTES` (`16384`)、`CONTROLLER_*` (`1024 / 3000 / 1500`)、`CODER_MAX_TOKENS` / `CODER_MIN_ROOM` (`4096 / 512`)。固定の安全制約（Docker サンドボックス上限・主張検証の 20 字門・参照画像 4 枚・ComfyUI ワークフロー構造）は維持した。
  - `cirka`（`client/`）: 応答予約 `4096` トークン、ツール結果クリップ上限 `24 KiB`、プロジェクト規則上限 `2400` トークン、`compact` 要約上限 `1200` トークン / 抜粋 `800` 文字、直接ツール出力表示 `6000` 文字へ引き上げた。
- `cirka 0.5.0`（`client/Cargo.toml` を `0.4.1` → `0.5.0` へ更新）:
  - `max_turns` の既定値を `40` から `0`（無制限）へ変更。正の整数を設定したときだけ上限を適用し、`0` を明示すると設定ファイルの制限を上書きして無制限にできる。従来の `1..=200` クランプを外し、任意の非負整数（`u32`）を受け付ける。
  - 環境変数 `CIRKA_MAX_TURNS` を追加（優先順位: 既定 < ユーザー設定 < プロジェクト設定 < 環境変数 < `--max-turns`）。
  - `/status` は `max_turns == 0` を「無制限」と表示し、`cirka config get / show` は設定値どおり `0` を出力する。
- 計測と確認（2026-12-02、`prism-b12232-f702476`）:
  - Windows（ROG Ally X・Radeon 890M・共有 24GB、Vulkan）: `probe-bonsai.ps1` で 8 モデルすべてを更新（`bonsai-2.5-27b-abliterated` 32k: 起動 8.5 秒・8,395 MB・10.9 tok/s、`ternary-8b` 8k: 起動 2.3 秒・3,629 MB・37.8 tok/s、`bonsai-4b` 8k: 2,018 MB・47.6 tok/s、`qwen3-1.7b-heretic` 8k: 2,384 MB・68.5 tok/s、`qwen3.5-4b-heretic` 8k は初回 `synthesize` のサンプリング揺らぎを単独再検証し合格）。実機 E2E で `/coder/health`・`/models`（4 項目とも `context: 32768`）、チャット（`n_ctx_slot = 32768`）、Tor 検索（Qwen 32k 計画 → unload → Bonsai-4B / Ternary-8B 8k → Bonsai 2.5 32k 代理リーダー、主張検証・後始末まで）、`cirka 0.5.0`（CLI / `CIRKA_MAX_TURNS` / `/status` 無制限・数値表示 / `-p` 無制限完走・`--max-turns 1` 停止）、画像タブ SDXL（`split mode=json` → eject 確認 → PNG 保存）を確認。
  - macOS（Apple M4・24GB、Metal）: `setup-llm.sh` でプリセットを 32k へ再生成し、`bonsai_probe` で `bonsai-2.5-27b-abliterated`（32k: 起動 6.1 秒・7,118 MB・7.8 tok/s）と `qwen3-1.7b-heretic`（8k: 単独再計測 起動 1.1 秒・3,127 MB・64.8 tok/s）を更新。実機 E2E で `/coder/health`・`/models`（`context: 32768`）、`/chat`、Tor 検索（Bonsai 2.5 32k + Qwen3-1.7B 8k、`n_ctx_slot = 32768 / 8192` をログで確認）、macOS 版 `cirka 0.5.0`（CLI / PTY `/status` / `-p` 無制限完走・`--max-turns 1` 停止）を確認。
  - Windows ↔ Mac リモート接続（一時 SSH ポート転送 `127.0.0.1:18090` → Mac `:8080`）: Windows の `GET /models` で 4 推論モデルすべてが `context: 32768`・利用可能になり、`mac-bonsai-2.5-27b-abliterated` のチャットと Windows 版 `cirka 0.5.0` → `mac-bonsai-2.5-27b-openai` のツール実行が Windows 側ルータ未ロードのまま完了することを確認（確認後に両機のサービスと転送を停止）。
  - テスト: Windows で `uv run pytest` 780 件通過（2 skipped）、`cargo test` 85 件通過、`cargo clippy --all-targets -- -D warnings` 警告なし。Mac で `cargo test` 86 件通過、`cargo clippy` 警告なし（Mac の pytest は既存の壁時計 0.001s テスト 2 件のみ環境速度起因で失敗、テンプレート整合は Mac の `LLM_MODEL=bonsai-2.5-27b-abliterated` 指定で 110 件通過）。
- `cirka` の自律コーディング信頼性改善と `/coder/turn` プリセット尊重（2026-12-03）:
  - ホスト側 `POST /coder/turn`（`src/furry_agent/coder_gate.py`）と `cirka`（`client/src/host.rs`）: `temperature` を省略可能（既定 `None`）にしてルータのモデル別プリセットを尊重。ループブロック後の回復ターン用に llama.cpp 専用の任意パラメータ `repeat_penalty` / `repeat_last_n` を追加（通常ターンと汎用 OpenAI 互換リモート先では送信しない）。
  - ループ遮断・回復と KV キャッシュ保護（`client/src/agent.rs`、`client/src/context.rs`、`client/src/tools/fs.rs`、`client/src/tools/todo.rs`）: `StopReason::LoopDetected`、同一/周期/`web_search`/正規化 `bash` スケルトン/高類似クラスタのハードブロック、ブロック直後の回復ターン（`repeat_penalty=1.10` / `repeat_last_n=512` / `max_tokens <= 1024` / ユーザーリダイレクト）、無変更 `write_file`/`edit_file` の拒否、`todo_write` 更新時の `messages[0]` 不変維持とインメモリ圧縮永続化（閾値 85%、単一結果 8 KiB 上限）。
  - Windows PowerShell 対応（`client/src/platform.rs`、`client/src/tools/bash.rs`、`client/src/workspace.rs`、`client/src/context.rs`、`client/src/tools/mod.rs`）: `PYTHONUTF8=1`・`NO_COLOR=1`・`$PSStyle.OutputRendering='PlainText'`＋ANSI 除去、終了後パイプ 2 秒上限ドレイン、PowerShell 向け誤用ヒント（`/dev/null`、`<<'EOF'`、`head`/`tail`、`ls -la`、無引数 `echo`、パイプによる Traceback / 終了コード隠蔽）、OS・シェル別システムプロンプトと空きポートでの自己完結サーバ検証指針を追加。
  - 実機検証（`veil-api` 静的ファイル配信＋echo サーバ実装・起動・HTTP 動作確認タスク、`prism-b12232-f702476`、Windows ROG Ally X）:
    - ベースライン（`main` `80af064`・`bonsai-2.5-27b-abliterated`）: 失敗（26 ターン・約 28 分・`web_search` 2 回・8080 競合の無限 `curl` ループで手動中断）。
    - 改善後最終版（`19cd02e`）: `bonsai-2.5-27b-abliterated` 3 回反復 3/3 合格（中央値 31 ターン・909 秒、範囲 28〜52 ターン・856〜2,172 秒、`web_search` 0 回）、`psmux` 実プロジェクト E2E 合格（55 ターン・1,717 秒）、`qwen3.8-27b-abliterated` 回帰検証合格（50 ターン・3,414 秒）。全 5 実行とも独立 HTTP 再検証（静的配信・echo・日本語 UTF-8・404・残存プロセス 0）を通過。
  - テスト: `uv run pytest` 782 passed / 2 skipped、`client/` の `cargo test` 97 passed、`cargo clippy --all-targets -- -D warnings` 警告なし。
- `cirka` 他タスク横断ベンチマークと追加信頼性修正（2026-12-03、`feat/cirka-cross-task-bench`）:
  - `src/furry_agent/coder_gate.py`: `settings.llm_thinking == False` のモデル（Bonsai 2.5 等）に `enable_thinking: False`（`effective_mode = fast`）を強制。思考有効モデルで思考が `max_tokens` を消費して空応答になった場合は `think=False` で 1 回自動再試行し、SSE `done.mode` へ実効モードを返す。
  - `client/src/host.rs`・`client/src/agent.rs`: `done.mode` を `TurnReply.resolved_mode` に取り込み、`Mode::Auto` の解決モードをリクエスト内でピン留め（ユーザーリダイレクトによる途中 `think -> fast` KV キャッシュ破棄を防止、ホスト側 `fast` フォールバック時は残りターンも `fast` に降格維持）。空応答を `StopReason::Completed` にせず `fast` で 1 回再試行（連発時は `HostError`）。`blocked_in_epoch` を導入し、ファイル編集成功まで `repeat_penalty=1.10` を維持しつつ 4 回到達で `LoopDetected` 停止することで `read_file <-> blocked bash` の 2 ターン周期振動を解消。
  - 実機ベンチマーク（8 タスク横断：`T1` Rust バグ修正、`T2` Python リファクタ＋CLI、`T3` SQLite ETL 冪等性、`T4` Git 非破壊バグ修正、`T5` CRLF/UTF-8 ログ解析、`T6` Rust 10 万件性能最適化、`T7` 読取専用監査、`T8` 永続化 HTTP KV サーバ、Windows ROG Ally X・`prism-b12232-f702476`）:
    - `bonsai-2.5-27b-abliterated` 8 タスク横断: 修正前（`a426547`）**6/8 PASS（75%）**（`T2`・`T5` 空応答失敗、`T3` 1,061.7s、`T8` 66 ターン / 3,656.9s / 5 blocks）→ 修正後 **8/8 PASS（100%）**（`T2` PASS 882.3s、`T5` PASS 491.2s、`T3` PASS 674.7s、`T8` 6 ターン / 427.0s / 0 blocks）。
    - `bonsai-2.5-27b-abliterated` 代表 4 タスク 3 回反復（最終修正後）: **12/12 PASS（100%）**（`T1` 中央値 14T / 565.6s、`T2` 中央値 22T / 882.3s、`T5` 中央値 13T / 491.2s、`T8` 中央値 9T / 592.1s・ベースライン比 6.2 倍高速化、全件残留プロセス 0）。`psmux` ペイン `0:0.0` での対話 TUI ライブ検証（`T5`）も独立採点 PASS。
    - `qwen3.8-27b-abliterated` クロスモデル回帰: **3/3 PASS（100%）**（`T1` `auto→fast` 21T / 2,043.2s、`T7` `auto→fast` 5T / 574.0s、`T2` `fast` 21T / 1,601.6s、全件ブロック 0・残留プロセス 0）。また `T2` `auto→think` で Turn 6 の思考上限到達→`coder_gate` `fast` 自動再試行による回復を実機確認。
  - テスト: `uv run pytest` 784 passed / 2 skipped、`client/` の `cargo test` 101 passed、`cargo clippy --all-targets -- -D warnings` 警告なし。

## v0.14.2 — 確認機（Mac）の Bonsai 2.5 27B への更新

- 確認機（macOS、Apple M4・24GB）の Bonsai 2 27B abliterated を、Windows と同じ `bonsai-2.5-27b-abliterated`（`AtomicChat/Ternary-Bonsai-2.5-27B-Uncensored-GGUF`、PTQ1_0）と PrismML の llama.cpp `prism-b12232-f702476`（macOS arm64、Metal）に替えた（`docs/models.md`）。
  - 選べるモデル `config/host_models.json`: 確認機のルータを指す同梱の 2 項目を `mac-bonsai-2.5-27b-abliterated`（`llamacpp`）と `mac-bonsai-2.5-27b-openai`（`openai`）に改め、接続先のモデル名を `bonsai-2.5-27b-abliterated` にした。
  - Mac 向けの無検閲版の MLX 2-bit 版（`barozp/Ternary-Bonsai-2.5-27B-Uncensored-MLX-2bit` など）は、mlx-lm 0.32 以降なら標準の `mlx_lm.server` で動く（`prism_hadamard_qwen35` に対応）が、確認機の計測で llama.cpp（Metal）より遅いか同じで、メモリ（+0.8GB）とディスク（8.6GB）が多いため採らず、Windows と同じ GGUF を Metal で動かす。MTPLX / JANG 版は別ランタイムか独自ライセンスのため採らなかった。
- 計測と確認（確認機、2026-11-30、`prism-b12232-f702476` Metal）:
  - `bonsai_probe`: `bonsai-2.5-27b-abliterated` が計画・批評・統合に合格（起動 2.7 秒・5,873MB・9.9 tok/s）、`qwen3-1.7b-heretic` がルータ・フィルタ・reader に合格。
  - ウォームアップ後の 3 回反復（Bonsai 2.5 → 2 の順）: decode 10.02 tok/s（Bonsai 2 は 9.77）、prefill 30.9 tok/s（同 30.9）、RSS 約 6.94GB（同 +47MB）、JSON・tool call の失敗 0/9。2 → 2.5 の順で測った 1 回目は、後から測った側が熱で遅くなり（Bonsai 2 の decode が 10.1 → 6.9 tok/s に下がった）比較に使えなかったため、順を入れ替えて測り直した。
  - Mac 単体の E2E: `start-all.sh` と `doctor.sh`、LAN から `:2024`・`:3000` に届き `:8080`・`:8188`・`:9050` が届かないこと、`GET /models` の既定が `bonsai-2.5-27b-abliterated`、チャット（思考モードで「思考を表示しません」の注記）、Tor 検索（proxy モード。計画・統合が Bonsai 2.5、reader が Qwen3-1.7B、主張の突き合わせと後始末まで）、画像タブ（yiffInHell VANTABLACK。`split mode=json` → eject が unload を確かめてからチェックポイント → 235 秒で PNG）。
  - Windows からのリモート確認（SSH のポート転送 `127.0.0.1:18090`）: 4 つの推論モデルがすべて使える状態になり、`mac-bonsai-2.5-27b-abliterated`（チャット、`remote: true`）と `mac-bonsai-2.5-27b-openai`（`/coder/turn` で `list_dir` の tool call）が Windows のルータを読み込まずに動いた。確認の後、Mac の llama-server と転送は止めた。
  - cirka 0.4.1（Mac でビルドし、Mac のホストに接続）: `cirka status` が `bonsai-2.5-27b-abliterated` を示し、`-p` でファイル作成 → `python3` で実行（66 秒）、テストの失敗の再現 → 原因の特定 → 修正 → 再実行で通る（46 秒）まで完了した。
  - pytest、cirka の `cargo test` 81 件と `cargo clippy`（Mac）が通る。Mac の pytest では、Bonsai と関係なく `test_think_stops_on_the_wall_clock` が落ちる（経過時間を 0.1 秒に丸めて上限と比べるため、速い端末では上限 0.001 秒に届かない）。

## v0.14.1 — Bonsai 2.5 27B への更新と PrismML llama.cpp b12232

- この端末の Bonsai 2 27B を Bonsai 2.5 27B に更新した（`docs/models.md`）。
  - 検索カタログ `config/search_models.json`: `bonsai-2.5-27b`（`prism-ml/Ternary-Bonsai-2.5-27B-GGUF`、PTQ1_0、5.99GB）と `bonsai-2.5-27b-abliterated`（`AtomicChat/Ternary-Bonsai-2.5-27B-Uncensored-GGUF`、PTQ1_0、5.99GB、Apache-2.0 の residual-projection 重み abliteration）。小型の Bonsai（4B / 8B / Ternary 8B）は第 1 世代のまま。
  - 選べるモデル `config/host_models.json`: ローカルの推論モデルを `bonsai-2.5-27b-abliterated`（`Bonsai 2.5 27B abliterated`）に替え、思考なしの推奨に合わせて `min-p` を `0.0` にした。確認機（Mac）のルータを指す `mac-bonsai-2-27b-abliterated` と `mac-bonsai-2-27b-openai` は確認機の設定のまま残した。
  - PrismML の llama.cpp fork を `prism-b10754-2459f68` から `prism-b12232-f702476` に更新した（`</think>` 後の JSON `response_format` パース修正、ペナルティ併用時の `top-k` 高速化、MTP スキップ時の検査修正）。
- 計測と確認（Windows の ROG Ally X、2026-11-28、`prism-b12232-f702476` Vulkan）:
  - `probe-bonsai.ps1`: 8 モデルすべてが対象タスクに合格（`bonsai-2.5-27b-abliterated` は起動 7.0 秒・6,809MB・10.1 tok/s、`bonsai-2.5-27b` は起動 10.5 秒・6,551MB・9.4 tok/s）。ウォームアップ後の 3 回反復計測では RSS 約 7.16GB（Bonsai 2 比 +45MB）、decode 11.7 tok/s（同 +3〜10%）、prefill 30.1 tok/s（同 +14〜30%）、JSON・tool call の失敗 0/9。
  - E2E 確認: チャットタブ（`bonsai-2.5-27b-abliterated`、思考非表示の注記と `model_info`）、Tor 検索（計画 → unload → reader → `Ternary-Bonsai-2.5-27B abliterated` 代理リーダーで統合・主張の突き合わせ・後始末）、`cirka 0.4.1`（`bonsai-2.5-27b-abliterated` でファイル作成 → コマンド実行）、画像タブ（yiffInHell VANTABLACK でタグ JSON → eject → 生成・保存）。
  - 検証機（Mac、`192.168.11.53`）との確認: Mac から Windows の `:2024/models` と `:3000` に届き、`:8080`・`:8188`・`:9050` がループバック隔離されていること。SSH トンネル経由で Mac の `bonsai-2-27b-abliterated` をつなぐと 4 つの推論モデルがすべて使える状態になり、`mac-bonsai-2-27b-abliterated`（チャット）と `mac-bonsai-2-27b-openai`（`/coder/turn` の tool call）が Windows のルータを使わずに動くこと。
  - pytest 778 件、UI の `tsc --noEmit`、cirka の `cargo test` 80 件と `cargo clippy` が通る。

## v0.14.0 — 動画タブ（画像 1 枚からケモノの短い動画、Wan 2.2 I2V A14B）

- 動画タブ（`docs/image-to-video-design.md`、作業は `docs/image-to-video-work-instruction.md`）: 画像 1 枚と日本語の指示（空なら控えめな自然な動き）から、Wan 2.2 I2V A14B の GGUF（High / Low の 2 エキスパート、ComfyUI-GGUF）と lightx2v の 4 ステップ LoRA で短い動画（16fps、2 / 3 / 5 秒、h264 の mp4）を作る。ケモノに特化させる利用者の指定で、Furry Enhancer の Wan 2.2 V3（I2V）を既定の LoRA にし、動きの説明のプロンプト（`prompts/system_video_i2v.txt`、`prompts/system_vision_video.txt`）も耳・尾・毛並みの動きを優先し、ケモノの特徴を最後まで保つよう書く。
  - ComfyUI のワークフロー `workflows/wan22/i2v.api.json`（マップ `workflows/maps/wan22.json`、`build_workflows.py` が生成）: 27B が開始画像を見て英語の動きの説明（`{"positive","negative"}`）を書く → eject → umT5 → `release_te` → VAE → High（ノイズを残して前半）→ `release_high` → Low（後半）→ `release_low` → タイルデコード → `CreateVideo` + `SaveVideo`。ローダはすべて前の段に `after` で依存し、大きなモデルは 1 つずつしか載らない。
  - ComfyUI のノード（`comfyui_nodes/furry_ja`）: `FurryJaTextEncoderAfter`、`FurryJaVAELoaderAfter`、`FurryJaVideoModelAfter`（`.gguf` は ComfyUI-GGUF の `UnetLoaderGGUF`）、`FurryJaReleaseAfter`（使い終えたモデルを GC で手放し、残っていないことと空きをログと UI の出力に出す。CPU への退避コピーはしない）。
  - LangGraph: graph `video`（`src/furry_agent/video_graph.py`、大きさと長さは `video_plan.py`）。画像タブと同じく `job_lock` を投入まで握り、生成中はチャットタブと `/coder/turn` が ComfyUI のキューを見て待つ。大きさは開始画像の縦横比のまま `VIDEO_MAX_PIXELS` 以下の 16 の倍数、フレーム数は秒数 × 16fps を 4k+1 に丸める。動画は `outputs/video/<UUID>.mp4`（条件は同名の `.json`）に保存し、LangGraph の http.app が `GET /media/video/<UUID>.mp4`（Range 対応、`?download=1` で保存用）で返す（スレッドに base64 を載せない）。
  - モデルの一覧 `config/host_models.json` の `video`: `wan22-i2v-a14b-q3`（既定）と `wan22-i2v-a14b-q4`。LoRA は画像モデルの `loras` と同じ `"<ファイル>:<強度>"` を High / Low に分けて書き、サンプリングの値と組の蒸留 LoRA は `distill_loras` に分ける。`GET /models` に `video`（使えるか、理由、LoRA）と `video_options`（既定の秒数、上限、選べる秒数）。
  - `.env`: `DEFAULT_VIDEO_MODEL` と、この端末に合わせる `VIDEO_MAX_PIXELS`、`VIDEO_SECONDS`、`VIDEO_MAX_SECONDS`、`VIDEO_VAE_TILE`、`VIDEO_VAE_TEMPORAL`、`VIDEO_TEXT_ENCODER_DEVICE`、`VIDEO_CRF`（`docs/configuration.md`）。
- UI: 動画タブ（画像 1 枚、長さ 2 / 3 / 5 秒、動画モデルのピッカー）、応答の中で再生と保存、画像タブの画像に「この画像を動画にする」（動画タブへ画像を渡す）。
- セットアップ: `scripts/setup-video-models.ps1`（ComfyUI-GGUF をコミット固定で入れ、既定の動画モデルのエキスパート・umT5・VAE・lightx2v の LoRA を取得して SHA-256 を照合し、ケモノ向けの LoRA は手元のフォルダから取り込む）、`setup.ps1 -SkipVideo`、`doctor.ps1` の動画の確認。macOS の `scripts/*.sh` は対象外。
- 仕様の改定: 動画の生成は動画タブの画像→動画だけ（画像タブとチャットタブは変えない）。動画モデルの重みを ComfyUI-GGUF で読むことは「ComfyUI の中で GGUF を動かさない」の例外（AGENTS.md、`docs/specification.md`、`docs/llm-comfyui-workflow-design.md`）。
- 計測（この端末、448×656・49 フレーム = 3 秒、`docs/image-to-video-design.md` §11、`docs/models.md`）: Q3_K_M 23.4 分、Q3_K_M + Furry Enhancer（High と Low）27.0 分、Q4_K_M 23.9 分。1 ステップは 300〜350 秒で、GPU に載る量（3.6GB〜0GB）にほとんどよらない。どれも黒いフレームや破損は無く、ケモノの特徴は最後まで保たれた。既定は Q3_K_M + Furry Enhancer（High と Low、1.0）、1 フレーム 307,200 画素まで、3 秒（選べる上限 5 秒）。Q4_K_M もこの端末で動くが RAM を約 2.4GB 多く使うため、ピッカーの「画質優先」にした。フレーム補間（設計書の `VIDEO_INTERPOLATE`）は見送った。
- テスト: `tests/test_video_workflow.py`（ノード ID、ローダの依存の順、LoRA の挿入）、`tests/test_video_nodes.py`（ComfyUI を差し替えた新ノード）、`tests/test_video_plan.py`、`tests/test_video_catalog.py`、`tests/test_video_graph.py`、`tests/test_media_api.py`。pytest 778 件。
- 確認（Windows の ROG Ally X、2026-11-18。この端末のヘッドレス Edge から LAN のアドレスで）:
  - 動画タブからケモノの画像 1 枚と「しっぽを振りながら、こちらを向いて笑う」を送り、32.7 分（27B の動きの説明 4.5 分を含む）で 448×656・49 フレームの mp4 が応答の中で再生でき（PC の幅と 390px）、ComfyUI の output と `outputs/video/` に保存された。ログで、各ローダの前にルータが空で、各 release の時点でモデルが残っていないことを確かめた。
  - 正方形の画像・指示なし・2 秒（544×544・33 フレーム、20.6 分。1 本目の生成中に送り、LangGraph の中で待ってから始まった）、`VIDEO_MAX_SECONDS` / `VIDEO_MAX_PIXELS` を変えた再起動の反映、取り消しで ComfyUI が止まること、画像なし・2 枚・未知のモデル id の拒否、`setup-video-models.ps1` の 2 回目、`doctor.ps1`。
  - デグレ確認: 画像タブ（既定の SDXL、テキストのみ）、Tor 検索（速いモード）、cirka（ファイルの作成からコマンドの実行まで）。
  - 確かめていない: 別ホストの実機のブラウザとスマートフォン、5 秒の動画（50 分前後の見込み）、UI の停止ボタンそのもの（LangGraph の取り消し API で確認）。

## v0.13.0 — 別ホストの LLM（リモートの llama.cpp、OpenAI 互換サービス）、UI の表示崩れの修正と応答時間

- 別ホストの推論モデル（`docs/remote-llm-design.md`）: `config/host_models.json` の推論モデルに `endpoint`（`kind` = `llamacpp` / `openai`、`url`、`model`、任意の `api_key`）を書くと、チャットタブと `POST /coder/turn` がその接続先を呼ぶ（`llm_client.RemoteLLM`）。接続先の情報はカタログに直接書き、`.env` と `.env.example` は変えない。
  - `GET /models` は接続先の `/models` を聞き、つながらない・認証を拒否した・モデルが無いときは理由つきで使えないと返す。使える項目には `remote`（種類、ホスト、モデル名）。鍵は返さない。
  - この端末のメモリを使わないので unload しない。検索で計画したリモートのモデルが批評と統合も行い、代理リーダーを起動しない（reader にこの端末のメモリが回る）。
  - `openai` には llama.cpp 固有の `chat_template_kwargs` を送らず、JSON スキーマは非 strict で頼む。
  - つながらなければ理由を返し、ローカルのモデルにも別の接続先にも替えない。画像のタグ生成はこの端末のルータのまま。
  - 同梱の 2 項目は確認機（Mac）のルータの Bonsai 2 27B abliterated（`llamacpp` と `openai`）。Mac の llama-server はループバックのまま、SSH のポート転送（`127.0.0.1:18090`）で届かせた（確認の後、サーバと転送は止めたので、ふだんは使えないと表示される）。
- 応答時間: チャットタブの回答とエラーに `additional_kwargs.response_time`（秒）を付け、UI が応答の下に「応答時間 1 分 08 秒」の形で出す。ホストで計り、承認（コード実行・次の章）で待った時間は含めない。
- UI の表示崩れ（表示だけ。送る内容と操作は変えていない）: スマートフォンで本体の列が画面より広がり、送信ボタンとモデル名が切れていた（グリッドの `1fr` 列が中身の最小幅まで広がっていた）。入力欄の操作の行を折り返し、会話中もタブを出し（以前は `md` 未満で隠れていた）、開始画面のタブと GitHub のリンクの重なり、文字ごとに折り返すラベル、表・コード・長い URL のはみ出し、画面の外に出るモデルの一覧を直した。タッチ画面ではコピー / 再生成を常に出し、高さは `100dvh`。
- cirka 0.4.1: Windows でコマンドの出力の日本語が文字化けしていた（Python などがパイプに ANSI コードページ = cp932 で書き、cirka が UTF-8 として読んでいた。cp932 に無い文字（絵文字）では Python が `UnicodeEncodeError` で落ちた）。コマンドに `PYTHONIOENCODING=utf-8`（利用者が設定していれば触らない）を渡し、出力は行ごとに UTF-8、だめなら ANSI コードページで読む。ロケールの無い Unix のセッションには `LC_CTYPE=UTF-8`（macOS 以外は `C.UTF-8`）。Windows と macOS の両方で、cirka から日本語と絵文字を出す Python を実行して正しく出ることを確かめた（`cargo test` は Windows 80 件・macOS 81 件、`cargo clippy` も通る）。macOS はもともと UTF-8 で出ていた。
- テスト: `tests/test_remote_llm.py`（カタログの検証、`RemoteLLM` の要求、`/coder/turn`、`GET /models`、プリセットに入らないこと）、チャットタブのリモートのリーダーと応答時間（`tests/test_chat_graph.py`）。pytest 670 件。
- 確認（Windows の ROG Ally X、2026-10-06〜07。リモートは Mac の llama-server のルータ、SSH のポート転送経由）:
  - リモート: `GET /models` で 2 項目が使える。チャット（`llamacpp`、速い）、`/coder/turn` の tool calling（`openai`）、Tor 検索（`llamacpp`・速い、`mode=resident` で代理リーダーなし、主張の突き合わせまで）、深い検索（`openai`・思考、4 ラウンド・参照 8 件・検証と監査まで）。どれもこの端末のルータには何も載らない。cirka（`CIRKA_INFERENCE_MODEL`）でファイルの作成と実行。鍵付きの接続（鍵なしは 401）。
  - デグレ確認: 画像（既定の yiffInHell VANTABLACK、テキストのみ）はタグが JSON（`split mode=json`）、KSampler の前にルータが unload され、ComfyUI の output と `outputs/` に保存。Tor 検索（既定の Qwen、速い）は計画 → unload → reader → 代理リーダーの統合 → 主張の突き合わせ、後始末でルータと検索用 llama-server が残らない。cirka（既定の Qwen）はファイルの作成からコマンドの実行まで完了。
  - UI: この端末のヘッドレス Edge で 1440 / 1024 / 390 / 360 px の各画面（開始画面、会話、検索、コード、モデルの一覧、履歴）を撮り、横にはみ出す要素が無いこと。別ホスト（Mac）の Chromium で iPhone 13 の大きさと 1280 px を開き、送信ボタンが画面内にあり、一覧から Mac のモデルを選んで送ると答えと応答時間が出ること。
  - 確認中、利用者のアプリ（VRChat、約 6GB）が動いていてメモリが少なく、ローカルの 27B の 1 ターンが 9 分ほどかかった（タグ生成は 17 分）。メモリ不足の時間帯の検索 1 件は reader が載らず理由つきで止まった（既存の動作。空いてから再実行して通った）。

## v0.12.0 — 推論モデル・画像モデルの選択、Krea 2（Wulver）と Anima、macOS（MLX 優先）

- モデルの一覧 `config/host_models.json`（`docs/host-model-selection-design.md`）: 推論 2 つ（Qwen3.8 27B abliterated、Bonsai 2 27B abliterated）と画像 8 つ（yiffInHell VANTABLACK / METALLIC TETRA / XXX-TENDED V2.0、Rekemono、Indigo Furry Mix XL（Noob EPS 11）、Indigo Furry Mix Anima、Chroma1-HD、Wulver）。モデルごとにパラメータを持つ（推論: context、思考の有無、llama-server のサンプリング。画像: steps、cfg、サンプラー、スケジューラ、サイズ、quality prefix、negative、LoRA）。値は各モデルの配布ページの推奨から決め、出典を `docs/configuration.md` に書いた。SDXL のモデルはすべて以前の `LORAS` の LoRA を使う。
  - `GET /models`（`/coder/turn` と同じ http.app）: 一覧と、使えるか（ルータのプリセットの節、ComfyUI のファイル、`HOST_MODELS_DISABLE`）とその理由。
  - 画像グラフ: `configurable.image_model`（無ければ `DEFAULT_IMAGE_MODEL`）の系統・ファイル・LoRA・パラメータをジョブに焼く。`CKPT_NAME`、`COMFY_MODEL_FAMILY`、`LORAS`、`CHROMA_LORAS`、`CHROMA_UNET_NAME` は読まない。本文のモデル名では切り替えない。SDXL のマップにサンプラーと `split` のスロットを足した（テンプレートは変えていない。既定のモデルの投入 JSON は v0.11 と同じ）。
  - チャットタブと `POST /coder/turn`: `configurable.inference_model` / body の `inference_model`（無ければ `DEFAULT_INFERENCE_MODEL`、それも無ければ v0.11 と同じ `LLM_MODEL`）。推論モデルはルータのプリセットの節（`scripts/host_models.py preset` が導入済みの GGUF ごとに書く）で、文脈と思考の有無もモデルに従う。Bonsai は思考を表示しない。未知・使えない id は拒否し、別のモデルへ替えない。応答に `model_info`、`/coder/health` に既定の id。
- 画像モデル Indigo Furry Mix XL（`indigoFurryMixXL_cknoobEPS11.safetensors`、NoobAI EPS 1.1 系の SDXL）: 28 steps、CFG 5、Euler a、quality prefix `masterpiece, best quality, very aesthetic`、LoRA は他の SDXL と同じ。
- `.env` の整理: 役割が `config/host_models.json` に移った設定と使わなくなった設定（`CKPT_NAME`、`COMFY_MODEL_FAMILY`、`LORAS`、`CHROMA_LORAS`、`CHROMA_UNET_NAME`、`LMSTUDIO_*`、`LOCAL_DOC_ROOTS`、`DOC_EXTENSIONS`）を `.env.example` とコードから消した（`build_workflows.py` も環境変数でチェックポイント名を変えない）。
- 画像系統 `krea2`（Wulver: Qwen3-VL-4B fp8 と qwen_image_vae、8 steps、cfg 1、英語の説明文、`prompts/system_krea2_prose.txt`）と `anima`（Indigo Furry Mix Anima: Qwen3 0.6B と qwen_image_vae、er_sde、cfg 4、タグ）。Chroma と同じ形（`ckpt` が eject の後に拡散モデル・テキストエンコーダ・VAE を読む、ノード ID は同じ、参照画像は元画像だけ）。`setup-image-models.ps1` / `.sh` が画像モデルのファイルを取り込み、エンコーダを Hugging Face から取得する（SHA-256 照合）。
- Web UI: 送信ボタンの横にモデルのピッカー（Claude / Gemini 型）。チャットタブは推論モデル、画像タブは画像モデル。使えないモデルは理由つきで無効、選択はスレッドごと（新しいチャットは既定）、応答の下にモデル名。
- cirka 0.4.0: `/model`、`/image-model`、`/models`。id は完全一致、`--save`（`--project`）、`CIRKA_INFERENCE_MODEL` / `CIRKA_IMAGE_MODEL`、セッションに保存して `/resume` で戻す。入力欄の下に `model:… image:…`（端末の幅に収める）。`cirka status` に両方の id。
- macOS（Apple silicon）: `scripts/*.sh`（`setup.sh`、`setup-llamacpp.sh`、`setup-llm.sh`、`setup-mlx.sh`、`setup-comfyui.sh`、`setup-image-models.sh`、`setup-comfyui-refs.sh`、`setup-search-models.sh`、`setup-tor.sh`、`setup-sandbox.sh`、`start-*.sh`、`start-all.sh`、`stop-all.sh`、`doctor.sh`、`build-cirka.sh`）。llama.cpp は PrismML fork の macOS arm64（Metal）版、ComfyUI は PyTorch の MPS、Tor は Homebrew。LLM は MLX を優先する: MLX 版を入れたモデルは `furry_agent.mlx_router`（llama.cpp のルータと同じ API で、MLX の節は `mlx_lm.server`、GGUF の節は llama-server を子にする。思考は既定で切り、`<think>` を `reasoning_content` に分ける）。空きメモリ（`vm_stat`）とポート（`lsof`）も macOS に対応した。
- デグレ確認（Windows、2026-10-06、ROG Ally X）:
  - SDXL（既定の yiffInHell VANTABLACK + novabeast）テキストのみと元画像 1 枚の img2img（denoise 0.45）。投入したサンプラーの値はテンプレートと同じ。
  - yiffInHell METALLIC TETRA を UI のピッカーで選んで送信（`configurable.image_model`、24 steps / cfg 3.5 / sgm_uniform が投入された）。
  - Wulver（Krea 2）: 英語の説明文、eject の確認の後に拡散モデル・Qwen3-VL・VAE を読み込み、1024×1024、約 12 分。
  - Indigo Furry Mix Anima: タグ + score タグ、er_sde / cfg 4、約 4 分。
  - Indigo Furry Mix XL（Noob EPS 11）: 28 steps / cfg 5 / euler_ancestral、novabeast の LoRA、約 5 分。
  - Chroma1-HD（`CHROMA_MAX_PIXELS` を一時的に 512×512 相当に下げた）。
  - Tor 検索（速いモード）: 計画（ルータの 27B）→ reader → 代理リーダーの統合、主張 12 件の突き合わせ。
  - チャットタブで Bonsai 2 27B を UI から選んで送信（ルータの Bonsai の節が答え、応答にモデル名）。
  - cirka 0.4.0: Bonsai 2 27B でファイル作成 → コマンド実行まで完了。ConPTY で `/model`、部分一致の拒否、`/image-model` と入力欄の下の表示を確認。
  - pytest 644 件、cirka の `cargo test` 75 件と `cargo clippy` が通る。
- デグレ確認（macOS、2026-10-06、Apple M4・24GB・macOS 15.5。空きディスクが少ないため推論は Bonsai 2 27B abliterated、画像は yiffInHell VANTABLACK、検索は Qwen3-1.7B-heretic だけを入れた）:
  - `scripts/setup.sh` の各段（llama.cpp の Metal 版、Tor、検索モデル、ルータのプリセット、ComfyUI と PyTorch 2.14 の MPS、画像モデルのリンク、UI）と `start-all.sh`、`doctor.sh`（ルータ・ComfyUI・Tor がループバックのまま）。
  - 画像（SDXL テキストのみ）: Bonsai がタグの JSON を返し（`split mode=json`）、eject の確認の後に MPS で生成、`outputs/` と ComfyUI の output に保存（約 11 分。別の VM がメモリを使っていてスワップしたため遅い）。
  - Tor 検索（速いモード）: Bonsai が計画と統合、Qwen3-1.7B がフィルタと reader、主張 12 件の突き合わせと監査、後始末でルータの Bonsai と検索用 llama-server が残らない。
  - cirka（Windows の cirka から Mac のホストへ）: 既定が Bonsai（context 8192）になり、ファイル作成 → コマンド実行まで完了。Mac で cirka をビルドし（`crossterm::ansi_support` が Windows 専用だったビルドエラーと、`/var` → `/private/var` の絶対パスを外と誤る不具合を直した）、`cargo test` 76 件と `cargo clippy` が通る。
  - 別ホスト（Windows）のブラウザから Mac の UI（`http://192.168.11.53:3000`）を開き、Qwen は理由つきで選べず、Bonsai を選んで送ると Bonsai が答える。画像タブは VANTABLACK だけが選べ、ほかは不足ファイルを表示する。
  - MLX: 小さな MLX モデルで MLX 優先のルータ（思考の既定オフと分離、ストリーム、tool call、unload、GGUF の節への切り替え）を確かめた。Qwen3.8 27B の MLX 版（14GB）と Chroma1-HD・Wulver は容量の都合で試していない。
  - 確認中に直した macOS の不具合: `.env.example` の CRLF が値に残る、hf 1.x の出力形式、`vm_stat` の subprocess がイベントループを止める（`sysctlbyname` に替えた）。

## v0.11.0 — LM Studio をやめて llama.cpp のルータへ、ComfyUI と llama.cpp の自前導入、README の整理

- LLM サーバを LM Studio から llama.cpp の llama-server（ルータモード、`--models-preset`、`127.0.0.1:8080`）に替えた（`docs/llamacpp-router-design.md`）。ComfyUI のタグ生成、チャットタブ、cirka の `/coder/turn` が同じ 27B を使う。モデルは最初の要求で子プロセスに載り、`POST /models/unload` で外れる（アイドル 300 秒で sleep してメモリを返す）。検索モデルと同じ PrismML fork の Vulkan 版を使い、build を 1 つにまとめた。
  - ComfyUI: `eject` ノードを `FurryJaEjectLLM`（ルータの unload と `GET /models` での確認）に替えた。`ckpt` のゲートも同じ確認をする（入力名 `llm_base_url`）。LM Connect のバックエンドは OpenAI 互換クライアントとして使い、LM Studio 専用の auto-eject は切った。ノード ID、JSON 契約、unload 順は変えていない。テンプレートを再生成した。
  - LangGraph: `LMStudio` クライアントを `LlamaRouter` にし、unload は外れるまで待つ。思考は `chat_template_kwargs` で切り替える（LM Studio 用の `reasoning_effort` と「Model is unloaded」の再送をやめた）。設定は `LLM_URL` / `LLM_MODEL` / `LLM_CONTEXT`（`LMSTUDIO_*` は読まない）。`SEARCH_PLANNER=lmstudio` は `llm` と同じ。`/coder/health` は `llm`（と互換の `lmstudio`）を返す。
  - この端末の 27B（IQ3_M）は約 2.0 トークン/秒（LM Studio では 0.9〜1.5）。共有メモリの iGPU では `load-mode = mmap` が要る（無いと `ErrorOutOfDeviceMemory`）。LM Studio の既定と同じ `repeat-penalty = 1.1` をプリセットに入れた（無いとタグの JSON が閉じず、`split` が生文字列に落ちた）。
- セットアップが llama.cpp と ComfyUI を `tools/` に自前で導入する。
  - `setup-llm.ps1`（`setup-lmstudio.ps1` を置き換え）: `config/llm_model.json` に固定した GGUF と mmproj を Hugging Face から取得して SHA-256 を照合し（`-SourceModel` で手元のファイルを使う）、IQ3_M に再量子化し、GGUF のヘッダ（`scripts/gguf_info.py`）から GPU に置く層を決めてルータのプリセットを書く。`start-llm.ps1` がルータを起動する（`start-all.ps1` も起動する）。
  - `setup-comfyui.ps1`: ComfyUI を検証済みのコミット（v0.38.0-32）で `tools/comfyui` に入れ、専用の Python 3.12 venv と GPU に合う PyTorch（Radeon は AMD の ROCm 7.2、NVIDIA は CUDA 12.8、ほかは CPU）を入れる。`-ModelsDir` で既存のモデルフォルダをそのまま読む（`extra_model_paths.yaml`）。参照画像と Chroma のセットアップは、どこかに同じモデルがあれば取得しない。Comfy Desktop の検出と起動引数の書き換えはやめた。`start-comfyui.ps1` は UTF-8 で ComfyUI を動かす。
  - `doctor.ps1` はルータ（待受、プリセット、画像入力、ワークフローの接続先）を確認する。
- モデルの置き場を整理し、指定なしで動くようにした: セットアップは、この端末に既にあるモデル（LM Studio のモデルフォルダ、Comfy Desktop / `Documents\ComfyUI\models`、`hf download` の Hugging Face キャッシュ）を探して `tools/` へハードリンクし、無いものだけを `hf download`（無ければ uv 経由の huggingface_hub）で Hugging Face のキャッシュに取得してからリンクする。同じモデルを二重に取得しない。ComfyUI は `tools/comfyui/models` だけを読む（`extra_model_paths.yaml` はやめた）。再量子化した IQ3_M の SHA-256 も固定した（この端末では変更前の LM Studio のファイルと一致）。
- チャットタブのコード実行の Docker: `docker` がエンジンにつながればそれを使う（Docker Desktop に触れない）。つながらないときだけ承認後に Docker Desktop を起動する（`docker desktop start`、無ければ `Docker Desktop.exe`）。`docker` コマンドが無ければ何も起動しない。`setup-sandbox.ps1` も同じ。
- cirka 0.3.1: ホストの `llm` を読む（古いホストの `lmstudio` も読む）。表示を llama.cpp に合わせた。
- README を QuickStart（概要、動作環境、インストール、実行、ドキュメントの一覧、ライセンス）だけにし、詳細を `docs/setup.md`、`docs/usage.md`、`docs/configuration.md`、`docs/architecture.md`、`docs/troubleshooting.md`、`docs/third-party-licenses.md` に分けた。`docs/lmstudio-comfyui-workflow-design.md` は `docs/llm-comfyui-workflow-design.md` に改名し、ルータに合わせて改訂した。AGENTS.md も合わせた。
- デグレ確認（2026-10-06、ROG Ally X、新しい `tools/comfyui` と llama.cpp ルータ、LangGraph の API 経由）:
  - SDXL テキストのみ: `split mode=json`、eject の確認 → チェックポイント → KSampler の順、`outputs/` と ComfyUI の output に保存（約 4.5 分）。
  - SDXL 元画像 1 枚（img2img、denoise 0.45）: Vision のタグ化、構図を保ったまま背景を変更。
  - Chroma1-HD（`COMFY_MODEL_FAMILY=flux`）: 英語の説明文、eject の後に拡散モデル・T5・VAE を読み込み、生成（確認のため `CHROMA_MAX_PIXELS` を 512×512 相当に下げた）。
  - Tor 検索（速いモード）: 計画をルータの 27B が作り、reader の前に unload、代理リーダーの統合と主張 8 件の突き合わせ、後始末で 27B と検索用 llama-server が残らない。
  - cirka 0.3.1: `cirka status` が `llm: true`。auto モードで読み取り → 編集 → コマンド実行まで完了。
  - pytest 577 件、cirka の `cargo test` 67 件と `cargo clippy` が通る。

## v0.10.0 — 定数だった上限を `.env` で変えられるようにした

- 検索（`SEARCH_MAX_INTENTS`、`SEARCH_INTENT_TIMEOUT_S`、`SEARCH_MAX_REDIRECTS`、`SEARCH_PAGE_TEXT_CHARS`、`TOR_BOOTSTRAP_TIMEOUT_S`）、reader（`BONSAI_MAX_TOOL_ROUNDS`、`BONSAI_PAGE_TIMEOUT_S`、`BONSAI_PAGE_CHARS`、`BONSAI_PAGE_KEEP_CHARS`、`BONSAI_LEADER_CTX`）、各段の `max_tokens`（`CHAT_*`、`SEARCH_*_TOKENS`、`CLAIM_*_TOKENS`、`WRITE_*`、`CODE_*`、`CONTROLLER_DECISION_TOKENS`、`CODER_*`）、長さと件数（`CLAIM_AUDIT_MAX`、`CHAT_HISTORY_CHARS`、`CHAT_THINK_RESERVE`、`WRITE_MAX_EDITS` など）、コード実行の出力とファイル（`SANDBOX_TAIL_BYTES`、`SANDBOX_MAX_FILES`、`SANDBOX_MAX_FILE_BYTES`、`SANDBOX_DESKTOP_START_S`）、ロック（`JOB_LOCK_LEASE_S`、`JOB_LOCK_RENEW_S`）、添付画像（`IMAGE_MAX_MB`、`IMAGE_MAX_SIDE`）。既定値は変えていない。
- 範囲の上限を広げた: `SEARCH_MAX_ROUNDS` 4→50、`SEARCH_MAX_PAGES` 12→500、`SEARCH_MAX_RESULTS` 8→30、`SEARCH_FETCH_PAGES` 2→10、`SEARCH_FANOUT_WIDTH` 3→7、`SEARCH_HITS_PER_INTENT` 8→30、`CLAIM_MAX` 12→200、`CLAIM_QUOTE_CHARS` 400→20000、`CONTROLLER_MAX_STEPS` 4→50。
- 推敲のプロンプトの「最大 8 件」は `WRITE_MAX_EDITS` に合わせる。添付画像の大きさのエラーは設定値を出す。
- コンテナ実行の上限、主張の検証の門、参照画像の枚数、ノード ID と生成の既定値は固定のまま。

## v0.9.0 — 「何も返ってこない時間」だけのタイムアウト、cirka の README

- タイムアウトを見直した: 何も返ってこない時間が `AGENT_IDLE_TIMEOUT_S`（`.env`、既定 1200 秒 = 20 分）続いたときだけ打ち切り、何かが返ってきている限り、全体にかかる時間では打ち切らない。
  - LM Studio と llama-server への呼び出しはすべてストリームで受け取り、トークン（思考トークンを含む）が届くたびに計り直す。時間で `max_tokens` を削るのもやめた（context だけで決める）。
  - 画像タブ: ComfyUI の待ちはその prompt の進捗イベント（サンプラーの 1 ステップごとを含む）で計り直す。遅い GPU の Chroma1-HD も最後まで待つ。ComfyUI の LM Connect ノードの read timeout にも同じ値を入れる。
  - llama-server の起動は `/health` の応答（読み込み中の 503 を含む）がある限り待つ。
  - もう片方のタブの処理や ComfyUI のキューは、相手が動いているあいだ待つ（すぐ「実行中です」と断らない）。止まった相手のロックは 15 分の期限で外れる。
  - 思考モードの検索全体・主張の検証・自律モード・reader 1 体の時間の予算は既定で無しにした（`SEARCH_WALL_CLOCK_S`、`CLAIM_TIMEOUT_S`、`CONTROLLER_WALL_CLOCK_S`、`SEARCH_TOTAL_TIMEOUT_S` を設定したときだけ掛かる）。量はラウンド・ページ・手数で決まる。
  - 時間の上限に合わせて下げていた量を元に戻した: アウトライン 1200→1500、推敲 800→1200、本文とコードの回答に残す最低量 800→1200 トークン（思考に回す余地 256 は据え置き）。
  - 1 件を諦めて先へ進むための短い上限（Tor 経由の HTTP リクエスト 30 秒、Tor の起動 90 秒、状態確認）と、コンテナ実行の 60 秒は残した。
  - `COMFYUI_TIMEOUT_S`、`CHAT_TIMEOUT_S`、`BONSAI_WORKER_TIMEOUT_S`、`LMSTUDIO_TOKENS_PER_S` は廃止（`AGENT_IDLE_TIMEOUT_S` にまとめた）。
- cirka 0.3.0: 設定 `idle_timeout_s`（既定 1200 秒、`CIRKA_IDLE_TIMEOUT_S` でも指定可）で同じ考え方にした。モデルの応答、ホストの検索・画像生成はデータが届いている限り待つ。`bash` は出力が途切れた時間で止める（モデルはそれより短い `timeout_s` を指定できる）。`search_timeout_s` / `image_timeout_s` は廃止。
- `client/README.md`（cirka の説明: ビルド、接続先、使い方、許可モード、画面とキー、設定、タイムアウト、ファイルの置き場、注意、トラブルシューティング、開発）を追加した。

## v0.8.1 — CUI のディレクトリ名とドキュメント

- CUI のソースのディレクトリを `cirka/` から `client/` に変えた（cirka は固有名詞なので、クライアント側のアプリであることが分かる汎用的な名前にした）。コマンド名 `cirka`、設定とデータの置き場（`%APPDATA%\cirka`、`.cirka/`）、`scripts/build-cirka.ps1`、`scripts/gen_cirka_art.py` はそのまま。ビルドは `cd client; cargo build --release`。
- `docs/logo` に SVG 版のロゴ（icon / logo / image）を加えた（端末の絵は引き続き JPG から作る）。
- README と AGENTS.md を v0.7.0〜v0.8.0 の内容に合わせて見直した: 設計書へのリンク、cirka のビルドに要る Rust、`/coder/turn` の起動とログ、cirka のトラブルシューティングと制約、AGENTS.md の CUI 経路の図・配置・禁止事項・作業規則。

## v0.8.0 — cirka の auto モードと新しい画面、`/docs` の削除

- cirka: 許可モード `auto` を足し、既定にした。編集とコマンドを確認なしで実行し、git push / reset --hard / clean -f、再帰的な削除、ダウンロードをそのまま実行、sudo、公開（npm / cargo publish）、ディスク・電源・レジストリの操作など、取り返しがつかないか外へ出るコマンドだけ確認する（`policy::guarded`）。`default` / `accept-edits` / `plan` / `bypass` はそのまま使える。Shift+Tab で auto → 確認 → 編集は自動 → plan を巡回する。
- cirka の画面を Claude Code に倣って作り直した: ロゴ入りのウェルカム枠、枠付きの入力欄（複数行、履歴、Tab 補完、貼り付け）と許可モードの行、`⏺` / `⎿` のブロックで流れる応答とツール、行番号付きの色付き差分、☐ / ◼ / ☒ のタスク一覧、経過秒数付きのスピナー、矢印キーで選ぶ確認メニュー。`/auto`、`/logo`、`/clear` と `cirka logo` を足した。
- ロゴ: `docs/logo/cirka-icon.jpg`（鷹と円と「式」の札）と `cirka-logo.jpg`（「cirka」と赤い点）を、`scripts/gen_cirka_art.py` で端末用の小さなビットマップ（`cirka/src/art_data.rs`）にし、▀ ▄ █ で描く。24 ビット色の端末ではロゴの赤、ほかは端末の赤。端末の大きさで大小を選ぶ。
- エージェント本体（チャットタブ）から `/docs`（ローカル文書の map-reduce）を削除した。`doc_resolve` / `doc_chunk` / `doc_nodes`、そのプロンプト、`LOCAL_DOC_ROOTS` と `DOC_*` の設定、UI の「ローカル文書」の折りたたみ、設計書 `docs/local-doc-mapreduce-design.md` を消した。行頭の `/docs` はふつうの文として振り分ける。主張の検証は検索の回答に残る。
- cirka のほかの機能（ツール、ホストの検索と画像、接続先の設定、セッション、undo、compact）は変えていない。

## v0.7.0 — 自律モード（制御ループ）と CUI cirka

- チャットタブの自律モード（`docs/autonomous-controller-design.md`）: 思考モードで、検索・文章・コードのうち 2 つ以上、または「調べてから」「根拠を確認して」「動くか試して直して」のように結果で次が決まる依頼は、27B が 1 手ずつ JSON で次の道具（検索 / 文章 / コード / 画像タブ案内）か最終回答を選ぶ。道具は既存の流れ（`plan` / `write_brief` / `code_plan`）にそのまま入り、終わると要約だけが制御へ戻る（`controller_record`）。上限は 3 手（`CONTROLLER_MAX_STEPS`、最大 4）と 20 分（`SEARCH_WALL_CLOCK_S` 以内、`CONTROLLER_WALL_CLOCK_S`）。同じ道具を同じ依頼文で二度呼ばない。JSON が読めなければ 1 回だけ聞き直し、だめなら短い失敗文で終える。章の確認とコンテナ実行の承認カードは残り、却下すると制御も終わる。画像は生成せず画像タブへ案内する（`graph.py` は呼ばない）。「自動」はこの形の依頼で思考を選ぶ。接頭辞、添付、`/docs`、続き、速いモードは今までどおり 1 つの道具で処理する。グラフは増やしていない。
- agent-chat-ui: 自律モードのメッセージに「自律の手順」（選んだ道具、理由、依頼文、結果の要約、終了理由）を、執筆・コードの手順と同じ折りたたみで出す（`search-trace.tsx` の `TaskTraceView` に `kind: "control"` を追加）。
- CUI `cirka`（`cirka/`、Rust、`docs/locus-cui-design.md`）: 作業ディレクトリで起動し、ホストの 27B が次のツール呼び出しを決め、cirka がそのツールを手元で実行する。`list_dir` / `glob` / `grep` / `read_file` / `edit_file`（一意な原文の置換、未読は不可）/ `write_file` / `bash`（タイムアウト、出力上限、プロセスツリーごと停止）/ `todo_write` / `ask_user`、ホストの `web_search`（チャットタブの検索）と `image_generate`（画像タブ、結果は `cirka-outputs/`）。許可は default / accept-edits / plan / bypass、差分とコマンドを見せて確認、`/undo`、`/compact`、セッションの再開。ワークスペースの外と秘密ファイルは扱わず、鍵らしい文字列は送る前に伏せる。context 4096 に収まるように毎ターン組み立てる。
- 接続先は設定できる: `cirka config set host http://<LAN IP>:2024`（ユーザー設定、`--project` でディレクトリごと）、`CIRKA_HOST`、`--host`、実行中の `/host`。`cirka status` で到達・モデル・文脈を確認する。`scripts/build-cirka.ps1` でリリースビルドと zip。
- モデルゲート `POST /coder/turn` と `GET /coder/health`（`src/furry_agent/coder_gate.py`、`langgraph.json` の `http.app`）: cirka のメッセージとツール定義を LM Studio の tool calling に渡し、SSE で返す。ツールは実行せず、会話を保存しない。共有ロック（tab `coder`）を握り、画像タブ・チャットタブの実行中は待つ（待ちを status で知らせる）。
- 確認: pytest、cargo test、この端末での実行（下の実装記録）、SDXL / Chroma1-HD の画像生成と Tor 検索の退行確認、LAN アドレス経由の UI 表示。
- 画像タブ（graph `agent`）、ComfyUI のワークフローとノード ID、eject の順は変えていない（`graph.py`、`workflows/`、`comfyui_nodes/` は `main` から差分なし）。

## v0.6.0 — 主張単位の検証とローカル文書の `/docs`

- 主張の突き合わせ（`docs/claim-verification-design.md`）: 検索の回答を、批評（速いモードは読解）のあと「主張の抽出 → 主張の判定 → 支持された主張だけで統合 → 文ごとの監査 → 支持されない文の削除」の順で作る。抽出・判定・統合・監査は、批評と同じ代理リーダー（Ternary-Bonsai-2-27B abliterated）の 1 プロセスで行う。採否はオーケストレータの門が決める（引用カードの実在、抜粋との 20 字一致または数値・日付・固有名詞、カードに無い数値は不可、引用未確認のカードだけなら「一部」まで）。削除した文は言い換えない。
- JSON が壊れたら同じプロセスに 1 回だけ直させる。2 回目の失敗や時間切れでは、無監査の回答を出さず抜粋だけを返す（`CLAIM_VERIFY_FAIL_OPEN=1` で、印を付けた無監査の統合）。`CLAIM_VERIFY=0` で v0.5.0 の統合に戻る。
- `/docs <パス> [質問]`（`docs/local-doc-mapreduce-design.md`）: `LOCAL_DOC_ROOTS`（空ならオフ）の中のファイルかフォルダを、検索と同じチームで読む。オーケストレータが実パス判定・拒否名（`.env`、鍵、`.git`、`node_modules`、出力画像、モデルなど）・拡張子・見出しでの分割を行い、計画（節が 12 を超えるときだけ LM Studio の 27B、読む前に unload）→ Ternary-Bonsai-8B × 最大 3 の波（4 波・12 節まで）→ 思考モードは代理リーダーのカバー判定 → 主張の突き合わせ → `パス#見出し` の出典付きの回答。モデルはパスを決めず、ツールも持たない。Tor もネットワークも使わない。
- agent-chat-ui: 回答の下に「主張の突き合わせ」（主張ごとの判定、出典番号、削除した文）と「ローカル文書」（対象ファイル、拒否したもの、波ごとに読んだ節）の折りたたみを追加した。
- 内部: llama-server の起動と停止を `chat_models.py` に分け、検索・主張の検証・`/docs` で共有する。
- この端末に合わせた調整: 主張の検証の時間上限を 600 秒（実測 150〜360 秒）、`/docs` の読む時間を 600 秒にした。reader が GPU メモリ不足で起動できないときは、その節を戻して幅を下げる。
- 確認: pytest（525 件）、この端末での実行（検索 + 主張の検証、`/docs` の速い / 思考、SDXL のテキストのみ、SDXL の参照画像 1 枚（ComfyUI の生成と eject の確認まで。試験用クライアントが止められたため、UI への返却はテキストのみの実行で確認）、Chroma1-HD のテキストのみ）、LAN アドレス経由での UI 表示（主張の表とローカル文書の折りたたみ）。画像タブのコード（`graph.py`、`workflows/`、`comfyui_nodes/`）は `main` から差分なし。
- 画像タブ（graph `agent`）、ComfyUI のワークフローとノード ID、eject の順は変えていない。
- 実装記録: 二つの設計書の末尾。

## v0.5.0 — チャットタブの深い検索、文章、コード実行、速い / 思考 / 自動

- チャットタブの入力欄に「自動 / 速い / 思考」を追加した（`configurable.mode`）。モデルは替えず、予算と思考トークンを替える。「自動」は Grok の自動モードのように、送った内容（比較・分析を含む調査、章立ての要る文章、実行を頼んだコード、推論の要る相談など）とルータの判定から速い / 思考を選び、選んだ理由を回答の下に出す。モード無指定の API 実行は「速い」。
- 深い検索（思考モード）: 27B が目的と下位問い（2〜5）を立て、批評役がラウンドごとに下位問いを「回答済み / 一部 / 未回答」で採点し、未回答のものだけを次のラウンドで検索する。未回答が残り、新しいカードが増え、予算（4 ラウンド、12 ページ、20 分）が残るあいだ続ける。回答に未解決の下位問い、食い違い（両方の出典番号）、停止理由を付ける。同じ URL は読み直さない。reader の同時数は増やさない。速いモードは検索意図 1 本、1 ラウンド、批評なし。
- 検索痕跡に、ラウンド、下位問いと状態、採用 / 不採用のカードと理由、停止理由、読んだページ数、経過秒を追加した。
- 文章（`/write`、「小説」「推敲」「続きを書いて」など）: 速いは 27B が一度で書く。思考はブリーフとアウトライン → 本文 → 置換指示による推敲（全文を書き直さない）。長編・章立ては章ごとに続けるかを確認する（HITL）。本文はスレッドの artifact に残り、「続き」はその末尾から書く。事実が要る創作は、思考モードなら先に検索する。
- コード（`/code`、「コードを書いて」「実行して」など）: 27B がファイルとコマンドを書き、`artifacts/code/<run_id>/` に置く。速いは実行しない。思考は確認カードで承認したあとにだけ、Docker の `python:3.12-slim`（Rust は `rust:1.88-slim`）で実行する。ネットワークなし（依存の取得だけ明示と承認のうえで別コンテナ）、読み取り専用、`/work` だけマウント、2GB / 2 CPU / 256 プロセス、権限なし、非 root、60 秒、argv のみ。失敗したら 1 回だけ直して承認し直す（合計 2 回）。Docker が無いときはファイルを書いて理由を返す。
- 思考モードでは LM Studio の 27B の思考トークン（`reasoning_effort`）を有効にし、回答とは別の折りたたみ（既定は閉じる）に出す。
- タイムアウト: チャットタブのモデル呼び出し 1 回を 180 秒から 20 分（`CHAT_TIMEOUT_S=1200`）に、思考モードの検索全体を 20 分（`SEARCH_WALL_CLOCK_S=1200`）にした。長い呼び出しのあいだも共有ロックを延長する。
- `scripts/setup-sandbox.ps1`（Docker Desktop の起動とイメージの取得、動作確認）を追加し、`doctor.ps1` に Docker の確認を足した。
- この端末（ROG Ally X）に合わせた調整: LM Studio の 27B は context 4096・約 0.9 トークン/秒のため、1 回の呼び出しの量（回答 + 思考）を context と 20 分で出せる量に収める（`LMSTUDIO_CONTEXT`、`LMSTUDIO_TOKENS_PER_S`、速さは応答ごとに測り直す）。思考が予算を使い切ったら思考なしで答え直す。Docker Desktop は承認した実行のときだけ起動して止める。LM Studio の自動 unload と要求が重なった "Model is unloaded." は 1 回だけ送り直す。
- 検索モデルの probe をルータ（`kind`）と批評（下位問いの採点）の新しい形式に合わせ、やり直した。8 モデルすべて合格し、Qwen3-0.6B-heretic がルータの 3 番手に入った。
- 確認: pytest、この端末での実行（会話・検索・文章・コード、SDXL と Chroma1-HD の画像生成の退行確認）、他ホストのブラウザからの操作。
- 画像タブ（graph `agent`）、ComfyUI のワークフローとノード ID、eject の順は変えていない。
- 実装記録: `docs/chat-deep-search-creative-sandbox.md` の末尾。

## v0.4.0 — 画像 / チャットのタブと Tor 経由検索

- agent-chat-ui の上部に「画像」「チャット」のタブを追加した（Grok の画面と同じ分け方）。画像タブは従来のグラフ（graph `agent`、別名 `image`）で、動作は変えていない。チャットタブは新しいグラフ `chat`。履歴はタブごとに分かれる。
- チャットタブ: LM Studio の Qwen3.8 27B と会話できる。`/search`、「調べて」「最新」「ニュース」、URL を含む文では Tor 経由で Web を検索し、出典付きで答える。検索語の無い質問文は Qwen3-1.7B が検索の要否を判断する。
- 検索は Grok のマルチエージェント検索の縮小版。27B が検索意図を 1〜3 本に分ける → Python が Tor 経由で並列に検索 → Bonsai-4B が関係の無い結果を落とす → Ternary-Bonsai-8B の reader（最大 3 体、並列）がページを選んで開き、事実カードを作る → 批評が不足を見つければ 1 回だけ追加検索 → 統合が [n] 付きで回答する。
- 27B と reader が同時に載らない端末（ROG Ally X 実測: 27B ロード中の空き 1GB 未満）では、計画のあとに 27B を unload する。批評と統合は Override-6 の Ternary-Bonsai-2-27B abliterated（PTQ1_0）が PrismML の llama.cpp fork で代理を務める。
- 検索モデル 8 つ（Bonsai 8B / 4B、Ternary Bonsai 8B、Ternary Bonsai 2 27B と abliterated 版、Qwen3.5-4B / Qwen3-1.7B / Qwen3-0.6B heretic）を、`config/search_models.json` の順と実機の検証結果（`scripts/probe-bonsai.ps1` → `tools/bonsai/rank.json`）、空きメモリからタスクごとに自動で選ぶ。llama-server は検索のあいだだけ起動し、PID を kill して後始末する。
- モデルの JSON 出力は Pydantic のスキーマで文法制約をかけて検証し、不正なら同じ呼び出しを 1 回だけ再試行する。カードの引用は、実際に取得した本文と照合する。
- Tor（socks5h のみ、127.0.0.1:9050）の導入と起動 `scripts/setup-tor.ps1` / `start-tor.ps1`、PrismML fork の導入 `scripts/setup-llamacpp.ps1`（Vulkan リリース、`-FromSource` でビルド）、モデルの取得 `scripts/setup-search-models.ps1` を追加した。`setup.ps1`、`start-all.ps1`、`doctor.ps1` も対応している。
- 画像タブとチャットタブは共有ロックで直列化する。検索の後始末（llama-server の停止と LM Studio の unload）が済むまで、画像タブは生成を始めない。
- llama-server は `127.0.0.1` だけで待ち受け、起動ごとにランダムな API キーを付ける。取得物（Tor、fork の zip、モデル 8 つ）は SHA-256 を照合する。`setup-search-models.ps1 -Verify` で、取得済みのファイルも再照合できる。
- モデルごとの役割と採否の理由を README（「検索で使うモデルと採否」）にまとめた。
- 実装記録と実測: `docs/chat-search-tor-bonsai-work-instruction.md`。

## v0.3.0 — Chroma1-HD

- `.env` の `COMFY_MODEL_FAMILY=flux` で、Flux.1 由来の Chroma1-HD（`CKPT_NAME=chroma_v10HD.safetensors`）に切り替えられるようにした。既定（空 / `sdxl`）は従来の yiffInHell とタグ生成のまま。
- Chroma では LLM が Danbooru タグではなく 1〜3 文の英語の説明文を作る（`prompts/system_chroma_prose.txt`）。`split` は重み構文や `masterpiece` などを取り除き、negative を空にしない。LLM の呼び出し → eject → ロードの順序は SDXL と同じ。
- Chroma のワークフロー（`workflows/flux/`、公式ワークフローを `workflows/reference/` に同梱）: 拡散モデル + T5-XXL fp8（CLIPLoader type chroma）+ Flux VAE を eject の後に読む `FurryJaDiffusionLoaderAfterEject`、ModelSamplingAuraFlow shift 1.0、1024×1024、steps 28、cfg 3.5、euler / beta。
- Chroma の参照画像は元画像 1 枚の img2img だけ。ポーズ・画風・キャラクター・マスクの画像は生成せず理由を返す。LoRA は `CHROMA_LORAS`。
- モデルファイル（拡散モデル・テキストエンコーダ・VAE）の不足は、投入前にファイル名を挙げて返す。
- `scripts/setup-comfyui-chroma.ps1`（T5 と VAE の取得、拡散モデルの fp8 変換）と `scripts/convert_chroma_fp8.py` を追加。

## v0.2.0 — 複数参照画像と LoRA

- 1 メッセージに参照画像を最大 4 枚添付し、各画像に役割（キャラクター / ポーズ・構図 / 画風 / 修正する元画像 / マスク）と強度を指定できるようにした。役割は UI で選ぶか、指示の文（`このキャラをこのポーズにして`、`AのキャラをBのポーズ、Cの画風で` など）から決める。
- 役割の組み合わせから 24 本の登録済みテンプレート（`workflows/sdxl/`）を一意に選び、ノードマップ経由で値を注入する。LLM がワークフローを組み立てることはない。
- キャラクターと画風は IP-Adapter Plus、ポーズは DWPose / Depth Anything V2 / Canny と ControlNet Union、マスクは inpaint。どの役割も役割専用の Vision プロンプトでタグ化して LLM に渡す。
- 役割を決められないときは生成前に確認カード（承認 / 編集 / 却下）を出す。
- 生成前と完了時に、テンプレート・役割・強度・サイズ・seed・LoRA の要約を返す。ポーズ参照では抽出した骨格も返す。
- `さっきの画像を…` で直前の生成画像を元画像として再利用できる。
- `.env` の `LORAS` で LoRA を複数指定できる（`名前[:モデル強度[:CLIP 強度]]`）。
- タイムアウトをタグ生成と画像生成のそれぞれに適用。タイムアウト時は prompt_id を返し、`再取得 <prompt_id>` で結果を受け取れる。UI で停止すると ComfyUI の prompt も中断する。
- 失敗時に段階（入力・ワークフロー選択・役割推定・アップロード・注入・キュー投入・生成・タイムアウト）を返す。
- 参照画像用のノードとモデルを入れる `scripts/setup-comfyui-refs.ps1` を追加。ComfyUI は `--cache-none` で起動する。`doctor.ps1` に参照ノード・ControlNet・LORAS・起動引数の確認を追加。
- `start-ui.ps1` は UI のソースが更新されたときも再ビルドする。
- README のライセンス節に、セットアップで取得する外部ノード・モデルとそのライセンスの一覧を追加。

## v0.1.0 — フェーズ 1

- 他ホストの agent-chat-ui から日本語の指示（参照画像 0〜2 枚）を送り、ComfyUI 上で LM Studio の LLM がタグを作り、LLM を unload してから yiffInHell で静止画を生成して UI に返す。
- セットアップ・起動・確認の PowerShell スクリプト（LM Studio の再量子化、ComfyUI の検出、ファイアウォール）。
