# -*- coding: utf-8 -*-
"""GF-F13-A · MT-MOG-01：已出证终签禁回退精琢中（facet 写口/列表堆口径）。

复现口径：ST-紫晶07 的镶托 MT-01 已出证，精琢 FC-01 已齐；终签之后仍可把
facet 回拽到「精琢中」，琢面列表随之增加/口径与出证态对不上。本测锁住：
回退被拒、列表不涨、回退审计行不涨、终签仍已出证。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from db import ensure_db, recent_audit  # noqa: E402
from seed import seed_data  # noqa: E402
from services import facet_svc, mount_svc  # noqa: E402

# 拒绝原因必须能贴到精琢芯片上（用户可见文案）
ROLLBACK_REFUSAL = "已出证终签禁回退精琢中"


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMFACET_DATA", str(tmp_path))
    ensure_db()
    seed_data()
    return tmp_path


def _facet_row(stone_no: str) -> dict:
    rows = facet_svc.list_items(500)
    for r in rows:
        if r["stone_no"] == stone_no:
            return r
    raise AssertionError(f"未找到原石 {stone_no} 的精琢记录")


def _mount_row(stone_no: str) -> dict:
    for r in mount_svc.list_items(500):
        if r["stone_no"] == stone_no:
            return r
    raise AssertionError(f"未找到原石 {stone_no} 的镶托记录")


def _facet_rollback_audit_count() -> int:
    return sum(
        1
        for a in recent_audit(300)
        if a["entity"] == "facet_cut" and a["action"] == "rollback"
    )


def test_a_issued_final_seal_rejects_rollback(lab):
    stone_no = "ST-紫晶07"  # MT-01 已出证
    assert mount_svc.is_final_sealed(stone_no), "夹具前提：该原石应为终签已出证"

    facet = _facet_row(stone_no)
    assert facet["status"] == "精琢齐"
    facet_id = int(facet["id"])
    before_total = len(facet_svc.list_items(500))
    before_rollback_audit = _facet_rollback_audit_count()

    with pytest.raises(ValueError) as excinfo:
        facet_svc.rollback_to_cutting(facet_id, "琢台长甲")
    assert ROLLBACK_REFUSAL in str(excinfo.value)

    # 1) 仍为精琢齐，没写出精琢中
    after = facet_svc.get_item(facet_id)
    assert after is not None and after["status"] == "精琢齐"

    # 2) 琢面列表不涨
    assert len(facet_svc.list_items(500)) == before_total

    # 3) 精琢回退行不涨（回退审计同事务未落）
    assert _facet_rollback_audit_count() == before_rollback_audit

    # 4) 拒因贴在琢面列表的芯片字段上
    listed = _facet_row(stone_no)
    assert listed.get("rollback_locked") is True
    assert ROLLBACK_REFUSAL in str(listed.get("rollback_reason") or "")
    # 终态与琢中不并列：版面只出终态
    assert listed.get("display_status") == "精琢齐"

    # 5) 镶托终签仍已出证，快照锁定未被刷写
    mount = _mount_row(stone_no)
    assert mount["status"] == "已出证"
    assert mount.get("final_locked") is True
    assert mount_svc.is_final_sealed(stone_no)
    assert mount_svc.seal_snapshot_of(stone_no) is not None
