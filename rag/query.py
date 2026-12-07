"""
查询改写 + 多路召回 + RRF 融合

为什么需要：
  用户会说"灯亮着但是上不了网"，文档里写的是"接口物理状态 UP 但三层不可达"。
  字面差太远，向量检索容易失手。

做法（三层）：
  1. 用「规则化提示词」把口语问题改写成 3 条规范表述
     —— 注意是规则，不是穷举，所以能覆盖任意说法
  2. 原问题 + 3 条改写，各检索一次
  3. RRF 融合 4 路排名（只看名次，不看分数）
  4. 对融合后的候选做 rerank（对着「原问题」打分，不是改写）

用法：
  from query import search_multi
  hits = search_multi(index, embed, llm, "灯亮着但是上不了网")
"""

import os
import sys

from openai import OpenAI

import build_index as bi
from rerank import rerank

SYSTEM_PROMPT = """你是网络运维领域的术语转换器。把用户的口语问题改写成规范的技术表述。

改写规则：
1. 口语词换成术语：灯亮着 → 接口指示灯正常；口子 → 接口；卡 → 延迟高或丢包；上不了网 → 三层不可达
2. 补全省略的主语：默认是交换机、端口、VLAN
3. 保留原意，不要添加用户没说的信息
4. 输出 3 条不同角度的改写，每行一条，不要编号，不要解释"""


def rewrite(llm: OpenAI, question: str, n: int = 3) -> list:
    """把口语问题改写成 n 条规范表述。失败时返回空列表，不影响主流程。"""
    try:
        resp = llm.chat.completions.create(
            model=os.getenv("LLM_MODEL", "deepseek-chat"),
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": question},
            ],
            temperature=0.3,
        )
        text = resp.choices[0].message.content or ""
    except Exception as e:
        print("  [改写失败] %s" % e)
        return []

    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        # 去掉可能的编号和项目符号
        for prefix in ("-", "*", "•", "1.", "2.", "3.", "4."):
            if line.startswith(prefix):
                line = line[len(prefix):].strip()
        if line:
            lines.append(line)
    return lines[:n]


def rrf(rank_lists: list, k: int = 60) -> list:
    """Reciprocal Rank Fusion：把多路排名合成一个。返回 [(key, 分数)]。"""
    scores = {}
    for ranks in rank_lists:
        for rank, key in enumerate(ranks, 1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda x: x[1], reverse=True)


def search_multi(index: list, embed: OpenAI, llm: OpenAI, question: str,
                 top_k: int = 3, recall_k: int = 10, n_rewrites: int = 3,
                 verbose: bool = False) -> list:
    """改写 → 多路召回 → RRF 融合 → rerank。返回 [(分数, chunk)]。"""

    rewrites = rewrite(llm, question, n_rewrites)
    queries = [question] + rewrites

    if verbose and rewrites:
        print("  改写结果：")
        for r in rewrites:
            print("    - %s" % r)

    rank_lists = []
    chunk_map = {}

    for q in queries:
        hits = bi.search(index, embed, q, top_k=recall_k)
        keys = []
        for _, c in hits:
            key = (c["source"], c["idx"])
            chunk_map[key] = c
            keys.append(key)
        rank_lists.append(keys)

    fused = rrf(rank_lists)
    candidates = [chunk_map[k] for k, _ in fused[:recall_k]]

    # rerank 时用「原问题」，不用改写——最终相关性要对用户原话负责
    ranked = rerank(question, [c["text"] for c in candidates], top_n=top_k)
    return [(score, candidates[i]) for i, score in ranked]


if __name__ == "__main__":
    from dotenv import load_dotenv
    from rag_chat import llm_client

    load_dotenv()

    if not os.path.exists(bi.INDEX_PATH):
        print("先运行 python build_index.py")
        sys.exit(1)

    embed = bi.get_client()
    llm = llm_client()
    index = bi.load_index()

    for q in ["灯亮着但是上不了网", "两个部门的网络怎么打通"]:
        print("\n" + "=" * 60)
        print("问题：", q)
        hits = search_multi(index, embed, llm, q, verbose=True)
        print("  最终排序：")
        for score, c in hits:
            print("    %.4f  %s#%d" % (score, c["source"], c["idx"]))
