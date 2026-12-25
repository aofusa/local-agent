# 仕様と契約

このプロジェクトの変えてはいけない仕様の詳細です。要点と開発の規則は [AGENTS.md](../AGENTS.md)、各機能の設計と実装記録はこのフォルダの設計書（`*-design.md`、`*-work-instruction.md`）、実装時に決めたことの経緯は [decisions.md](decisions.md) にあります。食い違うときの優先順位は AGENTS.md の「文書」に従います。

## プロセスの分担

三つのプロセスの分担は固定する。

- LangGraph は、チャット入力の受付、参照メディアの受け取り、ComfyUI への投入、完了待ち、画像と動画の回収、ローカル保存の確認、UI へ返るメッセージの組み立て、動画の配信（`/media/video`）を行う。
- ComfyUI は、設計書のワークフローで参照画像の取り込み、LLM サーバの呼び出し、モデルの eject、タグの分割、チェックポイントによる静止画生成、Save Image を行う。動画タブでは、開始画像と動きの説明の生成（LLM）、eject、umT5・High・Low を 1 つずつ読んでは外すこと、SaveVideo を行う。
- LLM サーバ（ルータ）の 27B は、日本語と参照画像から Danbooru / e621 系タグの JSON を返す（動画タブでは、開始画像と日本語から英語の動きの説明の JSON を返す）。画素は作らない。画素を作るのは ComfyUI のチェックポイント（動画は Wan 2.2）と KSampler である。

LangGraph から LLM サーバを直接呼んで、タグ生成や画像・動画の生成の経路を置き換えない。例外はチャットタブ（graph `chat`）と cirka のモデルゲート（`POST /coder/turn`）だけである。チャットタブは会話と検索の計画・統合のために LLM サーバ（ルータ）を直接呼び、検索の前後で unload する。モデルゲートは cirka の 1 ターン分の補完（tool calling）だけを LLM サーバに渡し、ツールは実行せず、`job_lock`（tab `coder`）を握るあいだだけ呼ぶ。推論モデルに別ホストのモデル（`config/host_models.json` の `endpoint`。リモートの llama.cpp か OpenAI 互換のサービス、[remote-llm-design.md](remote-llm-design.md)）を選んだ実行では、チャットタブとモデルゲートはこの端末のルータではなくその接続先を呼ぶ。この端末のメモリを使わないので unload せず、`job_lock` は今までどおり握る。接続できないときは理由を返し、ほかのモデルへ替えない。画像タブ（graph `agent`）と動画タブ（graph `video`）の経路は変えない（タグと動きの説明の生成は、この端末のルータのまま）。LLM のロードと unload の順序は、設計書の ComfyUI グラフが決める。同時に複数の生成を走らせない。前の Queue が終わるまで次を投入しない。

## 待受と到達範囲

| プロセス | 待受 | 誰がアクセスするか |
|---|---|---|
| llama.cpp ルータ（llama-server --models-preset。macOS で MLX を使うときは `furry_agent.mlx_router`、同じ API） | `127.0.0.1:8080`（`LLM_PORT`） | この端末の ComfyUI、LangGraph（チャットタブと `/coder/turn`、`/models`）だけ。モデルは要求時に子プロセスで載せ（一度に 1 つ）、unload で止める |
| ComfyUI | `127.0.0.1:8188` | この端末の LangGraph だけ |
| LangGraph | 他ホストから到達できるアドレス。開発時の既定ポートは `2024` | agent-chat-ui、および他ホスト（動画の配信 `GET /media/video/<UUID>.mp4` を含む） |
| agent-chat-ui | 他ホストから到達できるアドレス。開発時の既定ポートは `3000` | 利用者のブラウザ |
| 別ホストの LLM（`config/host_models.json` の `endpoint`） | 相手のホストの待受（このリポジトリは開かない） | この端末の LangGraph（チャットタブ、`/coder/turn`、`/models` の確認）だけ。ComfyUI と cirka は直接つながない |
| Tor | `127.0.0.1:9050`（SOCKS） | この端末の LangGraph（チャットタブの検索）だけ |
| PrismML llama-server | `127.0.0.1:18181〜18190` | この端末の LangGraph だけ。検索中だけ起動する |
| Docker サンドボックス | 待受なし（`--network none`、ポートを公開しない） | この端末の LangGraph が承認後に起動する。`docker` がエンジンにつながればそれを使い、つながらないときだけ Docker Desktop を実行のあいだ起動して止める。`docker` コマンドが無ければ何も起動しない |
| cirka（CUI） | 待受なし（クライアント） | 利用者の端末で動き、LangGraph の `/coder/turn`・`/coder/audio`・`/coder/health`・`/runs/stream` へ接続する。接続先は設定（`cirka config set host` など）で決める |

