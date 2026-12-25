"""The models a client may pick (docs/host-model-selection-design.md): config/host_models.json.

Clients send a catalog ``id``; the host checks it here and never falls back to another model on its own:
an unknown id, a disabled id (HOST_MODELS_DISABLE) or one whose files are missing is refused with the reason.
Requests without an id use DEFAULT_INFERENCE_MODEL / DEFAULT_IMAGE_MODEL.

Inference models are sections of the llama.cpp router preset (scripts/setup-llm writes one per entry whose GGUF
exists), so picking one only changes the ``model`` the chat tab and /coder/turn send to the router; ``context``
and ``thinking`` follow the entry. An inference entry with an ``endpoint`` runs on another host instead (a llama.cpp
server or an OpenAI-compatible service, docs/remote-llm-design.md): the chat tab and /coder/turn call that server,
and it is usable when the server lists its model. Image models give the image graph its family, file, LoRAs and sampler
parameters; the ComfyUI workflow still calls the LLM and ejects it before the model is loaded.

"audio" (docs/audio-input-design.md) is apart from the lists: the speech recogniser is a section of the router preset
too, but no client can pick it, and the sound tagger is an ONNX file a one-shot child process runs.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from furry_agent.templates import LoraSpec, TemplateError, parse_loras

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = REPO_ROOT / "config" / "host_models.json"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{0,63}$")
THINKING = ("qwen3", "off")
ENGINES = ("", "llamacpp", "llamacpp-upstream")
PROMPT_STYLES = {"danbooru": "tags", "prose": "prose"}
# Sampler parameters an image entry may set (everything else in "params" is refused at load).
IMAGE_PARAMS = {"steps": int, "cfg": float, "sampler_name": str, "scheduler": str, "width": int, "height": int,
                "quality_prefix": str, "negative": str}
LORA_WEIGHT = (0.0, 2.0)  # exclusive low, inclusive high (design doc §4)
# Family -> the prompt style its workflows are built for (workflows/maps/<family>.json "prompt_style").
FAMILY_STYLES = {"sdxl": "danbooru", "anima": "danbooru", "flux": "prose", "krea2": "prose"}
# A model on another host (docs/remote-llm-design.md): a llama.cpp server or an OpenAI-compatible service.
ENDPOINT_KINDS = ("llamacpp", "openai")
ENDPOINT_KEYS = {"kind", "url", "model", "api_key"}
# Video models (docs/image-to-video-design.md §6.3): video family -> prompt style of its workflows.
VIDEO_FAMILIES = {"wan22": "prose"}
VIDEO_KEYS = {"id", "label", "family", "experts", "models", "distill_loras", "loras", "params"}
VIDEO_MODEL_KEYS = {"clip_name", "vae_name", "weight_dtype"}
VIDEO_PARAMS = {"steps": int, "split_step": int, "cfg": float, "shift": float, "sampler_name": str, "scheduler": str,
                "fps": float, "max_pixels": int, "frames": int, "prompt_prefix": str, "negative": str}
# Images in the chat tab: the longest side sent to a model (catalog "image_side"; docs/audio-input-design.md §5.3).
IMAGE_SIDE = 768
AUDIO_KEYS = {"asr", "tagger", "speech_threshold", "window_seconds", "max_seconds", "max_mb"}
# Wan 2.2 A14B is two models: the high-noise expert samples the first steps, the low-noise expert the rest.
EXPERTS = ("high", "low")


class CatalogError(ValueError):
    """config/host_models.json is malformed (raised at load: a bad entry is never skipped silently)."""


class ModelChoiceError(ValueError):
    """A client asked for a model the host does not offer. ``code`` is unknown_model or model_unavailable."""

    def __init__(self, message: str, code: str = "unknown_model"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Endpoint:
    """A model served by another host: a llama.cpp server (``llamacpp``) or any OpenAI-compatible service
    (``openai``). Its base URL, model name and optional API key are written in the catalog entry itself."""

    kind: str
    url: str
    model: str
    api_key: str = ""

    def resolved(self) -> tuple[str, str, str]:
        """(base URL, model name, API key)."""
        return self.url.rstrip("/"), self.model, self.api_key

    def missing(self) -> str:
        """Why the endpoint cannot be called ("" when its URL and model are usable)."""
        if not self.url.startswith(("http://", "https://")):
            return f"接続先の URL は http:// か https:// で書いてください（{self.url}）"
        return ""


@dataclass(frozen=True)
class InferenceModel:
    id: str
    label: str
    gguf: dict
    context: int
    thinking: str
    vision: bool = False
    params: dict = field(default_factory=dict)
    mlx: dict = field(default_factory=dict)
    gpu_offload: float | None = None
    # Set for a model on another host (no GGUF here, never a section of this host's router preset).
    endpoint: Endpoint | None = None
    # Optional runtime engine selector ("llamacpp-upstream" for upstream llama.cpp alongside PrismML fork).
    engine: str = ""
    # Optional per-model harness settings applied by furry_agent.mlx_router (charset guard, sampling/effort policy).
    harness: dict = field(default_factory=dict)
    image_side: int = IMAGE_SIDE

    @property
    def thinks(self) -> bool:
        return self.thinking != "off"

    @property
    def remote(self) -> bool:
        return self.endpoint is not None


@dataclass(frozen=True)
class ImageModel:
    id: str
    label: str
    family: str
    ckpt: str
    prompt_style: str
    loras: tuple[LoraSpec, ...] = ()
    params: dict = field(default_factory=dict)
    models: dict = field(default_factory=dict)

    @property
    def lora_text(self) -> list[str]:
        return [f"{s.name}:{s.strength_model:g}" for s in self.loras]


@dataclass(frozen=True)
class VideoModel:
    """A video entry: the two Wan 2.2 experts, its text encoder / VAE, the distill LoRAs its sampler values assume
    (lightx2v) and the kemono LoRAs, both per expert in the image format ("<file>:<weight>")."""

    id: str
    label: str
    family: str
    experts: dict[str, str]
    models: dict[str, str] = field(default_factory=dict)
    distill_loras: dict[str, tuple[LoraSpec, ...]] = field(default_factory=dict)
    loras: dict[str, tuple[LoraSpec, ...]] = field(default_factory=dict)
    params: dict = field(default_factory=dict)

    def loras_for(self, expert: str) -> list[LoraSpec]:
        """The order they are chained after the expert: the distill LoRAs, then the kemono LoRAs."""
        return [*self.distill_loras.get(expert, ()), *self.loras.get(expert, ())]

    @property
    def lora_text(self) -> list[str]:
        return [f"{expert}: {s.name}:{s.strength_model:g}" for expert in EXPERTS for s in self.loras_for(expert)]


@dataclass(frozen=True)
class AudioModels:
    """How an attached audio file becomes text: the tagger (CED-base) and the speech recogniser (Qwen3-ASR)."""

    asr: InferenceModel
    tagger: str
    labels: str
    hints: tuple[str, ...] = ()
    speech_threshold: float = 0.10
    window_seconds: float = 10.0
    max_seconds: float = 1200.0
    max_mb: float = 100.0


@dataclass(frozen=True)
class HostCatalog:
    inference: dict[str, InferenceModel]
    image: dict[str, ImageModel]
    downloads: dict[str, list[dict]] = field(default_factory=dict)
    video: dict[str, VideoModel] = field(default_factory=dict)
    audio: AudioModels | None = None

    @property
    def router_models(self) -> list[InferenceModel]:
        """Every model that is a section of this host's router preset: the inference models, then the recogniser."""
        local = [m for m in self.inference.values() if not m.remote]
        return [*local, self.audio.asr] if self.audio else local


