import os
from modelscope.hub.snapshot_download import snapshot_download

# 在项目根目录运行：python -m app.tool.download_reranker
# 默认下载到 ./models/rerank/BAAI/bge-reranker-large（与 .env.example 中的 BGE_RERANKER_LARGE 一致）
local_dir = os.path.join(os.getenv("MODEL_DIR", "./models"), "rerank")

model_dir = snapshot_download(
    model_id="BAAI/bge-reranker-large",
    cache_dir=local_dir,
)

print("下载完成，模型目录：", model_dir)
