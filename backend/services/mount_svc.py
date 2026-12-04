# -*- coding: utf-8 -*-
"""宝石切磨鉴证台 · 镶托出证（宝石切磨主链，非渥堆/轧染/矿样同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, audit_on, connect, now_iso, transaction

import json

SEALED_STATUS = "已出证"
SNAPSHOT_BACKFILL_NOTE = "终签刻入鉴证快照表；拒刷回写，回退贴改读终态集合。"


def _latest_row(conn, table: str, stone_no: str) -> dict[str, Any] | None:
    r = conn.execute(
        f"SELECT * FROM {table} WHERE stone_no=? ORDER BY id DESC LIMIT 1",
        (stone_no,),
    ).fetchone()
    return dict(r) if r else None


def seal_snapshot_of(stone_no: str) -> dict[str, Any] | None:
    """读已出证终签快照（写一次，拒刷回写）。"""
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM seal_snapshot WHERE stone_no=? ORDER BY id DESC LIMIT 1",
            (stone_no,),
        ).fetchone()
        if r:
            return dict(r)
        mount = _latest_row(conn, "mount_issue", stone_no)
        if not mount or mount.get("status") != SEALED_STATUS:
            return None
        # 老库补刻：已出证但尚无快照时，读当前终态刻一次；此后只读不改。
        facet = _latest_row(conn, "facet_cut", stone_no)
        seal_snapshot(mount, facet, actor=str(mount.get("actor") or "system"))
        r = conn.execute(
            "SELECT * FROM seal_snapshot WHERE stone_no=? ORDER BY id DESC LIMIT 1",
            (stone_no,),
        ).fetchone()
    return dict(r) if r else None


def is_final_sealed(stone_no: str) -> bool:
    """终签判定：鉴证快照已刻，或最新镶托已出证。"""
    if seal_snapshot_of(stone_no):
        return True
    with connect() as conn:
        mount = _latest_row(conn, "mount_issue", stone_no)
    return bool(mount and mount.get("status") == SEALED_STATUS)


def seal_snapshot(mount: dict[str, Any], facet: dict[str, Any] | None, actor: str) -> dict[str, Any]:
    """刻终签快照；同一石号只刻一次，重复调用拒绝刷新回写。"""
    stone_no = str(mount["stone_no"])
    with transaction() as conn:
        existing = conn.execute(
            "SELECT * FROM seal_snapshot WHERE stone_no=?", (stone_no,)
        ).fetchone()
        if existing:
            return dict(existing)
        snap = {
            "stone_no": stone_no,
            "mount": mount,
            "facet": facet,
            "note": SNAPSHOT_BACKFILL_NOTE,
        }
        conn.execute(
            "INSERT INTO seal_snapshot(stone_no, mount_no, mount_id, mount_style, facet_no,"
            " facet_id, facet_status, status, snapshot_json, locked_at, locked_by)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                stone_no,
                str(mount.get("mount_no") or ""),
                mount.get("id"),
                mount.get("mount_style") or "",
                (facet or {}).get("facet_no"),
                (facet or {}).get("id"),
                str((facet or {}).get("status") or "精琢齐"),
                SEALED_STATUS,
                json.dumps(snap, ensure_ascii=False),
                now_iso(),
                actor or "system",
            ),
        )
        audit_on(conn, "seal_snapshot", mount.get("id"), "seal",
                 "已出证终签刻入鉴证快照表", actor or "system")
        cur = conn.execute(
            "SELECT * FROM seal_snapshot WHERE stone_no=? ORDER BY id DESC LIMIT 1",
            (stone_no,),
        ).fetchone()
    return dict(cur)


def _decorate(row: dict[str, Any], sealed_stones: dict[str, dict[str, Any]]) -> dict[str, Any]:
    item = dict(row)
    snap = sealed_stones.get(str(item.get("stone_no")))
    item["final_locked"] = bool(snap)
    if snap:
        item["seal_snapshot_id"] = snap.get("id")
        item["seal_facet_status"] = snap.get("facet_status")
    return item


def _sealed_map(stone_nos: set[str]) -> dict[str, dict[str, Any]]:
    if not stone_nos:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for stone_no in stone_nos:
        snap = seal_snapshot_of(stone_no)
        if snap:
            out[stone_no] = snap
    return out


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM mount_issue ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    items = [dict(r) for r in rows]
    sealed = _sealed_map({str(i.get("stone_no")) for i in items})
    return [_decorate(i, sealed) for i in items]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM mount_issue WHERE id=?", (item_id,)).fetchone()
    if not r:
        return None
    item = dict(r)
    snap = seal_snapshot_of(str(item.get("stone_no")))
    return _decorate(item, {str(item.get("stone_no")): snap} if snap else {})


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '草稿出证')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("mount_no") in (None, ""):
        raise ValueError("mount_no不能为空")
    if data.get("stone_no") in (None, ""):
        raise ValueError("stone_no不能为空")
    if data.get("mount_style") in (None, ""):
        raise ValueError("mount_style不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")


    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['mount_no', 'stone_no', 'mount_style', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['mount_no', 'stone_no', 'mount_style', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO mount_issue (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("mount_issue", item_id, "create", "镶托出证写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("mount_issue", status)
    with transaction() as conn:
        r = conn.execute("SELECT * FROM mount_issue WHERE id=?", (item_id,)).fetchone()
        if not r:
            raise ValueError("记录不存在")
        old = dict(r)
        stone_no = str(old.get("stone_no"))
        sealed = conn.execute(
            "SELECT * FROM seal_snapshot WHERE stone_no=?", (stone_no,)
        ).fetchone()
        if sealed and str(sealed["status"]) == SEALED_STATUS:
            # 终签快照只读：拒刷回写，也禁把已出证改回草稿。
            raise ValueError("已出证终签快照锁定，拒刷回写；须走作废单证而非改写终签")
        conn.execute(
            "UPDATE mount_issue SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        audit_on(conn, "mount_issue", item_id, "status",
                 transition_note("mount_issue", str(old.get("status")), status), actor)
        if status == SEALED_STATUS:
            facet = conn.execute(
                "SELECT * FROM facet_cut WHERE stone_no=? ORDER BY id DESC LIMIT 1",
                (stone_no,),
            ).fetchone()
            snap = {
                "stone_no": stone_no,
                "mount": {**old, "status": status},
                "facet": dict(facet) if facet else None,
                "note": SNAPSHOT_BACKFILL_NOTE,
            }
            conn.execute(
                "INSERT INTO seal_snapshot(stone_no, mount_no, mount_id, mount_style,"
                " facet_no, facet_id, facet_status, status, snapshot_json, locked_at, locked_by)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    stone_no,
                    str(old.get("mount_no") or ""),
                    item_id,
                    old.get("mount_style") or "",
                    (dict(facet) if facet else {}).get("facet_no"),
                    (dict(facet) if facet else {}).get("id"),
                    str((dict(facet) if facet else {}).get("status") or "精琢齐"),
                    SEALED_STATUS,
                    json.dumps(snap, ensure_ascii=False),
                    now_iso(),
                    actor or "system",
                ),
            )
            audit_on(conn, "seal_snapshot", item_id, "seal",
                     "已出证终签刻入鉴证快照表", actor or "system")
        new_row = conn.execute("SELECT * FROM mount_issue WHERE id=?", (item_id,)).fetchone()
    item = dict(new_row)
    snap = seal_snapshot_of(str(item.get("stone_no")))
    return _decorate(item, {str(item.get("stone_no")): snap} if snap else {})


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "镶托出证", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "mount_svc.py",
        "title": "镶托出证",
        "table": "mount_issue",
        "summary": summarize(),
        "note": "镶托出证写口只服务本工序；下游可读须走 gem_gate 联读。",
    }


def stone_snapshot(stone_no: str) -> dict[str, Any]:
    with connect() as conn:
        stone = conn.execute("SELECT * FROM stone_intake WHERE stone_no=? ORDER BY id DESC LIMIT 1", (stone_no,)).fetchone()
        plan = conn.execute("SELECT * FROM cut_plan WHERE stone_no=? ORDER BY id DESC LIMIT 1", (stone_no,)).fetchone()
        rough = conn.execute("SELECT * FROM rough_grind WHERE stone_no=? ORDER BY id DESC LIMIT 1", (stone_no,)).fetchone()
        facet = conn.execute("SELECT * FROM facet_cut WHERE stone_no=? ORDER BY id DESC LIMIT 1", (stone_no,)).fetchone()
        clarity = conn.execute("SELECT * FROM clarity_grade WHERE stone_no=? ORDER BY id DESC LIMIT 1", (stone_no,)).fetchone()
        carat = conn.execute("SELECT * FROM carat_weigh WHERE stone_no=? ORDER BY id DESC LIMIT 1", (stone_no,)).fetchone()
        mount = conn.execute("SELECT * FROM mount_issue WHERE stone_no=? ORDER BY id DESC LIMIT 1", (stone_no,)).fetchone()
        cert = conn.execute("SELECT * FROM cert_seal WHERE stone_no=? ORDER BY id DESC LIMIT 1", (stone_no,)).fetchone()
    return {
        "stone_no": stone_no,
        "stone": dict(stone) if stone else None,
        "plan": dict(plan) if plan else None,
        "rough": dict(rough) if rough else None,
        "facet": dict(facet) if facet else None,
        "clarity": dict(clarity) if clarity else None,
        "carat": dict(carat) if carat else None,
        "mount": dict(mount) if mount else None,
        "cert": dict(cert) if cert else None,
    }


def gem_check_01() -> str:
    """鉴证台值班核对 1：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_02() -> str:
    """鉴证台值班核对 2：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_03() -> str:
    """鉴证台值班核对 3：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_04() -> str:
    """鉴证台值班核对 4：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_05() -> str:
    """鉴证台值班核对 5：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_06() -> str:
    """鉴证台值班核对 6：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_07() -> str:
    """鉴证台值班核对 7：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_08() -> str:
    """鉴证台值班核对 8：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_09() -> str:
    """鉴证台值班核对 9：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_10() -> str:
    """鉴证台值班核对 10：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_11() -> str:
    """鉴证台值班核对 11：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_12() -> str:
    """鉴证台值班核对 12：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_13() -> str:
    """鉴证台值班核对 13：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_14() -> str:
    """鉴证台值班核对 14：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_15() -> str:
    """鉴证台值班核对 15：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def gem_check_16() -> str:
    """鉴证台值班核对 16：镶托出证与邻工序对照。"""
    s = summarize()
    return '镶托出证核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def gem_bundle() -> list[str]:
    return [fn() for fn in [gem_check_01, gem_check_02, gem_check_03, gem_check_04, gem_check_05, gem_check_06, gem_check_07, gem_check_08, gem_check_09, gem_check_10, gem_check_11, gem_check_12, gem_check_13, gem_check_14, gem_check_15, gem_check_16]]
