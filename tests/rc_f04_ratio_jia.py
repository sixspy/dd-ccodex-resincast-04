"""resincast-04 失败测甲：浇注归档后禁改配比点（浇注工单服务侧）。

正确性口径（甲写法，不得与乙混用）：
配比改写与归档锁检查写入同一数据库事务；抽屉已落锁则整笔冲销，
配比正式点零改。锁未落下时改点正常生效。

复现主线：工单 RC-251201-02 已归档落锁；聚氨酯（PU-320）工单
固化剂配比 12.5 在归档后仍被改成 18 —— 本文件见红后才准改实现。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from tests.test_smoke import _login, client  # noqa: F401

ARCHIVED_JOB_ID = 2  # 种子工单 RC-251201-02，archived = 1


def _ratio_of(c: TestClient, h: dict, job_id: int) -> float:
    r = c.get(f"/api/jobs/{job_id}", headers=h)
    assert r.status_code == 200, r.text
    return float(r.json()["job"]["ratio_pct"])


def _ensure_f04_mold(code: str = "MOLD-F04-JIA") -> int:
    """甲测专用型腔（真空/合模均达线），与既有用例的模具互不干扰。"""
    from backend.main import conn

    c = conn()
    row = c.execute("SELECT id FROM molds WHERE mold_code = ?", (code,)).fetchone()
    if row:
        return int(row["id"])
    cur = c.execute(
        """
        INSERT INTO molds (mold_code, cavity_name, clamp_sensor_ok, vacuum_line_ok, status)
        VALUES (?, '甲测型腔', 1, 1, '空闲')
        """,
        (code,),
    )
    c.commit()
    return int(cur.lastrowid)


def _draft_pu_job(c: TestClient, h: dict, job_code: str) -> int:
    """建聚氨酯（PU-320，固化剂 12.5%）工单，返回 job_id。"""
    r = c.post(
        "/api/jobs/draft",
        headers=h,
        json={
            "job_code": job_code,
            "mold_id": _ensure_f04_mold(),
            "recipe_id": 1,
            "pail_id": 1,
            "is_trial": True,
        },
    )
    assert r.status_code == 200, r.text
    job = r.json()["job"]
    assert float(job["ratio_pct"]) == 12.5, "聚氨酯工单建档配比点须取自配方 12.5"
    return int(job["id"])


def test_seed_job_rc_251201_02_already_archived(client: TestClient):
    """复现前提：工单 RC-251201-02 已归档，抽屉落锁。"""
    h = _login(client)
    r = client.get(f"/api/jobs/{ARCHIVED_JOB_ID}", headers=h)
    assert r.status_code == 200, r.text
    job = r.json()["job"]
    assert job["job_code"] == "RC-251201-02"
    assert int(job["archived"]) == 1


def test_archived_seed_job_ratio_point_zero_change(client: TestClient):
    """甲：落锁工单改点须整笔冲销，正式配比点零改。"""
    h = _login(client)
    before = _ratio_of(client, h, ARCHIVED_JOB_ID)
    r = client.post(
        "/api/actions/ratio-point",
        headers=h,
        json={"job_id": ARCHIVED_JOB_ID, "hardener_pct": 12.5},
    )
    assert r.status_code == 400, r.text
    assert "归档" in r.json()["error"]
    assert _ratio_of(client, h, ARCHIVED_JOB_ID) == before


def test_polyurethane_ratio_locked_at_archive_scale(client: TestClient):
    """复现主线：聚氨酯工单 12.5 落锁后不得被改成 18。"""
    h = _login(client)
    job_id = _draft_pu_job(client, h, "RC-F04-JIA-PU")
    mold_id = _ensure_f04_mold()
    r = client.post(
        "/api/actions/claim-mold",
        headers=h,
        json={"mold_id": mold_id, "job_id": job_id, "lane": "A"},
    )
    assert r.status_code == 200, r.text
    r = client.post(
        "/api/actions/pour",
        headers=h,
        json={"job_id": job_id, "vacuum_kpa": 92, "clamp_ok": True},
    )
    assert r.status_code == 200, r.text
    r = client.post(f"/api/actions/archive/{job_id}", headers=h)
    assert r.status_code == 200, r.text
    assert int(r.json()["job"]["archived"]) == 1
    # 落锁后把聚氨酯固化剂从 12.5 改成 18 —— 须整笔冲销
    r = client.post(
        "/api/actions/ratio-point",
        headers=h,
        json={"job_id": job_id, "hardener_pct": 18.0},
    )
    assert r.status_code == 400, r.text
    assert "归档" in r.json()["error"]
    assert _ratio_of(client, h, job_id) == 12.5, "正式配比栏须停在归档当时的刻度"


def test_unlocked_job_ratio_point_change_ok(client: TestClient):
    """对照：锁未落下时改点正常落账（非一禁了之的假绿）。"""
    h = _login(client)
    job_id = _draft_pu_job(client, h, "RC-F04-JIA-OPEN")
    r = client.post(
        "/api/actions/ratio-point",
        headers=h,
        json={"job_id": job_id, "hardener_pct": 13.0},
    )
    assert r.status_code == 200, r.text
    assert _ratio_of(client, h, job_id) == 13.0
