"""
评测：量一量检索和拒答到底准不准

开关（用环境变量控制，不用改代码）：

  USE_RERANK=1     开启 rerank 精排
  USE_REWRITE=1    开启查询改写 + 多路召回（含 rerank）
  USE_JUDGE=1      开启答案性判断（模型判断资料够不够）
  MIN_SCORE=0.45   阈值（未开 judge 时生效）
  HIGH_CONF=0.65   高于此分数直接回答，不问模型

拒答策略（三段式）：

  分数 < 0.20          → 直接拒（肯定没戏）
  分数 >= HIGH_CONF    → 直接答（judge 容易过度保守）
  中间                 → 交给模型判断

用法示例（PowerShell）：

  python eval.py
  $env:USE_RERANK="1"; python eval.py
  $env:USE_JUDGE="1"; python eval.py
"""

import os
import sys
import json

import build_index as bi

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
Q_PATH = os.path.join(BASE_DIR, "eval", "questions.jsonl")

USE_RERANK = os.getenv("USE_RERANK", "0") == "1"
USE_REWRITE = os.getenv("USE_REWRITE", "0") == "1"
USE_JUDGE = os.getenv("USE_JUDGE", "0") == "1"
MIN_SCORE = float(os.getenv("MIN_SCORE", "0.45"))

# 低于这个分数直接拒答，连模型都不用问
HARD_FLOOR = 0.20

# 高于这个分数直接回答，也不用问模型（judge 有时会过度保守）
HIGH_CONF = float(os.getenv("HIGH_CONF", "0.65"))

_llm = None


def get_llm():
    global _llm
    if _llm is None:
        from rag_chat import llm_client
        _llm = llm_client()
    return _llm


def load_questions():
    items = []
    with open(Q_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            items.append(json.loads(line))
    return items


def match(item, chunk):
    if chunk["source"] != item.get("expected_source"):
        return False
    kw = item.get("keyword")
    if kw and kw not in chunk["text"]:
        return False
    return True


def get_hits(index, embed, query):
    if USE_REWRITE:
        from query import search_multi
        return search_multi(index, embed, get_llm(), query, top_k=3, recall_k=10)
    if USE_RERANK:
        from rerank import search_rerank
        return search_rerank(index, embed, query, top_k=3, recall_k=10)
    return bi.search(index, embed, query, top_k=3)


def should_refuse(question, hits):
    """统一决定是否拒答。返回 (是否拒答, 理由)。"""
    best = hits[0][0] if hits else 0.0

    # 第一段：分数极低，直接拒，省一次模型调用
    if best < HARD_FLOOR:
        return True, "低分直接拒"

    # 第二段：分数很高，直接答，不问模型
    if best >= HIGH_CONF:
        return False, "高分直接答"

    # 第三段：模糊区交给模型判断资料够不够
    if USE_JUDGE:
        from judge import can_answer
        ok = can_answer(get_llm(), question, [c for _, c in hits])
        return (not ok), ("判断可答" if ok else "判断不可答")

    return best < MIN_SCORE, "阈值"


def main():
    if not os.path.exists(bi.INDEX_PATH):
        print("索引不存在，先运行 python build_index.py")
        sys.exit(1)

    embed = bi.get_client()
    index = bi.load_index()
    items = load_questions()

    top1_ok = 0
    top3_ok = 0
    false_reject = 0
    refuse_ok = 0
    n_answer = 0
    n_refuse = 0

    if USE_REWRITE:
        mode = "改写 + 多路召回 + rerank"
    elif USE_RERANK:
        mode = "向量检索 + rerank"
    else:
        mode = "纯向量检索"

    if USE_JUDGE:
        refuse_mode = "三段式（<%.2f 拒 / >%.2f 答 / 中间问模型）" % (HARD_FLOOR, HIGH_CONF)
    else:
        refuse_mode = "阈值 %.2f" % MIN_SCORE

    print("=" * 84)
    print("检索：%s" % mode)
    print("拒答：%s" % refuse_mode)
    print("=" * 84)
    print("%-3s %-36s %-6s %-7s %-12s %s" % ("#", "问题", "类型", "分数", "判定", "结果"))
    print("-" * 84)

    for i, item in enumerate(items, 1):
        hits = get_hits(index, embed, item["q"])
        best = hits[0][0] if hits else 0.0
        refused, why = should_refuse(item["q"], hits)

        if item["type"] == "无答案":
            n_refuse += 1
            refuse_ok += 1 if refused else 0
            mark = "OK 拒答" if refused else ("FAIL 未拒答 %.3f" % best)
        else:
            n_answer += 1
            h1 = match(item, hits[0][1]) if hits else False
            h3 = any(match(item, h[1]) for h in hits[:3])
            top1_ok += 1 if h1 else 0
            top3_ok += 1 if h3 else 0

            if refused:
                false_reject += 1
                mark = "假拒答 %.3f" % best
            else:
                mark = "OK" if h1 else ("Top3命中" if h3 else "MISS")

        print("%-3d %-36s %-6s %-7.3f %-12s %s" % (
            i, item["q"][:34], item["type"], best, why, mark))

    print("-" * 84)
    if n_answer:
        print("有答案 %d 条：Top1 命中率 %.1f%%  Top3 命中率 %.1f%%" % (
            n_answer, top1_ok / n_answer * 100, top3_ok / n_answer * 100))
        print("            假拒答 %d 条，假拒答率 %.1f%%" % (
            false_reject, false_reject / n_answer * 100))
    if n_refuse:
        print("无答案 %d 条：拒答正确率 %.1f%%" % (
            n_refuse, refuse_ok / n_refuse * 100))
    print("-" * 84)


if __name__ == "__main__":
    main()
