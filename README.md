# 掌柜智库：设备说明书智能问答系统（RAG）

上传设备说明书 PDF，系统自动完成解析、切块、向量化和入库；之后用自然语言提问，系统会从手册中检索相关段落，生成带出处、带配图的回答，并通过 SSE 流式输出。

## 效果展示

| 文档导入：8 个阶段逐步完成 | 问答：多路召回 → 融合 → 重排 → 生成 | 回答附带手册原图 |
|---|---|---|
| ![导入](docs/images/import.jpg) | ![问答进度](docs/images/chat-progress.jpg) | ![带图回答](docs/images/chat-answer.jpg) |

## 系统架构

整个系统由两条 [LangGraph](https://github.com/langchain-ai/langgraph) 流水线组成，各自由一个 FastAPI 服务提供接口和页面。

### 离线导入（`app/import_process`，端口 8000）

```mermaid
flowchart LR
    A[上传 PDF/MD] --> B[node_entry<br/>判断文件类型]
    B -->|PDF| C[node_pdf_to_md<br/>MinerU 云端解析<br/>vlm 失败自动改用 pipeline]
    B -->|MD| D
    C --> D[node_md_img<br/>图片存 MinIO<br/>多模态模型生成图片描述]
    D --> E[node_document_split<br/>按标题切 → 超 2000 字再切<br/>→ 不足 500 字合并]
    E --> F[node_item_name_recognition<br/>大模型识别商品名]
    F --> G[node_bge_embedding<br/>BGE-M3 稠密 + 稀疏向量]
    G --> H[node_import_milvus<br/>写入 Milvus]
```

### 在线问答（`app/query_process`，端口 8001）

```mermaid
flowchart LR
    Q[用户提问] --> A[node_item_name_confirm<br/>改写问题 + 确认商品]
    A --> B1[向量混合检索<br/>dense 0.8 + sparse 0.2]
    A --> B2[HyDE<br/>先生成假设答案再检索]
    A --> B3[联网搜索 MCP]
    A --> B4[知识图谱<br/>占位]
    B1 & B2 & B3 & B4 --> C[node_rrf<br/>RRF 粗排 k=60]
    C --> D[node_rerank<br/>bge-reranker-large 精排<br/>+ 断崖式动态截断]
    D --> E[node_answer_output<br/>大模型生成回答<br/>SSE 流式推送]
```

## 技术栈

| 类别 | 选型 |
|---|---|
| 编排 | LangGraph（条件边、并行分支汇合） |
| 后端 / 前端 | FastAPI + BackgroundTasks；原生 HTML/JS；SSE 流式输出 + 节点级进度推送 |
| 文档解析 | MinerU 云 API（vlm / pipeline 两种模式） |
| 向量化 | BAAI/bge-m3（同时输出稠密向量和稀疏向量），本地 CPU 推理 |
| 检索 | Milvus 2.5：HNSW（COSINE）+ 稀疏倒排索引（IP），WeightedRanker 混合检索 |
| 融合 / 重排 | RRF 倒数排名融合；BAAI/bge-reranker-large 交叉编码器 |
| 大模型 | 阿里云百炼（OpenAI 兼容接口）：qwen3.7-plus 负责文本，qwen3-vl-plus 负责图片描述 |
| 存储 | MinIO（原始文件与图片，生成可访问的网址）、MongoDB（会话历史） |
| 部署 | Docker Compose（etcd + MinIO + Milvus + MongoDB）、uv |

## 快速开始（Windows）

**前置条件**：Docker Desktop（WSL 2 后端）、Python ≥ 3.11、[uv](https://github.com/astral-sh/uv)、阿里云百炼 API Key、MinerU API Token。

```powershell
# 1. 安装依赖
uv sync

# 2. 配置：复制模板后填写 OPENAI_API_KEY 和 MINERU_API_TOKEN
copy .env.example .env

# 3. 下载本地模型（约 4.5 GB，默认放到 ./models）
uv run python -m app.tool.download_bgem3
uv run python -m app.tool.download_reranker

# 4. 一键启动：数据库容器 + 导入服务 + 问答服务
powershell -ExecutionPolicy Bypass -File .\start_all.ps1
```

大约 40 秒后，打开：

- 导入页面：<http://127.0.0.1:8000/import.html>
- 问答页面：<http://127.0.0.1:8001/chat.html>

提问时请写成"产品型号 + 具体问题"，例如"MateBook B5-430 怎么连接无线网络？"。

> 不想配置数据库和密钥，只想看看界面？运行 `uv run python demo_server.py`，然后打开 <http://127.0.0.1:8010/chat.html>。这是一个模拟后端，接口和真实服务一致，但回答是预设的，仅用于界面演示。

## 我做的工作

我主要完成了以下工作：

1. **Windows 本机完整部署**
   - 编写 `docker-compose.yml`，在本机启动 Milvus 单机版（etcd + MinIO）和 MongoDB，替代原先依赖的远程服务器。
   - MinIO 官方镜像已从 Docker Hub 和 quay.io 下架，改用兼容的 Bitnami 打包版本，并验证了 Milvus 存储、建桶、公开读策略和图片网址访问都正常。
   - 编写一键启动脚本 `start_all.ps1`。

2. **排查并修复 PDF 解析失败**
   - 现象：A3 横版、单页文字极密的 PDF，在 MinerU `vlm` 模式下必定失败（`retry limit reached`）。
   - 定位：直接调用 MinerU 接口，对比两种模式：`vlm` 4 秒内失败，`pipeline` 16 秒解析成功。
   - 修复：在 `node_pdf_to_md.py` 中，`vlm` 返回解析失败时自动改用 `pipeline` 重试；网络错误、超时等其他异常不重试，避免掩盖真正的问题。

3. **模型迁移与兼容性验证**
   - 原配置的视觉模型 `qwen3-vl-flash` 已下架（`model_not_found`），导致所有图片描述失败。改用 `qwen3-vl-plus` 后，失败数从 27 降为 0。
   - 文本模型从按量计费的 `qwen-flash` 迁移到有免费额度的 `qwen3.7-plus`。迁移前先实测了 JSON 输出模式和关闭思考模式（`enable_thinking=False`）是否兼容；迁移后，原来无法识别的"只输入产品名"类提问也能正常回答。

4. **网络环境问题**
   - 定位到系统代理环境变量会让 pymilvus 的 gRPC 连接本机 Milvus 时也走代理，导致连接失败。通过 `NO_PROXY` 解决，并固化到启动脚本中。

5. **模型下载**
   - ModelScope 网络不可用时，改用 hf-mirror 镜像，并支持断点续传下载。

## 实测数据

测试环境：i5-12400F、16 GB 内存，无独立显卡，模型全部在 CPU 上运行。

| 场景 | 结果 |
|---|---|
| 导入 31 页手册（含 27 张图） | 约 5 分钟，生成 29 个切片；主要耗时在逐张生成图片描述 |
| 导入 1 页 A3 安全手册（vlm 失败后改用 pipeline） | 约 55 秒 |
| 单次问答（流式） | 约 26～40 秒，其中 CPU 上的 reranker 精排约占 20 秒 |

## 已知限制

- 知识图谱节点 `node_query_kg` 目前是占位实现。
- 联网搜索需要在百炼控制台开通 WebSearch MCP；未开通时这一路召回为空，不影响生成回答。
- 没有 GPU 时，重排是主要的性能瓶颈。
- 问答页面不渲染 Markdown，模型输出的 `**` 等符号会原样显示。
- 问答接口返回的 `image_urls` 在网址包含 `(` 时会被截断；页面使用的是回答正文中完整的图片网址，显示不受影响。

## 目录结构

```
app/
├── import_process/   # 导入流水线：agent/nodes（7 个节点）、api（FastAPI）、page（import.html）
├── query_process/    # 问答流水线：agent/nodes（8 个节点）、api（FastAPI + SSE）、page（chat.html）
├── clients/          # Milvus / MinIO / MongoDB 客户端
├── lm/               # 大模型、BGE-M3、Reranker 封装
├── conf/ core/ utils/
└── tool/             # 模型下载脚本
prompts/              # 提示词模板
docker-compose.yml    # 本地依赖服务
start_all.ps1         # 一键启动
demo_server.py        # 纯前端演示用的模拟后端
```
