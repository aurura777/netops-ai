"""
Agent 批量评测：把 8 条告警都跑一遍，统计过程指标

为什么评"过程"而不是"结果"：
  处置建议对不对，需要人来判断；但"它有没有认真调查"可以自动量：
  调了几个工具、用了几轮、有没有建单、有没有把推测写成假设。

用法：
  python eval_agent.py

产出：
  eval/traces.md   每条告警的完整输出（供人工看质量）
  终端打印汇总表
"""

import os
import json
import time

import agent

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ALARM_PATH = os.path.join(BASE_DIR, "data", "alarms.json")
OUT_DIR = os.path.join(BASE_DIR, "eval")
TRACE_PATH = os.path.join(OUT_DIR, "traces.md")

# 拦截工具调用，记录过程指标（不改 agent.py）
_orig_call = agent.call_tool
_record = {"calls": [], "ticket": None}


def _patched_call(name, args):
    _record["calls"].append(name)
    result = _orig_call(name, args)
    if name == "create_ticket" and isinstance(result, dict) and result.get("ticket"):
        _record["ticket"] = result["ticket"]["id"]
    return result


agent.call_tool = _patched_call


def main():
    os.makedirs(OUT_DIR, exist_ok=True)

    with open(ALARM_PATH, encoding="utf-8") as f:
        alarms = json.load(f)

    rows = []
    traces = ["# Agent 运行轨迹\n"]

    for a in alarms:
        _record["calls"] = []
        _record["ticket"] = None

        print("\n" + "#" * 70)
        print("# 运行 %s  %s  %s" % (a["id"], a["device"], a["type"]))
        print("#" * 70)

        t0 = time.time()
        try:
            r = agent.run(a, auto=True)
            content = r.content if hasattr(r, "content") else (r or "")
        except Exception as e:
            content = "[运行异常] %s" % e
        cost = time.time() - t0

        content = content or ""
        tools = _record["calls"]
        rows.append({
            "id": a["id"],
            "type": a["type"],
            "tools": len(tools),
            "unique": len(set(tools)),
            "ticket": _record["ticket"] or "-",
            "chars": len(content),
            "assume": "有" if "假设" in content else "无",
            "concl": "有" if ("是什么" in content and "影响谁" in content) else "无",
            "sec": round(cost, 1),
        })

        traces.append("\n## %s  %s  %s\n" % (a["id"], a["device"], a["type"]))
        traces.append("工具调用：%s\n\n" % (" → ".join(tools) if tools else "无"))
        traces.append("```\n" + content.strip() + "\n```\n")

    with open(TRACE_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(traces))

    print("\n" + "=" * 92)
    print("%-5s %-14s %-5s %-5s %-7s %-6s %-5s %-5s %s" % (
        "ID", "类型", "工具", "种类", "建单", "字数", "假设", "三行", "耗时"))
    print("-" * 92)
    for r in rows:
        print("%-5s %-14s %-5d %-5d %-7s %-6d %-5s %-5s %ss" % (
            r["id"], r["type"], r["tools"], r["unique"],
            r["ticket"], r["chars"], r["assume"], r["concl"], r["sec"]))
    print("-" * 92)

    n = len(rows)
    ok_tools = sum(1 for r in rows if r["unique"] >= 2)
    ok_ticket = sum(1 for r in rows if r["ticket"] != "-")
    ok_concl = sum(1 for r in rows if r["concl"] == "有")
    avg_tools = sum(r["tools"] for r in rows) / n

    print("调查充分（≥2 类工具）：%d/%d = %.0f%%" % (ok_tools, n, ok_tools / n * 100))
    print("产出工单：%d/%d = %.0f%%" % (ok_ticket, n, ok_ticket / n * 100))
    print("结论格式合规（三行）：%d/%d = %.0f%%" % (ok_concl, n, ok_concl / n * 100))
    print("平均工具调用：%.1f 次/条" % avg_tools)
    print("\n完整轨迹：%s" % TRACE_PATH)


if __name__ == "__main__":
    main()
