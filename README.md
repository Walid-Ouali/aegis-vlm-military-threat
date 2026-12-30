# AEGIS-VLM v3 — Military Threat, Anomaly & Safe-State Detection C2

**Institution:** École Marocaine des Sciences de l'Ingénieur (EMSI Orangers)  
**Class:** 5IADO-G1 (2026–2027)  
**Supervisor:** Mme. Kaoutar Karboub  
**Team:** Walid Ouali & Pasri Mohamed Amine  

---

## Key Features in v3

1. **Upload & Play Videos Directly in the Website:** Click **ADD VIDEO** to upload `.mp4/.avi/.mov` files into `data/`, switch between uploaded videos in one click, and use **PLAY / PAUSE / RESTART** controls with auto-looping.
2. **Military & Anomaly Detection (`YOLOE-26` + `ByteTrack`):** Open-vocabulary detection of `tank`, `soldier`, `armored vehicle`, `military truck`, `rifle`, `drone`, `helicopter`, `fire`, `smoke`, `explosion`, `backpack`, and `person`, plus automatic **loitering detection** (> 8 seconds).
3. **3-State Live Safety System (`SAFE` / `ANOMALY` / `THREAT`):**
   - **Green (`ALL CLEAR — NO DANGER DETECTED`)**: Confirmed via periodic full-scene VLM sweeps even when zero targets are detected, and when civilian scenes are harmless.
   - **Amber (`ANOMALY DETECTED`)**: Fire, smoke, abandoned bags, loitering, or suspicious posture.
   - **Red (`DANGER — ACTIVE THREAT DETECTED`)**: Armed personnel, weapons, tanks, military convoys, or combat.
4. **Phone-as-Drone Ready:** Paste your phone's IP Webcam or RTSP URL into the top bar and click **PLAY / LINK**.
5. **Tactical VLM Chat & Incident Archive:** Ask live questions about the current frame and filter/export logged assessments (`THREAT`, `ANOMALY`, `SAFE`).

---

## Quick Start (Windows with Native Ollama)

### First-Time Setup
1. Open the **Ollama** app on Windows.
2. Open this folder (`aegis-vlm-military-threat-pfa`) in VS Code and run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```
   *(Installs `qwen3-vl:4b`, CUDA PyTorch for your NVIDIA RTX GPU, `python-multipart`, and React dependencies with the Vite 6 compatible React plugin.)*

### Daily 1-Click Launch (After First Setup)
1. Ensure **Ollama** is running in your taskbar.
2. Double-click **`run.bat`** — it launches both the backend (`localhost:8000`) and website (`localhost:5173`) and opens your browser automatically.

---

## Manual Commands
```cmd
:: Terminal 1 (Backend)
.\.venv\Scripts\uvicorn backend.main:app --host 0.0.0.0 --port 8000

:: Terminal 2 (Frontend)
cd frontend
npm run dev
```
Open **http://localhost:5173** in your browser.
