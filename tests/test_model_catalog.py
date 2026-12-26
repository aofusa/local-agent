import copy
import json
import sys
from pathlib import Path

import pytest

from furry_agent import model_catalog as mc
from furry_agent.templates import load_map

ROOT = Path(__file__).resolve().parent.parent
RAW = json.loads((ROOT / "config" / "host_models.json").read_text(encoding="utf-8"))
MAPS = {family: load_map(family) for family in ("sdxl", "flux", "krea2", "anima")}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("DEFAULT_INFERENCE_MODEL", "DEFAULT_IMAGE_MODEL", "HOST_MODELS_DISABLE", "HOST_MODELS_PATH"):
        monkeypatch.delenv(name, raising=False)


def _raw(**changes):
    raw = copy.deepcopy(RAW)
    for path, value in changes.items():
        kind, index, key = path.split("__")
        raw[kind][int(index)][key] = value
    return raw


def test_shipped_catalog_lists_the_requested_models():
    catalog = mc.load_catalog()
    assert list(catalog.inference) == [
        "muse-glimmer-1.5-30b-uncensored", "qwen4-35b-a3b-abliterated", "qwen3.8-27b-abliterated",
        "bonsai-2.5-27b-abliterated", "gemma-4-e4b-heretic", "mac-bonsai-2.5-27b-abliterated",
        "mac-bonsai-2.5-27b-openai", "presence-gemma4-e4b", "presence-gemma4-e4b-notebook",
        "presence-gemma4-e2b"]
    assert [m.id for m in catalog.inference.values() if not m.remote] == list(catalog.inference)[:5]
    assert catalog.inference["qwen4-35b-a3b-abliterated"].engine == "llamacpp-upstream"
    assert catalog.inference["muse-glimmer-1.5-30b-uncensored"].engine == "llamacpp-upstream"
    assert catalog.inference["qwen4-35b-a3b-abliterated"].params.get("lazy-mode") == "on"
    # thinking is not guarded; only this model asks for it
    assert [i for i, m in catalog.inference.items() if (m.harness or {}).get("charset_answer_only")] == ["qwen4-35b-a3b-abliterated"]
    assert "spec-type" not in catalog.inference["muse-glimmer-1.5-30b-uncensored"].params
    files = {m.ckpt for m in catalog.image.values()}
    assert files == {
        "yiffInHell_yihVANTABLACK.safetensors", "yiffInHell_yihMETLLICTETR.safetensors",
        "yiffInHell_yihxxxTENDEDV20.safetensors", "indigoFurryMixXL_cknoobEPS11.safetensors",
        "indigoFurryMixAnima_v10.safetensors",
        "chroma_v10HD.safetensors", "wulverKrea2_v05_fp8.safetensors", "rekemono_v100.safetensors"}
    # Every SDXL model uses the LoRA that LORAS had before the catalog.
    for model in catalog.image.values():
        if model.family == "sdxl":
            assert model.lora_text == ["novabeast xl v1 rank64 pony.safetensors:1"]
        else:
            assert model.loras == ()
    assert catalog.inference["bonsai-2.5-27b-abliterated"].thinking == "off"
    assert catalog.inference["muse-glimmer-1.5-30b-uncensored"].context == 65536
    assert catalog.inference["muse-glimmer-1.5-30b-uncensored"].params.get("cache-type-k") == "q8_0"
    assert catalog.inference["muse-glimmer-1.5-30b-uncensored"].params.get("cache-type-v") == "q4_0"
    assert catalog.inference["muse-glimmer-1.5-30b-uncensored"].params.get("fit-target") == 5120
    assert catalog.inference["muse-glimmer-1.5-30b-uncensored"].gguf.get("lora") == "Muse-Glimmer-1.5-30B-Uncensored-LoRA.gguf"
    assert all(m.context >= 32768 for m in catalog.inference.values() if not m.id.startswith("presence-"))


def test_defaults_are_the_first_entries_or_the_env(monkeypatch):
    catalog = mc.load_catalog()
    assert mc.default_ids(catalog) == {"inference": "muse-glimmer-1.5-30b-uncensored", "image": "yiffinhell-vantablack",
                                       "video": "wan22-i2v-a14b-q3"}
    monkeypatch.setenv("DEFAULT_IMAGE_MODEL", "wulver")
    assert mc.resolve_image(None, catalog).id == "wulver"
    assert mc.resolve_image("", catalog).id == "wulver"
    assert mc.resolve_image("chroma-hd", catalog).family == "flux"


