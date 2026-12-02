"""
掌柜智库 · 前端演示用模拟后端（不连 Milvus / MongoDB / MinIO，不调大模型）

接口与真实服务一致：
  导入页 import.html：POST /upload、GET /status/{task_id}
  问答页 chat.html  ：POST /query、GET /stream/{session_id}（SSE）、GET/DELETE /history/{session_id}、GET /health
节点进度、流式输出都按真实流程的顺序模拟，回答内容是预置的示例文本。

运行：.venv\\Scripts\\python.exe demo_server.py
打开：http://127.0.0.1:8010/import.html  和  http://127.0.0.1:8010/chat.html
（端口可用环境变量 DEMO_PORT 修改）
"""
import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Dict, List

import uvicorn
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.middleware.cors import CORSMiddleware

ROOT = Path(__file__).resolve().parent
IMPORT_HTML = ROOT / "app" / "import_process" / "page" / "import.html"
CHAT_HTML = ROOT / "app" / "query_process" / "page" / "chat.html"

app = FastAPI(title="掌柜智库演示服务（模拟数据）")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ---------------- 内存态任务 ----------------
tasks: Dict[str, dict] = {}          # task_id -> {status, done, running, answer}
history: Dict[str, List[dict]] = {}  # session_id -> 消息列表

IMPORT_NODES_PDF = ["检查文件", "PDF转Markdown", "Markdown图片处理", "文档切分", "主体名称识别", "向量生成", "导入向量库"]
IMPORT_NODES_MD = ["检查文件", "Markdown图片处理", "文档切分", "主体名称识别", "向量生成", "导入向量库"]
QUERY_STEPS = [
    (["确认问题产品"], 0.6),
    (["切片搜索", "切片搜索(假设性文档)", "网络搜索"], 1.2),  # 三路并行召回
    (["倒排融合"], 0.4),
    (["重排序"], 0.8),
    (["生成答案"], 0.0),
]

