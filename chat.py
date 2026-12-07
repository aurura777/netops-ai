"""
W1 第一个程序：命令行聊天机器人

功能：
  - 多轮对话（记得上下文）
  - 流式输出（像打字机一样逐字返回）
  - 切换模型
  - 统计 token 消耗

运行：
  python chat.py
  python chat.py --model qwen-plus

命令：
  /clear   清空上下文，重新开始
  /model   查看当前模型
  /help    查看命令
  /quit    退出
"""

import os
import sys
import argparse

from openai import (
    OpenAI,
    AuthenticationError,
    APIConnectionError,
    RateLimitError,
    APIStatusError,
)
from dotenv import load_dotenv

# 读取同目录下的 .env 文件（里面放 Key 和地址）
load_dotenv()

SYSTEM_PROMPT = "你是一个简洁、准确的中文助手。不确定的时候直说不知道，不要编造。"


def build_client() -> OpenAI:
    """从 .env 读取配置，创建一个客户端。"""
    api_key = os.getenv("LLM_API_KEY", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "").strip()

    if not api_key or "在这里填" in api_key:
        print("[错误] 没有找到 API Key。")
        print("       把 .env.example 复制成 .env，然后把 LLM_API_KEY 填上。")
        sys.exit(1)
    if not base_url:
        print("[错误] 没有配置 LLM_BASE_URL。")
        print("       参考 .env.example，DeepSeek 是 https://api.deepseek.com")
        sys.exit(1)

    return OpenAI(api_key=api_key, base_url=base_url)


def chat_once(client: OpenAI, model: str, messages: list) -> tuple[str, object]:
    """发一次请求，流式打印回复，返回 (完整文本, usage)。"""
    kwargs = {
        "model": model,
        "messages": messages,
        "stream": True,
        "temperature": 0.7,
    }

    # 大多数服务支持在流式结束时返回 token 用量；不支持就去掉这个参数重试一次
    try:
        stream = client.chat.completions.create(
            **kwargs, stream_options={"include_usage": True}
        )
    except Exception:
        stream = client.chat.completions.create(**kwargs)

    pieces: list[str] = []
    usage = None

    for chunk in stream:
        # 最后一个 chunk 可能只带 usage，没有 choices
        if getattr(chunk, "usage", None):
            usage = chunk.usage
        if not chunk.choices:
            continue

        delta = chunk.choices[0].delta
        text = getattr(delta, "content", None)
        if text:
            pieces.append(text)
            print(text, end="", flush=True)

    print()  # 换行
    return "".join(pieces), usage


def main() -> None:
    parser = argparse.ArgumentParser(description="W1 CLI 聊天机器人")
    parser.add_argument(
        "--model",
        default=os.getenv("LLM_MODEL", "deepseek-chat"),
        help="模型名，默认取 .env 里的 LLM_MODEL",
    )
    args = parser.parse_args()

    client = build_client()
    model = args.model

    # 对话历史。第一条是 system，之后是 user / assistant 交替
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    total_tokens = 0

    print("=" * 50)
    print(f"模型：{model}")
    print("命令：/clear 清空  /model 查看  /help 帮助  /quit 退出")
    print("=" * 50)

    while True:
        try:
            user = input("\n你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            break

        if not user:
            continue

        # ---- 内置命令 ----
        if user in ("/quit", "/exit", "exit", "quit"):
            print("再见。")
            break
        if user == "/clear":
            messages = [{"role": "system", "content": SYSTEM_PROMPT}]
            print("[已清空上下文]")
            continue
        if user == "/model":
            print(f"[当前模型] {model}")
            continue
        if user == "/help":
            print("/clear 清空上下文  /model 查看模型  /help 帮助  /quit 退出")
            continue

        # ---- 正常对话 ----
        messages.append({"role": "user", "content": user})
        print("AI > ", end="", flush=True)

        try:
            reply, usage = chat_once(client, model, messages)
        except AuthenticationError:
            print("\n[错误] Key 无效，或这个账号没开通该模型（401）。")
            print("       检查 .env 里的 LLM_API_KEY，注意不要有空格和引号。")
            messages.pop()
            continue
        except RateLimitError:
            print("\n[错误] 被限流，或余额不足（429）。")
            print("       等一会儿再试，或换成 DeepSeek。")
            messages.pop()
            continue
        except APIConnectionError:
            print("\n[错误] 连不上服务器。")
            print("       检查网络；如果开了代理，试试关掉；确认 base_url 没写错。")
            messages.pop()
            continue
        except APIStatusError as e:
            print(f"\n[错误] 服务返回 {e.status_code}：{e.message}")
            print("       常见原因：模型名写错（比如 qwen-plus 写成了 qwen_plus）。")
            messages.pop()
            continue

        # 把回复也放进历史，下一轮模型才能记住
        messages.append({"role": "assistant", "content": reply})

        if usage:
            total_tokens += usage.total_tokens
            print(f"[tokens] 本次 {usage.total_tokens}，累计 {total_tokens}")


if __name__ == "__main__":
    main()