def test_unknown_and_partial_ids_are_refused():
    catalog = mc.load_catalog()
    for value in ("qwen", "Qwen 3.8 27B abliterated", "QWEN3.8-27B-ABLITERATED"):
        with pytest.raises(mc.ModelChoiceError) as info:
            mc.resolve_inference(value, catalog)
        assert info.value.code == "unknown_model"
    with pytest.raises(mc.ModelChoiceError) as info:
        mc.resolve_image(3, catalog)
    assert info.value.code == "bad_request"


def test_disabled_and_unavailable_ids(monkeypatch):
    catalog = mc.load_catalog()
    monkeypatch.setenv("HOST_MODELS_DISABLE", "wulver, rekemono")
    with pytest.raises(mc.ModelChoiceError) as info:
        mc.resolve_image("wulver", catalog)
    assert info.value.code == "model_unavailable"
    with pytest.raises(mc.ModelChoiceError, match="プリセット"):
        mc.resolve_inference("bonsai-2.5-27b-abliterated", catalog,
                             mc.inference_unavailable(catalog, ["qwen3.8-27b-abliterated"]))


@pytest.mark.parametrize("loras", [
    ["novabeast.safetensors"], ["a:0"], ["a:2.5"], ["a:-1"], ["a:x"], ["a:0.5:0.5"], "a:1", [3],
])
def test_bad_loras_are_refused_at_load(loras):
    with pytest.raises(mc.CatalogError):
        mc.parse_catalog(_raw(image__0__loras=loras))


def test_lora_weight_is_model_and_clip():
    catalog = mc.parse_catalog(_raw(image__0__loras=["KemonoStyleAV1:0.8", "b.safetensors:2"]))
    specs = catalog.image["yiffinhell-vantablack"].loras
    assert [(s.name, s.strength_model, s.strength_clip) for s in specs] == [
        ("KemonoStyleAV1", 0.8, 0.8), ("b.safetensors", 2.0, 2.0)]


@pytest.mark.parametrize("change", [
    {"image__0__id": "Bad Id"}, {"image__0__family": "sd15"}, {"image__0__prompt_style": "prose"},
    {"image__0__params": {"clip_skip": 2}}, {"image__0__params": {"steps": "many"}},
    {"inference__1__thinking": "maybe"}, {"inference__1__gguf": {"catalog": "lmstudio"}},
])
def test_malformed_entries_are_refused(change):
    with pytest.raises(mc.CatalogError):
        mc.parse_catalog(_raw(**change))


def test_duplicate_ids_are_refused():
    raw = copy.deepcopy(RAW)
    raw["image"].append(dict(raw["image"][0]))
    with pytest.raises(mc.CatalogError, match="重複"):
        mc.parse_catalog(raw)


def test_empty_ckpt_and_missing_files_are_unavailable():
    catalog = mc.parse_catalog(_raw(image__1__ckpt=""))
    offered = {
        "sdxl": {"ckpt_name": ["yiffInHell_yihVANTABLACK.safetensors"]},
        "flux": {"ckpt_name": ["chroma_v10HD.safetensors"], "clip_name": ["t5xxl_fp8_e4m3fn.safetensors"],
                 "vae_name": ["ae.safetensors"]},
        "krea2": {"ckpt_name": ["wulverKrea2_v05_fp8.safetensors"], "clip_name": [], "vae_name": []},
    }
    out = mc.image_unavailable(catalog, MAPS, offered, ["novabeast xl v1 rank64 pony.safetensors"])
    assert "yiffinhell-vantablack" not in out and "chroma-hd" not in out
    assert out["yiffinhell-metallictetra"] == "ckpt が空です"
    assert "rekemono_v100.safetensors" in out["rekemono"]
    assert "qwen3vl_4b_fp8_scaled.safetensors" in out["wulver"] and "qwen_image_vae.safetensors" in out["wulver"]
    # A missing LoRA makes the model unavailable too (no run without its LoRA).
    out = mc.image_unavailable(catalog, MAPS, offered, [])
    assert "novabeast" in out["yiffinhell-vantablack"]
    # ComfyUI not reachable: nothing is refused for files (the run checks again before it queues).
    assert mc.image_unavailable(catalog, MAPS, None, None) == {"yiffinhell-metallictetra": "ckpt が空です"}