def _check_id(value: Any, where: str) -> str:
    if not isinstance(value, str) or not ID_RE.match(value):
        raise CatalogError(f"{where}: id {value!r} は英小文字・数字・ハイフン・ドットで書いてください")
    return value


def parse_catalog_loras(items: Any, where: str) -> tuple[LoraSpec, ...]:
    """["<lora>:<weight>", ...] -> specs (clip strength = model strength). Anything else is refused."""
    if not isinstance(items, list):
        raise CatalogError(f"{where}: loras は配列です")
    specs = []
    for item in items:
        if not isinstance(item, str) or item.count(":") != 1:
            raise CatalogError(f"{where}: LoRA は \"<ファイル>:<強度>\" で書いてください（{item!r}）")
        name, weight = (part.strip() for part in item.split(":"))
        try:
            value = float(weight)
        except ValueError as exc:
            raise CatalogError(f"{where}: LoRA の強度が数値ではありません（{item!r}）") from exc
        if not name or not LORA_WEIGHT[0] < value <= LORA_WEIGHT[1]:
            raise CatalogError(f"{where}: LoRA の強度は 0 より大きく 2 以下です（{item!r}）")
        try:
            specs.extend(parse_loras(f"{name}:{value}"))
        except TemplateError as exc:
            raise CatalogError(f"{where}: {exc}") from exc
    return tuple(specs)


