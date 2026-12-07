"""
最小连通性测试：只发一句话，确认 Key 和地址都对。

运行：
  python check_api.py

如果这一步过不了，先别急着写别的——99% 的问题是 Key、base_url 或模型名。
"""

import os
import sys

from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("LLM_API_KEY", "").strip()
base_url = os.getenv("LLM_BASE_URL", "").strip()
model = os.getenv("LLM_MODEL", "deepseek-chat").strip()

print(f"base_url = {base_url}")
print(f"model    = {model}")
print(f"api_key  = {api_key[:6] + '...' + api_key[-4:] if len(api_key) > 12 else '(未配置)'}")
print("-" * 40)

if not api_key or not base_url:
    print("配置不完整：请先复制 .env.example 为 .env 并填写。")
    sys.exit(1)

client = OpenAI(api_key=api_key, base_url=base_url)

try:
    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "只回复四个字：连通成功"}],
        temperature=0,
    )
    print("回复：", resp.choices[0].message.content)
    print("用量：", resp.usage.total_tokens, "tokens")
    print("-" * 40)
    print("OK，配置没问题，可以运行 chat.py 了。")
except Exception as e:
    print("失败：", type(e).__name__, e)
    print("-" * 40)
    print("排查顺序：")
    print("1. Key 是否复制完整（不要带空格、引号）")
    print("2. base_url 是否和 Key 对应（DeepSeek 的 Key 不能配百炼的地址）")
    print("3. 模型名是否拼错")
    print("4. 账号是否已开通该模型 / 是否有余额")
    sys.exit(1)