def test_env_ckpt_and_loras_are_not_read(monkeypatch):
    monkeypatch.setenv("CKPT_NAME", "other.safetensors")
    monkeypatch.setenv("LORAS", "other_lora:0.5")
    monkeypatch.setenv("COMFY_MODEL_FAMILY", "flux")
    model = mc.resolve_image(None, mc.load_catalog())
    assert model.ckpt == "yiffInHell_yihVANTABLACK.safetensors" and model.family == "sdxl"
    assert model.lora_text == ["novabeast xl v1 rank64 pony.safetensors:1"]


def test_inference_availability_falls_back_to_files(tmp_path, monkeypatch):
    catalog = mc.load_catalog()
    monkeypatch.setenv("BONSAI_MODELS_DIR", str(tmp_path))
    out = mc.inference_unavailable(catalog, None)
    assert "bonsai-2.5-27b-abliterated" in out
    assert "qwen4-35b-a3b-abliterated" in out
    assert "muse-glimmer-1.5-30b-uncensored" in out
    (tmp_path / "Ternary-Bonsai-2.5-27B-Uncensored-PTQ1_0.gguf").write_bytes(b"x")
    (tmp_path / "llm").mkdir()
    (tmp_path / "llm" / "Qwen4-35B-A3B-Uncensored-GSQ-RCO-Q3_K_XXS-00001-of-00002.gguf").write_bytes(b"x")
    (tmp_path / "llm" / "Muse-Glimmer-1.5-30B-UD-Q4_K_XL.gguf").write_bytes(b"x")
    avail = mc.inference_unavailable(catalog, None)
    assert "bonsai-2.5-27b-abliterated" not in avail
    assert "qwen4-35b-a3b-abliterated" not in avail
    assert "muse-glimmer-1.5-30b-uncensored" not in avail
    assert mc.inference_unavailable(catalog, [
        "qwen3.8-27b-abliterated", "qwen4-35b-a3b-abliterated",
        "muse-glimmer-1.5-30b-uncensored", "bonsai-2.5-27b-abliterated", "gemma-4-e4b-heretic"]) == {}


def test_every_image_family_has_its_map():
    catalog = mc.load_catalog()
    assert {m.family for m in catalog.image.values()} <= set(MAPS)
    for model in catalog.image.values():
        assert MAPS[model.family]["prompt_style"] == model.prompt_style