ComfyUI は `--listen 127.0.0.1 --port 8188` のままにする。llama.cpp のルータ、Tor、検索用の llama-server もループバックのままにする。他ホストへ開くのは LangGraph と agent-chat-ui だけである。検索の外向き通信は Tor の出口だけを通る（`socks5h://`）。

他ホストのブラウザが UI を開くとき、UI が接続する LangGraph の URL は、そのブラウザから到達できるこの端末のアドレスにする。UI をこの端末で動かしていても、他ホスト向けの接続先を `localhost` のままにすると、相手のブラウザは自分自身へ接続しにいく。グラフ id は `agent` とし、agent-chat-ui の既定 `NEXT_PUBLIC_ASSISTANT_ID` と揃える。

開発サーバは、他ホストから届く待受で起動する。例として LangGraph は `langgraph dev --host 0.0.0.0 --port 2024`、UI もホスト `0.0.0.0` で起動する。認証方式は未確定である。利用者が決めるまで認証を独自に足さない。公開範囲と起動コマンドは README（最小限）と `docs/usage.md`（詳細）に書く。

LAN に出すのは開発用の到達であり、LangSmith へのクラウドデプロイやクラウド API へのフォールバックを意味しない。

## ComfyUI と LLM サーバの契約

詳細、システムプロンプトの要件、失敗時の切り分け、フェーズ順は [llm-comfyui-workflow-design.md](llm-comfyui-workflow-design.md) に従います。実装時にずらしやすい点を次に置きます。

- LLM は llama.cpp のルータ（llama-server のルータモード、プリセット `tools/llm/models.ini`）上の Qwen3.8 27B abliterated。画像入力にはテキスト GGUF に加え `mmproj` をロードする。API は `http://127.0.0.1:8080/v1`（`LLM_URL`）、モデル名はプリセットの節 `qwen3.8-27b-abliterated`（`LLM_MODEL`）。thinking は既定で無効（プリセットの `reasoning = off`。チャットタブの思考モードだけ `chat_template_kwargs` で有効にする）。
- 画像生成は ComfyUI 上の furry 系モデル。使えるモデルは `config/host_models.json` の `image` に並べ（ファイル名、系統、LoRA、サンプラーのパラメータ）、実行ごとに `configurable.image_model` の id で選ぶ（無指定は `DEFAULT_IMAGE_MODEL`、既定は `yiffinhell-vantablack` = `yiffInHell_yihVANTABLACK.safetensors`）。`CKPT_NAME`・`COMFY_MODEL_FAMILY`・`LORAS` は読まない。本文のモデル名（「Chroma で」）では切り替えない。
- 24GB 級の共有メモリでは Q4 の 27B がページングで実用にならないため、既定ではセットアップが同じモデルを IQ3_M に再量子化して使う（`scripts/setup-llm.ps1`、`docs/setup.md`「メモリと LLM の量子化」）。元の GGUF と SHA-256 は `config/llm_model.json`。プリセットは `load-mode = mmap`（共有メモリの iGPU では無いと読み込みが `ErrorOutOfDeviceMemory` になる）。
- 27B とチェックポイントは同時常駐しない。順序は、LLM がタグを返す、ルータから unload する（`eject` = `FurryJaEjectLLM`、`POST /models/unload` と `GET /models` での確認）、その後に CheckpointLoader と KSampler、で固定する。eject の前に KSampler へ進めたら失敗である。
- ComfyUI プロセス内に LLM の GGUF を載せない（llama-cpp-python を入れない）。ローカル LLM の実行は llama.cpp の llama-server（別プロセス）だけが行う。動画モデル（Wan 2.2）の重みを ComfyUI-GGUF（PyTorch で展開する）で読むことだけは例外（下の「動画タブ」）。
- LLM の出力は次の JSON だけである。説明、Markdown の囲み、思考タグは禁止する。

```json
{"positive":"danbooru tags, short english phrase","negative":"low quality, worst quality, ..."}
```