# 预置回答均取自 doc/ 下对应手册原文（页码为 PDF 页码）
# 匹配规则：问题里出现 keys 中任意一个词，且（若给了 also）出现 also 中任意一个词
CANNED = [
    # 《PantumP3500用户手册》第 79～80 页 10.1 清除卡纸
    (("卡纸", "夹纸", "卡住"), None,
     "根据《奔图 P3500 用户手册》第 10.1 节「清除卡纸」：\n\n"
     "标准纸盒卡纸：\n"
     "1. 打开纸盒。\n"
     "2. 将卡住的纸张轻轻地向外拉出。\n"
     "3. 取出卡纸后，将纸盒重新装入打印机，打印机将自动恢复打印。\n\n"
     "多功能纸盒卡纸：将卡住的纸张轻轻地向外拉出，重新装入纸张后，打印机将自动恢复打印。\n\n"
     "注意：取出卡纸后要合上前盖、在纸盒中整理好纸张；如果打印机不能自动恢复打印，请按控制面板按键；"
     "如果不能自行取出卡纸，请联系奔图授权维修中心。"),
    # 《PantumP3500用户手册》第 86 页 10.3.2 图像缺陷、第 58 页 7.3 省墨设置、第 76 页 9.2.2 更换碳粉盒
    (("偏淡", "发白", "变淡", "颜色淡", "很淡"), None,
     "根据《奔图 P3500 用户手册》第 10.3.2 节「图像缺陷」，打印发白或偏淡的原因有：\n\n"
     "1. 碳粉不足；\n"
     "2. 打印介质不符合规格，例如纸张受潮或太粗糙；\n"
     "3. 打印程序中分辨率或浓度设置过低，或勾选了省墨模式；\n"
     "4. 激光碳粉盒损坏。\n\n"
     "解决办法：使用规格范围内的纸张；调高打印分辨率和浓度，或取消省墨模式"
     "（控制面板：菜单 → 1.系统设置 → 3.省墨）。\n"
     "如需更换碳粉盒，新粉盒装入前握住把手，轻轻左右摇晃 5～6 次，使碳粉均匀分散。"),
    # 《H3C ER2100企业级路由器 用户手册》第 76 页 10.1.1 配置管理
    (("ER2100", "路由器"), ("恢复出厂", "重置", "复位", "出厂设置"),
     "根据《H3C ER2100 企业级路由器用户手册》第 10.1.1 节「配置管理」：\n\n"
     "登录路由器 Web 管理页面，进入「设备管理 → 基本管理 → 配置管理」，即可将路由器恢复到出厂设置。\n"
     "同一页面还可以把当前设置备份为 .cfg 文件，或恢复到之前备份的设置。\n\n"
     "注意：\n"
     "1. 恢复出厂设置后，当前设置会丢失，如需保留请先备份；\n"
     "2. 恢复出厂设置后路由器会重新启动，期间请勿断开电源；\n"
     "3. 不要编辑备份到本地的设置文件，文件经过加密，修改后无法再恢复到路由器中。"),
    # 《HUAWEI MateBook B5-430 用户手册》第 14 页 F10 一键恢复出厂
    (("MateBook", "B5-430", "笔记本", "电脑", "F10"), ("恢复出厂", "重置", "恢复系统", "出厂设置", "F10"),
     "根据《HUAWEI MateBook B5-430 用户手册》「F10 一键恢复出厂」：\n\n"
     "计算机内置 F10 系统恢复出厂功能，可在短时间内把系统恢复到初始状态。\n"
     "1. 将计算机连接电源，开机过程中长按或点按 F10 键；\n"
     "2. 进入界面后，根据界面提示进行恢复出厂。\n\n"
     "注意：恢复出厂会删除 C 盘中的数据（包括桌面文件、下载、文档等个人数据），请先备份 C 盘内的个人数据。"),
    # 《HUAWEI MateBook B5-430 用户手册》第 10 页 新机入手
    (("MateBook", "B5-430", "笔记本", "电脑"), ("第一次", "新机", "激活", "无线", "联网", "开机"),
     "根据《HUAWEI MateBook B5-430 用户手册》「新机入手」，拿到新机后依次完成：\n\n"
     "第一步 连接无线网络：点击桌面右下角网络图标，选择要连接的无线网络，根据指引完成连接。\n"
     "第二步 激活 Windows：首次联网后 Windows 自动激活，可在「设置 → 更新和安全 → 激活」中查看；"
     "激活失败可重启后联网重试，或更换网络、稍后再试。\n"
     "第三步 激活 Office：若预装了 Office 家庭和学生版，建议在 Windows 激活后 6 个月内完成激活，"
     "激活后可永久使用；方法是新建一个 Word、Excel 或 PPT 文档并打开，根据指引完成激活。\n\n"
     "之后手册还建议录入指纹、升级驱动。"),
]
DEFAULT_ANSWER = (
    "（演示模式）知识库中检索到 3 条相关片段，经过重排序后综合回答如下：\n\n"
    "您的问题是「{q}」。在真实环境中，系统会先识别您问的具体产品型号，"
    "再通过向量检索、HyDE 假设文档检索和联网搜索三路召回，经 RRF 融合和 BGE-Reranker 精排后，"
    "由大模型根据手册原文生成答案。\n\n"
    "当前是前端演示服务，可以试试这些问题：\n"
    "- 奔图 P3500 打印机卡纸了怎么处理？\n"
    "- P3500 打印出来颜色偏淡是什么原因？\n"
    "- H3C ER2100 路由器怎么恢复出厂设置？\n"
    "- 华为 MateBook B5-430 怎么一键恢复出厂？\n"
    "- MateBook B5-430 新电脑第一次开机要做什么？"
)


def make_answer(q: str) -> str:
    for keys, also, text in CANNED:
        if any(k in q for k in keys) and (also is None or any(a in q for a in also)):
            return text
    return DEFAULT_ANSWER.format(q=q)


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ---------------- 页面 ----------------
@app.get("/")
async def index():
    return RedirectResponse("/chat.html")


@app.get("/import.html")
async def import_page():
    # 原页面把接口地址写死为 127.0.0.1:8000，这里改成"当前页面所在地址"，原文件不动
    html = IMPORT_HTML.read_text(encoding="utf-8").replace(
        "const API_BASE = 'http://127.0.0.1:8000';", "const API_BASE = location.origin;")
    return HTMLResponse(html)


@app.get("/chat.html")
async def chat_page():
    return FileResponse(CHAT_HTML)


@app.get("/health")
async def health():
    return {"ok": True, "mode": "demo"}


