# -*- coding: utf-8 -*-
"""乙路径：指派意图先进旁路账册，双写两轨影子占用票；正式 pools 与图边零改。

升正后同条件改读占用图集合；无图占用沉只读归档，fields 不得把它刷成可升正的假绿。
"""
import pytest


def _intent(pools_svc, slot="S-B1", demold="DEMO-B1"):
    return pools_svc.register_shadow_intent(
        {"pool_slot": slot, "pool_no": "POOL-03", "demold_no": demold, "pool_c": 21.0},
        "dispatcher",
    )


def test_shadow_intent_double_writes_two_tracks_touches_nothing_official(fresh_db):
    from db import connect
    from services import pools_svc

    ticket = _intent(pools_svc)
    assert ticket["lane"] == "影子"
    assert ticket["ticket_status"] == "待升正"

    with connect() as conn:
        # 两轨：影子票主账 + 影子图边（影子态，绝不写正式 slot_edge）
        n_ticket = conn.execute(
            "SELECT COUNT(*) AS c FROM shadow_slot_ticket WHERE pool_slot=? AND lane='影子'",
            ("S-B1",),
        ).fetchone()["c"]
        n_shadow_edge = conn.execute(
            "SELECT COUNT(*) AS c FROM slot_edge WHERE pool_slot=? AND edge_status='影子'",
            ("S-B1",),
        ).fetchone()["c"]
        n_official_main = conn.execute(
            "SELECT COUNT(*) AS c FROM pool_slot WHERE pool_slot=?", ("S-B1",)
        ).fetchone()["c"]
        n_official_edge = conn.execute(
            "SELECT COUNT(*) AS c FROM slot_edge WHERE pool_slot=? AND edge_status='正式'",
            ("S-B1",),
        ).fetchone()["c"]
    assert n_ticket == 1
    assert n_shadow_edge == 1
    # 正式 pools 与图边零改
    assert n_official_main == 0
    assert n_official_edge == 0


def test_fields_must_not_promote_edge_less_shadow_as_green(fresh_db):
    """失败测乙：fields 把无图占用刷成可升正假绿——必须拒绝。"""
    from services import pools_svc, fields_svc

    ticket = _intent(pools_svc, slot="S-B2", demold="DEMO-B2")
    # 影子票尚无正式图边
    assert fields_svc.is_promotable(ticket["id"]) is False

    # 试图绕过升正门闩直接刷 fields，必须因“无正式占用图边”被拒
    with pytest.raises(ValueError) as ei:
        fields_svc.create_item(
            {"field_no": "FIEL-X", "pool_no": "POOL-03", "site_c": 20.0,
             "status": "未齐", "pool_slot": "S-B2"},
            "dispatcher",
        )
    assert "图边" in str(ei.value)


def test_promotion_writes_official_pair_and_fields_reads_graph_set(fresh_db):
    """升正后：正式主行+正式图边齐套，同条件改读占用图集合。"""
    from db import connect
    from services import pools_svc, fields_svc

    ticket = _intent(pools_svc, slot="S-B3", demold="DEMO-B3")
    assert fields_svc.is_promotable(ticket["id"]) is False

    promoted = pools_svc.promote_shadow(ticket["id"], "dispatcher")
    assert promoted["status"] == "正式"

    with connect() as conn:
        n_main = conn.execute(
            "SELECT COUNT(*) AS c FROM pool_slot WHERE pool_slot=? AND status='正式'",
            ("S-B3",),
        ).fetchone()["c"]
        n_edge = conn.execute(
            "SELECT COUNT(*) AS c FROM slot_edge WHERE pool_slot=? AND edge_status='正式'",
            ("S-B3",),
        ).fetchone()["c"]
        ticket_state = conn.execute(
            "SELECT ticket_status FROM shadow_slot_ticket WHERE id=?", (ticket["id"],)
        ).fetchone()["ticket_status"]
    assert n_main == 1 and n_edge == 1
    assert ticket_state == "已升正"

    # 升正后同条件读占用图集合，能读到该池位
    todo = fields_svc.pending_todo()
    assert any(r["pool_slot"] == "S-B3" for r in todo)
    assert fields_svc.is_promotable(ticket["id"]) is True


def test_edge_less_occupancy_sinks_to_readonly_archive(fresh_db):
    """无图占用沉只读归档：归档票不得再被升正，也不进正式待办。"""
    from services import pools_svc, fields_svc

    ticket = _intent(pools_svc, slot="S-B4", demold="DEMO-B4")
    pools_svc.sink_shadow(ticket["id"], "dispatcher")

    with pytest.raises(ValueError):
        pools_svc.promote_shadow(ticket["id"], "dispatcher")

    archived = pools_svc.shadow_archive()
    assert any(r["pool_slot"] == "S-B4" and r["ticket_status"] == "已沉档" for r in archived)

    todo_slots = {r["pool_slot"] for r in fields_svc.pending_todo()}
    assert "S-B4" not in todo_slots
    assert fields_svc.is_promotable(ticket["id"]) is False
