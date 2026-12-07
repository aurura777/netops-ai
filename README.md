# fde-lab

FDE 求职作品集的实验仓库。当前：**W1 第一个程序——命令行聊天机器人**。

---

## 3 步跑起来

### 第 1 步：装依赖

在 `fde-lab` 目录里打开 PowerShell：

```powershell
# 如果 PowerShell 报「禁止运行脚本」，先执行这一行（只对当前窗口生效）
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> 看到命令行前面出现 `(.venv)` 就说明环境激活了。

### 第 2 步：填 Key

```powershell
Copy-Item .env.example .env
notepad .env
```

把 `LLM_API_KEY=sk-在这里填你的Key` 改成你自己的 Key。

- **DeepSeek**：登录 https://platform.deepseek.com → API keys → 创建
- **阿里云百炼**：登录 https://bailian.console.aliyun.com → API-KEY → 创建

两家选一个就行。DeepSeek 更便宜，建议先用它。

### 第 3 步：先测连通，再聊天

```powershell
python check_api.py
```

看到「连通成功」再运行：

```powershell
python chat.py
```

---

## 你会看到什么

```
==================================================
模型：deepseek-chat
命令：/clear 清空  /model 查看  /help 帮助  /quit 退出
==================================================

你 > 你好
AI > 你好！有什么可以帮你的吗？
[tokens] 本次 23，累计 23
```

**重点观察三件事**：

1. **流式输出**：文字是逐字冒出来的，不是等完再一次性出现。
2. **多轮记忆**：说「我叫小明」，再问「我叫什么」，它能答对。
3. **上下文会累积**：聊得越久，`累计 tokens` 涨得越快——这就是为什么长对话贵。

试试 `/clear` 再问「我叫什么」，它会忘掉。这就是**上下文**的边界。

---

## 常见报错对照

| 报错 | 原因 | 怎么办 |
|---|---|---|
| `401 AuthenticationError` | Key 错了 / 没开通 | 重新复制 Key，注意别带空格和引号 |
| `404 model not found` | 模型名拼错 | DeepSeek 用 `deepseek-chat`；百炼用 `qwen-plus` |
| `429 RateLimit` | 限流或余额不足 | 等一会儿，或换另一家 |
| 连不上 / 超时 | 网络或代理 | 关代理再试；确认 base_url 没写错 |
| `禁止运行脚本` | PowerShell 执行策略 | 先跑 `Set-ExecutionPolicy -Scope Process Bypass` |
| 中文乱码 | 终端编码 | 先执行 `chcp 65001` |

---

## 今天要理解的概念（不用背，能讲清就行）

1. **token**：模型处理文本的最小单位，计费按它算，不是按字数。
2. **上下文窗口**：模型一次能「看到」的 token 上限，超了就会截断或报错。
3. **messages 的结构**：`system` 定人设，`user` 是你说的话，`assistant` 是模型说的话。历史越长，每次请求越贵。
4. **temperature**：0 更稳定、更保守；1 更发散。写代码/查资料用 0.2–0.3，头脑风暴用 0.8。
5. **流式（stream）**：服务端边生成边返回，所以你能看到逐字输出，首字延迟更低。

---

## 本周作业：把它改成「你的」

跑通只是及格。要让它变成简历上的东西，至少做下面 3 个改造：

- [ ] **加一个 system 人设**：把它改成「网络排障助手」，让它用运维口吻回答。
- [ ] **加 token 成本估算**：按 DeepSeek 单价算出这次对话花了多少钱（写个函数）。
- [ ] **加日志**：每次问答存到 `logs/chat.jsonl`，一行一条 JSON（后面做评测要用）。

加分项（选做）：

- [ ] 支持 `--temperature` 参数
- [ ] 支持从文件读入 prompt（批量测试）
- [ ] 把历史消息保存到本地，下次启动能恢复

---

## 目录说明

```
fde-lab/
├── chat.py           # 主程序：多轮 + 流式 + 命令
├── check_api.py      # 连通性测试，先跑这个
├── .env.example      # 配置模板（复制成 .env）
├── requirements.txt  # 依赖
└── README.md
```

> `.env` 里有你的 Key，**不要提交到 GitHub**。仓库已用 `.gitignore` 排除。