# ---------------- 导入流程（模拟） ----------------
async def run_import(task_id: str, filename: str):
    t = tasks[task_id]
    nodes = IMPORT_NODES_MD if filename.lower().endswith(".md") else IMPORT_NODES_PDF
    t["status"] = "processing"
    for node in nodes:
        t["running"] = [node]
        await asyncio.sleep(2.5 if node in ("PDF转Markdown", "向量生成") else 1.5)
        t["running"] = []
        t["done"].append(node)
    t["status"] = "completed"


@app.post("/upload")
async def upload(files: List[UploadFile] = File(...)):
    task_ids = []
    for f in files:
        await f.read()  # 演示模式不落盘
        task_id = str(uuid.uuid4())
        tasks[task_id] = {"status": "pending", "done": ["开始上传文件"], "running": [], "answer": ""}
        asyncio.create_task(run_import(task_id, f.filename or ""))
        task_ids.append(task_id)
    return {"code": 200, "message": f"文件上传成功，共 {len(task_ids)} 个（演示模式）", "task_ids": task_ids}


@app.get("/status/{task_id}")
async def status(task_id: str):
    t = tasks.get(task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="task not found")
    return {"task_id": task_id, "status": t["status"], "done_list": t["done"],
            "running_list": t["running"], "answer": t.get("answer", "")}


# ---------------- 问答流程（模拟） ----------------
class QueryRequest(BaseModel):
    query: str = Field(...)
    session_id: str = Field(None)
    is_stream: bool = Field(False)


def add_history(sid: str, role: str, text: str):
    history.setdefault(sid, []).append({"_id": str(uuid.uuid4()), "session_id": sid, "role": role,
                                       "text": text, "rewritten_query": "", "item_names": [], "ts": time.time()})


@app.post("/query")
async def query(req: QueryRequest):
    sid = req.session_id or str(uuid.uuid4())
    answer = make_answer(req.query)
    tasks[sid] = {"status": "processing", "done": [], "running": [], "answer": answer, "query": req.query}
    add_history(sid, "user", req.query)
    if req.is_stream:
        return {"message": "结果正在处理中...", "session_id": sid}
    # 非流式：模拟整体耗时后一次返回
    await asyncio.sleep(2.0)
    done = [n for step, _ in QUERY_STEPS for n in step]
    tasks[sid].update(status="completed", done=done)
    add_history(sid, "assistant", answer)
    return {"message": "处理完成！", "session_id": sid, "answer": answer, "done_list": done}


@app.get("/stream/{session_id}")
async def stream(session_id: str, request: Request):
    t = tasks.get(session_id)

    async def gen():
        yield sse("ready", {})
        if t is None:
            yield sse("error", {"error": "会话不存在"})
            return

        def progress():
            return sse("progress", {"status": t["status"], "done_list": t["done"], "running_list": t["running"]})

        for nodes, delay in QUERY_STEPS:
            t["running"] = list(nodes)
            yield progress()
            await asyncio.sleep(delay)
            if nodes[0] == "生成答案":
                break
            t["running"] = []
            t["done"].extend(nodes)
            yield progress()
        # 生成答案：逐字流式输出
        answer = t["answer"]
        for i in range(0, len(answer), 3):
            if await request.is_disconnected():
                return
            yield sse("delta", {"delta": answer[i:i + 3]})
            await asyncio.sleep(0.03)
        t["running"] = []
        t["done"].append("生成答案")
        t["status"] = "completed"
        yield progress()
        add_history(session_id, "assistant", answer)
        yield sse("final", {"answer": answer, "image_urls": []})

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"})


@app.get("/history/{session_id}")
async def get_history(session_id: str, limit: int = 50):
    return {"session_id": session_id, "items": history.get(session_id, [])[-limit:]}


@app.delete("/history/{session_id}")
async def clear_history(session_id: str):
    n = len(history.pop(session_id, []))
    return {"message": "History cleared", "deleted_count": n}


if __name__ == "__main__":
    import os
    port = int(os.getenv("DEMO_PORT", "8010"))
    print("演示服务已启动：")
    print(f"  导入页面  http://127.0.0.1:{port}/import.html")
    print(f"  问答页面  http://127.0.0.1:{port}/chat.html")
    uvicorn.run(app, host="127.0.0.1", port=port)
