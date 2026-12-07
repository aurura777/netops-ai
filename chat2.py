"""
W1 升级版：网络排障助手

比 chat.py 多了三件事：
  1. 人设：从"通用助手"变成"网络排障工程师"
  2. 成本：按 token 估算每次对话花了多少钱
  3. 日志：每轮问答写进 logs/chat.jsonl（后面做评测要用）

运行：
  python chat2.py
"""

import os
import sys
import json
import argparse
from datetime import datetime

from openai import (
    OpenAI,
    AuthenticationError,
    APIConnectionError,
    RateLimitError,
    APIStatusError,
)
from dotenv import load_dotenv

load_dotenv()

# ============================================================
# 改造 1：人设
# 把这里换成你想做的任何角色。改完重跑，回答风格会明显不同。
# ============================================================
SYSTEM_PROMPT = """你是一名华为数通设备配置顾问。
回答要求：
1. 先给配置命令，再逐条解释作用。
2. 命令用华为 VRP 语法。
3. 涉及删除、重启、改路由这类操作，先提醒备份配置。
4. 不确定的型号差异要明确说明。
5. 不要客套话。"""
# ============================================================
# 改造 2：单价（单位：元 / 百万 token）
# 去 platform.deepseek.com 的"定价"页看当前数字，改成最新的。
# 这里只是估算，不是账单。
# ============================================================
PRICE_INPUT = 2.0
PRICE_OUTPUT = 8.0

LOG_DIR = "logs"
LOG_FILE = os.path.join(LOG_DIR, "chat.jsonl")


def build_client() -> OpenAI:
    api_key = os.getenv("LLM_API_KEY", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "").strip()

    if not api_key or "在这里填" in api_key:
        print("[错误] 没有找到 API Key。检查 .env 里的 LLM_API_KEY。")
        sys.exit(1)
    if not base_url:
        print("[错误] 没有配置 LLM_BASE_URL。")
        sys.exit(1)

    return OpenAI(api_key=api_key, base_url=base_url)


def calc_cost(usage) -> float:
    """按 token 用量估算本次花费（元）。"""
    if not usage:
        return 0.0
    return (
        usage.prompt_tokens / 1_000_000 * PRICE_INPUT
        + usage.completion_tokens / 1_000_000 * PRICE_OUTPUT
    )


def save_log(model: str, user: str, reply: str, usage, cost: float) -> None:
    """每轮问答追加一行 JSON，方便以后分析、做评测集。"""
    os.makedirs(LOG_DIR, exist_ok=True)
    record = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "model": model,
        "user": user,
        "assistant": reply,
        "prompt_tokens": getattr(usage, "prompt_tokens", None) if usage else None,
        "completion_tokens": getattr(usage, "completion_tokens", None) if usage else None,
        "total_tokens": getattr(usage, "total_tokens", None) if usage else None,
        "cost_yuan": round(cost, 6),
    }
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def chat_once(client: OpenAI, model: str, messages: list):
    """流式请求一次，返回 (完整回复, usage)。"""
    kwargs = {
        "model": model,
        "messages": messages,
        "stream": True,
        "temperature": 0.3,  # 排障场景要稳定，别太发散
    }
    try:
        stream = client.chat.completions.create(
            **kwargs, stream_options={"include_usage": True}
        )
    except Exception:
        stream = client.chat.completions.create(**kwargs)

    pieces = []
    usage = None
    for chunk in stream:
        if getattr(chunk, "usage", None):
            usage = chunk.usage
        if not chunk.choices:
            continue
        text = getattr(chunk.choices[0].delta, "content", None)
        if text:
            pieces.append(text)
            print(text, end="", flush=True)
    print()
    return "".join(pieces), usage


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=os.getenv("LLM_MODEL", "deepseek-chat"))
    args = parser.parse_args()

    client = build_client()
    model = args.model
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    total_tokens = 0
    total_cost = 0.0

    print("=" * 56)
    print("网络排障助手")
    print(f"模型：{model}")
    print("命令：/clear 清空  /cost 花费  /model 模型  /quit 退出")
    print("=" * 56)

    while True:
        try:
            user = input("\n你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            break

        if not user:
            continue

        if user in ("/quit", "/exit", "exit", "quit"):
            print(f"本次共 {total_tokens} tokens，约 ¥{total_cost:.4f}。再见。")
            break
        if user == "/clear":
            messages = [{"role": "system", "content": SYSTEM_PROMPT}]
            print("[已清空上下文]")
            continue
        if user == "/model":
            print(f"[当前模型] {model}")
            continue
        if user == "/cost":
            print(f"[累计] {total_tokens} tokens，约 ¥{total_cost:.4f}")
            continue
        if user == "/help":
            print("/clear 清空  /cost 花费  /model 模型  /help 帮助  /quit 退出")
            continue

        messages.append({"role": "user", "content": user})
        print("AI > ", end="", flush=True)

        try:
            reply, usage = chat_once(client, model, messages)
        except AuthenticationError:
            print("\n[错误] Key 无效或未开通模型（401）。")
            messages.pop()
            continue
        except RateLimitError:
            print("\n[错误] 限流或余额不足（429）。")
            messages.pop()
            continue
        except APIConnectionError:
            print("\n[错误] 连不上服务器，检查网络或 base_url。")
            messages.pop()
            continue
        except APIStatusError as e:
            print(f"\n[错误] 服务返回 {e.status_code}：{e.message}")
            messages.pop()
            continue

        messages.append({"role": "assistant", "content": reply})

        cost = calc_cost(usage)
        total_cost += cost
        if usage:
            total_tokens += usage.total_tokens
            print(f"[tokens] 本次 {usage.total_tokens}，累计 {total_tokens}")
        print(f"[花费] 本次约 ¥{cost:.4f}，累计约 ¥{total_cost:.4f}")

        save_log(model, user, reply, usage, cost)


if __name__ == "__main__":
    main()