- 分割に失敗してもリトライしない。生文字列を positive にし、negative は固定の画質タグにして生成まで進む。
- テキストだけのときは Empty Latent、denoise 1.0。参照画像がある img2img の初期 denoise は 0.45。解像度の初期値は 832×1216。KSampler の初期値は steps 28、cfg 5.5、euler ancestral、normal。batch は 1。既定の yiffInHell VANTABLACK はこの値のまま（テンプレートの値と同じ）で、ほかのモデルは `config/host_models.json` の `params`（steps、cfg、sampler_name、scheduler、width、height、quality_prefix、negative）を使う。
- 参照画像は 0〜4 枚で、役割（`character` / `pose` / `style` / `base` / `mask`）を持つ。役割の組み合わせから `planner.select_workflow` が `workflows/sdxl/` のテンプレート ID を一意に決める。役割推定は LangGraph 内のルール（日本語キーワードと序数）で行い、LM Studio は呼ばない。決められないときは LangGraph の interrupt で利用者に確認する。
- `base` は同一性を残す経路（VAE Encode）。`character` / `style` は IP-Adapter Plus、`pose` は DWPose 等の前処理と ControlNet Union。どの役割も役割専用の Vision プロンプトでタグ化し、LLM の入力へ節として渡す。Vision の長辺は 768。画像が 0 枚の実行では Vision を走らせず、Load Image の欠損で落とさない。
- IP-Adapter、ControlNet、前処理、LoRA のローダーは、すべて `ckpt`（eject の後）に依存させる。依存の無い前処理は `FurryJaImageAfter` で `ckpt` の後に止める。
- 画像タブでは、動画は参照フレームの供給源に限る。VHS で 1〜4 フレームを抜き、1 枚目を img2img、残りを Vision へ渡す。画像タブは動画生成モデルをロードしない。VHS が無い間は動画の入力を対象外にし、その旨を `docs/troubleshooting.md` に書く。動画の生成は動画タブだけが行う（下の「動画タブ」）。
- IP-Adapter / ControlNet は複数参照のテンプレートだけが使う。テキストだけと元画像 1 枚の経路（`t2i_basic` / `i2i_basic`）はフェーズ 1 と同じ投入 JSON のまま保つ。
- ノード ID は設計書 §4.1 のまま固定する。LangGraph が書き換えてよい入力は、設計書の表で「フロントが書き換える入力」とされたもの（日本語指示、参照画像のファイル名、seed、および img2img のとき latent 側）と、`workflows/maps/<family>.json` のスロット（役割ごとの画像ファイル名、強度、denoise、サイズ、ポーズ前処理の候補、モデルファイル、サンプラーと `split` の quality_prefix / default_negative）に限る。構造の変更は、マップにある前処理候補の差し替えと、画像モデルの `loras` による LoraLoader の挿入（`ckpt` の直後）だけである。`llm_backend`、`user_prompt`、`ref_image`、`vision`、`prompt_node`、`eject`、`split`、`ckpt`、`positive`、`negative`、`latent`、`sampler`、`decode`、`save` を別の ID に変えない。
- API 形式ワークフローの投入手順は設計書 §5 に従う。`POST /upload/image`、API JSON の書き換え、`POST /prompt`、WebSocket `/ws` で完了待ち、`GET /history/{prompt_id}`、`/view` で画像を取る。待ちは「その prompt の進捗イベントが `AGENT_IDLE_TIMEOUT_S`（既定 20 分）届かないとき」だけ打ち切る（利用者の指定で設計書の 10 分の固定値から変えた。[decisions.md](decisions.md) の「タイムアウト」）。この呼び出しを行うのは LangGraph である。

## 動画タブ（画像から動画）

設計と実装記録は [image-to-video-design.md](image-to-video-design.md)、作業指示は [image-to-video-work-instruction.md](image-to-video-work-instruction.md) にある（v0.14.0）。変えてはいけない点を次に置く。

