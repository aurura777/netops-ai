"""
网络运维知识库 - 网页界面

启动：
  ..\\.venv\\Scripts\\python.exe -m streamlit run app.py

打开 http://localhost:8501
"""

import streamlit as st

import build_index as bi
import rag_chat as rc

st.set_page_config(page_title="网络运维知识库", page_icon="📚", layout="centered")


@st.cache_resource
def load():
    embed = bi.get_client()
    llm = rc.llm_client()
    index = bi.load_index()
    roles = rc.load_acl()
    return embed, llm, index, roles


embed, llm, index, roles = load()

# ---------------- 侧边栏 ----------------
with st.sidebar:
    st.header("设置")
    role = st.selectbox(
        "当前角色",
        sorted(roles.keys()),
        index=sorted(roles.keys()).index("engineer") if "engineer" in roles else 0,
        help="不同角色能看到的文档不同",
    )
    st.metric("知识块", len(index))
    st.caption("可访问文档：")
    for doc in sorted(roles[role]):
        st.caption("· " + doc)

    st.divider()
    st.caption("角色切换后，历史对话不变，但新问题按新权限检索。")

# ---------------- 主区 ----------------
st.title("📚 网络运维知识库")
st.caption("基于 H3C 配置指导与排障手册。答案均标注出处；资料中没有的会直接说明。")

if "history" not in st.session_state:
    st.session_state.history = []

for item in st.session_state.history:
    with st.chat_message("user"):
        st.write(item["q"])
    with st.chat_message("assistant"):
        st.write(item["a"])
        if item["sources"]:
            st.caption("出处：" + " · ".join(item["sources"]))
        if item["blocked"]:
            st.caption("🔒 已过滤 %d 个无权访问的片段" % item["blocked"])

question = st.chat_input("例如：端口 up 但 ping 不通怎么排查")

if question:
    with st.chat_message("user"):
        st.write(question)

    with st.chat_message("assistant"):
        with st.spinner("检索并生成答案…"):
            text, used, blocked = rc.answer(
                llm, embed, index, question, set(roles[role]), role, verbose=False
            )
        st.write(text)
        # 拒答时不显示出处，避免误导用户以为答案有文档依据
        refused = text.startswith("资料中没有找到")
        srcs = [] if refused else ["%s#%d" % (c["source"], c["idx"]) for _, c in used]
        if srcs:
            st.caption("出处：" + " · ".join(srcs))
        if blocked:
            st.caption("🔒 已过滤 %d 个无权访问的片段" % blocked)

    st.session_state.history.append({
        "q": question,
        "a": text,
        "sources": srcs,
        "blocked": blocked,
    })
