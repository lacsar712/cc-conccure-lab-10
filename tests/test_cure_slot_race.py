# -*- coding: utf-8 -*-
"""争用失败测：同池位双指派——并发两请求只准一条正式占用，主行/图边都不得双写。"""
import threading

import pytest


def _assign_kwargs(slot, demold):
    return {
        "payload": {"pool_slot": slot, "pool_no": "POOL-03", "demold_no": demold, "pool_c": 22.0},
        "actor": "dispatcher",
    }


def test_concurrent_double_assign_same_slot(fresh_db):
    from db import connect
    from services import pools_svc

    slot = "S-RACE"
    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def worker(demold):
        barrier.wait()  # 尽量让两个线程同时冲进写口
        try:
            pools_svc.assign_slot(**_assign_kwargs(slot, demold))
        except Exception as e:  # noqa: BLE001 - 争用失败是预期路径
            errors.append(e)

    t1 = threading.Thread(target=worker, args=("DEMO-R1",))
    t2 = threading.Thread(target=worker, args=("DEMO-R2",))
    t1.start(); t2.start()
    t1.join(); t2.join()

    # 恰好一个请求失败
    assert len(errors) == 1
    assert isinstance(errors[0], ValueError)

    with connect() as conn:
        n_main = conn.execute(
            "SELECT COUNT(*) AS c FROM pool_slot WHERE pool_slot=?", (slot,)
        ).fetchone()["c"]
        n_edge = conn.execute(
            "SELECT COUNT(*) AS c FROM slot_edge WHERE pool_slot=? AND edge_status='正式'", (slot,)
        ).fetchone()["c"]
    # 双指派不双主行，图边同样不双
    assert n_main == 1
    assert n_edge == 1


def test_reconcile_reports_no_orphans_after_clean_assign(fresh_db):
    """占用图边跨表双写联查账实对账：齐套指派后对账必须零差异。"""
    from services import pools_svc, cure_gate

    pools_svc.assign_slot(**_assign_kwargs("S-REC1", "DEMO-REC1"))
    pools_svc.assign_slot(**_assign_kwargs("S-REC2", "DEMO-REC2"))

    rec = cure_gate.reconcile()
    assert rec["main_rows"] == 2
    assert rec["edges"] == 2
    assert rec["orphan_main"] == []
    assert rec["orphan_edge"] == []
    assert rec["balanced"] is True


def test_reconcile_detects_half_written_main_only(fresh_db):
    """半修只写主行时，对账必须把无图主行列为差异（假绿红仍在）。"""
    from services import pools_svc, cure_gate

    pools_svc.assign_slot(**_assign_kwargs("S-GOOD", "DEMO-GOOD"))
    pools_svc._insert_occupancy_main_only(
        {"pool_slot": "S-ORPHAN", "pool_no": "POOL-03", "demold_no": "DEMO-BAD", "pool_c": 20.0},
        "dispatcher",
    )

    rec = cure_gate.reconcile()
    assert rec["balanced"] is False
    assert "S-ORPHAN" in rec["orphan_main"]
    assert "S-GOOD" not in rec["orphan_main"]