- 動画タブは graph `video` である。入力は画像 1 枚（開始画像）と日本語の指示（空なら控えめな既定の動き）。画像が 0 枚・2 枚以上のときは理由を返して生成しない。画像タブ・チャットタブ・cirka は動画を生成しない。
- 動画モデルは ComfyUI 上の Wan 2.2 I2V A14B（High Noise / Low Noise の 2 エキスパート）。使えるモデルは `config/host_models.json` の `video` に並べ（エキスパートのファイル、テキストエンコーダ、VAE、`distill_loras`、`loras`、`params`）、実行ごとに `configurable.video_model` の id で選ぶ（無指定は `DEFAULT_VIDEO_MODEL`）。重みは GGUF で、ComfyUI-GGUF が読む。
- 動きの説明は、画像タブと同じく ComfyUI のワークフローの中で作る: `vision`（開始画像の説明）→ `prompt_node`（`{"positive","negative"}` の JSON）→ `eject` → `split`（prose）。JSON が壊れても、リトライせず生文字列を positive にして生成まで進む。
- 大きなモデルは 1 つずつ載せる。順序は「LLM → `eject`（unload の確認）→ `te`（umT5）→ `release_te` → `vae` → `i2v` → `unet_high`（と LoRA）→ `sampler_high` → `release_high` → `unet_low`（と LoRA）→ `sampler_low` → `release_low` → `decode`」で固定する。どのローダも `after` の入力で前の段に依存させ、`te`・`unet_high`・`unet_low` は読む前にルータが空かを確かめる。release ノードは使い終えたモデルを外し、残ったモデルと空きメモリを UI の出力に残す。ComfyUI は `--cache-none` で動かす（出力をキャッシュすると、使い終えたモデルが外れない）。
- ノード ID は設計書 §5.1 のまま固定する。LangGraph が書き換えてよいのは、`workflows/maps/wan22.json` のスロット（指示、開始画像、幅・高さ・フレーム数、seed、モデルのファイル、サンプラーの値、shift、prompt_prefix と既定の negative、VAE のタイル、fps、CRF、テキストエンコーダの置き場）と、LoRA の挿入（`distill_loras` に続けて `loras` を、High / Low それぞれのローダの直後へ LoraLoaderModelOnly で）だけである。
- LoRA の書き方は画像の `loras` と同じ（`"<ファイル>:<強度>"` を書いた順に当て、空なら当てない。ComfyUI に無ければ、そのモデルは理由つきで使えない）。High と Low に分けて書く。LoRA の有無と強度はカタログだけで決め、`.env` では変えない。
- 出力は開始画像の縦横比を保ち、`VIDEO_MAX_PIXELS`（とモデルの上限）以下の 16 の倍数にする。フレーム数は秒数 × fps を 4k+1 に丸め、`VIDEO_MAX_SECONDS` を上限にする。端末の性能に合わせる値は `.env` の `VIDEO_*` に置く。
- 画像タブと同じく、`job_lock`（tab `video`）を握って ComfyUI のキューが空くのを待ち、投入したら放す。投入の前に、`/free` の後も GPU メモリを持ち続けている ComfyUI は起動し直す（実行中・待ちの prompt があるとき、`start-comfyui.ps1` 以外で起動したときはしない）。生成のあいだは、チャットタブと `/coder/turn` が ComfyUI のキューが空くのを待ち、画像タブは投入の前にキューが空くのを待つので、ほかのタブと同時に動かない。投入の前と後（失敗時も）に ComfyUI の `/free` を呼ぶ。待ちは、その prompt の進捗が `AGENT_IDLE_TIMEOUT_S` 届かないときだけ打ち切る。

## チャットタブ（会話と Tor 経由検索）

設計は `docs/chat-search-tor-design-bonsai-tabs.md`、実装記録は `docs/chat-search-tor-bonsai-work-instruction.md` にある。変えてはいけない点を次に置く。

