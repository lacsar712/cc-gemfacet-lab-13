# -*- coding: utf-8 -*-
"""GF-F13-C · race_gf_outrev_13：双路回拽单轨。

复现口径：两名琢台长同一窗口对同一石号并发拽回「精琢中」，不加锁会互相覆盖、
双写成双份。本测并发两路回退：
- 终签石号：两路都必须被拒，0 成功；
- 未终签石号：至多 1 成功，另 1 被单轨拒，回退审计与成功次数对账一致。
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from db import ensure_db, recent_audit  # noqa: E402
from seed import seed_data  # noqa: E402
from services import facet_svc, mount_svc  # noqa: E402


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMFACET_DATA", str(tmp_path))
    ensure_db()
    seed_data()
    return tmp_path


def _facet_row(stone_no: str, facet_no: str | None = None) -> dict:
    for r in facet_svc.list_items(500):
        if r["stone_no"] == stone_no and (facet_no is None or r["facet_no"] == facet_no):
            return r
    raise AssertionError(f"未找到 {stone_no}/{facet_no} 的精琢记录")


def _facet_rollback_audit_count() -> int:
    return sum(
        1
        for a in recent_audit(300)
        if a["entity"] == "facet_cut" and a["action"] == "rollback"
    )


def _race_rollback(facet_id: int, actors: tuple[str, ...]) -> list[str]:
    barrier = threading.Barrier(len(actors))
    results: list[str] = []
    guard = threading.Lock()

    def worker(actor: str) -> None:
        barrier.wait(timeout=10)
        try:
            facet_svc.rollback_to_cutting(facet_id, actor)
            outcome = "ok"
        except ValueError:
            outcome = "reject"
        with guard:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(a,)) for a in actors]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert not any(t.is_alive() for t in threads), "并发回退线程未收敛"
    return results


def test_c_final_seal_two_way_rollback_both_rejected(lab):
    stone_no = "ST-紫晶07"  # MT-01 已出证
    assert mount_svc.is_final_sealed(stone_no)
    facet = _facet_row(stone_no)
    before_audit = _facet_rollback_audit_count()

    results = _race_rollback(int(facet["id"]), ("琢台长甲", "琢台长乙"))

    assert results.count("ok") == 0, "终签石号两端并发回拽不得双成"
    assert results.count("reject") == 2
    assert _facet_row(stone_no)["status"] == "精琢齐"
    assert _facet_rollback_audit_count() == before_audit, "失败回退不得落回退审计行"
    assert mount_svc.is_final_sealed(stone_no)
    assert mount_svc.seal_snapshot_of(stone_no) is not None


def test_c_unsealed_two_way_rollback_single_track(lab):
    # 未终签石号：可回退，但同窗只许单轨
    stone_no = "ST-碧玺21"
    assert not mount_svc.is_final_sealed(stone_no)
    created = facet_svc.create_item(
        {
            "facet_no": "FC-RACE-13",
            "stone_no": stone_no,
            "face_count": 56,
            "status": "精琢齐",
        },
        "seed",
    )
    facet_id = int(created["id"])
    before_audit = _facet_rollback_audit_count()

    results = _race_rollback(facet_id, ("琢台长甲", "琢台长乙"))

    assert results.count("ok") == 1, "同窗回退须单轨，不得叠双份"
    assert results.count("reject") == 1
    assert _facet_row(stone_no, "FC-RACE-13")["status"] == "精琢中"
    # 同事务双写对账：成功一次只落一条回退审计
    assert _facet_rollback_audit_count() == before_audit + 1
    assert len(facet_svc.list_items(500)) >= 1
