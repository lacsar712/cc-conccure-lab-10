# -*- coding: utf-8 -*-
"""联读门闩 · 混凝土试块养护台。"""
from __future__ import annotations
from typing import Any
from db import connect


def occupancy_badge(pool_slot: str) -> dict[str, Any]:
    """占用徽：图边未落则不亮。只认正式图边。"""
    with connect() as conn:
        n_edge = conn.execute(
            "SELECT COUNT(*) AS c FROM slot_edge WHERE pool_slot=? AND edge_status='正式'",
            (pool_slot,),
        ).fetchone()["c"]
        n_main = conn.execute(
            "SELECT COUNT(*) AS c FROM pool_slot WHERE pool_slot=? AND status='正式'",
            (pool_slot,),
        ).fetchone()["c"]
    lit = n_edge > 0 and n_main > 0
    return {
        "pool_slot": pool_slot,
        "lit": lit,
        "detail": "主行+图边齐套，占用正式" if lit else "图边未落，占用不正式，徽不亮",
    }


def occupancy_board() -> dict[str, Any]:
    """占用图附页：只列主行+正式图边齐套的池位；无图脏主行不出现。"""
    with connect() as conn:
        edges = conn.execute(
            "SELECT e.pool_slot, e.pool_no, e.demold_no, e.edge_status, e.actor, e.created_at"
            " FROM slot_edge e"
            " INNER JOIN pool_slot s ON s.pool_slot=e.pool_slot AND s.status='正式'"
            " WHERE e.edge_status='正式' ORDER BY e.id DESC"
        ).fetchall()
        shadows = conn.execute(
            "SELECT pool_slot, pool_no, demold_no, ticket_status FROM shadow_slot_ticket"
            " ORDER BY id DESC"
        ).fetchall()
    return {
        "title": "占用图附页",
        "edges": [dict(r) for r in edges],
        "shadow_tickets": [dict(r) for r in shadows],
    }


def reconcile() -> dict[str, Any]:
    """占用图边跨表双写联查账实对账：主行与正式图边必须一一对应。"""
    with connect() as conn:
        main_rows = conn.execute(
            "SELECT pool_slot FROM pool_slot WHERE status='正式'"
        ).fetchall()
        edges = conn.execute(
            "SELECT pool_slot FROM slot_edge WHERE edge_status='正式'"
        ).fetchall()
    main_slots = [r["pool_slot"] for r in main_rows]
    edge_slots = [r["pool_slot"] for r in edges]
    edge_set = set(edge_slots)
    main_set = set(main_slots)
    orphan_main = sorted(main_set - edge_set)   # 只插主行、图边空的假绿
    orphan_edge = sorted(edge_set - main_set)   # 有图边无主行
    return {
        "main_rows": len(main_slots),
        "edges": len(edge_slots),
        "orphan_main": orphan_main,
        "orphan_edge": orphan_edge,
        "balanced": not orphan_main and not orphan_edge,
    }


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
        "casts": conn.execute("SELECT * FROM cast_batch ORDER BY id DESC LIMIT 8").fetchall(),
        "demolds": conn.execute("SELECT * FROM demold_mark ORDER BY id DESC LIMIT 8").fetchall(),
        "pools": conn.execute("SELECT * FROM std_pool ORDER BY id DESC LIMIT 8").fetchall(),
        "fields": conn.execute("SELECT * FROM field_cure ORDER BY id DESC LIMIT 8").fetchall(),
        "breaks": conn.execute("SELECT * FROM break_test ORDER BY id DESC LIMIT 8").fetchall(),
        "grades": conn.execute("SELECT * FROM strength_grade ORDER BY id DESC LIMIT 8").fetchall(),
        "ages": conn.execute("SELECT * FROM age_ledger ORDER BY id DESC LIMIT 8").fetchall(),
        "reports": conn.execute("SELECT * FROM report_issue ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    from services.rules import rules_bundle
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "readiness": {
            "summary_zh": "联读齐套概览（基线占位，功能题再钉门闩）",
            "checks": checks,
        },
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '混凝土试块养护台', "triage": t, "chain": '试块浇筑 → 拆模编号 → 标养入池 → 同条件养护 → 抗压破型 → 强度评定 → 龄期台账 → 报告签发', "rules": rules_bundle()}