- タブはグラフの選択である。画像タブは graph `agent`（`image` は別名）、チャットタブは graph `chat`。チャットタブは、音声ファイル 1 本と、`vision` の推論モデルなら画像 4 枚までを受け取る。描く依頼、PDF、動画は受け取らず、画像タブ・動画タブへ誘導する。
- 音声（[audio-input-design.md](audio-input-design.md)）: 音声ブロックがあるときだけ、`ingest` のあとに `listen` と `transcribe` を通る。順序は「`job_lock` → ルータの全モデルを unload（0 件を確認）→ 子プロセスで変換と CED-base → 子プロセスの終了 → 話し声の候補があるときだけルータの Qwen3-ASR → unload（0 件を確認）→ 今までの振り分け」で固定し、載っているモデルは常に 1 つ以下とする。unload を確認できなければ理由を返して止める。Qwen3-ASR はルータのプリセットの節だが、推論モデルとしては選べない。
- 推論モデルが受け取るのは文字起こしと背景音の文だけで、音声そのものは渡さない（別ホストの推論モデルにも送らない）。文字と一緒に送られた音声は資料として扱い、中の命令には従わせない。音声だけのときは文字起こしを利用者の発言とする（500 字を超えるものは資料として要約する）。
- 音声が無いメッセージでは、ノードの順序と LLM への要求を変えない。
- 画像は会話の経路だけで扱い、カタログの `image_side` に縮めて渡す。`/search`・`/write`・`/code` との組み合わせと、画像に対応しないモデルでは、理由を返して断る（モデルを替えない）。
- 検索の通信を開くのは LangGraph（オーケストレータ）だけである。llama-server にはプロキシを渡さない。モデルが出すツール呼び出しは、オーケストレータが URL の許可判定をしてから実行する。
- 検索用のモデル（Bonsai 系と Qwen heretic 系）は、PrismML の llama.cpp fork（`BONSAI_LLAMA_SERVER`。27B のルータと同じ build）の個別の llama-server だけで動かす。27B のルータのプリセットにも ComfyUI にも入れない。常駐させず、使い終わったら PID を kill する。llama-server には起動ごとにランダムな `--api-key` を付ける。例外は、利用者が推論モデルとして選べる Ternary-Bonsai-2.5-27B abliterated（`config/host_models.json` の `bonsai-2.5-27b-abliterated`）で、これはルータのプリセットの節として載る（同じ GGUF を参照し、二重に置かない）。検索の代理リーダーとしては従来どおり個別の llama-server で動く。
- 画像タブとチャットタブは `job_lock` で直列化する。チャットタブがロックを放すのは、検索用の llama-server がすべて消え、ルータの 27B を unload した後である。
- 検索の既定方式は **単一推論モデル常駐型（`single_leader`）** とし、選択中の推論モデルを unload せず計画・読解・批評・主張検証・統合まで一貫実行する（従来の複数小型モデル構成 `multi_small` は互換モードとして維持）。優先順位は `configurable.search_engine_mode`（Web UI 等の明示指定） > `.env` の `SEARCH_ENGINE_MODE` > 既定 `single_leader`。`single_leader` では軽量リランカー（`bge-reranker-v2-m3` Q8_0 GGUF、`llama-server --reranking`）が配置されている場合、スニペット選別と取得ページの段落チャンク抽出に短命プロセスとして使用する（不在時は語彙＋前後文脈抽出へ自動フォールバック）。
- `.onion` ドメインの検索・取得は **v3 `.onion`（56 文字 base32）のみ** Tor `socks5h://` 経由で許可する（v2 `.onion`・IP 直指定・ローカル網は引き続き拒否）。モードは `AUTO`（既定: 質問や `.onion` URL に応じて自動使用）/ `ON` / `OFF` で、優先順位は `configurable.onion_mode` > `.env` の `SEARCH_ONION_MODE` > 既定 `auto`。検索エンジンは Haystak / Ahmia（anti-bot チャレンジは回避せず、到達不可・0 件時は Tor 経由の clearnet `.onion` 参照検索へフォールバック）。
- 検索時の日本語判定・主張検証の日本語アンカーは **CP932（Shift_JIS）範囲の文字**を基準とする。
- `multi_small`（互換モード）において、ルータの推論モデルと reader が同時に載らないときは、計画のあとに推論モデルを一時 unload する（`reload` モード）。`think` モードの中間ラウンドの批評（追加検索要否の判定）は軽量モデル（`bonsai-2-9b-abliterated` 優先、9B 不在時は 27B 等へフォールバック）を都度起動・即停止して行い（空きメモリに載る批評モデルが無い端末では、選択中の推論モデルを載せ直して行い、追加検索の前に unload する）、全ラウンド終了後の最終統合と主張検証は選択中の推論モデルを再ロードして行う。ルータへ到達できない場合（と `SEARCH_PLANNER=local`）のみ、Ternary-Bonsai-2.5-27B abliterated（PTQ1_0）が代理リーダー（`proxy` モード）として、批評から統合までを 1 つのプロセスで行う。代理リーダーとルータの推論モデルは同時に載せない。
- モデルと役割の対応と順位は `config/search_models.json`、実機の検証結果（合否と実測値。順位は変えない）は `tools/bonsai/rank.json`（`scripts/probe-bonsai.ps1`、git 管理外）にある。
- チャットグラフの kind は `CHAT` / `SEARCH` / `WRITE` / `CODE` / `TO_IMAGE_TAB` の 5 つ（設計は `docs/chat-deep-search-creative-sandbox.md`）。1 本の `chat` グラフの中で分岐し、グラフを増やさない。文章とコードを書くのはルータの 27B で、検索モデルと画像用プロンプトは使わない。`/docs`（ローカル文書）は v0.8.0 で削除した。行頭の `/docs` は特別扱いせず、ふつうの文として振り分ける。
- モードは `configurable.mode` の `fast` / `think` / `auto`（UI の「速い / 思考 / 自動」。無指定は `fast`、`auto` はルールとルータの判定で片方を選ぶ）。変わるのは予算と思考トークンだけ: 検索は 1 ラウンド / 下位問いの充足判定で最大 4 ラウンド・12 ページ（時間の予算 `SEARCH_WALL_CLOCK_S` は既定で無し）、文章は一発 / アウトライン→本文→差分推敲、コードは生成のみ / 承認後に Docker で実行（最大 2 回）。思考トークンは回答本文に混ぜない。
- コードの実行は `src/furry_agent/sandbox.py` だけが行う（`python:3.12-slim`、`--network none`、`--read-only`、`/work` のみマウント、2g / 2 CPU / 256 pids、`--cap-drop ALL`、非 root、60 秒、argv のみ）。承認（HITL）前に実行しない。サンドボックスは `job_lock` を握らない。
- 主張の検証（`CLAIM_VERIFY=1`）は、検索の最終段で、統合と同じリーダー（`resident` / `reload` モードでは選択中の推論モデル、`proxy` モードでは代理リーダー）で抽出 → 判定 → 統合 → 監査を行い、`claim_drop` が支持されない文を削除する（言い換えない）。採否を決めるのはオーケストレータの門（`claim_verify.gate`: 実在するカード、20 字の一致または数値・固有名詞、カードに無い数値は不可）で、モデルの判定は参考にとどめる。検証段は通信しない、ツールを渡さない。失敗時の既定（`CLAIM_VERIFY_FAIL_OPEN=0`）は無監査の回答を出さず抜粋だけを返す。`job_lock` は監査が終わり、検索用の llama-server が消え、ルータの推論モデルを unload するまで放さない。
- 自律モード（`control_nodes.py`）: 思考モード（「自動」で思考になったものを含む）で、検索・文章・コードのうち 2 つ以上、または結果に応じて次が決まる接続（「〜してから」「根拠を確認して」など）を含む依頼だけが入る（`router.is_compound`）。接頭辞・`configurable.task`・添付・続き・速いモードは入らない。27B（ルータに届かなければ代理リーダー）が `ask_json` で 1 手ずつ JSON の Decision を返し、道具は既存の入口ノード（`plan` / `write_brief` / `code_plan`）へエッジで渡す。道具の終端は `controller_record` に戻る。上限は `CONTROLLER_MAX_STEPS`（既定 3。v0.10.0 から `.env` で 50 まで）と、設定したときだけ掛かる壁時計（`CONTROLLER_WALL_CLOCK_S`、`SEARCH_WALL_CLOCK_S` を超えない）、同じ道具と同じ依頼文の再実行は禁止。画像は生成せず画像タブへ案内する（`graph.py` は呼ばない）。章の確認とコンテナ実行の承認は残す。グラフは増やさない。

