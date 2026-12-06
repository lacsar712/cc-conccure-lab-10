# -*- coding: utf-8 -*-
"""甲路径：指派写口必须同事务写占用主行(pool_slot)与占用图边(slot_edge)。

红灯刻画：夹具指派漏图边——主行在而图边空；图边写入失败必须整笔回滚；
入池列表/占用图附页/同条件待办三处都只认“主行+图边”齐套的正式占用。
"""
import pytest


def _assign(pools_svc, slot="S-A1", demold="DEMO-ASSIGN-1"):
    return pools_svc.assign_slot(
        {"pool_slot": slot, "pool_no": "POOL-03", "demold_no": demold, "pool_c": 20.0},
        "dispatcher",
    )


def test_assign_writes_occupancy_main_row_and_graph_edge_in_one_tx(fresh_db):
    from db import connect
    from services import pools_svc

    item = _assign(pools_svc)
    assert item["status"] == "正式"
    assert item["pool_slot"] == "S-A1"

    with connect() as conn:
        n_main = conn.execute(
            "SELECT COUNT(*) AS c FROM pool_slot WHERE pool_slot=? AND status='正式'",
            ("S-A1",),
        ).fetchone()["c"]
        n_edge = conn.execute(
            "SELECT COUNT(*) AS c FROM slot_edge WHERE pool_slot=? AND edge_status='正式'",
            ("S-A1",),
        ).fetchone()["c"]
    # 图边空则占用不正式：主行与图边必须同时存在
    assert n_main == 1
    assert n_edge == 1


def test_missing_graph_edge_rolls_back_whole_assignment(fresh_db, monkeypatch):
    """图边落不下去时，占用主行必须一起回滚——禁止只插占用主行。"""
    from db import connect
    from services import pools_svc

    def boom(*_a, **_kw):
        raise RuntimeError("模拟图边写入失败")

    monkeypatch.setattr(pools_svc, "_insert_slot_edge", boom)

    with pytest.raises(RuntimeError):
        _assign(pools_svc)

    with connect() as conn:
        main_rows = conn.execute("SELECT COUNT(*) AS c FROM pool_slot").fetchone()["c"]
        edge_rows = conn.execute("SELECT COUNT(*) AS c FROM slot_edge").fetchone()["c"]
        reject_rows = conn.execute(
            "SELECT COUNT(*) AS c FROM slot_reject WHERE reason LIKE '%图边%'"
        ).fetchone()["c"]
    # 甲路径缺图边整笔回滚：主行不得残留
    assert main_rows == 0
    assert edge_rows == 0
    # 拒因必须留痕，入池详情可查
    assert reject_rows == 1


def test_three_read_views_reject_edge_less_occupancy(fresh_db, monkeypatch):
    """入池列表、占用图附页、同条件待办同拒：无图边的主行不算正式占位。"""
    from services import pools_svc, fields_svc, cure_gate

    # 正常指派一次作为对照（有主行+图边，应被三处读到）
    _assign(pools_svc, slot="S-OK", demold="DEMO-OK")
    # 再造一笔“漏图边”的脏主行（模拟半修只写主行）
    pools_svc._insert_occupancy_main_only(
        {"pool_slot": "S-DIRTY", "pool_no": "POOL-03", "demold_no": "DEMO-DIRTY", "pool_c": 20.0},
        "dispatcher",
    )

    pool_list = pools_svc.occupancy_list()
    board = cure_gate.occupancy_board()
    todos = fields_svc.pending_todo()

    slots_in_list = {r["pool_slot"] for r in pool_list}
    slots_in_board = {r["pool_slot"] for r in board["edges"]}
    slots_in_todo = {r["pool_slot"] for r in todos}

    assert "S-OK" in slots_in_list and "S-DIRTY" not in slots_in_list
    assert "S-OK" in slots_in_board and "S-DIRTY" not in slots_in_board
    assert "S-OK" in slots_in_todo and "S-DIRTY" not in slots_in_todo
    # 占用徽：图边未落则不亮
    assert cure_gate.occupancy_badge("S-OK")["lit"] is True
    assert cure_gate.occupancy_badge("S-DIRTY")["lit"] is False


def test_double_assign_same_slot_does_not_double_main_row(fresh_db):
    """双指派不双主行：同池位第二次指派必须被唯一约束挡住。"""
    from db import connect
    from services import pools_svc

    _assign(pools_svc, slot="S-DUP", demold="DEMO-1")
    with pytest.raises(ValueError):
        _assign(pools_svc, slot="S-DUP", demold="DEMO-2")

    with connect() as conn:
        n_main = conn.execute(
            "SELECT COUNT(*) AS c FROM pool_slot WHERE pool_slot=?", ("S-DUP",)
        ).fetchone()["c"]
        n_edge = conn.execute(
            "SELECT COUNT(*) AS c FROM slot_edge WHERE pool_slot=?", ("S-DUP",)
        ).fetchone()["c"]
    assert n_main == 1
    assert n_edge == 1


def test_reject_reason_visible_in_pool_detail(fresh_db, monkeypatch):
    """验收：拒因在入池详情。"""
    from services import pools_svc

    monkeypatch.setattr(pools_svc, "_insert_slot_edge", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        _assign(pools_svc, slot="S-RJ", demold="DEMO-RJ")

    detail = pools_svc.occupancy_detail("S-RJ")
    assert detail["pool_slot"] == "S-RJ"
    assert detail["rejected"] is True
    assert "图边" in detail["reject_reason"]
    assert detail["main_row"] is None
