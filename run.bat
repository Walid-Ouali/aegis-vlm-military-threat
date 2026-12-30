@echo off
echo Starting AEGIS-VLM Backend (port 8000) and C2 Website (port 5173)...
echo Make sure the Ollama app is running in your taskbar!
start "AEGIS Backend" cmd /k ".\.venv\Scripts\uvicorn backend.main:app --host 0.0.0.0 --port 8000"
start "AEGIS Frontend" cmd /k "cd frontend && npm run dev"
timeout /t 4 >nul
start http://localhost:5173
