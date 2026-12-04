# -*- coding: utf-8 -*-
"""GF-F13-B · 齐套灯不得把终签涂成「可回琢绿」。

复现口径：回拽齐套灯只看 latest facet status / 缺终态集合，已出证石号被涂成
可回退（绿）灯。本测要求 gem_gate 旁证读终态集合：终签石号恒锁定红，齐套灯
facet_ok 仍真、阻断队列不为「精琢未齐」假绿/假红，镶托详情页对出证态。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from db import ensure_db  # noqa: E402
from seed import seed_data  # noqa: E402
from services import facet_svc, gem_gate, mount_svc  # noqa: E402

ROLLBACK_REFUSAL = "已出证终签禁回退精琢中"


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMFACET_DATA", str(tmp_path))
    ensure_db()
    seed_data()
    return tmp_path


def _facet_id(stone_no: str) -> int:
    for r in facet_svc.list_items(500):
        if r["stone_no"] == stone_no:
            return int(r["id"])
    raise AssertionError(f"未找到原石 {stone_no} 的精琢记录")


def test_b_gate_lamp_stays_red_on_final_seal(lab):
    stone_no = "ST-紫晶07"  # MT-01 已出证
    assert mount_svc.is_final_sealed(stone_no)

    # 齐套/回退灯：终签石号必须是锁定红，不得为「可回琢绿」
    lock = gem_gate.facet_rollback_lock(stone_no)
    assert lock["locked"] is True
    assert lock["lamp"] == "red"
    assert ROLLBACK_REFUSAL in str(lock.get("reason") or "")

    snap = gem_gate.snapshot(stone_no)
    assert snap["flags"]["mount_ok"] is True
    assert snap["flags"]["facet_ok"] is True
    assert snap["flags"].get("facet_locked") is True
    # 终态集合读法：不得因被拽回琢中而冒出「精琢未齐」阻断
    assert snap["blockers"] == []

    # 镶托详情页对出证态
    mounts = [r for r in mount_svc.list_items(500) if r["stone_no"] == stone_no]
    assert mounts and all(r["status"] == "已出证" for r in mounts)
    assert mounts[0].get("final_locked") is True

    # 即便有人试拽回琢中，灯也不得翻绿
    with pytest.raises(ValueError):
        facet_svc.rollback_to_cutting(_facet_id(stone_no), "琢台长乙")

    after = gem_gate.facet_rollback_lock(stone_no)
    assert after["locked"] is True and after["lamp"] == "red"
    assert gem_gate.snapshot(stone_no)["flags"]["facet_ok"] is True