def test_preset_check_finds_what_the_catalog_changed(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    import host_models

    model = mc.load_catalog().inference["qwen4-35b-a3b-abliterated"]
    lines = ["version = 1", f"[{model.id}]", f"ctx-size = {model.context}"]
    lines += [f"{k} = {host_models._value(v)}" for k, v in {**host_models.COMMON, **model.params}.items()]
    lines += [f"harness-{k.replace('_', '-')} = {host_models._value(v)}" for k, v in model.harness.items()]
    preset = tmp_path / "models.ini"
    preset.write_text("\n".join(lines), encoding="utf-8")
    assert host_models.preset_check(preset) == []
    preset.write_text("\n".join([*(x for x in lines if not x.startswith("harness-charset-guard")),
                                 "harness-old = 1"]).replace(f"temp = {model.params['temp']}", "temp = 0.1", 1), encoding="utf-8")
    assert host_models.preset_check(preset) == [
        f"[{model.id}] temp: 0.1 -> {model.params['temp']}", f"[{model.id}] harness-charset-guard: なし -> cp932",
        f"[{model.id}] harness-old: 1 -> なし"]
    # A preset written before the prompt cache was turned off.
    preset.write_text("\n".join(x for x in lines if not x.startswith("cache-ram")), encoding="utf-8")
    assert host_models.preset_check(preset) == [f"[{model.id}] cache-ram: なし -> 0"]
    preset.write_text("version = 1\n", encoding="utf-8")
    assert host_models.preset_check(preset) == ["モデルがひとつもありません"]


# --- the audio section (docs/audio-input-design.md §7.1) ---------------------------------------------------------------


def test_the_recogniser_is_a_router_section_that_nobody_can_pick(tmp_path, monkeypatch):
    catalog = mc.load_catalog()
    asr = catalog.audio.asr
    assert asr.id == "qwen3-asr-1.7b" and asr.id not in catalog.inference
    assert [m.id for m in catalog.router_models][-1] == asr.id and not any(m.remote for m in catalog.router_models)
    with pytest.raises(mc.ModelChoiceError):
        mc.resolve_inference(asr.id, catalog)
    monkeypatch.setenv("BONSAI_MODELS_DIR", str(tmp_path))
    assert "ced-base.int8.onnx" in mc.audio_unavailable(catalog, [asr.id])
    (tmp_path / "audio").mkdir()
    for path in mc.tagger_paths(catalog.audio):
        path.write_bytes(b"x")
    assert mc.audio_unavailable(catalog, [asr.id]) == ""
    assert asr.label in mc.audio_unavailable(catalog, ["qwen4"]) and asr.label in mc.audio_unavailable(catalog, None)


def test_vision_models_and_their_image_size():
    sides = {m.id: m.image_side for m in mc.load_catalog().inference.values() if m.vision}
    assert sides == {"muse-glimmer-1.5-30b-uncensored": 512, "qwen4-35b-a3b-abliterated": 768,
                     "qwen3.8-27b-abliterated": 768, "gemma-4-e4b-heretic": 768, "presence-gemma4-e4b": 768,
                     "presence-gemma4-e4b-notebook": 768}


@pytest.mark.parametrize("change", [
    {"asr": {"id": "qwen4-35b-a3b-abliterated"}}, {"tagger": {}}, {"speech_threshold": 0}, {"speech_threshold": 1.5},
    {"max_seconds": "long"}, {"cloud": True}])
def test_a_malformed_audio_section_is_refused(change):
    raw = copy.deepcopy(RAW)
    raw["audio"].update(change)
    with pytest.raises(mc.CatalogError, match="audio"):
        mc.parse_catalog(raw)


def test_every_audio_and_gemma_file_can_be_downloaded():
    catalog = mc.load_catalog()
    gemma = catalog.inference["gemma-4-e4b-heretic"]
    names = {d.get("target") or d["file"] for key in ("audio", gemma.id) for d in catalog.downloads[key]}
    assert names == {gemma.gguf["file"], gemma.gguf["mmproj"], catalog.audio.asr.gguf["file"],
                     catalog.audio.asr.gguf["mmproj"], catalog.audio.tagger, catalog.audio.labels}


def test_preset_add_keeps_every_other_line(tmp_path, monkeypatch, capsys):
    sys.path.insert(0, str(ROOT / "scripts"))
    import host_models

    monkeypatch.setattr(host_models, "_gpu_layers", lambda path, offload: 99)
    monkeypatch.setenv("BONSAI_MODELS_DIR", str(tmp_path))
    (tmp_path / "llm").mkdir()
    catalog = mc.load_catalog()
    gemma, asr = catalog.inference["gemma-4-e4b-heretic"], catalog.audio.asr
    for name in (gemma.gguf["file"], gemma.gguf["mmproj"], asr.gguf["file"]):
        (tmp_path / "llm" / name).write_bytes(b"x")
    preset = tmp_path / "models.ini"
    before = "version = 1\n\n[qwen4-35b-a3b-abliterated]\nmodel = mine.gguf\ntemp = 0.123\n"
    preset.write_text(before, encoding="utf-8")
    argv = ["preset-add", "--out", str(preset), "--ids", f"{gemma.id},{asr.id}", "--models-dir", str(tmp_path)]
    host_models.main(argv)
    assert "mmproj" in json.loads(capsys.readouterr().out)[1]["skipped"]["reason"]  # deaf without its mmproj
    (tmp_path / "llm" / asr.gguf["mmproj"]).write_bytes(b"x")
    host_models.main(argv)
    assert [s.get("role") for s in json.loads(capsys.readouterr().out)] == [None, "audio"]
    text = preset.read_text(encoding="utf-8")
    assert text.startswith(before)
    host_models.main(argv)
    assert preset.read_text(encoding="utf-8") == text  # again: the same file
    from furry_agent.mlx_router import read_preset

    sections = {s.id: s.settings for s in read_preset(preset)}
    assert list(sections) == ["qwen4-35b-a3b-abliterated", gemma.id, asr.id]
    assert sections[asr.id]["mmproj"].endswith(asr.gguf["mmproj"]) and sections[asr.id]["n-gpu-layers"] == "99"
    assert not [x for x in host_models.preset_check(preset) if gemma.id in x or asr.id in x]
    with pytest.raises(SystemExit):
        host_models.main([*argv[:4], "mac-bonsai-2.5-27b-openai"])
