"""
真实场景可用性评估

和 eval.py 的区别：
  eval.py 自动判断「检索对不对」；这个脚本输出回答，由人来判断「能不能用」。

两步：
  1. python usability.py --run    跑 20 个真实问题，生成 eval/usable.csv
  2. 用 Excel 打开 usable.csv，填两列：
       「可用」    1 = 回答能直接用，0 = 不能用
       「失败类型」 从下面选一个：
                   答非所问 / 缺少关键信息 / 编造内容 / 应拒答未拒 / 其他
  3. python usability.py --score  统计可用率和失败分布
"""

import os
import csv
import io
import sys

import build_index as bi
import rag_chat as rc

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
Q_PATH = os.path.join(BASE_DIR, "eval", "real_questions.jsonl")
CSV_PATH = os.path.join(BASE_DIR, "eval", "usable.csv")

ROLE = "admin"   # 评估回答质量时用全权限角色，避免权限过滤干扰结论
COLUMNS = ["id", "问题", "回答", "引用", "可用", "失败类型"]


def run():
    import json

    if not os.path.exists(Q_PATH):
        print("缺少 eval/real_questions.jsonl")
        sys.exit(1)

    questions = []
    with open(Q_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                questions.append(json.loads(line))

    embed = bi.get_client()
    llm = rc.llm_client()
    index = bi.load_index()
    roles = rc.load_acl()
    allowed = set(roles[ROLE])

    rows = []
    for item in questions:
        q = item["question"]
        print("[%d/%d] %s" % (item["id"], len(questions), q))
        text, used, blocked = rc.answer(
            llm, embed, index, q, allowed, ROLE, verbose=False
        )
        rows.append({
            "id": item["id"],
            "问题": q,
            "回答": text.replace("\n", " "),
            "引用": ";".join("%s#%d" % (c["source"], c["idx"]) for _, c in used),
            "可用": "",
            "失败类型": "",
        })

    # utf-8-sig：Excel 打开中文不乱码
    with open(CSV_PATH, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    print("\n已生成：%s" % CSV_PATH)
    print("下一步：用 Excel 打开，填「可用」(1/0) 和「失败类型」，保存后运行 --score")


def score():
    if not os.path.exists(CSV_PATH):
        print("找不到 eval/usable.csv，先运行 --run")
        sys.exit(1)

    total = 0
    usable = 0
    fail_types = {}

    # Excel 在中文 Windows 下保存 CSV 会用 GBK，这里两种编码都试
    raw = open(CSV_PATH, "rb").read()
    text = None
    for enc in ("utf-8-sig", "gbk", "utf-8"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        print("无法识别 CSV 编码，请用“CSV UTF-8”格式另存一次")
        sys.exit(1)

    for row in csv.DictReader(io.StringIO(text)):
        mark = (row.get("可用") or "").strip()
        if mark == "":
            continue
        total += 1
        if mark == "1":
            usable += 1
        else:
            t = (row.get("失败类型") or "未分类").strip() or "未分类"
            fail_types[t] = fail_types.get(t, 0) + 1

    if total == 0:
        print("CSV 里还没有标注，先用 Excel 填「可用」列")
        return

    print("=" * 46)
    print("已标注 %d 条，可用 %d 条" % (total, usable))
    print("可用率：%.1f%%" % (usable / total * 100))
    print("-" * 46)
    if fail_types:
        print("失败分布：")
        for t, c in sorted(fail_types.items(), key=lambda x: -x[1]):
            print("  %-12s %d 条" % (t, c))
    print("=" * 46)


if __name__ == "__main__":
    if "--run" in sys.argv:
        run()
    elif "--score" in sys.argv:
        score()
    else:
        print("用法：python usability.py --run | --score")