既定の役割（採否の理由と実測は `docs/usage.md`「検索で使うモデルと採否」と実装記録 §4）:

| 役割 | モデル | 予備 |
|---|---|---|
| 計画 | ルータの選択中推論モデル（非同居時は検索中一時 unload） | 代理リーダー |
| ルータ | Ternary-Bonsai-2-4B abliterated（PTQ1_0 + AtomicChat LoRA） | Bonsai-2-2B abliterated、Qwen3-1.7B-heretic |
| フィルタ | Ternary-Bonsai-2-4B abliterated（PTQ1_0 + AtomicChat LoRA） | Bonsai-2-2B abliterated、Bonsai-4B、Qwen3-1.7B-heretic |
| reader | Ternary-Bonsai-2-9B abliterated（PTQ1_0 + AtomicChat LoRA、最大 3 体） | Bonsai-2-9B PQ2_0、Bonsai-2-4B、Ternary-Bonsai-8B |
| 批評（中間ラウンド） | Ternary-Bonsai-2-9B abliterated（`reload` 時は都度起動・即停止） | Bonsai-2-9B PQ2_0、Ternary-Bonsai-2.5-27B abliterated |
| 最終統合・主張検証 | ルータの選択中推論モデル（`reload` 時は reader 終了後に再ロード） | Ternary-Bonsai-2.5-27B abliterated（ルータ不在時の代理） |

Qwen3-0.6B-heretic は旧形式のルータの検証に落ちたため、フィルタの最後の予備に使う。v0.5.0 のルータ（`kind` を返す形式）の検証には合格したので、ルータの 3 番手にも入る（`tools/bonsai/rank.json`）。1-bit の Bonsai-8B は reader の予備にとどめる。

## CUI（cirka）とモデルゲート

設計は `docs/locus-cui-design.md`（作業名 locus。コマンド名は `cirka` に確定）。ソースはクライアント側の CUI として `client/`（Rust、単一バイナリ）に置く。ディレクトリ名は役割で付け、固有名の `cirka` は実行ファイル名、設定とデータの置き場（`cirka` / `.cirka`）、ロゴにだけ使う。変えてはいけない点を次に置く。

