"""
API 冒烟测试：确认服务能正常响应，并且权限生效。

用法（先另开一个窗口启动 api.py）：
  python test_api.py
"""

import json
import sys

import requests

BASE = "http://127.0.0.1:8000"


def show(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main():
    try:
        health = requests.get(BASE + "/health", timeout=30).json()
    except Exception as e:
        print("[失败] 连不上 %s：%s" % (BASE, e))
        print("       先确认另一个窗口已经运行：python api.py")
        sys.exit(1)

    print("=== /health ===")
    show(health)

    question = "静态路由怎么配置"

    for role in ("intern", "admin"):
        print("\n=== /ask  role=%s ===" % role)
        try:
            resp = requests.post(
                BASE + "/ask",
                json={"question": question, "role": role},
                timeout=120,
            )
            show(resp.json())
        except Exception as e:
            print("[失败] %s" % e)


if __name__ == "__main__":
    main()
