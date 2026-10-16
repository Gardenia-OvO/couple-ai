# Couple AI

> 基于大语言模型与 RAG 的情侣场景个性化智能助手

一个只服务于一段亲密关系里两个人的中文 AI 助手：帮情侣沟通、记录共同回忆、给出具体可执行的生活建议。

当前进度：对话核心 + FastAPI 服务化已跑通，RAG 长期记忆与前端页面待开发。

## 快速开始

```bash
# 1. 依赖
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# 2. 配置
cp .env.example .env      # 填入 DEEPSEEK_API_KEY

# 3. 启动服务
.venv/bin/uvicorn app.main:app --reload
```

启动后打开 <http://127.0.0.1:8000/docs>，可以直接在 Swagger 页面上试用所有接口。

## 目录结构

```text
app/
├── main.py                 # FastAPI 应用入口（建表、挂路由、业务异常 → 状态码）
├── db.py                   # 数据库引擎与会话
├── models.py               # 数据库表：User / CoupleSpace / SpaceMember / Conversation / Message
├── schemas.py              # 接口的请求体与响应体
├── core/
│   └── config.py           # 配置读取（惰性，无导入副作用）
├── ai/
│   ├── chat.py             # 流式对话内核 iter_reply() / ask()
│   └── prompts.py          # 助手的身份与行为边界
├── services/
│   ├── space_service.py    # 用户、情侣空间、会话的读写 + 成员校验
│   ├── chat_service.py     # 一轮对话的完整流程与回滚
│   └── errors.py           # 业务异常
└── api/
    ├── deps.py             # 数据库会话、当前用户、模型流来源
    └── routes/             # users / spaces / chat
tests/                      # 交叉隔离测试、异常回滚测试
工作日志/                    # 开发日志与导出工具
```

## 接口一览

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| POST | `/api/users` | 注册用户（开发阶段无密码） |
| GET | `/api/users/me` | 查看当前用户 |
| POST | `/api/spaces` | 创建情侣空间 |
| POST | `/api/spaces/join` | 用邀请码加入 |
| GET | `/api/spaces` | 我参与的情侣空间 |
| POST | `/api/spaces/{id}/conversations` | 新建会话 |
| GET | `/api/spaces/{id}/conversations` | 会话列表 |
| GET | `/api/spaces/{id}/conversations/{cid}/messages` | 会话历史 |
| POST | `/api/spaces/{id}/chat` | 发消息（等回答生成完返回） |
| POST | `/api/spaces/{id}/chat/stream` | 发消息（SSE 流式返回） |
| GET | `/health` | 健康检查 |

### 身份说明

⚠️ 开发阶段身份靠请求头 `X-User-Id` 传递，**没有任何安全性**：改成别人的 ID 就能冒充别人。
真正的登录（密码哈希 + JWT）属于后续工作，届时只需替换 `app/api/deps.py` 里的 `current_user_id`。

```bash
curl -X POST http://127.0.0.1:8000/api/users \
  -H 'Content-Type: application/json' \
  -d '{"username":"ming","display_name":"小明"}'

curl -X POST http://127.0.0.1:8000/api/spaces/1/chat \
  -H 'Content-Type: application/json' -H 'X-User-Id: 1' \
  -d '{"content":"我女朋友最喜欢的动物是猫。"}'
```

## 测试

```bash
.venv/bin/python -m pytest
```

测试不联网、不花钱：模型流通过 `get_stream_factory` 依赖被替换成假流，
因此「流式请求中途失败」这类真实网络很难复现的情况也能稳定验证。

## 设计要点

- **历史隔离靠每次请求校验成员关系。** 所有涉及某个空间数据的操作，第一件事都是查 `SpaceMember`，查不到就 403。
- **失败不留痕。** AI 回复只有在流正常读完后才和用户消息一起提交；中途失败则一个字都不写，本次刚建的空会话也会被清掉。
- **system 提示词不落库。** 它来自代码常量——用户改了提示词之后，历史记录不该跟着变。

## 文档

- [工作日志](工作日志/README.md) —— 按开发日归档的日志索引
