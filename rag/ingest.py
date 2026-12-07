"""
RAG 第一步：解析文档 -> 切成 chunk

关键设计：
  1. 解析：PDF 用 pymupdf，Markdown 直接读
  2. 清洗：去页码、合并被 PDF 拆断的行
  3. 切块：Markdown 按标题切节并加前缀；PDF 不按标题切（PDF 里的 # 是配置注释，不是标题）
  4. 过滤：太短或中文占比过低的块直接丢弃

用法：
  python ingest.py            # 看统计
  python ingest.py --debug    # 额外打印样本块
"""

import os
import re
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

MAX_CHARS = 400
OVERLAP = 60
MIN_CHUNK = 80
MIN_CHUNK_HEADING = 30   # 带章节标题的块可以更短（标题已提供上下文）
MIN_CN_RATIO = 0.20

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
PAGE_NUM_RE = re.compile(r"^[-—\s]*\d{1,4}[-—\s]*$")


def load_pdf(path):
    import pymupdf
    doc = pymupdf.open(path)
    pages = [page.get_text("text", sort=True) for page in doc]
    doc.close()
    return "\n\n".join(pages)


def load_text(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        return load_pdf(path)
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def reflow(text):
    """PDF 会把一句话拆成多行，把断行合并回去。"""
    lines = [ln.strip() for ln in text.split("\n")]
    out = []
    for line in lines:
        if not line:
            out.append("")
            continue
        if out and out[-1]:
            prev = out[-1]
            ends_punct = prev.endswith(("。", "！", "？", "；", "：", ".", "!", "?", ";", ":"))
            looks_like_heading = bool(re.match(
                r"^(\d+(\.\d+)*\s|第.{1,4}[章节]|[一二三四五六七八九十]+、)", line))
            if len(prev) > 20 and not ends_punct and not looks_like_heading:
                out[-1] = prev + line
                continue
        out.append(line)
    return "\n".join(out)


def clean(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln for ln in text.split("\n") if not PAGE_NUM_RE.match(ln.strip())]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def load_document(path):
    """统一入口：读文件 → (PDF 才) 合并断行 → 清洗。"""
    raw = load_text(path)
    if path.lower().endswith(".pdf"):
        raw = reflow(raw)
    return clean(raw)


def cn_ratio(text):
    cn = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return cn / max(1, len(text))


def split_blocks(text):
    parts = re.split(r"\n\s*\n", text)
    return [p.strip() for p in parts if p.strip()]


def is_real_heading(title):
    """判定一个 # 行是不是真标题。

    PDF 里的 # 常是配置注释（一整句话），必须排除。
    """
    if len(title) > 40:
        return False
    if title.endswith(("。", "，", "；", "：", "、", ".", ",", ";")):
        return False
    if re.search(r"[，。；]", title):
        return False
    return True


def split_sections(text, use_headings=True):
    sections = []
    path = []
    buf = []

    def flush():
        body = "\n".join(buf).strip()
        if body:
            heading = " > ".join(t for _, t in path)
            sections.append((heading, body))

    for line in text.split("\n"):
        m = HEADING_RE.match(line.strip()) if use_headings else None
        if m and is_real_heading(m.group(2).strip()):
            flush()
            buf = []
            level = len(m.group(1))
            title = m.group(2).strip()
            path = [(lv, t) for lv, t in path if lv < level]
            path.append((level, title))
        else:
            buf.append(line)

    flush()
    return sections


def presplit(blocks, max_chars, overlap):
    out = []
    step = max(1, max_chars - overlap)
    for b in blocks:
        if len(b) <= max_chars:
            out.append(b)
        else:
            for i in range(0, len(b), step):
                piece = b[i:i + max_chars]
                if piece:
                    out.append(piece)
    return out


def merge_blocks(blocks, max_chars, overlap):
    chunks = []
    buf = ""
    for b in blocks:
        if not buf:
            buf = b
        elif len(buf) + 2 + len(b) <= max_chars:
            buf = buf + "\n\n" + b
        else:
            chunks.append(buf)
            tail = buf[-overlap:] if overlap else ""
            new_buf = (tail + "\n\n" + b).strip()
            if len(new_buf) > max_chars:
                new_buf = new_buf[-max_chars:]
            buf = new_buf
    if buf:
        chunks.append(buf)
    return chunks


def split_body(text, max_chars=MAX_CHARS, overlap=OVERLAP):
    blocks = presplit(split_blocks(text), max_chars, overlap)
    return merge_blocks(blocks, max_chars, overlap)


def chunk_text(text, source, max_chars=MAX_CHARS, overlap=OVERLAP, use_headings=True):
    """返回 (chunks, dropped)。"""
    chunks = []
    idx = 0
    dropped = 0
    for heading, body in split_sections(text, use_headings):
        prefix = ("【%s】\n" % heading) if heading else ""
        min_len = MIN_CHUNK_HEADING if heading else MIN_CHUNK
        for piece in split_body(body, max_chars, overlap):
            # 长度按「标题前缀 + 正文」算：标题本身就是有效上下文
            if len(prefix + piece) < min_len or cn_ratio(piece) < MIN_CN_RATIO:
                dropped += 1
                continue
            chunks.append({
                "text": prefix + piece,
                "source": source,
                "idx": idx,
                "section": heading,
            })
            idx += 1
    return chunks, dropped


def main():
    debug = "--debug" in sys.argv

    if not os.path.isdir(DATA_DIR):
        print("找不到 data 目录")
        return

    files = [f for f in sorted(os.listdir(DATA_DIR)) if os.path.isfile(os.path.join(DATA_DIR, f))]
    if not files:
        print("data/ 里没有文件")
        return

    total = 0
    for name in files:
        path = os.path.join(DATA_DIR, name)
        text = load_document(path)
        use_headings = not name.lower().endswith(".pdf")
        chunks, dropped = chunk_text(text, name, use_headings=use_headings)
        total += len(chunks)

        if not chunks:
            print("\n=== %s ===\n解析不出内容（可能是扫描版 PDF）" % name)
            continue

        lens = [len(c["text"]) for c in chunks]
        print("\n=== %s ===" % name)
        print("原文 %d 字 -> %d 块（丢弃 %d 个低质量块）" % (len(text), len(chunks), dropped))
        print("块长度: 最短 %d, 最长 %d, 平均 %d" % (
            min(lens), max(lens), sum(lens) // len(lens)))

        if debug:
            step = max(1, len(chunks) // 3)
            for c in chunks[::step][:3]:
                print("\n  --- 样本 #%d（%d 字，中文占比 %.2f）---" % (
                    c["idx"], len(c["text"]), cn_ratio(c["text"])))
                print("  " + c["text"][:220].replace("\n", " "))

    print("\n总计 %d 个 chunk" % total)
    print("预估 embedding 调用：%d 次（约 %d 次请求）" % (total, (total + 7) // 8))


if __name__ == "__main__":
    main()
