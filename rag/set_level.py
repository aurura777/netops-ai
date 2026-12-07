"""
调整文档的可见等级

为什么单独写个脚本：
  命令行里嵌套引号在 PowerShell / CMD / bash 下行为不一致，很容易出错。
  把 SQL 封装成脚本，参数只传文档名和等级，就不会有转义问题。

用法：
  python set_level.py --list
  python set_level.py h3c_l3_route_config.pdf 1
  python set_level.py h3c_l3_route_config.pdf 3
"""

import os
import sys
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "rag.db")

LEVEL_NAMES = {1: "公开（intern 及以上）", 2: "内部（engineer 及以上）", 3: "机密（仅 admin）"}


def list_docs():
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        "SELECT name, min_level FROM documents ORDER BY min_level, name"
    ).fetchall()
    conn.close()
    print("%-34s %-6s %s" % ("文档", "等级", "谁能看"))
    print("-" * 70)
    for name, level in rows:
        print("%-34s %-6d %s" % (name, level, LEVEL_NAMES.get(level, "?")))


def set_level(doc, level):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.execute(
        "UPDATE documents SET min_level=? WHERE name=?", (level, doc)
    )
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        print("没有找到文档：%s（先用 --list 看有哪些）" % doc)
        return
    print("已设置：%s -> min_level=%d（%s）" % (doc, level, LEVEL_NAMES.get(level, "?")))


def main():
    if not os.path.exists(DB_PATH):
        print("rag.db 不存在，先运行：python db.py --init")
        sys.exit(1)

    if len(sys.argv) == 2 and sys.argv[1] == "--list":
        list_docs()
        return

    if len(sys.argv) != 3:
        print("用法：")
        print("  python set_level.py --list")
        print("  python set_level.py <文档名> <等级 1-3>")
        sys.exit(1)

    doc = sys.argv[1]
    try:
        level = int(sys.argv[2])
    except ValueError:
        print("等级必须是数字 1 / 2 / 3")
        sys.exit(1)
    if level not in (1, 2, 3):
        print("等级只能是 1 / 2 / 3")
        sys.exit(1)

    set_level(doc, level)


if __name__ == "__main__":
    main()
