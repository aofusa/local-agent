"""Setup helper for config/host_models.json (used by the PowerShell and the macOS shell scripts alike).

    uv run python scripts/host_models.py wanted [--ids a,b]
        JSON list of the ComfyUI files the image entries need: {"folders", "name", "required", "kind"} for each
        checkpoint / diffusion model, LoRA, text encoder and VAE, and {"download": {...}} for the files the setup
        fetches from Hugging Face (config/host_models.json "downloads", per family in use).

    uv run python scripts/host_models.py video-wanted [--ids a,b]
        The same for video entries (default: DEFAULT_VIDEO_MODEL, else the first): {"download": {...}} for every file
        "downloads" lists under the entry's family or its id (experts, text encoder, VAE, distill LoRAs), and
        {"folders", "name", ...} for the rest (the kemono LoRAs the user places; setup imports them, never downloads).

    uv run python scripts/host_models.py preset --out tools/llm/models.ini [--offload 0.45] [--engine llamacpp|mlx]
            [--qwen-model PATH] [--qwen-mmproj PATH] [--models-dir DIR] [--sleep-idle 300]
        Write the llama.cpp router preset: one section per inference entry whose GGUF exists (the others are
        reported and left out, so the router never offers a model it cannot load). Keys are llama-server's long
        option names; the entry's own "context" and "params" go into its section. With --engine mlx (macOS),
        entries that have an MLX build downloaded get "engine = mlx" and their MLX folder instead
        (scripts/mlx_router.py serves those; the rest stay on llama-server).
        Prints the sections as JSON.

    uv run python scripts/host_models.py preset-add --out tools/llm/models.ini --ids a,b [--models-dir DIR] [...]
        Write only the sections of these ids (an inference entry or the speech recogniser) into an existing preset:
        a section that is there is replaced, a new one is appended, every other line stays as it is.

    uv run python scripts/host_models.py model-files --ids a,b
        JSON list of the "downloads" of these keys (a model id, or "audio"): {"folder", "repo", "file", "name", "size",
        "sha256"}; the folder is under tools/models (BONSAI_MODELS_DIR).

    uv run python scripts/host_models.py preset-check --preset tools/llm/models.ini
        Compare the preset's sections with the catalog (context, params, harness) and COMMON, and list what is out of date
        (exit code 1). The preset is only rewritten by the setup, so a catalog change silently has no effect until then.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from furry_agent.model_catalog import EXPERTS, default_ids, gguf_path, image_files, load_catalog, video_files  # noqa: E402
from furry_agent.templates import load_map  # noqa: E402

FOLDERS = {"ckpt_name": ["checkpoints", "diffusion_models", "unet"], "clip_name": ["text_encoders", "clip"],
           "vae_name": ["vae"], "high_name": ["diffusion_models", "unet"], "low_name": ["diffusion_models", "unet"]}
# Router defaults for every section (scripts/setup-llm.ps1 before v0.12.0 wrote these for the 27B only).
COMMON = {
    "flash-attn": "on",
    "parallel": 1,
    # Vulkan on a shared-memory iGPU: without mmap the CPU-side weights go to pinned memory and the load fails
    # with ErrorOutOfDeviceMemory (measured on the Radeon 890M). Harmless on Metal.
    "load-mode": "mmap",
    "jinja": True,
    "reasoning-format": "deepseek",
    "reasoning": "off",
    # No prompt cache in RAM (llama-server's default is 8 GiB). Saving a slot copies its state through one staging
    # buffer of the same size (0.6 GB for a 22k-token agent turn): on the Radeon 890M that allocation failed inside a
    # destructor and took the server down (HTTP 500 in cirka), and it is never given back when it succeeds. The slot's
    # own KV cache, which continues a conversation, is not affected.
    "cache-ram": 0,
}


def wanted(ids: set[str] | None) -> list[dict]:
    catalog = load_catalog()
    out, seen, families = [], set(), set()
    for model in catalog.image.values():
        if ids and model.id not in ids:
            continue
        families.add(model.family)
        family_map = load_map(model.family)
        for slot, name in image_files(model, family_map).items():
            key = (slot, name)
            if key not in seen:
                seen.add(key)
                out.append({"folders": FOLDERS[slot], "name": name, "required": slot == "ckpt_name",
                            "kind": slot, "model": model.id})
        for spec in model.loras:
            if ("lora", spec.name) not in seen:
                seen.add(("lora", spec.name))
                out.append({"folders": ["loras"], "name": spec.name, "required": True, "kind": "lora",
                            "model": model.id})
    for family in sorted(families):
        for item in catalog.downloads.get(family, []):
            name = item["file"].rsplit("/", 1)[-1]
            if ("download", name) in seen:
                continue
            seen.add(("download", name))
            out.append({"download": {**item, "name": name}, "family": family})
    return out


def video_wanted(ids: set[str] | None) -> list[dict]:
    catalog = load_catalog()
    ids = ids or {default_ids(catalog)["video"]} - {""}
    unknown = sorted(ids - set(catalog.video))
    if unknown:
        raise SystemExit(f"動画モデル {', '.join(unknown)} は config/host_models.json にありません（{', '.join(catalog.video)}）")
    out, seen = [], set()
    for model in (catalog.video[i] for i in catalog.video if i in ids):
        downloads = {item["file"].rsplit("/", 1)[-1]: item
                     for item in catalog.downloads.get(model.family, []) + catalog.downloads.get(model.id, [])}
        needed = [(slot, name) for slot, name in video_files(model, load_map(model.family)).items()]
        needed += [("lora", spec.name) for expert in EXPERTS for spec in model.loras_for(expert)]
        for slot, name in needed:
            if name in seen:
                continue
            seen.add(name)
            if name in downloads:
                out.append({"download": {**downloads[name], "name": name}, "model": model.id})
            else:
                out.append({"folders": FOLDERS.get(slot, ["loras"]), "name": name, "required": True, "kind": slot,
                            "model": model.id})
    return out


def _gpu_layers(path: Path, offload: float) -> int:
    from gguf_info import read_metadata, summary

    with open(path, "rb") as f:
        return int(summary(read_metadata(f), offload)["gpu_layers"])


def _value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _section(model, args, spec: dict) -> dict:
    """The preset section of one model: {"id", "settings"}, or {"skipped": {...}} when its file is not here."""
    settings: dict = {}
    mlx_dir = ROOT / "tools" / "models" / "mlx" / model.mlx["repo"].replace("/", "--") if model.mlx else None
    if args.engine == "mlx" and mlx_dir is not None and (mlx_dir / "config.json").exists():
        settings = {"engine": "mlx", "model": mlx_dir.as_posix(), "ctx-size": model.context}
        settings.update({k: v for k, v in model.params.items()})
        for hk, hv in model.harness.items():
            settings[f"harness-{hk.replace('_', '-')}"] = hv
        return {"id": model.id, "settings": settings}
    if model.gguf["catalog"] == "llm_model" and args.qwen_model:
        path = Path(args.qwen_model)
    else:
        path = gguf_path(model)
    if path is None or not path.exists():
        return {"skipped": {"id": model.id, "reason": f"GGUF がありません: {path}"}}
    # The recogniser hears through its mmproj: without it there is nothing to serve.
    listens = model.id == _asr_id()
    if listens and not (path.parent / model.gguf["mmproj"]).exists():
        return {"skipped": {"id": model.id, "reason": f"mmproj がありません: {path.parent / model.gguf['mmproj']}"}}
    offload = model.gpu_offload if model.gpu_offload is not None else args.offload
    if model.engine:
        settings["engine"] = model.engine
    settings["model"] = Path(os.path.abspath(path)).as_posix()
    if model.gguf["catalog"] == "llm_model":
        mmproj = Path(args.qwen_mmproj) if args.qwen_mmproj else path.parent / spec["mmproj"]["file"]
        if model.vision and mmproj.exists():
            settings["mmproj"] = mmproj.resolve().as_posix()
    elif model.gguf["catalog"] == "downloads":
        if (model.vision or listens) and model.gguf.get("mmproj"):
            mmproj = path.parent / model.gguf["mmproj"]
            if mmproj.exists():
                settings["mmproj"] = mmproj.resolve().as_posix()
        if model.gguf.get("draft"):
            draft = path.parent / model.gguf["draft"]
            if draft.exists():
                settings["model-draft"] = draft.resolve().as_posix()
        if model.gguf.get("lora"):
            lora = path.parent / model.gguf["lora"]
            if lora.exists():
                settings["lora"] = lora.resolve().as_posix()
    settings["ctx-size"] = model.context
    auto_fit = model.params.get("fit") == "on" or bool(model.params.get("moe-cache-fit"))
    if model.gpu_offload is not None or not auto_fit:
        settings["n-gpu-layers"] = _gpu_layers(path, offload)
    settings.update(COMMON)
    settings.update(model.params)
    for hk, hv in model.harness.items():
        settings[f"harness-{hk.replace('_', '-')}"] = hv
    settings["sleep-idle-seconds"] = args.sleep_idle if args.sleep_idle is not None else spec.get("sleep_idle_s", 300)
    return {"id": model.id, "settings": settings, **({"role": "audio"} if listens else {})}


def _asr_id() -> str:
    audio = load_catalog().audio
    return audio.asr.id if audio else ""


def _section_lines(section: dict) -> list[str]:
    return [f"[{section['id']}]"] + [f"{k} = {_value(v)}" for k, v in section["settings"].items()]


def _sections(args, ids: set[str] | None = None) -> list[dict]:
    spec = json.loads((ROOT / "config" / "llm_model.json").read_text(encoding="utf-8"))
    if args.models_dir:
        os.environ["BONSAI_MODELS_DIR"] = args.models_dir
    # A model served by another host (catalog "endpoint") is not a section of this router.
    return [_section(model, args, spec) for model in load_catalog().router_models if ids is None or model.id in ids]


def preset(args) -> list[dict]:
    result = _sections(args)
    sections = [s for s in result if "id" in s]
    lines = ["version = 1"]
    for section in sections:
        lines += ["", *_section_lines(section)]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    return [*sections, *(s for s in result if "skipped" in s)]


def _ids(text: str) -> set[str]:
    return {x.strip() for x in text.split(",") if x.strip()}


def preset_add(args) -> list[dict]:
    """Replace or append the sections of ``--ids`` and keep every other line of the preset as it is."""
    ids = _ids(args.ids)
    unknown = sorted(ids - {m.id for m in load_catalog().router_models})
    if not ids or unknown:
        raise SystemExit(f"--ids にはこのホストで動かすモデルの id を書いてください（不明: {', '.join(unknown) or 'なし'}）")
    out = Path(args.out)
    if not out.exists():
        raise SystemExit(f"プリセットがありません: {out}（先に scripts/setup-llm を実行してください）")
    result = _sections(args, ids)
    blocks: list[list[str]] = [[]]
    for line in out.read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            blocks.append([])
        blocks[-1].append(line)
    for section in (s for s in result if "id" in s):
        new = _section_lines(section)
        at = next((n for n, block in enumerate(blocks) if block and block[0].strip() == f"[{section['id']}]"), None)
        if at is None:
            if blocks[-1] and blocks[-1][-1].strip():
                blocks[-1].append("")
            blocks.append(new)
        else:
            tail = [""] if at + 1 < len(blocks) else []
            blocks[at] = [*new, *tail]
    out.write_bytes(("\n".join(line for block in blocks for line in block) + "\n").encode("utf-8"))
    return result


def model_files(ids: set[str]) -> list[dict]:
    downloads = load_catalog().downloads
    unknown = sorted(ids - set(downloads))
    if unknown:
        raise SystemExit(f"config/host_models.json の downloads にありません: {', '.join(unknown)}")
    return [{**{k: item[k] for k in ("folder", "repo", "file", "size", "sha256")},
             "name": item.get("target") or item["file"].rsplit("/", 1)[-1], "id": key}
            for key in downloads if key in ids for item in downloads[key]]


def preset_check(path: Path) -> list[str]:
    """What the preset's sections have that the catalog no longer says ("[id] key: preset -> catalog")."""
    from furry_agent.mlx_router import read_preset

    catalog, out = load_catalog(), []
    sections = list(read_preset(path))
    if not sections:
        return ["モデルがひとつもありません"]
    for section in sections:
        model = next((m for m in catalog.router_models if m.id == section.id), None)
        if model is None:
            out.append(f"[{section.id}] はカタログにありません")
            continue
        want = {"ctx-size": model.context, **({} if section.engine == "mlx" else COMMON), **model.params,
                **{f"harness-{k.replace('_', '-')}": v for k, v in model.harness.items()}}
        want = {k: _value(v) for k, v in want.items()}
        stale = {k for k in section.settings if k.startswith("harness-")} - set(want)
        for key in [*want, *sorted(stale)]:
            have = section.settings.get(key)
            if have != want.get(key):
                out.append(f"[{section.id}] {key}: {have if have is not None else 'なし'} -> {want.get(key, 'なし')}")
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    w = sub.add_parser("wanted")
    w.add_argument("--ids", default="")
    v = sub.add_parser("video-wanted")
    v.add_argument("--ids", default="")
    for command in ("preset", "preset-add"):
        p = sub.add_parser(command)
        p.add_argument("--out", required=True)
        p.add_argument("--offload", type=float, default=1.0)
        p.add_argument("--engine", choices=("llamacpp", "mlx"), default="llamacpp")
        p.add_argument("--qwen-model", default="")
        p.add_argument("--qwen-mmproj", default="")
        p.add_argument("--models-dir", default="")
        p.add_argument("--sleep-idle", type=int, default=None)
        if command == "preset-add":
            p.add_argument("--ids", required=True)
    f = sub.add_parser("model-files")
    f.add_argument("--ids", required=True)
    c = sub.add_parser("preset-check")
    c.add_argument("--preset", required=True)
    args = parser.parse_args(argv)
    if args.command == "preset-check":
        stale = preset_check(Path(args.preset))
        if stale:
            sys.stdout.write("\n".join(stale) + "\n")
            raise SystemExit(1)
        return
    if args.command == "wanted":
        ids = {x.strip() for x in args.ids.split(",") if x.strip()} or None
        result = wanted(ids)
    elif args.command == "video-wanted":
        result = video_wanted({x.strip() for x in args.ids.split(",") if x.strip()} or None)
    elif args.command == "model-files":
        result = model_files(_ids(args.ids))
    elif args.command == "preset-add":
        result = preset_add(args)
    else:
        result = preset(args)
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
