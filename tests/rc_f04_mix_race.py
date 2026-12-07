"""resincast-04 争用失败测：两人同时改同一归档工单的配比。

无锁时代：双路对打双双写上，正式配比点被后写覆盖。
口径：归档工单改点须双双冲销，正式配比点零改（与甲同事务口径）。

服务层双连接对打，确定性复现争用；HTTP 对打见
scripts/race_rc_f04_ratio_duel.py。
"""
from __future__ import annotations

import threading

import pytest

from backend import actions_svc
from backend.db import bootstrap, connect
from backend.rules import RuleError

ARCHIVED_JOB_ID = 2  # 种子工单 RC-251201-02，archived = 1


def test_archived_job_ratio_duel_both_rolled_back(tmp_path):
    db = tmp_path / "rc_f04_race.db"
    seed = bootstrap(db)
    row = seed.execute(
        "SELECT archived, ratio_pct FROM casting_jobs WHERE id = ?",
        (ARCHIVED_JOB_ID,),
    ).fetchone()
    assert int(row["archived"]) == 1, "复现前提：RC-251201-02 已归档落锁"
    before = float(row["ratio_pct"])
    seed.close()

    outcomes: list[tuple[str, str]] = []

    def duel(tag: str, pct: float) -> None:
        conn = connect(db)
        try:
            actions_svc.change_job_ratio_point(
                conn, job_id=ARCHIVED_JOB_ID, new_pct=pct, operator=tag
            )
            outcomes.append((tag, "written"))
        except RuleError:
            outcomes.append((tag, "rejected"))
        finally:
            conn.close()

    t1 = threading.Thread(target=duel, args=("op-a", 12.5))
    t2 = threading.Thread(target=duel, args=("op-b", 15.0))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert len(outcomes) == 2
    assert all(o[1] == "rejected" for o in outcomes), (
        f"归档工单改点须双双冲销，实际：{outcomes}"
    )
    check = connect(db)
    try:
        after = float(
            check.execute(
                "SELECT ratio_pct FROM casting_jobs WHERE id = ?",
                (ARCHIVED_JOB_ID,),
            ).fetchone()[0]
        )
    finally:
        check.close()
    assert after == before, "争用后正式配比点须零改"


def test_unlocked_job_ratio_duel_single_winner(tmp_path):
    """对照：锁未落下时双路改点不丢账，最终只有一个胜者刻度。"""
    db = tmp_path / "rc_f04_race_open.db"
    seed = bootstrap(db)
    row = seed.execute(
        "SELECT id FROM casting_jobs WHERE job_code = 'RC-251201-01'"
    ).fetchone()
    job_id = int(row["id"])
    seed.close()

    outcomes: list[tuple[str, str]] = []

    def duel(tag: str, pct: float) -> None:
        conn = connect(db)
        try:
            actions_svc.change_job_ratio_point(
                conn, job_id=job_id, new_pct=pct, operator=tag
            )
            outcomes.append((tag, "written"))
        except RuleError:
            outcomes.append((tag, "rejected"))
        finally:
            conn.close()

    t1 = threading.Thread(target=duel, args=("op-a", 13.5))
    t2 = threading.Thread(target=duel, args=("op-b", 14.5))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert all(o[1] == "written" for o in outcomes), (
        f"锁未落下时两笔改点都须能落账，实际：{outcomes}"
    )
    check = connect(db)
    try:
        after = float(
            check.execute(
                "SELECT ratio_pct FROM casting_jobs WHERE id = ?", (job_id,)
            ).fetchone()[0]
        )
    finally:
        check.close()
    assert after in (13.5, 14.5), "最终刻度须为两笔之一，不得串味"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
