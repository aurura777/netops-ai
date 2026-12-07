"""
Agent 的工具层

工具分工（重要）：
  search_runbook  查 7 条结构化排障手册 → 给"照着做"的步骤
  search_kb       查项目一的 808 块文档索引 → 给原理、命令细节、厂商说明
  两个并存，让 LLM 自己选，不要用一个替代另一个。

设计原则：
1. 返回结构化 dict，字段名稳定
2. 参数只用简单类型
3. 只读自动执行，写操作（create_ticket）必须人工确认
4. 每个工具可独立自测

用法：
  python tools.py
"""

import os
import json
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
TICKET_PATH = os.path.join(DATA_DIR, "tickets.json")


def _load(name):
    with open(os.path.join(DATA_DIR, name), encoding="utf-8") as f:
        return json.load(f)


# ---------------- 只读工具 ----------------

def query_alarms(severity=None, device=None, limit=5):
    """查询告警。可按严重程度或设备过滤。"""
    alarms = _load("alarms.json")
    out = []
    for a in alarms:
        if severity and a["severity"] != severity:
            continue
        if device and a["device"] != device:
            continue
        out.append(a)
    return {"count": len(out), "alarms": out[:limit]}


def get_device_status(device):
    """查设备的运行状态与关键端口指标。"""
    devices = _load("devices.json")
    d = devices.get(device)
    if not d:
        return {"error": "设备不存在", "device": device, "known": list(devices.keys())}
    return {"device": device, **d}


def get_neighbors(device):
    """查设备的上游和下游邻居，用于判断影响范围。"""
    topo = _load("topology.json")
    t = topo.get(device)
    if not t:
        return {"error": "拓扑中无此设备", "device": device}
    return {"device": device, "upstream": t["upstream"], "downstream": t["downstream"]}


def search_runbook(keyword, top_k=2):
    """检索结构化排障手册（7 条），返回标题与编号步骤。"""
    books = _load("runbooks.json")
    kw = keyword.lower()
    scored = []
    for b in books:
        hit = sum(1 for k in b["keywords"] if k.lower() in kw or kw in k.lower())
        if hit or kw in b["title"].lower():
            scored.append((hit, b))
    scored.sort(key=lambda x: -x[0])
    if not scored:
        return {"count": 0, "results": [], "hint": "结构化手册未匹配，可改用 search_kb"}
    return {"count": len(scored), "results": [b for _, b in scored[:top_k]], "source": "runbook"}


def search_kb(query, top_k=3):
    """检索项目一的知识库（808 块 H3C 文档 + 排障手册），返回文档片段。"""
    try:
        from kb import search_kb as _kb
        return _kb(query, top_k=top_k)
    except Exception as e:
        return {"count": 0, "results": [], "error": str(e), "source": "vector-kb"}


# ---------------- 写操作（需人工确认） ----------------

def create_ticket(device, alarm_id, summary, actions):
    """建工单。属于写操作，调用前必须人工确认。"""
    tickets = []
    if os.path.exists(TICKET_PATH):
        with open(TICKET_PATH, encoding="utf-8") as f:
            tickets = json.load(f)

    ticket = {
        "id": "T%04d" % (len(tickets) + 1),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "device": device,
        "alarm_id": alarm_id,
        "summary": summary,
        "actions": actions if isinstance(actions, list) else [actions],
        "status": "open",
    }
    tickets.append(ticket)
    with open(TICKET_PATH, "w", encoding="utf-8") as f:
        json.dump(tickets, f, ensure_ascii=False, indent=2)
    return {"ok": True, "ticket": ticket}


# ---------------- 给 LLM 的工具定义 ----------------

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "query_alarms",
            "description": "查询当前告警列表，可按严重程度（高/中/低）或设备名过滤",
            "parameters": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["高", "中", "低"]},
                    "device": {"type": "string"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_device_status",
            "description": "查询指定设备的 CPU、内存、端口状态等运行指标",
            "parameters": {
                "type": "object",
                "properties": {"device": {"type": "string"}},
                "required": ["device"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_neighbors",
            "description": "查询设备的上游和下游邻居，用于评估故障影响范围",
            "parameters": {
                "type": "object",
                "properties": {"device": {"type": "string"}},
                "required": ["device"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_runbook",
            "description": "检索结构化排障手册，返回编号步骤（如「端口 DOWN 排查」）。适合需要照着做的操作流程，关键词用故障类型，如 端口DOWN、CPU、VLAN、环路",
            "parameters": {
                "type": "object",
                "properties": {"keyword": {"type": "string"}},
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_kb",
            "description": "检索厂商文档知识库（H3C 配置指导，808 个片段）。适合查命令语法、协议原理、参数说明这类细节；用自然语句描述要查的内容效果更好",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_ticket",
            "description": "创建工单。属于写操作，必须经过人工确认后才能调用",
            "parameters": {
                "type": "object",
                "properties": {
                    "device": {"type": "string"},
                    "alarm_id": {"type": "string"},
                    "summary": {"type": "string"},
                    "actions": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["device", "alarm_id", "summary", "actions"],
            },
        },
    },
]

TOOL_MAP = {
    "query_alarms": query_alarms,
    "get_device_status": get_device_status,
    "get_neighbors": get_neighbors,
    "search_runbook": search_runbook,
    "search_kb": search_kb,
    "create_ticket": create_ticket,
}

WRITE_TOOLS = {"create_ticket"}


def call_tool(name, args):
    fn = TOOL_MAP.get(name)
    if not fn:
        return {"error": "未知工具", "name": name}
    return fn(**args)


def _main():
    print("=" * 66)
    print("工具自测")
    print("=" * 66)

    print("\n[1] query_alarms(severity='高')")
    r = query_alarms(severity="高")
    print("  count =", r["count"], [a["id"] for a in r["alarms"]])

    print("\n[2] get_device_status('SW-ACC-03')")
    d = get_device_status("SW-ACC-03")
    print("  cpu=%s ports=%s" % (d.get("cpu"), list(d.get("ports", {}))))

    print("\n[3] search_runbook('端口DOWN')")
    rb = search_runbook("端口DOWN")
    for b in rb["results"]:
        print("  ", b["id"], b["title"], "->", b["steps"][0])

    print("\n[4] search_kb('CRC 计数持续增长说明什么')")
    kb = search_kb("CRC 计数持续增长说明什么", top_k=2)
    print("  来源：%s  命中：%d" % (kb.get("source"), kb.get("count")))
    for item in kb.get("results", []):
        print("   %.3f  %s" % (item.get("score", 0), item["title"]))

    print("\n[5] 未知设备")
    print(" ", get_device_status("不存在")["error"])

    print("\n只读工具 %d 个，写操作 %s" % (
        len(TOOL_SPECS) - len(WRITE_TOOLS), ", ".join(sorted(WRITE_TOOLS))))


if __name__ == "__main__":
    _main()
