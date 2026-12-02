import os
from modelscope.hub.snapshot_download import snapshot_download

# 在项目根目录运行：python -m app.tool.download_bgem3
# 默认下载到 ./models/BAAI/bge-m3（与 .env.example 中的 BGE_M3_PATH 一致），可用环境变量 MODEL_DIR 修改
cache_dir = os.getenv("MODEL_DIR", "./models")
model_dir = snapshot_download('BAAI/bge-m3', cache_dir=cache_dir)
print(f"模型已下载到: {model_dir}")