def _image_params(raw: Any, where: str) -> dict:
    params = dict(raw or {})
    for key, value in params.items():
        cast = IMAGE_PARAMS.get(key)
        if cast is None:
            raise CatalogError(f"{where}: params の {key} は使えません（{', '.join(IMAGE_PARAMS)}）")
        try:
            params[key] = cast(value)
        except (TypeError, ValueError) as exc:
            raise CatalogError(f"{where}: params の {key} が不正です（{value!r}）") from exc
    return params


def _video_params(raw: Any, where: str) -> dict:
    params = dict(raw or {})
    for key, value in params.items():
        cast = VIDEO_PARAMS.get(key)
        if cast is None:
            raise CatalogError(f"{where}: params の {key} は使えません（{', '.join(VIDEO_PARAMS)}）")
        try:
            params[key] = cast(value)
        except (TypeError, ValueError) as exc:
            raise CatalogError(f"{where}: params の {key} が不正です（{value!r}）") from exc
    steps, split = params.get("steps"), params.get("split_step")
    if steps is not None and steps < 2:
        raise CatalogError(f"{where}: params の steps は 2 以上です（High と Low に分けるため）")
    if split is not None and not 0 < split < (steps or 10 ** 6):
        raise CatalogError(f"{where}: params の split_step は 1 以上、steps 未満です（{split}）")
    frames = params.get("frames")
    if frames is not None and (frames < 5 or (frames - 1) % 4):
        raise CatalogError(f"{where}: params の frames は 4k+1（5 以上）です（{frames}）")
    if params.get("fps") is not None and not 1 <= params["fps"] <= 60:
        raise CatalogError(f"{where}: params の fps は 1〜60 です")
    if params.get("max_pixels") is not None and params["max_pixels"] < 64 * 64:
        raise CatalogError(f"{where}: params の max_pixels が小さすぎます")
    for key in ("cfg", "shift"):
        if params.get(key) is not None and params[key] <= 0:
            raise CatalogError(f"{where}: params の {key} は 0 より大きい値です")
    return params