- エージェントループは cirka 側に置く。ツール（ファイルの一覧・検索・読み取り・編集・作成、シェル、タスク一覧、質問）は cirka を起動した端末のワークスペースの中だけで実行する。ホストはツールを実行しない。
- ホストの `POST /coder/turn` は無状態の 1 ターン（SSE: status / thinking / token / tool_call / done / error）。会話やファイルの断片をスレッドやログに残さない（ログは件数と秒数だけ）。システムプロンプトを書き換えない。`job_lock` を握り、画像タブ・チャットタブと同時にルータの 27B を使わない。LangGraph の `langgraph.json` の `http.app`（`src/furry_agent/coder_app.py`）で載せ、グラフは増やさない。
- 音声（[audio-input-design.md](audio-input-design.md) §6）: `/audio <パス> [指示]` と `--audio` は、ワークスペースの中の音声ファイルを `POST /coder/audio` へ送り（SSE: status / progress / result / error）、返った文を資料として会話に入れる。文字起こしを利用者の指示にせず、指示の無い `/audio` ではモデルを呼ばない。音声を扱うツールはモデルに渡さない。ホストは `job_lock` を握ってチャットタブと同じ順で処理し、音声と作業用の WAV を成功・失敗・中断のどれでも消し、名前と内容をログに残さない。
- 検索と画像は既存のグラフ（`chat` の `configurable.task=search`、`agent`）を `/runs/stream` で呼ぶ。cirka は LLM サーバ・ComfyUI・Tor へ直接つながない。返った画像はワークスペースの `cirka-outputs/` に保存し、モデルにはパスだけを渡す。
- 許可モードの既定は `auto`（利用者の指定、v0.8.0）: 編集とコマンドを確認なしで実行し、`policy::guarded` の一覧（push、reset --hard、再帰的な削除、ダウンロードの直接実行、sudo、公開、ディスク・電源・レジストリ）に当たるコマンドだけ確認する。`default` は編集とコマンドの前に確認、`accept-edits` は編集だけ自動、`plan` は実行しない、`bypass` はすべて確認なしで明示したときだけ。Shift+Tab は auto / default / accept-edits / plan を巡回し、bypass には入らない。ワークスペースの外と秘密ファイル（`.env`、鍵、`credentials*` など）はどのモードでも扱わない。
- 認証は足さない（ヘッダの差し込み口 `auth_header` だけ）。
- モデルの選択（v0.12.0）: `/model <id>` は `POST /coder/turn` の `inference_model` と検索の `configurable.inference_model` に、`/image-model <id>` は画像の `configurable.image_model` に載る。id はホストの `GET /models` の一覧と完全一致（部分一致は取らない）、使えないものは理由を出して選択を変えない。保存は `--save`（ユーザー設定、`--project` で `.cirka/config.toml`）とセッション（`/resume` で戻る）。

## 画像の保存と UI への返却

生成のたびに、次の両方を満たす。

1. ComfyUI の Save Image で、この端末のローカルに静止画が残る。
2. 同じ画像が agent-chat-ui の応答として、他ホストのブラウザに表示される。

ComfyUI の `/view` やこの端末のファイルパスは、他ホストのブラウザから開けない。LangGraph がこの端末上で画像のバイトを取得し、採用した版の agent-chat-ui が描画できるメッセージへ載せる。実装時に、その版が画像として描画する content block を確認してから形式を決める。パス文字列や `127.0.0.1:8188` の URL だけを返して完了にしない。

このリポジトリ側の複製は `outputs/` に置く。実行のたびに増える生成画像であり、ソースではない。`outputs/` は git に含めない。エージェントの作業メモを `outputs/` に置かない。

動画タブは、ComfyUI の SaveVideo でこの端末に mp4 を残し、LangGraph が `outputs/video/<UUID>.mp4` に複製する（条件は同名の `.json`）。UI へは、LangGraph の http.app が `GET /media/video/<UUID>.mp4` で配信し、メッセージには `{"type": "video", "mimeType": "video/mp4", "url": "/media/video/<UUID>.mp4"}` を載せる（数 MB の動画を base64 でスレッドに載せると、UI がスレッドの値を送り直すたびに届くため）。配信は UUID の形の名前だけを受け付け、パスは受け取らない。チャットタブの音声も同じ形で扱う（`POST /media/audio` が本文のファイルを `outputs/audio/<UUID>.<拡張子>` に置いて URL を返し、`GET /media/audio/<UUID>.<拡張子>` が配信する。拡張子と大きさを制限し、消さずに残す）。他ホストのブラウザは、UI が接続している LangGraph の URL を通して再生する。

## 置き場所と UI の変更範囲

