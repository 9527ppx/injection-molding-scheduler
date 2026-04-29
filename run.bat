@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

cd /d "%~dp0"

echo ============================================
echo  注塑排产工具 - 启动中...
echo  浏览器访问 http://localhost:8501
echo  关闭此窗口即可停止服务
echo ============================================
echo.

start "" http://localhost:8501

"E:\Users\Piano\Desktop\test\.venv\Scripts\streamlit.exe" run app.py ^
  --server.headless true ^
  --server.port 8501 ^
  --browser.gatherUsageStats false ^
  --server.runOnSave true

pause
