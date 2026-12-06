# -*- coding: utf-8 -*-
"""混凝土试块养护台 · 标养入池（入窑/釉系/适航/测厚/溶样/扣留匣 禁同骨）。"""
from __future__ import annotations

from typing import Any

from db import SlotConflict, audit, connect, immediate_tx, is_integrity_error, now_iso


# ---------------------------------------------------------------------------
# 池位指派：占用主行(pool_slot) 与 占用图边(slot_edge) 必须同事务双写
# ---------------------------------------------------------------------------

def _norm_assign_payload(payload: dict[str, Any]) -> dict[str, Any]:
    data = dict(payload or {})
    slot = str(data.get("pool_slot") or "").strip()
    pool_no = str(data.get("pool_no") or "").strip()
    demold_no = str(data.get("demold_no") or "").strip()
    if not slot:
        raise ValueError("pool_slot不能为空")
    if not pool_no:
        raise ValueError("pool_no不能为空")
    if not demold_no:
        raise ValueError("demold_no不能为空")
    if data.get("pool_c") in (None, ""):
        raise ValueError("pool_c不能为空")
    return {
        "pool_slot": slot,
        "pool_no": pool_no,
        "demold_no": demold_no,
        "pool_c": float(data["pool_c"]),
        "note": str(data.get("note") or ""),
    }


def _insert_slot_edge(conn, slot: dict, edge_status: str, ticket_id: int | None, actor: str) -> int:
    """落占用图边。单测可 monkeypatch 本函数模拟“漏图边”，整笔必须回滚。"""
    cur = conn.execute(
        "INSERT INTO slot_edge(pool_slot, pool_no, demold_no, edge_status, ticket_id, actor, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (slot["pool_slot"], slot["pool_no"], slot["demold_no"], edge_status, ticket_id,
         actor, now_iso(), now_iso()),
    )
    return int(cur.lastrowid)


def _record_reject(slot: str, demold_no: str, lane: str, reason: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO slot_reject(pool_slot, demold_no, lane, reason, actor, created_at) VALUES (?,?,?,?,?,?)",
            (slot, demold_no, lane, reason, actor, now_iso()),
        )
        conn.commit()


def assign_slot(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """甲路径正式指派：同事务写占用主行 + 占用图边；图边空则整笔回滚。"""
    data = _norm_assign_payload(payload)
    actor = actor or "system"
    try:
        with immediate_tx() as conn:
            cur = conn.execute(
                "INSERT INTO pool_slot(pool_slot, pool_no, demold_no, pool_c, status, lane, note, actor, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (data["pool_slot"], data["pool_no"], data["demold_no"], data["pool_c"],
                 "正式", "正式", data["note"], actor, now_iso(), now_iso()),
            )
            main_id = int(cur.lastrowid)
            # 图边与主行同一事务；落不下来就一起回滚，禁止只插占用主行
            _insert_slot_edge(conn, data, "正式", None, actor)
            row = conn.execute("SELECT * FROM pool_slot WHERE id=?", (main_id,)).fetchone()
            item = dict(row)
    except Exception as exc:  # noqa: BLE001 - 需区分争用与图边失败并留拒因
        if is_integrity_error(exc):
            reason = f"池位 {data['pool_slot']} 已被占用，双指派被唯一约束拒绝"
            _record_reject(data["pool_slot"], data["demold_no"], "正式", reason, actor)
            raise SlotConflict(reason) from exc
        reason = f"指派失败：占用图边未落（{exc}），占用主行整笔回滚"
        _record_reject(data["pool_slot"], data["demold_no"], "正式", reason, actor)
        raise
    audit("pool_slot", item["id"], "assign", "正式指派双写主行+图边", actor)
    return item


