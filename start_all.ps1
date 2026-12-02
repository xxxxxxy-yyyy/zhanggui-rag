# 掌柜智库 一键启动：数据库容器 + 导入服务(8000) + 问答服务(8001)
# 用法：在 PowerShell 中运行
#   powershell -ExecutionPolicy Bypass -File .\start_all.ps1
# 前提：Docker Desktop 已打开（左下角 Engine running）

$root = $PSScriptRoot
$docker = (Get-Command docker -ErrorAction SilentlyContinue).Source
if (-not $docker) { $docker = "C:\Program Files\Docker\Docker\resources\bin\docker.exe" }  # Docker Desktop 默认安装位置

Write-Host "1/3 启动 Milvus / MinIO / MongoDB 容器..."
Push-Location $root
& $docker compose up -d
Pop-Location
if ($LASTEXITCODE -ne 0) { Write-Host "容器启动失败：请先打开 Docker Desktop，等左下角显示 Engine running 再运行本脚本"; exit 1 }

# 系统里设置了一个可能未开启的代理(HTTP_PROXY)，服务进程里清掉它，并让本机地址不走代理
$prep = "Set-Location '$root'; Remove-Item Env:HTTP_PROXY,Env:HTTPS_PROXY,Env:http_proxy,Env:https_proxy -ErrorAction SilentlyContinue; " +
        "`$env:NO_PROXY='localhost,127.0.0.1'; `$env:PYTHONIOENCODING='utf-8'; "

Write-Host "2/3 启动导入服务（新窗口，端口 8000）..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", "$prep `$host.UI.RawUI.WindowTitle='掌柜智库-导入服务 8000'; .\.venv\Scripts\python.exe -m app.import_process.api.file_import_service"

Write-Host "3/3 启动问答服务（新窗口，端口 8001）..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", "$prep `$host.UI.RawUI.WindowTitle='掌柜智库-问答服务 8001'; .\.venv\Scripts\python.exe -m app.query_process.api.query_service"

Write-Host ""
Write-Host "约 40 秒后可以打开："
Write-Host "  导入页面  http://127.0.0.1:8000/import.html"
Write-Host "  问答页面  http://127.0.0.1:8001/chat.html"
Write-Host "关闭服务：直接关掉那两个 PowerShell 窗口。"
