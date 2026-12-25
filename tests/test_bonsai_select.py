import json
from pathlib import Path

import pytest

from furry_agent.bonsai_select import Catalog, Rank, SelectionError, available_models, free_memory_mb, select_model

ROOT = Path(__file__).resolve().parent.parent
CATALOG = Catalog.load(ROOT / "config" / "search_models.json")
ALL = {m: Path(f"/models/{s.file}") for m, s in CATALOG.models.items()}


def test_catalog_has_the_models_and_user_roles():
    assert set(CATALOG.models) == {
        "bonsai-2-9b-abliterated", "bonsai-2-9b-pq2-abliterated",
        "bonsai-2-4b-abliterated", "bonsai-2-2b-abliterated",
        "bonsai-8b", "ternary-8b", "bonsai-4b", "bonsai-2.5-27b", "bonsai-2.5-27b-abliterated",
        "qwen3.5-4b-heretic", "qwen3-1.7b-heretic", "qwen3-0.6b-heretic",
        "gemma-4-e4b-heretic", "gemma-4-e2b-heretic",
    }
    assert CATALOG.tasks["synthesize"][0] == "bonsai-2.5-27b-abliterated"
    assert CATALOG.tasks["critique"][0] == "bonsai-2-9b-abliterated"
    assert CATALOG.tasks["worker"][0] == "bonsai-2-9b-abliterated"
    assert "ternary-8b" in CATALOG.tasks["worker"]
    assert CATALOG.tasks["route"][0] == "bonsai-2-4b-abliterated"
    assert CATALOG.tasks["filter"][0] == "bonsai-2-4b-abliterated"
    # 1-bit Bonsai-8B and Qwen3-0.6B are only fallbacks.
    assert CATALOG.tasks["worker"].index("bonsai-8b") > CATALOG.tasks["worker"].index("qwen3.5-4b-heretic")
    assert CATALOG.tasks["route"][-1] == "qwen3-0.6b-heretic"
    assert CATALOG.models["bonsai-2.5-27b-abliterated"].file == "Ternary-Bonsai-2.5-27B-Uncensored-PTQ1_0.gguf"
    assert CATALOG.models["bonsai-2-9b-abliterated"].lora is not None
    assert CATALOG.models["bonsai-2-9b-abliterated"].lora.file == "Ternary-Bonsai-2-9B-Uncensored-LoRA.gguf"
    assert CATALOG.models["bonsai-2-4b-abliterated"].lora is not None
    assert CATALOG.models["bonsai-2-2b-abliterated"].lora is not None
    for gid in ("gemma-4-e4b-heretic", "gemma-4-e2b-heretic"):
        spec = CATALOG.models[gid]
        assert spec.engine == "llamacpp-upstream"
        assert spec.text_only is True
        assert spec.params == {"temp": 1.0, "top-p": 0.95, "top-k": 64}
    assert CATALOG.models["gemma-4-e4b-heretic"].subdir == "llm"
    for task in ("route", "filter", "worker"):
        assert CATALOG.tasks[task].index("gemma-4-e2b-heretic") < CATALOG.tasks[task].index("gemma-4-e4b-heretic")
    assert CATALOG.tasks["critique"].index("gemma-4-e4b-heretic") < CATALOG.tasks["critique"].index("gemma-4-e2b-heretic")


def test_large_model_never_chosen_while_leader_resident():
    rank = Rank()
    sel = select_model("synthesize", CATALOG, rank, ALL, 20000, leader_resident=True, reserve_mb=0)
    assert not sel.model.large
    assert "27B（llama.cpp）" in sel.skipped["bonsai-2.5-27b-abliterated"]
    sel = select_model("synthesize", CATALOG, rank, ALL, 20000, leader_resident=False, reserve_mb=0)
    assert sel.model.id == "bonsai-2.5-27b-abliterated"


def test_comfy_resident_also_excludes_large():
    sel = select_model("synthesize", CATALOG, Rank(), ALL, 20000, leader_resident=False, comfy_resident=True,
                       reserve_mb=0)
    assert not sel.model.large


def test_width_is_bounded_by_memory_and_falls_back_to_smaller_model():
    mem = CATALOG.models["bonsai-2-9b-abliterated"].mem_mb
    sel = select_model("worker", CATALOG, Rank(), ALL, 3072 + 2 * mem + 10, leader_resident=False, max_width=3)
    assert sel.model.id == "bonsai-2-9b-abliterated" and sel.width == 2
    assert sel.lora_path == Path("/models/Ternary-Bonsai-2-9B-Uncensored-LoRA.gguf")
    assert sel.lora_scale == 1.0
    # Not even one 9B fits: the next candidate that fits is used.
    small = CATALOG.models["qwen3-1.7b-heretic"].mem_mb
    sel = select_model("worker", CATALOG, Rank(), ALL, 3072 + small + 1, leader_resident=False, max_width=3)
    assert sel.model.id == "qwen3-1.7b-heretic" and sel.width == 1
    assert sel.lora_path is None
    with pytest.raises(SelectionError, match="メモリ不足"):
        select_model("worker", CATALOG, Rank(), ALL, 3000, leader_resident=False)


