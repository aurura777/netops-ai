"""
把 RAG 暴露成 HTTP API

为什么需要：
  命令行是给人用的；要部署到服务器、被网页或工单系统调用，必须有 HTTP 接口。

接口：
  GET  /health          健康检查（返回块数、可用角色）
  POST /ask             提问 {"question": "...", "role": "engineer"}

启动：
  python api.py
  或  uvicorn api:app --host 0.0.0.0 --port 8000
"""

import os
from typing import List

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

import build_index as bi
import rag_chat as rc

app = FastAPI(title="网络运维知识库", version="0.1.0")

_state = {}


def ensure_loaded():
    """首次请求时加载，避免不同 FastAPI 版本的启动钩子差异。"""
    if "index" not in _state:
        _state["embed"] = bi.get_client()
        _state["llm"] = rc.llm_client()
        _state["index"] = bi.load_index()
        _state["roles"] = rc.load_acl()


class AskIn(BaseModel):
    question: str
    role: str = "engineer"


class AskOut(BaseModel):
    answer: str
    role: str
    sources: List[str]
    blocked: int


@app.get("/health")
def health():
    ensure_loaded()
    return {
        "status": "ok",
        "chunks": len(_state["index"]),
        "roles": sorted(_state["roles"].keys()),
    }


@app.post("/ask", response_model=AskOut)
def ask(body: AskIn):
    ensure_loaded()

    if not body.question.strip():
        raise HTTPException(status_code=400, detail="question 不能为空")

    roles = _state["roles"]
    if body.role not in roles:
        raise HTTPException(
            status_code=400,
            detail="未知角色 %s，可选：%s" % (body.role, ", ".join(sorted(roles))),
        )

    allowed = set(roles[body.role])
    text, used, blocked = rc.answer(
        _state["llm"], _state["embed"], _state["index"],
        body.question, allowed, body.role, verbose=False,
    )

    # 审计：API 路径也要记录，否则容器部署后没有审计数据
    rc.audit(body.role, body.question, used, blocked)

    return AskOut(
        answer=text,
        role=body.role,
        sources=["%s#%d" % (c["source"], c["idx"]) for _, c in used],
        blocked=blocked,
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
