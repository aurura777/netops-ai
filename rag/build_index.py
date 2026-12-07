"""
RAG 第二步：向量化 + 检索（支持增量更新）

增量逻辑：
  1. 给每个文件算哈希，和上次记录比对
  2. 只对「新增 / 变更」的文件重新切片和向量化
  3. 删除已删文件的旧块
  4. 未变更文件的向量原样保留（不重复花钱）

用法：
  python build_index.py            增量更新（默认）
  python build_index.py --rebuild  全量重建（清空重来）
"""

import os
import sys
import json
import math
import hashlib
import argparse
from datetime import datetime

from openai import OpenAI
from dotenv import load_dotenv

from ingest import load_document, chunk_text, DATA_DIR

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INDEX_PATH = os.path.join(BASE_DIR, "index.json")
MANIFEST_PATH = os.path.join(BASE_DIR, "index_meta.json")

load_dotenv()

EMBED_API_KEY = os.getenv("EMBED_API_KEY", "").strip()
EMBED_BASE_URL = os.getenv(
    "EMBED_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
).strip()
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-v3").strip()

QUERIES = [
    "端口 up 但是 ping 不通怎么排查",
    "VLANIF 一直是 down 是什么原因",
    "交换机 CPU 占用高怎么办",
]


def get_client() -> OpenAI:
    if not EMBED_API_KEY or "在这里填" in EMBED_API_KEY:
        print("[错误] 没有配置 EMBED_API_KEY")
        print("")
        print("去 D:\\FDE\\fde-lab\\.env 文件里加三行：")
        print("EMBED_API_KEY=sk-你的百炼Key")
        print("EMBED_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1")
        print("EMBED_MODEL=text-embedding-v3")
        sys.exit(1)
    return OpenAI(api_key=EMBED_API_KEY, base_url=EMBED_BASE_URL)


def embed(client: OpenAI, texts: list) -> list:
    vectors = []
    for i in range(0, len(texts), 8):
        batch = texts[i:i + 8]
        resp = client.embeddings.create(model=EMBED_MODEL, input=batch)
        vectors.extend([d.embedding for d in resp.data])
    return vectors


def file_hash(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_manifest() -> dict:
    if not os.path.exists(MANIFEST_PATH):
        return {"files": {}}
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_manifest(manifest: dict) -> None:
    manifest["updated"] = datetime.now().isoformat(timespec="seconds")
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)


def plan_changes() -> tuple:
    """比对磁盘和清单，返回 (新增或变更的文件, 已删除的文件, 当前哈希表)。"""
    files = [
        f for f in sorted(os.listdir(DATA_DIR))
        if os.path.isfile(os.path.join(DATA_DIR, f))
    ]
    manifest = load_manifest()
    old = manifest.get("files", {})

    current = {}
    changed = []
    for name in files:
        h = file_hash(os.path.join(DATA_DIR, name))
        current[name] = h
        if old.get(name, {}).get("hash") != h:
            changed.append(name)

    deleted = [n for n in old if n not in files]
    return changed, deleted, current


def build_index(client: OpenAI, full: bool = False, force_files=None) -> list:
    changed, deleted, current = plan_changes()
    if force_files:
        changed = sorted(set(changed) | {f for f in force_files if f in current})

    if full:
        index = []
        changed = list(current.keys())
        deleted = []
        print("全量重建：%d 个文件" % len(changed))
    else:
        index = load_index() if os.path.exists(INDEX_PATH) else []
        print("增量更新：变更 %d 个，删除 %d 个，未变 %d 个" % (
            len(changed), len(deleted), len(current) - len(changed)))

    drop_sources = set(changed) | set(deleted)
    kept = [c for c in index if c.get("source") not in drop_sources]

    new_chunks = []
    for name in changed:
        text = load_document(os.path.join(DATA_DIR, name))
        use_headings = not name.lower().endswith(".pdf")
        part, dropped = chunk_text(text, name, use_headings=use_headings)
        print("  + %s：%d 块（丢弃 %d）" % (name, len(part), dropped))
        new_chunks.extend(part)

    if new_chunks:
        print("向量化 %d 个新块（模型 %s）..." % (len(new_chunks), EMBED_MODEL))
        vectors = embed(client, [c["text"] for c in new_chunks])
        for c, v in zip(new_chunks, vectors):
            c["vector"] = v
            c["dim"] = len(v)
    else:
        print("没有新内容需要向量化")

    final = kept + new_chunks

    with open(INDEX_PATH, "w", encoding="utf-8") as f:
        json.dump(final, f, ensure_ascii=False)

    manifest = {"files": {}}
    for name, h in current.items():
        manifest["files"][name] = {
            "hash": h,
            "chunks": sum(1 for c in final if c.get("source") == name),
        }
    save_manifest(manifest)

    print("索引已保存：%d 块（保留 %d，新增 %d，移除 %d）" % (
        len(final), len(kept), len(new_chunks), len(index) - len(kept)))
    if new_chunks:
        print("本次 embedding 调用：%d 条（全量重建需 %d 条，省了 %.0f%%）" % (
            len(new_chunks), len(final),
            (1 - len(new_chunks) / max(1, len(final))) * 100))
    return final


def load_index() -> list:
    with open(INDEX_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def cosine(a: list, b: list) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb + 1e-8)


def search(index: list, client: OpenAI, query: str, top_k: int = 3):
    qv = client.embeddings.create(model=EMBED_MODEL, input=[query]).data[0].embedding
    scored = [(cosine(qv, c["vector"]), c) for c in index]
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:top_k]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rebuild", action="store_true", help="全量重建")
    parser.add_argument("--no-demo", action="store_true", help="不跑示例查询")
    parser.add_argument("--only", default=None, help="强制重建指定文件（文件名）")
    args = parser.parse_args()

    client = get_client()
    force = [args.only] if args.only else None

    if args.rebuild or not os.path.exists(INDEX_PATH):
        index = build_index(client, full=True)
    else:
        index = build_index(client, full=False, force_files=force)

    if args.no_demo:
        return

    for q in QUERIES:
        print("\n" + "=" * 60)
        print("问题：%s" % q)
        print("=" * 60)
        for rank, (score, c) in enumerate(search(index, client, q), 1):
            preview = c["text"][:90].replace("\n", " ")
            if len(c["text"]) > 90:
                preview += "..."
            print("\n  Top%d  相似度 %.4f  [%s #%d]" % (rank, score, c["source"], c["idx"]))
            print("  " + preview)


if __name__ == "__main__":
    main()
