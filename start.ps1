# ==============================================================================
# AEGIS-VLM v3 // First-Time Setup & Launch Script (Windows PowerShell)
# Prerequisite: Make sure native Windows Ollama app is open (localhost:11434)
# ==============================================================================

$ErrorActionPreference = "Stop"

Write-Host "[1/4] Pulling Qwen3-VL 4B model in Ollama (RTX 4060 8 GB VRAM)..." -ForegroundColor Cyan
ollama pull qwen3-vl:4b

Write-Host "[2/4] Setting up Python virtual environment & CUDA PyTorch..." -ForegroundColor Cyan
if (!(Test-Path ".venv")) {
    python -m venv .venv
}
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\pip install --force-reinstall torch torchvision --index-url https://download.pytorch.org/whl/cu126

Write-Host "[3/4] Installing React C2 frontend packages..." -ForegroundColor Cyan
Push-Location frontend
npm install
Pop-Location

Write-Host "[4/4] Launching Backend (port 8000) & C2 Website (port 5173)..." -ForegroundColor Green
Start-Process cmd -ArgumentList "/k", "cd /d `"$PWD`" && .\.venv\Scripts\uvicorn backend.main:app --host 0.0.0.0 --port 8000"
Start-Process cmd -ArgumentList "/k", "cd /d `"$PWD\frontend`" && npm run dev"

Write-Host ""
Write-Host "AEGIS-VLM v3 Ready -> Open http://localhost:5173 in your browser." -ForegroundColor Green
