"""
复用项目一的知识库检索

为什么不在 agent 里另写一套：
  项目一已经有 808 块的向量索引 + rerank，重写一遍就是两套实现、两份维护成本。
  这里直接调用，Agent 的工具层只是薄封装。

返回结构对齐 runbook（title + steps），这样上层 Agent 不需要区分数据来源。
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RAG_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "rag"))
ENV_PATH = os.path.join(os.path.dirname(RAG_DIR), ".env")

_cache = {}


def _load():
    """懒加载：第一次调用时才读索引（19MB），之后复用。"""
    if "index" in _cache:
        return _cache["embed"], _cache["index"]

    if RAG_DIR not in sys.path:
        sys.path.insert(0, RAG_DIR)

    from dotenv import load_dotenv
    load_dotenv(ENV_PATH)

    import build_index as bi
    _cache["embed"] = bi.get_client()
    _cache["index"] = bi.load_index()
    _cache["bi"] = bi
    return _cache["embed"], _cache["index"]


def search_kb(query, top_k=2):
    """向量检索知识库，返回与 runbook 相同的结构。"""
    try:
        embed, index = _load()
        bi = _cache["bi"]
        hits = bi.search(index, embed, query, top_k=top_k)
    except Exception as e:
        return {"count": 0, "results": [], "error": str(e), "source": "vector-kb"}

    results = []
    for score, chunk in hits:
        results.append({
            "title": "%s#%d" % (chunk["source"], chunk["idx"]),
            "steps": [chunk["text"][:300]],
            "score": round(float(score), 4),
        })
    return {"count": len(results), "results": results, "source": "vector-kb"}


if __name__ == "__main__":
    for q in ["CRC 计数增长", "端口 DOWN", "链路聚合只有一个口 Selected"]:
        print("\n查询：", q)
        r = search_kb(q)
        print("  来源：", r.get("source"), " 命中：", r.get("count"))
        for item in r.get("results", []):
            print("   %.3f  %s" % (item.get("score", 0), item["title"]))
            print("         " + item["steps"][0][:80].replace("\n", " ") + "...")
