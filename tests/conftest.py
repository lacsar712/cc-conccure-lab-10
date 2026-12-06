# -*- coding: utf-8 -*-
"""测试公共夹具：每次测试使用独立临时 sqlite 库。"""
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CONCCURE_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(BACKEND.parent / "frontend"))
    from seed import seed_data
    seed_data()
    yield tmp_path
