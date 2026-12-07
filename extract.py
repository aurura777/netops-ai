"""
W2 第一课：结构化输出

目标：让模型返回严格 JSON，程序能直接解析，而不是一大段自然语言。

场景：把一段口语化的网络故障描述，抽成结构化字段。

字段：
  device     设备型号 / 名称
  interface  接口
  symptom    故障现象
  since      发生时间
  severity   严重程度（高 / 中 / 低）
  actions    排查建议（字符串数组）

运行：
  python extract.py
"""

import os
import sys
import json

from openai import (
    OpenAI,
    AuthenticationError,
    APIConnectionError,
    RateLimitError,
    APIStatusError,
)
from dotenv import load_dotenv

load_dotenv()

FIELDS = ["device", "interface", "symptom", "since", "severity", "actions", "root_cause"]
SEVERITY = {"高", "中", "低"}

SYSTEM_PROMPT = """你是一个网络故障信息抽取器。
用户会用口语描述一个网络故障，你要把它抽成 JSON。

只输出 JSON，不要输出任何解释，不要用 markdown 代码块。

JSON 必须且只能包含这 6 个字段：
- device: 字符串，设备型号或名称；没提到就填 "未知"
- interface: 字符串，接口名；没提到就填 "未知"
- symptom: 字符串，故障现象，一句话
- since: 字符串，发生时间；没提到就填 "未知"
- severity: 字符串，只能是 "高"、"中"、"低" 之一
- actions: 字符串数组，2-4 条排查建议
- root_cause: 字符串，最可能的原因，一句话

严重程度判断标准：
- 高：业务中断、核心设备、影响多人
- 中：部分业务受影响、单台设备异常
- 低：只有告警、业务正常、可延后处理
"""

SAMPLES = [
    "昨天下午三点左右，核心交换机 S12700 的 GE0/0/24 口一直闪红灯，下面整个办公区都上不了网了，急死了。",
    "S5700 有个接入口 GE0/0/8 偶尔丢包，用户说刷视频卡，但 ping 网关基本正常，不急。",
    "机房那台 S6700 今天早上开始 CPU 占用一直在 90% 以上，风扇声音也变大了，暂时业务没受影响。",
]


def build_client() -> OpenAI:
    api_key = os.getenv("LLM_API_KEY", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "").strip()
    if not api_key or "在这里填" in api_key:
        print("[错误] 没有找到 API Key，检查 .env。")
        sys.exit(1)
    if not base_url:
        print("[错误] 没有配置 LLM_BASE_URL。")
        sys.exit(1)
    return OpenAI(api_key=api_key, base_url=base_url)


def ask_raw(client: OpenAI, model: str, text: str) -> str:
    """让模型返回 JSON 字符串。"""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": text},
    ]
    # 首选 JSON 模式；服务不支持时退回普通模式（靠提示词约束）
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0,
            response_format={"type": "json_object"},
        )
    except Exception:
        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0,
        )
    return resp.choices[0].message.content or ""


def parse_and_validate(raw: str) -> dict:
    """解析 + 校验。任何不合规都抛异常，交给上层重试。"""
    data = json.loads(raw)  # JSON 格式错误会在这里抛

    missing = [f for f in FIELDS if f not in data]
    if missing:
        raise ValueError(f"缺少字段：{missing}")

    extra = [k for k in data if k not in FIELDS]
    if extra:
        raise ValueError(f"多出字段：{extra}")

    if data["severity"] not in SEVERITY:
        raise ValueError(f"severity 取值非法：{data['severity']}")

    if not isinstance(data["actions"], list) or not data["actions"]:
        raise ValueError("actions 必须是非空数组")

    for k in ("device", "interface", "symptom", "since"):
        if not isinstance(data[k], str):
            raise ValueError(f"{k} 必须是字符串")

    return data


def extract(client: OpenAI, model: str, text: str, retries: int = 2) -> dict:
    """抽取 + 失败重试。"""
    last_error = None
    for attempt in range(retries + 1):
        try:
            raw = ask_raw(client, model, text)
            return parse_and_validate(raw)
        except json.JSONDecodeError as e:
            last_error = f"JSON 解析失败：{e}"
            print(f"  [重试 {attempt + 1}] {last_error}")
        except ValueError as e:
            last_error = str(e)
            print(f"  [重试 {attempt + 1}] 校验失败：{last_error}")
    raise RuntimeError(f"重试 {retries} 次仍失败：{last_error}")


def print_result(data: dict) -> None:
    print(f"  设备    : {data['device']}")
    print(f"  接口    : {data['interface']}")
    print(f"  现象    : {data['symptom']}")
    print(f"  时间    : {data['since']}")
    print(f"  严重程度: {data['severity']}")
    print(f"  可能原因: {data['root_cause']}")
    print("  建议    :")
    for i, act in enumerate(data["actions"], 1):
        print(f"    {i}. {act}")


def main() -> None:
    client = build_client()
    model = os.getenv("LLM_MODEL", "deepseek-chat")

    print("=" * 60)
    print("故障描述 → 结构化字段")
    print(f"模型：{model}")
    print("=" * 60)

    for idx, text in enumerate(SAMPLES, 1):
        print(f"\n【样本 {idx}】")
        print(f"原文: {text}")
        try:
            data = extract(client, model, text)
            print("抽取结果:")
            print_result(data)
            print("原始 JSON:")
            print("  " + json.dumps(data, ensure_ascii=False))
        except (AuthenticationError, APIConnectionError, RateLimitError, APIStatusError) as e:
            print(f"  [接口错误] {type(e).__name__}: {e}")
        except RuntimeError as e:
            print(f"  [失败] {e}")


if __name__ == "__main__":
    main()
