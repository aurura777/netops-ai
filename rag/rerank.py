"""
Rerank（精排）：给召回的候选块重新打分

为什么要 rerank？
  向量检索（embedding）是"各算各的向量再比距离"，区分度有限，
  相关和不相关的分数常常只差 0.01~0.05。
  rerank 模型（cross-encoder）把"问题 + 文档"放在一起读，
  直接判断相关性，分数能拉得很开（0.9 vs 0.1）。

用法：
  1. 先单独测通：
       python rerank.py

  2. 在代码里用：
       from rerank import search_rerank
       hits = search_rerank(index, embed_client, "问题", top_k=3)

配置（.env）：
  EMBED_API_KEY     复用百炼的 Key（默认）
  RERANK_MODEL      默认 qwen3-rerank
  RERANK_BASE_URL   默认 DashScope 公共地址；如报 404，改成带 WorkspaceId 的地址
"""

import os
import sys

import requests
from dotenv import load_dotenv

import build_index as bi

load_dotenv()

RERANK_API_KEY = os.getenv("EMBED_API_KEY", "").strip()
RERANK_MODEL = os.getenv("RERANK_MODEL", "qwen3-rerank").strip()
RERANK_BASE_URL = os.getenv(
    "RERANK_BASE_URL",
    "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
).strip()


def rerank(query: str, documents: list, top_n: int = None) -> list:
    """给候选文档打分，返回 [(原索引, 相关性分数)]，按分数从高到低。"""
    if not RERANK_API_KEY:
        raise RuntimeError("缺少 EMBED_API_KEY，无法调用 rerank")

    payload = {
        "model": RERANK_MODEL,
        "input": {"query": query, "documents": documents},
    }
    if top_n:
        payload["parameters"] = {"top_n": top_n}

    resp = requests.post(
        RERANK_BASE_URL,
        headers={
            "Authorization": "Bearer " + RERANK_API_KEY,
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30,
    )

    if resp.status_code != 200:
        raise RuntimeError(
            "rerank 调用失败 HTTP %d\n%s\n\n"
            "排查：\n"
            "1. 如果 404 或 400，可能是地址需要 WorkspaceId，\n"
            "   在 .env 里加 RERANK_BASE_URL=https://{你的WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank\n"
            "2. 检查 EMBED_API_KEY 是否有效\n"
            "3. 检查模型名 RERANK_MODEL 是否为 qwen3-rerank"
            % (resp.status_code, resp.text[:500])
        )

    data = resp.json()
    results = data.get("output", {}).get("results", [])
    return [(r["index"], r["relevance_score"]) for r in results]


def search_rerank(index: list, embed_client, query: str, top_k: int = 3, recall_k: int = 10):
    """先向量召回 recall_k 个，再用 rerank 精排出 top_k。

    返回 [(rerank分数, chunk), ...]
    """
    hits = bi.search(index, embed_client, query, top_k=recall_k)
    docs = [c["text"] for _, c in hits]

    ranked = rerank(query, docs, top_n=top_k)

    out = []
    for idx, score in ranked:
        out.append((score, hits[idx][1]))
    return out


if __name__ == "__main__":
    query = "端口 up 但 ping 不通怎么排查"
    docs = [
        "端口 up 只说明物理层通了，还要检查 VLAN 归属、IP 掩码、ARP 表。",
        "交换机 CPU 占用持续偏高，先看占用最高的进程。",
        "今天食堂的午饭是红烧肉。",
    ]

    print("模型：", RERANK_MODEL)
    print("地址：", RERANK_BASE_URL)
    print("问题：", query)
    print("-" * 60)

    try:
        result = rerank(query, docs)
    except Exception as e:
        print("[失败]", e)
        sys.exit(1)

    for idx, score in result:
        print("  %.4f  %s" % (score, docs[idx]))

    print("-" * 60)
    print("对比一下：向量检索里，这三条的差距通常只有 0.01~0.05；")
    print("rerank 应该能把第 1 条拉到明显高于第 3 条。")
