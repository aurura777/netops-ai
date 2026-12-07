"""
SQLite 数据层：角色 + 文档授权

为什么先迁权限：
  - 权限要事务、要查询、以后要接登录系统，天然适合数据库
  - 向量索引和审计日志暂时留在 JSON，等项目三统一上 PostgreSQL

表结构：
  roles      角色 → 等级（数字越大权限越高）
  documents  文档 → 最低可见等级

用法：
  python db.py --init    建表并从 acl.json 导入
  python db.py --show    查看当前数据
"""

import os
import sys
import json
import sqlite3
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "rag.db")
ACL_PATH = os.path.join(BASE_DIR, "acl.json")

ROLE_LEVELS = {"intern": 1, "engineer": 2, "admin": 3}


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(seed_acl=True):
    conn = connect()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS roles (
            name  TEXT PRIMARY KEY,
            level INTEGER NOT NULL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS documents (
            name       TEXT PRIMARY KEY,
            min_level  INTEGER NOT NULL,
            updated_at TEXT
        )
    """)

    for name, level in ROLE_LEVELS.items():
        cur.execute(
            "INSERT INTO roles(name, level) VALUES(?, ?) "
            "ON CONFLICT(name) DO UPDATE SET level=excluded.level",
            (name, level),
        )

    if seed_acl and os.path.exists(ACL_PATH):
        with open(ACL_PATH, encoding="utf-8") as f:
            data = json.load(f)
        now = datetime.now().isoformat(timespec="seconds")
        for role, docs in data.get("roles", {}).items():
            level = ROLE_LEVELS.get(role)
            if level is None:
                continue
            for doc in docs:
                # 同一文档被多个角色看见时，取最宽松（最小）的等级
                cur.execute(
                    "INSERT INTO documents(name, min_level, updated_at) VALUES(?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET "
                    "min_level=MIN(documents.min_level, excluded.min_level), "
                    "updated_at=excluded.updated_at",
                    (doc, level, now),
                )

    conn.commit()
    conn.close()


def get_role_docs(role: str) -> list:
    """返回该角色可访问的文档名列表。"""
    conn = connect()
    rows = conn.execute("""
        SELECT d.name
        FROM documents d, roles r
        WHERE r.name = ? AND d.min_level <= r.level
        ORDER BY d.name
    """, (role,)).fetchall()
    conn.close()
    return [r["name"] for r in rows]


def all_roles() -> dict:
    """返回 {角色: [可见文档]}，与老的 acl.json 结构兼容。"""
    conn = connect()
    roles = [r["name"] for r in conn.execute("SELECT name FROM roles ORDER BY level")]
    conn.close()
    return {r: get_role_docs(r) for r in roles}


def show():
    conn = connect()
    print("=== roles ===")
    for r in conn.execute("SELECT name, level FROM roles ORDER BY level"):
        print("  %-8s level=%d" % (r["name"], r["level"]))
    print("\n=== documents ===")
    for d in conn.execute("SELECT name, min_level FROM documents ORDER BY min_level, name"):
        print("  min_level=%d  %s" % (d["min_level"], d["name"]))
    conn.close()

    print("\n=== 各角色可见 ===")
    for role, docs in all_roles().items():
        print("  %-8s %s" % (role, ", ".join(docs) if docs else "(无)"))


def main():
    if "--init" in sys.argv:
        init_db()
        print("数据库已初始化：%s" % DB_PATH)
        show()
    elif "--show" in sys.argv:
        show()
    else:
        print("用法：python db.py --init | --show")


if __name__ == "__main__":
    main()