def _video_loras(raw: Any, where: str, key: str) -> dict[str, tuple[LoraSpec, ...]]:
    """{"high": [...], "low": [...]} -> per-expert specs; each list is an image entry's "loras" ("<file>:<weight>")."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - set(EXPERTS):
        raise CatalogError(f"{where}: {key} は {{\"high\": [...], \"low\": [...]}} です（Wan 2.2 の 2 つのモデルに分けて書きます）")
    return {expert: parse_catalog_loras(raw.get(expert) or [], f"{where} {key}.{expert}") for expert in EXPERTS}


def _video_model(item: dict, model_id: str) -> VideoModel:
    where = f"video {model_id}"
    unknown = set(item) - VIDEO_KEYS
    if unknown:
        raise CatalogError(f"{where}: {', '.join(sorted(unknown))} は使えません（{', '.join(sorted(VIDEO_KEYS))}）")
    family = str(item.get("family") or "")
    if family not in VIDEO_FAMILIES:
        raise CatalogError(f"{where}: family {family!r} は登録されていません（{', '.join(VIDEO_FAMILIES)}）")
    experts = item.get("experts")
    if not isinstance(experts, dict) or set(experts) != set(EXPERTS) or not all(
            isinstance(v, str) and v.strip() for v in experts.values()):
        raise CatalogError(f"{where}: experts は {{\"high\": <ファイル>, \"low\": <ファイル>}} です")
    models = item.get("models") or {}
    if not isinstance(models, dict) or set(models) - VIDEO_MODEL_KEYS:
        raise CatalogError(f"{where}: models に書けるのは {', '.join(sorted(VIDEO_MODEL_KEYS))} です")
    return VideoModel(
        model_id, str(item.get("label") or model_id), family, {k: v.strip() for k, v in experts.items()},
        {k: str(v) for k, v in models.items()}, _video_loras(item.get("distill_loras"), where, "distill_loras"),
        _video_loras(item.get("loras"), where, "loras"), _video_params(item.get("params"), where))


def _endpoint(raw: Any, where: str) -> Endpoint:
    if not isinstance(raw, dict):
        raise CatalogError(f"{where}: endpoint はオブジェクトです")
    unknown = set(raw) - ENDPOINT_KEYS
    if unknown:
        raise CatalogError(f"{where}: endpoint の {', '.join(sorted(unknown))} は使えません（{', '.join(sorted(ENDPOINT_KEYS))}）")
    kind = raw.get("kind")
    if kind not in ENDPOINT_KINDS:
        raise CatalogError(f"{where}: endpoint の kind は {' / '.join(ENDPOINT_KINDS)} です")
    url, model = str(raw.get("url") or "").strip(), str(raw.get("model") or "").strip()
    if not url.startswith(("http://", "https://")):
        raise CatalogError(f"{where}: endpoint の url は http:// か https:// で始まる URL です（{url!r}）")
    if not model:
        raise CatalogError(f"{where}: endpoint には model（接続先のモデル名）が要ります")
    return Endpoint(kind, url.rstrip("/"), model, str(raw.get("api_key") or "").strip())


def _positive(raw: dict, key: str, default: float, where: str, high: float = float("inf")) -> float:
    try:
        value = float(raw.get(key, default))
    except (TypeError, ValueError) as exc:
        raise CatalogError(f"{where}: {key} が数値ではありません（{raw.get(key)!r}）") from exc
    if not 0 < value <= high:
        raise CatalogError(f"{where}: {key} の範囲が不正です（{value:g}）")
    return value


def _audio_models(raw: Any, taken: set[str]) -> AudioModels:
    where = "audio"
    if not isinstance(raw, dict) or set(raw) - AUDIO_KEYS:
        raise CatalogError(f"{where}: 書けるのは {', '.join(sorted(AUDIO_KEYS))} です")
    asr, tagger = raw.get("asr") or {}, raw.get("tagger") or {}
    model_id = _check_id(asr.get("id"), "audio asr")
    if model_id in taken:
        raise CatalogError(f"audio asr {model_id}: id が推論モデルと重複しています")
    gguf = asr.get("gguf") or {}
    if gguf.get("catalog") != "downloads" or not gguf.get("file") or not gguf.get("mmproj"):
        raise CatalogError(f"audio asr {model_id}: gguf は {{\"catalog\": \"downloads\", \"file\": ..., \"mmproj\": ...}} です")
    engine = str(asr.get("engine") or "").strip().lower()
    if engine not in ENGINES:
        raise CatalogError(f"audio asr {model_id}: engine は {' / '.join(e for e in ENGINES if e)} です（{engine!r}）")
    if not tagger.get("file") or not tagger.get("labels"):
        raise CatalogError("audio tagger: file（ONNX）と labels（CSV）が要ります")
    model = InferenceModel(
        model_id, str(asr.get("label") or model_id), dict(gguf), int(asr.get("context") or 16384), "off", False,
        dict(asr.get("params") or {}), gpu_offload=float(asr["gpu_offload"]) if asr.get("gpu_offload") is not None else None,
        engine=engine)
    return AudioModels(model, str(tagger["file"]), str(tagger["labels"]), tuple(str(h) for h in asr.get("hints") or []),
                       _positive(raw, "speech_threshold", 0.10, where, 1.0), _positive(raw, "window_seconds", 10, where, 60),
                       _positive(raw, "max_seconds", 1200, where), _positive(raw, "max_mb", 100, where))


def parse_catalog(raw: dict) -> HostCatalog:
    inference: dict[str, InferenceModel] = {}
    for item in raw.get("inference") or []:
        model_id = _check_id(item.get("id"), "inference")
        where = f"inference {model_id}"
        if model_id in inference:
            raise CatalogError(f"{where}: id が重複しています")
        endpoint = _endpoint(item["endpoint"], where) if item.get("endpoint") is not None else None
        gguf = item.get("gguf") or {}
        if endpoint is not None:
            if gguf or item.get("mlx"):
                raise CatalogError(f"{where}: endpoint のモデルに gguf / mlx は書けません（このホストでは動かしません）")
        elif gguf.get("catalog") not in ("llm_model", "search_models", "downloads") or (
                gguf.get("catalog") == "search_models" and not gguf.get("id")) or (
                gguf.get("catalog") == "downloads" and not gguf.get("file")):
            raise CatalogError(f"{where}: gguf は {{\"catalog\": \"llm_model\"}}、 "
                               "{\"catalog\": \"search_models\", \"id\": ...} または "
                               "{\"catalog\": \"downloads\", \"file\": ...} です（別ホストのモデルは endpoint）")
        thinking = item.get("thinking", "off")
        if thinking not in THINKING:
            raise CatalogError(f"{where}: thinking は {' / '.join(THINKING)} です")
        engine = str(item.get("engine") or "").strip().lower()
        if engine not in ENGINES:
            raise CatalogError(f"{where}: engine は {' / '.join(e for e in ENGINES if e)} です（{engine!r}）")
        image_side = int(item.get("image_side") or IMAGE_SIDE)
        if not 64 <= image_side <= 4096:
            raise CatalogError(f"{where}: image_side は 64〜4096 です（{image_side}）")
        inference[model_id] = InferenceModel(
            model_id, str(item.get("label") or model_id), dict(gguf), int(item.get("context") or 4096), thinking,
            bool(item.get("vision", False)), dict(item.get("params") or {}), dict(item.get("mlx") or {}),
            float(item["gpu_offload"]) if item.get("gpu_offload") is not None else None, endpoint, engine,
            dict(item.get("harness") or {}), image_side)
    image: dict[str, ImageModel] = {}
    for item in raw.get("image") or []:
        model_id = _check_id(item.get("id"), "image")
        where = f"image {model_id}"
        if model_id in image:
            raise CatalogError(f"{where}: id が重複しています")
        family = str(item.get("family") or "")
        style = str(item.get("prompt_style") or FAMILY_STYLES.get(family, ""))
        if family not in FAMILY_STYLES:
            raise CatalogError(f"{where}: family {family!r} は登録されていません（{', '.join(FAMILY_STYLES)}）")
        if style != FAMILY_STYLES[family]:
            raise CatalogError(f"{where}: {family} の prompt_style は {FAMILY_STYLES[family]} です（{style!r}）")
        image[model_id] = ImageModel(
            model_id, str(item.get("label") or model_id), family, str(item.get("ckpt") or "").strip(), style,
            parse_catalog_loras(item.get("loras") or [], where), _image_params(item.get("params"), where),
            {k: str(v) for k, v in (item.get("models") or {}).items()})
    video: dict[str, VideoModel] = {}
    for item in raw.get("video") or []:
        model_id = _check_id(item.get("id"), "video")
        if model_id in video:
            raise CatalogError(f"video {model_id}: id が重複しています")
        video[model_id] = _video_model(item, model_id)
    audio = _audio_models(raw["audio"], set(inference)) if raw.get("audio") is not None else None
    return HostCatalog(inference, image, {k: list(v) for k, v in (raw.get("downloads") or {}).items()}, video, audio)


_cache: dict[str, tuple[float, HostCatalog]] = {}


def _load(path: Path) -> HostCatalog:
    try:
        mtime = path.stat().st_mtime
        cached = _cache.get(str(path))
        if cached and cached[0] == mtime:
            return cached[1]
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(f"モデルの一覧 {path} を読めません: {exc}") from exc
    catalog = parse_catalog(raw)
    _cache[str(path)] = (mtime, catalog)
    return catalog


def catalog_path() -> Path:
    raw = os.environ.get("HOST_MODELS_PATH", "").strip()
    path = Path(raw) if raw else DEFAULT_PATH
    return path if path.is_absolute() else REPO_ROOT / path


def load_catalog(path: Path | None = None, *, cached: bool = False) -> HostCatalog:
    """The catalog, re-read when the file changed. ``cached=True`` returns the copy read last without touching the
    disk (for code on the event loop; the run's first node refreshes it in a thread)."""
    path = Path(path or catalog_path())
    if cached and str(path) in _cache:
        return _cache[str(path)][1]
    return _load(path)


def disabled_ids() -> set[str]:
    return {x.strip() for x in os.environ.get("HOST_MODELS_DISABLE", "").split(",") if x.strip()}


def default_ids(catalog: HostCatalog) -> dict[str, str]:
    """The ids used when a request names none (.env; else the first entry of each list)."""
    inference = os.environ.get("DEFAULT_INFERENCE_MODEL", "").strip() or next(iter(catalog.inference), "")
    image = os.environ.get("DEFAULT_IMAGE_MODEL", "").strip() or next(iter(catalog.image), "")
    video = os.environ.get("DEFAULT_VIDEO_MODEL", "").strip() or next(iter(catalog.video), "")
    return {"inference": inference, "image": image, "video": video}


def requested_id(value: Any) -> str:
    """configurable / body value -> id ("" = the default). Non-strings are refused, not ignored."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ModelChoiceError(f"モデルの指定は id の文字列です（{value!r}）", "bad_request")
    return value.strip()


def _pick(kind: str, entries: dict, requested: Any, default: str, unavailable: dict[str, str] | None):
    model_id = requested_id(requested) or default
    label = {"inference": "推論モデル", "image": "画像モデル", "video": "動画モデル"}[kind]
    if model_id not in entries:
        raise ModelChoiceError(f"{label} {model_id!r} はホストのモデル一覧にありません"
                               f"（{', '.join(entries) or 'なし'}）", "unknown_model")
    if model_id in disabled_ids():
        raise ModelChoiceError(f"{label} {model_id} はこのホストで無効です（HOST_MODELS_DISABLE）", "model_unavailable")
    reason = (unavailable or {}).get(model_id)
    if reason:
        raise ModelChoiceError(f"{label} {entries[model_id].label}（{model_id}）は使えません: {reason}",
                               "model_unavailable")
    return entries[model_id]


def resolve_inference(requested: Any = None, catalog: HostCatalog | None = None,
                      unavailable: dict[str, str] | None = None) -> InferenceModel:
    catalog = catalog or load_catalog()
    return _pick("inference", catalog.inference, requested, default_ids(catalog)["inference"], unavailable)


def resolve_image(requested: Any = None, catalog: HostCatalog | None = None,
                  unavailable: dict[str, str] | None = None) -> ImageModel:
    catalog = catalog or load_catalog()
    return _pick("image", catalog.image, requested, default_ids(catalog)["image"], unavailable)


def resolve_video(requested: Any = None, catalog: HostCatalog | None = None,
                  unavailable: dict[str, str] | None = None) -> VideoModel:
    catalog = catalog or load_catalog()
    return _pick("video", catalog.video, requested, default_ids(catalog)["video"], unavailable)


# --- availability -------------------------------------------------------------------------------------------------


def models_root(root: Path = REPO_ROOT) -> Path:
    """The folder the setup scripts put model files in (BONSAI_MODELS_DIR, else tools/models)."""
    models_dir = os.environ.get("BONSAI_MODELS_DIR", "").strip()
    return Path(models_dir) if models_dir else root / "tools" / "models"


def tagger_paths(audio: AudioModels, root: Path = REPO_ROOT) -> tuple[Path, Path]:
    """(ONNX model, label list) of the sound tagger."""
    folder = models_root(root) / "audio"
    return folder / audio.tagger, folder / audio.labels


def audio_unavailable(catalog: HostCatalog, router_models: list[str] | None) -> str:
    """Why audio files cannot be handled ("" = they can). ``router_models`` as in inference_unavailable."""
    if catalog.audio is None:
        return "音声のモデルが config/host_models.json にありません"
    missing = [p.name for p in tagger_paths(catalog.audio) if not p.is_file()]
    asr = catalog.audio.asr
    if router_models is not None:
        if asr.id not in router_models:
            missing.append(asr.label)
    else:
        path = gguf_path(asr)
        if path is None or not path.exists():
            missing.append(asr.label)
    if missing:
        return f"音声のモデルがありません: {', '.join(missing)}（scripts/setup-audio-models で導入し、LLM ルータを再起動してください）"
    return ""


def gguf_path(model: InferenceModel, root: Path = REPO_ROOT) -> Path | None:
    """Where scripts/setup-llm puts the entry's GGUF (used when the router cannot be asked)."""
    try:
        if model.gguf["catalog"] == "llm_model":
            spec = json.loads((root / "config" / "llm_model.json").read_text(encoding="utf-8"))
            quant = (spec.get("quantized") or {}).get(spec.get("quant") or "")
            name = (quant or {}).get("file") or spec["file"]
            return root / "tools" / "models" / "llm" / name
        if model.gguf["catalog"] == "downloads":
            return models_root(root) / "llm" / model.gguf["file"]
        spec = json.loads((root / "config" / "search_models.json").read_text(encoding="utf-8"))
        entry = next(m for m in spec["models"] if m["id"] == model.gguf["id"])
        return models_root(root) / entry["file"]
    except (OSError, KeyError, StopIteration, json.JSONDecodeError):
        return None


def remote_unavailable(model: InferenceModel, offered: list[str] | str | None) -> str:
    """Why a model on another host cannot be used ("" = usable). ``offered`` is the model list its server returned,
    or the reason it could not be asked (a string), or None when it was not asked."""
    assert model.endpoint is not None
    missing = model.endpoint.missing()
    if missing:
        return missing
    if isinstance(offered, str):
        return offered
    _, name, _ = model.endpoint.resolved()
    if offered is not None and name not in offered:
        return f"接続先にモデル {name} がありません（{', '.join(offered[:5]) or 'なし'}）"
    return ""


def inference_unavailable(catalog: HostCatalog, router_models: list[str] | None,
                          remote: dict[str, list[str] | str | None] | None = None) -> dict[str, str]:
    """id -> reason for the inference entries that cannot be used. ``router_models`` is the router's model list
    (None when the router is not reachable: the GGUF files decide). ``remote`` is id -> what the other host's
    server answered for the entries with an endpoint (see remote_unavailable)."""
    out = {}
    for model in catalog.inference.values():
        if model.id in disabled_ids():
            out[model.id] = "このホストで無効（HOST_MODELS_DISABLE）"
        elif model.remote:
            reason = remote_unavailable(model, (remote or {}).get(model.id))
            if reason:
                out[model.id] = reason
        elif router_models is not None:
            if model.id not in router_models:
                out[model.id] = "LLM ルータのプリセットにありません（scripts/setup-llm でモデルを導入してください）"
        else:
            path = gguf_path(model)
            if path is None or not path.exists():
                out[model.id] = "モデルファイルがこのホストにありません"
    return out


def image_files(model: ImageModel, family_map: dict) -> dict[str, str]:
    """slot -> file name the entry needs in ComfyUI (the ckpt, and the family's text encoder / VAE)."""
    files = {"ckpt_name": model.ckpt}
    models = {**(family_map.get("models") or {}), **model.models}
    for slot in ("clip_name", "vae_name"):
        if models.get(slot):
            files[slot] = models[slot]
    return files


def image_unavailable(catalog: HostCatalog, maps: dict[str, dict],
                      comfy_files: dict[str, dict[str, list[str]]] | None,
                      comfy_loras: list[str] | None) -> dict[str, str]:
    """id -> reason. ``comfy_files`` is family -> slot -> the names ComfyUI offers for that family's loader (None:
    ComfyUI is not reachable, nothing is refused for missing files then; the run checks again before it queues)."""
    from furry_agent.templates import resolve_lora_names

    out = {}
    for model in catalog.image.values():
        if model.id in disabled_ids():
            out[model.id] = "このホストで無効（HOST_MODELS_DISABLE）"
            continue
        if not model.ckpt:
            out[model.id] = "ckpt が空です"
            continue
        if model.family not in maps:
            out[model.id] = f"モデル系統 {model.family} のテンプレートがありません"
            continue
        if comfy_files is None:
            continue
        offered = comfy_files.get(model.family) or {}
        missing = [name for slot, name in image_files(model, maps[model.family]).items()
                   if name not in (offered.get(slot) or [])]
        if missing:
            out[model.id] = f"ComfyUI にファイルがありません: {', '.join(missing)}"
            continue
        if model.loras and comfy_loras is not None:
            try:
                resolve_lora_names(list(model.loras), comfy_loras)
            except TemplateError as exc:
                out[model.id] = str(exc)
    return out


# The ComfyUI nodes a video run needs (furry_ja's stage loaders; UnetLoaderGGUF only for GGUF experts).
VIDEO_NODES = ("FurryJaTextEncoderAfter", "FurryJaVAELoaderAfter", "FurryJaVideoModelAfter", "FurryJaReleaseAfter")
# Which loader input lists the files of each video slot (ComfyUI /object_info).
VIDEO_LOADERS = {"high_name": ("FurryJaVideoModelAfter", "unet_name"), "low_name": ("FurryJaVideoModelAfter", "unet_name"),
                 "clip_name": ("FurryJaTextEncoderAfter", "clip_name"), "vae_name": ("FurryJaVAELoaderAfter", "vae_name")}


def video_nodes(model: VideoModel) -> set[str]:
    gguf = any(name.lower().endswith(".gguf") for name in model.experts.values())
    return set(VIDEO_NODES) | ({"UnetLoaderGGUF"} if gguf else set())


def video_files(model: VideoModel, family_map: dict) -> dict[str, str]:
    """slot -> file the entry needs in ComfyUI: both experts, then the family's (or the entry's) text encoder and VAE."""
    models = {**(family_map.get("models") or {}), **model.models}
    files = {"high_name": model.experts["high"], "low_name": model.experts["low"]}
    for slot in ("clip_name", "vae_name"):
        if models.get(slot):
            files[slot] = models[slot]
    return files


def video_unavailable(catalog: HostCatalog, maps: dict[str, dict],
                      comfy_files: dict[str, dict[str, list[str]]] | None, comfy_loras: list[str] | None,
                      comfy_nodes: set[str] | None = None) -> dict[str, str]:
    """id -> reason, like image_unavailable. ``comfy_nodes`` is the node classes ComfyUI offers (None: not checked).
    A LoRA written in the entry (distill or kemono) that ComfyUI lacks makes the model unusable, as for images."""
    from furry_agent.templates import resolve_lora_names

    out = {}
    for model in catalog.video.values():
        if model.id in disabled_ids():
            out[model.id] = "このホストで無効（HOST_MODELS_DISABLE）"
            continue
        if model.family not in maps:
            out[model.id] = f"動画の系統 {model.family} のテンプレートがありません"
            continue
        if comfy_files is None:
            continue
        if comfy_nodes is not None:
            missing_nodes = sorted(video_nodes(model) - comfy_nodes)
            if missing_nodes:
                out[model.id] = (f"ComfyUI にノードがありません: {', '.join(missing_nodes)}"
                                 f"（{maps[model.family].get('node_setup_hint', '')}）")
                continue
        offered = comfy_files.get(model.family) or {}
        missing = [name for slot, name in video_files(model, maps[model.family]).items()
                   if name not in (offered.get(slot) or [])]
        if missing:
            out[model.id] = f"ComfyUI にファイルがありません: {', '.join(missing)}"
            continue
        loras = model.loras_for("high") + model.loras_for("low")
        if loras and comfy_loras is not None:
            try:
                resolve_lora_names(loras, comfy_loras)
            except TemplateError as exc:
                out[model.id] = str(exc)
    return out