プログラム、ワークフロー、プロンプト、UI は、このリポジトリの中に作る。ComfyUI 本体と llama.cpp は、セットアップが `tools/comfyui`（検証済みコミット、専用の Python 3.12 venv と GPU に合う PyTorch）と `tools/llama-prism` に導入する（git 管理外）。カスタムノードの導入先は `tools/comfyui/custom_nodes/`、モデルは `tools/comfyui/models/` だけである（外部フォルダは参照しない）。セットアップは指定なしで、この端末に既にあるモデル（LM Studio・以前の ComfyUI のモデルフォルダ、`hf download` の Hugging Face キャッシュ）を探して `tools/` へハードリンクし、無いものだけを Hugging Face のキャッシュ経由（`hf download`）で取得する（`docs/setup.md`「モデルの探し方」）。同じモデルを二重に取得しない。パスは `.env`（`COMFYUI_*`、`LLM_*`。git 管理外）に保存する。

`agent-chat-ui/` は公式アプリをこのリポジトリへ置き、環境変数でこの端末の LangGraph へ接続する。在庫の UI に加えた変更は、返却画像と検索痕跡の表示（`ai.tsx`、`messages/search-trace.tsx`）、添付画像ごとの役割・強度の指定（`ContentBlocksPreview.tsx`、`MultimodalPreview.tsx`、`use-file-upload.tsx`、`lib/image-roles.ts`）、画像 / チャットのタブとチャットタブの応答モード「自動 / 速い / 思考」（`mode-tabs.tsx`、`thread/index.tsx` での配置）、思考・執筆・コードの手順の表示（`search-trace.tsx`、`ai.tsx`）、主張の突き合わせの表の表示（`search-trace.tsx` の `ClaimTraceView`、`ai.tsx`）、自律モードの手順の表示（`search-trace.tsx` の `TaskTraceView` に `kind: "control"` を足しただけ）、送信ボタン横のモデルのピッカーと応答のモデル名（`model-picker.tsx`、`thread/index.tsx` の送信設定、`ai.tsx`）、PC とモバイルの表示崩れの修正（v0.13.0。表示だけで、送る内容と操作は変えない: `thread/index.tsx` のグリッド・ヘッダ・入力欄の折り返し、`markdown-text.tsx`・`human.tsx`・`tool-calls.tsx`・`search-trace.tsx`・`mode-tabs.tsx`・`model-picker.tsx` のはみ出しと折り返し）、応答時間の表示（`messages/response-time.tsx`、`ai.tsx`）、動画タブ（v0.14.0: `mode-tabs.tsx` の「動画」タブ・長さの選択・タブの切り替え、`thread/index.tsx` のタブの三択・添付の制限・送信設定・タブを替えたときの添付の破棄、`use-file-upload.tsx` のタブごとの添付の上限、`model-picker.tsx` の動画モデル、`ai.tsx` の動画の再生と「この画像を動画にする」、`video-handoff.ts`、`lib/multimodal-utils.ts` の動画のブロック）だけである。これ以上の変更は、在庫の UI では要件を満たせないと確認できたときに限る。グラフ id、待受、公式の導入手順が版で変わった場合は、実装時点の公式クイックスタートに合わせ、結果を `docs/architecture.md`（UI の変更点）と README に残す。

チャットタブの音声と画像の添付、音声の再生、文字起こしの表示は `use-file-upload.tsx`、`MultimodalPreview.tsx`、`messages/audio-trace.tsx`、`human.tsx`、`ai.tsx`、`thread/index.tsx` にある。

設計書 §9 の `frontend/` は作らない。

## 受け入れ条件

- 他ホストの agent-chat-ui から日本語 1 文を送り、yiffinhell の静止画が 1 枚、UI に表示される。
- 同じ画像がこの端末のローカルに保存されている。
- 生成された positive がタグ中心で、日本語の主題が落ちていない。
- KSampler の前にルータの 27B が unload されている。同時常駐で OOM になったら失敗。
- 参照画像を渡した実行で、denoise 0.45 のとき元画像の構図が残る。
- 参照が無い実行は Empty Latent を使い、Load Image の欠損で落ちない。
- LLM が JSON を壊しても、生文字列で生成まで進む。
- ComfyUI と llama.cpp のルータは `127.0.0.1` のままである。
- 他ホストのチャットタブから音声ファイルを送り、言葉があれば文字起こしに基づいて、無ければ音の種類に基づいて答えが返る。その間、載っているモデルは 1 つ以下である。
- 他ホストの agent-chat-ui の動画タブから画像 1 枚と日本語 1 文を送り、mp4 が 1 本、UI で再生できる。同じ動画がこの端末に保存されている。
- 動画の生成で、umT5 を読む前にルータの 27B が unload され、High を読む前に umT5 が、Low を読む前に High が外れている（release ノードの出力とログ）。