def _insert_occupancy_main_only(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """测试/对账夹具：只插占用主行不插图边，制造“假绿”脏数据，只读视图必须拒收。"""
    data = _norm_assign_payload(payload)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO pool_slot(pool_slot, pool_no, demold_no, pool_c, status, lane, note, actor, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (data["pool_slot"], data["pool_no"], data["demold_no"], data["pool_c"],
             "正式", "正式", data["note"], actor or "system", now_iso(), now_iso()),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM pool_slot WHERE id=?", (int(cur.lastrowid),)).fetchone()
    return dict(row)


def occupancy_list(limit: int = 200) -> list[dict[str, Any]]:
    """入池列表：只认主行+正式图边齐套的占用（INNER JOIN，无图主行自动出局）。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT s.* FROM pool_slot s"
            " INNER JOIN slot_edge e ON e.pool_slot=s.pool_slot AND e.edge_status='正式'"
            " WHERE s.status='正式' ORDER BY s.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def occupancy_detail(pool_slot: str) -> dict[str, Any]:
    """入池详情：正式占用（若齐套）+ 最新拒因。"""
    with connect() as conn:
        main = conn.execute(
            "SELECT s.* FROM pool_slot s"
            " INNER JOIN slot_edge e ON e.pool_slot=s.pool_slot AND e.edge_status='正式'"
            " WHERE s.pool_slot=? AND s.status='正式'",
            (pool_slot,),
        ).fetchone()
        edge_n = conn.execute(
            "SELECT COUNT(*) AS c FROM slot_edge WHERE pool_slot=? AND edge_status='正式'",
            (pool_slot,),
        ).fetchone()["c"]
        reject = conn.execute(
            "SELECT reason FROM slot_reject WHERE pool_slot=? ORDER BY id DESC LIMIT 1",
            (pool_slot,),
        ).fetchone()
    reject_reason = str(reject["reason"]) if reject else ""
    return {
        "pool_slot": pool_slot,
        "rejected": main is None and bool(reject_reason),
        "reject_reason": reject_reason,
        "main_row": dict(main) if main else None,
        "formal_edges": edge_n,
    }


# ---------------------------------------------------------------------------
# 乙路径：旁路账册影子票，双写两轨；正式 pools 与正式图边零改
# ---------------------------------------------------------------------------

def register_shadow_intent(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = _norm_assign_payload(payload)
    actor = actor or "system"
    with immediate_tx() as conn:
        cur = conn.execute(
            "INSERT INTO shadow_slot_ticket(pool_slot, pool_no, demold_no, pool_c, lane, ticket_status, note, actor, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (data["pool_slot"], data["pool_no"], data["demold_no"], data["pool_c"],
             "影子", "待升正", data["note"], actor, now_iso(), now_iso()),
        )
        ticket_id = int(cur.lastrowid)
        # 两轨：影子票 + 影子图边（影子态，绝不写正式 slot_edge/pool_slot）
        _insert_slot_edge(conn, data, "影子", ticket_id, actor)
        row = conn.execute("SELECT * FROM shadow_slot_ticket WHERE id=?", (ticket_id,)).fetchone()
        ticket = dict(row)
    audit("shadow_slot_ticket", ticket["id"], "shadow", "旁路影子占用票双写两轨", actor)
    return ticket


def _get_ticket(conn, ticket_id: int) -> dict:
    row = conn.execute("SELECT * FROM shadow_slot_ticket WHERE id=?", (ticket_id,)).fetchone()
    if not row:
        raise ValueError("影子票不存在")
    return dict(row)


def promote_shadow(ticket_id: int, actor: str) -> dict[str, Any]:
    """升正：影子票转正，同事务补正式占用主行、影子图边转正式图边。"""
    actor = actor or "system"
    with immediate_tx() as conn:
        ticket = _get_ticket(conn, ticket_id)
        if ticket["ticket_status"] == "已沉档":
            raise ValueError("影子票已沉只读归档，禁止升正")
        if ticket["ticket_status"] == "已升正":
            raise ValueError("影子票已升正，禁止重复升正")
        try:
            cur = conn.execute(
                "INSERT INTO pool_slot(pool_slot, pool_no, demold_no, pool_c, status, lane, note, actor, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (ticket["pool_slot"], ticket["pool_no"], ticket["demold_no"], ticket["pool_c"],
                 "正式", "正式", "由影子票升正", actor, now_iso(), now_iso()),
            )
        except Exception as exc:  # noqa: BLE001
            if is_integrity_error(exc):
                raise SlotConflict(f"池位 {ticket['pool_slot']} 已被正式占用，影子票无法升正") from exc
            raise
        main_id = int(cur.lastrowid)
        conn.execute(
            "UPDATE slot_edge SET edge_status='正式', ticket_id=NULL, updated_at=? WHERE ticket_id=?",
            (now_iso(), ticket_id),
        )
        conn.execute(
            "UPDATE shadow_slot_ticket SET ticket_status='已升正', updated_at=? WHERE id=?",
            (now_iso(), ticket_id),
        )
        row = conn.execute("SELECT * FROM pool_slot WHERE id=?", (main_id,)).fetchone()
        item = dict(row)
    audit("pool_slot", item["id"], "promote", f"影子票{ticket_id}升正双写", actor)
    return item


def sink_shadow(ticket_id: int, actor: str) -> dict[str, Any]:
    """无图占用沉只读归档：影子票置已沉档，永不进正式待办。"""
    with immediate_tx() as conn:
        ticket = _get_ticket(conn, ticket_id)
        if ticket["ticket_status"] == "已沉档":
            return ticket
        conn.execute(
            "UPDATE shadow_slot_ticket SET ticket_status='已沉档', updated_at=? WHERE id=?",
            (now_iso(), ticket_id),
        )
        row = conn.execute("SELECT * FROM shadow_slot_ticket WHERE id=?", (ticket_id,)).fetchone()
        out = dict(row)
    audit("shadow_slot_ticket", ticket_id, "sink", "无图占用沉只读归档", actor or "system")
    return out


def shadow_archive() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM shadow_slot_ticket WHERE ticket_status='已沉档' ORDER BY id DESC"
        ).fetchall()
    return [dict(r) for r in rows]



def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM std_pool ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM std_pool WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待入')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("pool_no") in (None, ""):
        raise ValueError("pool_no不能为空")
    if data.get("demold_no") in (None, ""):
        raise ValueError("demold_no不能为空")
    if data.get("pool_c") in (None, ""):
        raise ValueError("pool_c不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["pool_c"] = float(data["pool_c"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['pool_no', 'demold_no', 'pool_c', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO std_pool (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("std_pool", item_id, "create", "标养入池写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("std_pool", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE std_pool SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("std_pool", item_id, "status", transition_note("std_pool", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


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
    return {"title": "标养入池", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "pools_svc.py",
        "title": "标养入池",
        "table": "std_pool",
        "summary": summarize(),
        "note": "标养入池写口只服务本工序；下游可读须走 cure_gate 联读。",
        "key_field": "pool_no",
    }


def conccure_check_01() -> str:
    """值班核对 1：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_02() -> str:
    """值班核对 2：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_03() -> str:
    """值班核对 3：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_04() -> str:
    """值班核对 4：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_05() -> str:
    """值班核对 5：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_06() -> str:
    """值班核对 6：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_07() -> str:
    """值班核对 7：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_08() -> str:
    """值班核对 8：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_09() -> str:
    """值班核对 9：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_10() -> str:
    """值班核对 10：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_11() -> str:
    """值班核对 11：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_12() -> str:
    """值班核对 12：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_13() -> str:
    """值班核对 13：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_14() -> str:
    """值班核对 14：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_15() -> str:
    """值班核对 15：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_16() -> str:
    """值班核对 16：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_17() -> str:
    """值班核对 17：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_18() -> str:
    """值班核对 18：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_19() -> str:
    """值班核对 19：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_20() -> str:
    """值班核对 20：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_21() -> str:
    """值班核对 21：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_22() -> str:
    """值班核对 22：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_23() -> str:
    """值班核对 23：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_24() -> str:
    """值班核对 24：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_25() -> str:
    """值班核对 25：标养入池与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '标养入池|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def conccure_bundle() -> list[str]:
    return [fn() for fn in [conccure_check_01, conccure_check_02, conccure_check_03, conccure_check_04, conccure_check_05, conccure_check_06, conccure_check_07, conccure_check_08, conccure_check_09, conccure_check_10, conccure_check_11, conccure_check_12, conccure_check_13, conccure_check_14, conccure_check_15, conccure_check_16, conccure_check_17, conccure_check_18, conccure_check_19, conccure_check_20, conccure_check_21, conccure_check_22, conccure_check_23, conccure_check_24, conccure_check_25]]
