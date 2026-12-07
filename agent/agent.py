"""
Agent 编排层：告警 → 调查 → 建议（带人工确认）

不依赖 LangGraph，手写 function calling 循环。
目的：先看清每一步的输入输出，再决定要不要上框架。

用法：
  python agent.py           处理 A001
  python agent.py A003      处理指定告警
  python agent.py --auto    写操作自动确认（仅用于演示）
"""

import os
import sys
import json

from openai import OpenAI
from dotenv import load_dotenv

from tools import TOOL_SPECS, WRITE_TOOLS, call_tool

load_dotenv()

MODEL = os.getenv("LLM_MODEL", "deepseek-chat")
MAX_STEPS = 6

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ALARM_PATH = os.path.join(BASE_DIR, "data", "alarms.json")

SYSTEM_PROMPT = """你是一名有 10 年经验的网络运维工程师，正在协助值班同事处理告警。

工作方式：
1. 先调查再下结论。至少调用两个工具获取事实，不要凭告警文字臆测。
2. 可用工具：查告警、查设备状态、查上下游邻居、查结构化排障手册、
   查厂商文档知识库（命令语法与原理）、建工单。手册给步骤，知识库给细节，按需选用。
3. 结论按「判断 → 依据 → 处置步骤」组织，步骤编号，每步写清命令或检查项。
4. 涉及重启、改配置、建工单等写操作，先说明风险，等待人工确认后再执行。
5. 信息不足时明确说出还缺什么，不要编造设备状态。
6. 不要输出与告警无关的客套话。

证据边界（最重要）：
7. 任何因果判断都必须能在工具返回结果中找到直接依据。若只是推测，
   必须写成「假设：……；验证方法：……」并说明所需证据，不得写成确定结论。
8. 两条告警/两个端口之间的关联，必须先有拓扑或 LLDP 证据；
   仅有时间接近或指标相似时，只能列为「待验证的关联」。

输出格式（正文即交付物，必须完整）：
9. 正文结构固定为三段：
   一、结论三行：是什么 / 影响谁 / 先做什么
   二、依据：事实 + 每条来自哪个工具
   三、处置步骤：编号，写清命令
10. 正文控制在 800 字以内，细节能用命令或表格表达就不要写长段文字。
11. 先把正文完整写给值班员看，再调用 create_ticket。

工单：
12. create_ticket 的 summary 只是正文的**摘要**，控制在 100 字以内，
    actions 不超过 6 条。工单不能替代正文——正文写不清楚，值班员就看不到分析。
13. 系统会在执行前自动向值班员请求确认，不要在正文里反复询问是否建单。
14. 如果工具返回「人工拒绝执行」，只说明「本次未建单」，不要重复调用。"""


def client() -> OpenAI:
    key = os.getenv("LLM_API_KEY", "").strip()
    base = os.getenv("LLM_BASE_URL", "").strip()
    if not key or not base:
        print("[错误] 缺少 LLM_API_KEY / LLM_BASE_URL，检查 D:\\FDE\\fde-lab\\.env")
        sys.exit(1)
    return OpenAI(api_key=key, base_url=base)


def load_alarm(alarm_id=None):
    with open(ALARM_PATH, encoding="utf-8") as f:
        alarms = json.load(f)
    if alarm_id:
        for a in alarms:
            if a["id"] == alarm_id:
                return a
        print("没有这条告警：%s，可选：%s" % (alarm_id, ", ".join(x["id"] for x in alarms)))
        sys.exit(1)
    return alarms[0]


def brief(result):
    """把工具结果压成一行摘要，用于打印 trace。"""
    if not isinstance(result, dict):
        return str(result)[:80]
    if "error" in result:
        return "错误：" + str(result["error"])
    if "alarms" in result:
        return "命中 %d 条告警" % result.get("count", 0)
    if "results" in result:
        titles = [b["title"] for b in result.get("results", [])]
        return "命中手册：" + ("、".join(titles) if titles else "无")
    if "downstream" in result:
        return "上游 %s，下游 %s" % (result.get("upstream"), result.get("downstream"))
    if "ticket" in result:
        return "已建单 %s" % result["ticket"]["id"]
    if "ports" in result:
        return "CPU %s%% / 端口 %s" % (result.get("cpu"), list(result["ports"].keys()))
    return json.dumps(result, ensure_ascii=False)[:80]


def ask_confirm(name, args):
    print("\n  ⚠ 即将执行写操作：%s" % name)
    print("    参数：%s" % json.dumps(args, ensure_ascii=False))
    try:
        ans = input("    确认执行？(y/N) ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return ans in ("y", "yes")


def run(alarm, auto=False):
    cli = client()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "收到一条告警，请调查并给出处置建议：\n" +
                                    json.dumps(alarm, ensure_ascii=False, indent=2)},
    ]
    best_content = ""   # 记录最长的一段输出，避免被「工单已创建」这类短回执覆盖

    print("=" * 70)
    print("告警：%s  %s  %s" % (alarm["id"], alarm["device"], alarm["type"]))
    print("=" * 70)

    for step in range(1, MAX_STEPS + 1):
        resp = cli.chat.completions.create(
            model=MODEL, messages=messages, tools=TOOL_SPECS, temperature=0.2
        )
        msg = resp.choices[0].message

        if msg.content and len(msg.content) > len(best_content):
            best_content = msg.content

        assistant_msg = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            assistant_msg["tool_calls"] = [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in msg.tool_calls
            ]
        messages.append(assistant_msg)

        if not msg.tool_calls:
            print("\n【最终建议】\n" + (best_content or "(空)"))
            return best_content

        for tc in msg.tool_calls:
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}

            print("\n[第 %d 步] 调用 %s  %s" % (step, name, json.dumps(args, ensure_ascii=False)))

            if name in WRITE_TOOLS:
                ok = True if auto else ask_confirm(name, args)
                result = call_tool(name, args) if ok else {"ok": False, "reason": "人工拒绝执行"}
            else:
                result = call_tool(name, args)

            print("          -> %s" % brief(result))
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, ensure_ascii=False),
            })

    print("\n[警告] 达到最大步数 %d，强制结束" % MAX_STEPS)
    return None


def main():
    auto = "--auto" in sys.argv
    ids = [a for a in sys.argv[1:] if not a.startswith("--")]
    alarm = load_alarm(ids[0] if ids else None)
    run(alarm, auto=auto)


if __name__ == "__main__":
    main()
