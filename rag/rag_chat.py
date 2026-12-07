"""
RAG 问答（权限隔离 + 审计 + 输入防呆）

关键设计：
  1. 按角色过滤：只把「你有权看」的文档片段送进模型
  2. 过滤在送进 prompt 之前，未授权内容绝不进入上下文
  3. 每次问答写审计日志
  4. 输入防呆：识别退出词、拦截误粘的命令行

用法：
  python rag_chat.py                    # 默认 engineer
  python rag_chat.py --role intern
  python rag_chat.py --role admin
"""

import os
import sys
import json
import argparse
from datetime import datetime, timezone, timedelta

from openai import OpenAI, APIError
from dotenv import load_dotenv

import build_index as bi

load_dotenv()

MIN_SCORE = 0.45
TOP_K = 3
RECALL_K = 10

# 三段式拒答：分数极低直接拒，很高直接答，中间交给模型判断
HARD_FLOOR = 0.20
HIGH_CONF = 0.65

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ACL_PATH = os.path.join(BASE_DIR, "acl.json")
AUDIT_PATH = os.path.join(BASE_DIR, "logs", "audit.jsonl")

QUIT_WORDS = {"quit", "exit", "bye", "q", "退出", "结束", "不问了"}

SYSTEM_PROMPT = """你是企业知识库助手，只能依据【参考资料】回答。

规则：
1. 资料里有的：分点回答，每个结论末尾标注来源，格式 [出处: 文件名#块号]
2. 资料里没有的：直接回答"资料中没有找到相关内容"，不要编造
3. 不要使用参考资料以外的知识
4. 回答简洁，不要客套话"""


def load_acl() -> dict:
    """优先从 SQLite 读权限；数据库不可用时回退到 acl.json。"""
    try:
        from db import all_roles
        roles = all_roles()
        if roles:
            return roles
    except Exception as e:
        print("[提示] 读取数据库失败，回退到 acl.json：%s" % e)

    with open(ACL_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("roles", {})


def llm_client() -> OpenAI:
    api_key = os.getenv("LLM_API_KEY", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "").strip()
    if not api_key or not base_url:
        print("[错误] .env 里缺少 LLM_API_KEY / LLM_BASE_URL")
        sys.exit(1)
    return OpenAI(api_key=api_key, base_url=base_url)


def is_quit(text: str) -> bool:
    t = text.strip().lower().lstrip("/")
    return t in QUIT_WORDS


def looks_like_command(text: str) -> bool:
    """识别误粘进来的命令行，避免当问题检索（白花钱）。"""
    t = text.strip().lower()
    if t.startswith(("..\\", "./", ".\\", "cd ", "python", "pip ", "powershell", "cmd", "dir", "ls ")):
        return True
    if ".exe" in t or t.endswith(".py") or t.endswith(".json"):
        return True
    if "\\scripts\\" in t or "/scripts/" in t:
        return True
    return False


def build_context(hits: list) -> str:
    parts = []
    for score, c in hits:
        parts.append("[%s#%d] 相似度 %.3f\n%s" % (c["source"], c["idx"], score, c["text"]))
    return "\n\n".join(parts)


def audit(role: str, question: str, hits: list, blocked: int) -> None:
    os.makedirs(os.path.dirname(AUDIT_PATH), exist_ok=True)
    rec = {
        "time": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "role": role,
        "question": question,
        "used_sources": ["%s#%d" % (c["source"], c["idx"]) for _, c in hits],
        "blocked_chunks": blocked,
    }
    with open(AUDIT_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def answer(llm: OpenAI, embed: OpenAI, index: list, question: str, allowed: set, role: str, verbose: bool = True):
    hits = bi.search(index, embed, question, top_k=RECALL_K)

    visible = [(s, c) for s, c in hits if c["source"] in allowed]
    blocked = len(hits) - len(visible)

    if verbose:
        print("\n检索结果：")
        for score, c in hits:
            flag = "OK " if c["source"] in allowed else "BLOCKED"
            print("  [%s] %.3f  %s#%d" % (flag, score, c["source"], c["idx"]))

    if not visible:
        return "资料中没有找到相关内容。", [], blocked

    # 精排：只对有权访问的片段做
    try:
        from rerank import rerank
        ranked = rerank(question, [c["text"] for _, c in visible], top_n=TOP_K)
        visible = [(score, visible[i][1]) for i, score in ranked]
    except Exception as e:
        if verbose:
            print("  [rerank 失败，退回向量排序] %s" % e)
        visible = visible[:TOP_K]

    if not visible:
        return "资料中没有找到相关内容。", [], blocked

    best = visible[0][0]

    # 三段式拒答
    if best < HARD_FLOOR:
        return "资料中没有找到相关内容。", visible, blocked

    if best < HIGH_CONF:
        try:
            from judge import can_answer
            if not can_answer(llm, question, [c for _, c in visible]):
                return "资料中没有找到相关内容。", visible, blocked
        except Exception as e:
            if verbose:
                print("  [judge 失败，按阈值处理] %s" % e)
            if best < MIN_SCORE:
                return "资料中没有找到相关内容。", visible, blocked

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "【参考资料】\n%s\n\n【问题】\n%s" % (
            build_context(visible), question)},
    ]

    resp = llm.chat.completions.create(
        model=os.getenv("LLM_MODEL", "deepseek-chat"),
        messages=messages,
        temperature=0.2,
    )
    return (resp.choices[0].message.content or ""), visible, blocked


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--role", default="engineer", help="intern / engineer / admin")
    args = parser.parse_args()

    roles = load_acl()
    if args.role not in roles:
        print("[错误] 未知角色 %s，可选：%s" % (args.role, ", ".join(roles)))
        sys.exit(1)

    allowed = set(roles[args.role])

    embed = bi.get_client()
    llm = llm_client()

    if not os.path.exists(bi.INDEX_PATH):
        print("索引不存在，先运行：python build_index.py --rebuild")
        sys.exit(1)

    index = bi.load_index()

    print("=" * 62)
    print("企业知识库（%d 块）  角色：%s" % (len(index), args.role))
    print("可访问文档：%s" % ", ".join(sorted(allowed)))
    print("输入 /quit 或 退出 结束")
    print("=" * 62)

    while True:
        try:
            q = input("\n你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            break

        if not q:
            continue

        if is_quit(q):
            print("再见。")
            break

        if looks_like_command(q):
            print("[提示] 这看起来是一条命令，不是问题。")
            print("       命令请在 PowerShell 窗口执行，这里只接受自然语言提问。")
            continue

        try:
            text, used, blocked = answer(llm, embed, index, q, allowed, args.role)
        except APIError as e:
            print("[接口错误] %s" % e)
            continue

        print("\nAI > " + text)
        if blocked:
            print("[权限] 已过滤 %d 个无权访问的片段" % blocked)
        audit(args.role, q, used, blocked)


if __name__ == "__main__":
    main()
