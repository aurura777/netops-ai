"""
答案性判断（LLM as Judge）

为什么需要：
  相似度衡量的是"像不像"，不是"能不能答"。
  实测：有答案题最低分 0.389，无答案题最高分 0.486，两个区间重叠，
  任何单一阈值都无法同时做对。

做法（两段式）：
  1. 分数低于 HARD_FLOOR（0.2）→ 直接拒答，不调模型（省一次调用）
  2. 其余交给 LLM：把 top-3 资料和问题一起给它，问"够不够回答"
  3. 够 → 生成；不够 → 拒答

用法：
  from judge import can_answer
  ok = can_answer(llm, question, [c for _, c in hits])
"""

import os

from openai import OpenAI

# 低于这个分数，连问都不用问，肯定没戏
HARD_FLOOR = 0.20

JUDGE_PROMPT = """你是资料审核员。判断【参考资料】是否足以回答【问题】。

只输出一个字：能，或者 不能。

判断标准：
- 能：资料里有明确的事实、步骤、命令或数值，可以直接回答问题
- 不能：资料只是话题相关，但没给出答案；或者需要资料以外的知识

注意：话题相关不等于能回答。例如问"支持多少人登录"，
资料里只写了"检查 VTY 用户数是否已满"，没有给出具体人数，就属于"不能"。"""


def _fmt(chunks, limit=3) -> str:
    parts = []
    for c in chunks[:limit]:
        parts.append("[%s#%d]\n%s" % (c["source"], c["idx"], c["text"]))
    return "\n\n".join(parts)


def can_answer(llm: OpenAI, question: str, chunks: list) -> bool:
    """返回 True 表示资料足够回答，False 表示应该拒答。"""
    if not chunks:
        return False

    messages = [
        {"role": "system", "content": JUDGE_PROMPT},
        {
            "role": "user",
            "content": "【参考资料】\n%s\n\n【问题】\n%s" % (_fmt(chunks), question),
        },
    ]

    try:
        resp = llm.chat.completions.create(
            model=os.getenv("LLM_MODEL", "deepseek-chat"),
            messages=messages,
            temperature=0,
        )
        text = (resp.choices[0].message.content or "").strip()
    except Exception as e:
        print("  [判断失败，按不能答处理] %s" % e)
        return False

    # 注意：必须先判断"不能"，因为"不能"里面包含"能"字
    if "不能" in text:
        return False
    if "能" in text:
        return True

    # 模型没按格式回答，保守处理：拒答
    print("  [判断输出异常，按不能答处理] %r" % text[:30])
    return False
