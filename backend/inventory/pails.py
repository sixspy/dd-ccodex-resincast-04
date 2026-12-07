"""树脂料桶库存、配方绑定与扣减。"""
from __future__ import annotations

import sqlite3
from typing import Any

from backend import validators as vld
from backend.db import row_to_dict, utc_now
from backend.rules import RuleError, require_positive


def list_pails(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT p.*, r.recipe_code, r.resin_type
        FROM resin_pails p
        JOIN resin_recipes r ON r.id = p.recipe_id
        ORDER BY p.pail_code
        """
    ).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def get_pail(conn: sqlite3.Connection, pail_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT p.*, r.recipe_code
        FROM resin_pails p
        JOIN resin_recipes r ON r.id = p.recipe_id
        WHERE p.id = ?
        """,
        (pail_id,),
    ).fetchone()
    if not row:
        raise RuleError("料桶不存在")
    return row_to_dict(row)  # type: ignore[return-value]


def deduct_remain(
    conn: sqlite3.Connection, pail_id: int, used_kg: float, operator: str
) -> dict[str, Any]:
    used = require_positive(used_kg, "扣减量须为正")
    pail = get_pail(conn, pail_id)
    remain = float(pail["remain_kg"])
    if used > remain + 0.001:
        raise RuleError("料桶余量不足")
    new_remain = round(remain - used, 3)
    status = "用尽" if new_remain <= 0.05 else pail["status"]
    conn.execute(
        """
        UPDATE resin_pails
        SET remain_kg = ?, status = ?
        WHERE id = ?
        """,
        (new_remain, status, pail_id),
    )
    conn.execute(
        """
        INSERT INTO pour_events (job_id, event_type, detail, recorded_at, operator)
        VALUES (0, '料桶扣减', ?, ?, ?)
        """,
        (f"桶 {pail['pail_code']} 扣 {used}kg", utc_now(), operator),
    )
    conn.commit()
    return get_pail(conn, pail_id)


def change_pail_ratio_point(
    conn: sqlite3.Connection,
    pail_id: int,
    new_pct: float,
    operator: str,
) -> dict[str, Any]:
    """料桶改点（乙写法）：落锁后的改点只进影子配比草案。

    料桶被已归档浇注工单引用即落锁；锁未落下才原子升正，
    升正前正式配比栏停在归档当时的刻度，草案不得冒名当前配比。
    """
    pct = vld.check_hardener_pct(require_positive(new_pct, "配比点读数无效"))
    pail = get_pail(conn, pail_id)
    locked = bool(
        conn.execute(
            "SELECT COUNT(*) FROM casting_jobs WHERE pail_id = ? AND archived = 1",
            (pail_id,),
        ).fetchone()[0]
    )
    conn.rollback()  # 清掉遗留快照，草案/升正与锁判定同一事务
    conn.execute("BEGIN IMMEDIATE")
    try:
        if locked:
            conn.execute(
                "UPDATE resin_pails SET shadow_hardener_pct = ? WHERE id = ?",
                (pct, pail_id),
            )
        else:
            conn.execute(
                """
                UPDATE resin_pails
                SET hardener_pct = ?, shadow_hardener_pct = NULL
                WHERE id = ?
                """,
                (pct, pail_id),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return get_pail(conn, pail_id)


def bind_pail_recipe(
    conn: sqlite3.Connection, pail_id: int, recipe_id: int
) -> dict[str, Any]:
    recipe = conn.execute(
        "SELECT id FROM resin_recipes WHERE id = ?", (recipe_id,)
    ).fetchone()
    if not recipe:
        raise RuleError("配方不存在")
    pail = get_pail(conn, pail_id)
    if int(pail["recipe_id"]) != int(recipe_id):
        raise RuleError("料桶号与配方绑定不符，禁止错源领用")
    return pail


def list_recipes(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM resin_recipes ORDER BY recipe_code").fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]