def test_missing_files_and_failed_probe_are_skipped(tmp_path):
    available = {k: v for k, v in ALL.items() if k not in {
        "bonsai-2-9b-abliterated", "bonsai-2-9b-pq2-abliterated", "bonsai-2-4b-abliterated", "ternary-8b"}}
    rank_file = tmp_path / "rank.json"
    rank_file.write_text(json.dumps({"models": {"qwen3.5-4b-heretic": {"tasks": {"worker": False}},
                                                "bonsai-8b": {"tasks": {"worker": True}, "mem_mb": 1500}}}),
                         encoding="utf-8")
    sel = select_model("worker", CATALOG, Rank.load(rank_file), available, 30000, leader_resident=False)
    assert sel.model.id == "bonsai-8b" and sel.mem_mb == 1500
    assert sel.skipped["ternary-8b"] == "重みファイルがありません"
    assert sel.skipped["qwen3.5-4b-heretic"] == "検証に通っていません"


def test_catalog_order_wins_over_an_old_rank_file(tmp_path):
    """A rank file probed before the catalog changed carries the old order; only pass/fail and sizes count."""
    rank_file = tmp_path / "rank.json"
    rank_file.write_text(json.dumps({"order": {"worker": ["qwen3.5-4b-heretic", "ternary-8b"]},
                                     "models": {m: {"tasks": {"worker": True}} for m in CATALOG.models}}),
                         encoding="utf-8")
    rank = Rank.load(rank_file)
    assert select_model("worker", CATALOG, rank, ALL, 30000, leader_resident=False).model.id == \
        CATALOG.tasks["worker"][0] == "bonsai-2-9b-abliterated"


def test_override_is_refused_instead_of_silently_switching():
    with pytest.raises(SelectionError, match="メモリ不足"):
        select_model("worker", CATALOG, Rank(), ALL, 3500, leader_resident=False, override="ternary-8b")
    with pytest.raises(SelectionError, match="config/search_models.json"):
        select_model("worker", CATALOG, Rank(), ALL, 30000, leader_resident=False, override="nope")


def test_exclude_after_failed_start():
    sel = select_model("synthesize", CATALOG, Rank(), ALL, 30000, leader_resident=False,
                       exclude=("bonsai-2.5-27b-abliterated",))
    assert sel.model.id == "bonsai-2.5-27b"


def test_available_models_checks_size(tmp_path):
    spec = CATALOG.models["bonsai-4b"]
    (tmp_path / spec.file).write_bytes(b"x" * 10)  # partial download
    assert available_models(CATALOG, tmp_path) == {}


def test_available_models_requires_lora_file_when_configured(tmp_path):
    from furry_agent.bonsai_select import LoraSpec, ModelSpec

    spec = ModelSpec("b9", "B9", "b9.gguf", 5, 3000, "small", lora=LoraSpec("b9-lora.gguf", 3, scale=1.0))
    cat = Catalog({"b9": spec}, {"worker": ["b9"]})
    (tmp_path / "b9.gguf").write_bytes(b"12345")
    assert available_models(cat, tmp_path) == {}  # missing LoRA
    (tmp_path / "b9-lora.gguf").write_bytes(b"12")  # partial LoRA
    assert available_models(cat, tmp_path) == {}
    (tmp_path / "b9-lora.gguf").write_bytes(b"123")
    assert available_models(cat, tmp_path) == {"b9": tmp_path / "b9.gguf"}


def test_free_memory_is_positive():
    assert free_memory_mb() > 0


def test_unprobed_models_are_allowed_failed_ones_are_not(tmp_path):
    rank_file = tmp_path / "rank.json"
    rank_file.write_text(json.dumps({"models": {"ternary-8b": {"tasks": {"worker": False}}, "bonsai-8b": {"tool_ok": False}}}),
                         encoding="utf-8")
    rank = Rank.load(rank_file)
    assert not rank.passed("ternary-8b", "worker") and not rank.passed("bonsai-8b", "worker")
    assert rank.passed("qwen3.5-4b-heretic", "worker")


def test_macos_free_memory_from_vm_stat():
    from furry_agent.bonsai_select import parse_vm_stat

    out = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
           "Pages free:                               65536.\nPages active:                             1000.\n"
           "Pages inactive:                           65536.\nPages speculative:                        0.\n"
           "Pages purgeable:                          0.\n")
    assert parse_vm_stat(out) == 2048
