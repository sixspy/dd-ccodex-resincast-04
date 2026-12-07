"""resincast-04 并发双请求对打脚本：两人同时改同一归档工单的配比点。

复现：种子工单 RC-251201-02 已归档落锁；两路写手（双连接、双线程）
同时把聚氨酯固化剂改点 12.5 / 18.0 对打同一工单。

口径：落锁后双双冲销、正式配比点零改（甲写法，同一事务内检查+改写）。
退出码 0 = 口径成立；1 = 配比被写上（无锁时代的双双写上）。
"""
from __future__ import annotations

import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import actions_svc  # noqa: E402
from backend.db import bootstrap, connect  # noqa: E402
from backend.rules import RuleError  # noqa: E402

JOB_CODE = "RC-251201-02"
DUEL = (("op-a", 12.5), ("op-b", 18.0))


def main() -> int:
    db = Path(tempfile.mkdtemp(prefix="rc_f04_duel_")) / "duel.db"
    seed = bootstrap(db)
    row = seed.execute(
        "SELECT id, archived, ratio_pct FROM casting_jobs WHERE job_code = ?",
        (JOB_CODE,),
    ).fetchone()
    job_id = int(row["id"])
    before = float(row["ratio_pct"])
    print(f"工单 {JOB_CODE} archived={row['archived']} 归档配比点={before}%")
    seed.close()

    outcomes: list[tuple[str, float, str]] = []

    def hit(tag: str, pct: float) -> None:
        conn = connect(db)
        try:
            actions_svc.change_job_ratio_point(
                conn, job_id=job_id, new_pct=pct, operator=tag
            )
            outcomes.append((tag, pct, "written"))
        except RuleError as e:
            outcomes.append((tag, pct, f"rejected: {e}"))
        finally:
            conn.close()

    threads = [threading.Thread(target=hit, args=d) for d in DUEL]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for tag, pct, result in outcomes:
        print(f"  {tag} 改点 {pct}% → {result}")

    check = connect(db)
    try:
        after = float(
            check.execute(
                "SELECT ratio_pct FROM casting_jobs WHERE id = ?", (job_id,)
            ).fetchone()[0]
        )
    finally:
        check.close()

    ok = all("rejected" in o[2] for o in outcomes) and after == before
    verdict = "PASS 双双冲销，正式配比点零改" if ok else "FAIL 配比被写上"
    print(f"落锁后正式配比点：{before}% → {after}% ；{verdict}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
