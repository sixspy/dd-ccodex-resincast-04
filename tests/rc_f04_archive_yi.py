"""resincast-04 失败测乙：料桶页不得把影子配比草案误标成当前配比。

正确性口径（乙写法，不得与甲混用）：
落锁后的改点只进影子配比草案；锁未落下才原子升正；
升正前正式配比栏停在归档当时的刻度。

锁的判定：料桶被已归档浇注工单引用即落锁
（种子：PAIL-B02 ← 工单 RC-251201-02，archived = 1）。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from tests.test_smoke import _login, client  # noqa: F401

LOCKED_PAIL_ID = 2  # PAIL-B02：被已归档工单 RC-251201-02 引用
OPEN_PAIL_ID = 3  # PAIL-C03：无任何工单引用，锁未落下


def _pail(c: TestClient, h: dict, pail_id: int) -> dict:
    r = c.get("/api/inventory/pails", headers=h)
    assert r.status_code == 200, r.text
    for p in r.json()["items"]:
        if int(p["id"]) == pail_id:
            return p
    raise AssertionError(f"料桶 {pail_id} 不在库存页")


def test_locked_pail_change_parks_shadow_draft(client: TestClient):
    """乙：落锁料桶改点只进影子草案，当前配比停在归档刻度。"""
    h = _login(client)
    before = _pail(client, h, LOCKED_PAIL_ID)
    assert float(before["hardener_pct"]) == 18.0
    r = client.post(
        f"/api/inventory/pails/{LOCKED_PAIL_ID}/ratio",
        headers=h,
        json={"hardener_pct": 15.0},
    )
    assert r.status_code == 200, r.text
    after = _pail(client, h, LOCKED_PAIL_ID)
    # 正式配比栏零改，仍停在归档当时的刻度
    assert float(after["hardener_pct"]) == 18.0
    # 草案单列成影子字段，不得冒名当前配比
    assert float(after["shadow_hardener_pct"]) == 15.0


def test_unlocked_pail_promotes_atomically(client: TestClient):
    """乙：锁未落下的料桶改点原子升正，草案栏清空。"""
    h = _login(client)
    before = _pail(client, h, OPEN_PAIL_ID)
    assert float(before["hardener_pct"]) == 10.0
    r = client.post(
        f"/api/inventory/pails/{OPEN_PAIL_ID}/ratio",
        headers=h,
        json={"hardener_pct": 11.0},
    )
    assert r.status_code == 200, r.text
    after = _pail(client, h, OPEN_PAIL_ID)
    assert float(after["hardener_pct"]) == 11.0
    assert after["shadow_hardener_pct"] is None
