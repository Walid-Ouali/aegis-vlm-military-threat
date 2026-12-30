import asyncio
import os
import re
import shutil
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

import cv2
import torch
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from ultralytics import YOLOE

try:
    from backend.database import get_recent_alerts, init_db, save_alert
    from backend.vlm_analyzer import (
        VLM_MODEL,
        analyze_full_scene_with_vlm,
        analyze_threat_with_vlm,
        chat_about_live_frame,
        encode_frame_b64,
    )
except ImportError:
    from database import get_recent_alerts, init_db, save_alert
    from vlm_analyzer import (
        VLM_MODEL,
        analyze_full_scene_with_vlm,
        analyze_threat_with_vlm,
        chat_about_live_frame,
        encode_frame_b64,
    )

load_dotenv()
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
ALLOWED_VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}

USE_CUDA = torch.cuda.is_available()
YOLO_MODEL_PATH = os.getenv("YOLOE_MODEL", "yoloe-26s-seg.pt")
DEFAULT_SOURCE = os.getenv("DEFAULT_VIDEO_SOURCE", "0")
DEFAULT_CONF = float(os.getenv("CONFIDENCE_THRESHOLD", "0.25"))
VLM_COOLDOWN = float(os.getenv("VLM_COOLDOWN_SECONDS", "6"))
SCENE_SWEEP_INTERVAL = float(os.getenv("SCENE_SWEEP_INTERVAL", "8"))
LOITERING_SECONDS = float(os.getenv("LOITERING_SECONDS", "8"))
STATUS_HOLD_SECONDS = float(os.getenv("STATUS_HOLD_SECONDS", "30"))

# Concrete appearance-based military & anomaly classes for YOLOE-26
DETECTION_CLASSES = [
    "tank",
    "soldier",
    "armored vehicle",
    "military truck",
    "military vehicle",
    "rifle",
    "gun",
    "drone",
    "helicopter",
    "fire",
    "smoke",
    "explosion",
    "backpack",
    "person",
]

stream_state = {
    "source": DEFAULT_SOURCE,
    "thermal": False,
    "clahe_night": False,
    "conf": DEFAULT_CONF,
    "paused": False,
    "restart_requested": False,
    "running": True,
    "fps": 0.0,
    "stream_connected": False,
    "vlm_busy": False,
    "active_tracks": 0,
    "scene_status": "SAFE",  # SAFE | ANOMALY | THREAT
    "scene_message": "Sector clear — No danger or anomalies detected.",
    "last_checked": "--:--:--",
}

STATUS_SEVERITY = {"SAFE": 0, "ANOMALY": 1, "THREAT": 2}
# Latest verdict per track (0 = full-scene sweep) for the current source: {track_id: (time, report)}
recent_verdicts = {}

latest_jpeg: Optional[bytes] = None
latest_raw_frame = None
frame_lock = threading.Lock()
ws_clients: List[WebSocket] = []
main_loop: Optional[asyncio.AbstractEventLoop] = None
detector: Optional[YOLOE] = None


class StreamConfigUpdate(BaseModel):
    source: str
    thermal: bool = False
    clahe_night: bool = False
    conf: float = DEFAULT_CONF


class PlaybackRequest(BaseModel):
    action: str  # "play" | "pause" | "toggle" | "restart"


class ChatRequest(BaseModel):
    question: str


def list_local_videos() -> List[dict]:
    videos = []
    for p in sorted(DATA_DIR.iterdir()):
        if p.is_file() and p.suffix.lower() in ALLOWED_VIDEO_EXTS:
            videos.append(
                {
                    "name": p.name,
                    "path": f"data/{p.name}",
                    "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
                }
            )
    return videos


def resolve_source(raw: str):
    cleaned = str(raw).strip()
    if cleaned.isdigit():
        return int(cleaned)
    if cleaned.startswith(("http://", "https://", "rtsp://")):
        return cleaned
    candidate = PROJECT_ROOT / cleaned
    if candidate.exists():
        return str(candidate)
    return cleaned


def is_local_video(raw: str) -> bool:
    return Path(str(raw)).suffix.lower() in ALLOWED_VIDEO_EXTS


def apply_night_clahe(frame):
    lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    merged = cv2.merge((clahe.apply(l_ch), a_ch, b_ch))
    return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)


def draw_tactical_hud(frame, fps: float, active_tracks: int, mode_label: str):
    h, w = frame.shape[:2]
    status = stream_state["scene_status"]
    if status == "THREAT":
        accent = (0, 60, 255)      # Red
        status_text = "STATUS: DANGER / THREAT DETECTED"
    elif status == "ANOMALY":
        accent = (0, 180, 255)     # Amber/Orange
        status_text = "STATUS: ANOMALY DETECTED"
    else:
        accent = (0, 230, 120)     # Green
        status_text = "STATUS: ALL CLEAR - NO DANGER"

    # Center reticle
    cx, cy = w // 2, h // 2
    cv2.line(frame, (cx - 22, cy), (cx - 8, cy), accent, 1)
    cv2.line(frame, (cx + 8, cy), (cx + 22, cy), accent, 1)
    cv2.line(frame, (cx, cy - 22), (cx, cy - 8), accent, 1)
    cv2.line(frame, (cx, cy + 8), (cx, cy + 22), accent, 1)

    # Top status bar pill
    cv2.rectangle(frame, (12, 10), (min(w - 12, 460), 42), (10, 15, 25), -1)
    cv2.rectangle(frame, (12, 10), (min(w - 12, 460), 42), accent, 1)
    cv2.putText(
        frame, status_text, (22, 31),
        cv2.FONT_HERSHEY_SIMPLEX, 0.58, accent, 2, cv2.LINE_AA
    )

    if stream_state["paused"]:
        cv2.putText(
            frame, "PAUSED", (max(20, w - 120), 34),
            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 255), 2, cv2.LINE_AA
        )

    ts = time.strftime("%H:%M:%S")
    cv2.putText(
        frame,
        f"MODE: {mode_label} | FPS: {fps:.1f} | TRACKS: {active_tracks} | {ts}",
        (16, h - 18),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.5,
        accent,
        1,
        cv2.LINE_AA,
    )
    return frame


async def broadcast_ws(message: dict):
    stale = []
    for ws in ws_clients:
        try:
            await ws.send_json(message)
        except Exception:
            stale.append(ws)
    for ws in stale:
        if ws in ws_clients:
            ws_clients.remove(ws)


def update_scene_status(report: dict, track_id: int) -> dict:
    """Record a verdict and return the one the banner should show.

    The most severe recent verdict wins (newest on a tie), so SAFE on one target cannot
    hide a THREAT on another. A verdict ends when its own track is re-checked or after
    STATUS_HOLD_SECONDS.
    """
    now = time.monotonic()
    recent_verdicts[track_id] = (now, report)
    # Copy first: the video thread may clear the dict on a source change
    items = list(recent_verdicts.items())
    for tid, (seen, _) in items:
        if now - seen > STATUS_HOLD_SECONDS:
            recent_verdicts.pop(tid, None)
    live = [verdict for _, verdict in items if now - verdict[0] <= STATUS_HOLD_SECONDS]
    _, shown = max(live, key=lambda v: (STATUS_SEVERITY[v[1]["status"]], v[0]))
    stream_state["scene_status"] = shown["status"]
    stream_state["scene_message"] = shown["tactical_summary"]
    stream_state["last_checked"] = report["timestamp"]
    return shown


async def publish_assessment(report: dict, crop_copy, track_id: int, label: str, latency: float, source: str):
    snapshot_b64 = ""
    if crop_copy is not None and crop_copy.size > 0:
        snapshot_b64 = encode_frame_b64(crop_copy, max_dim=240, quality=75)

    ts = time.strftime("%H:%M:%S")
    enriched = {
        **report,
        "track_id": track_id,
        "detected_class": label,
        "timestamp": ts,
        "latency_sec": latency,
        "snapshot_b64": snapshot_b64,
    }
    enriched["id"] = save_alert(enriched)

    await broadcast_ws({"type": "VLM_ALERT", "payload": enriched})
    # The feed changed while the VLM was thinking: log the verdict, but leave the banner alone
    if source != stream_state["source"]:
        return

    shown = update_scene_status(enriched, track_id)
    await broadcast_ws(
        {
            "type": "STATUS_UPDATE",
            "payload": {
                "status": stream_state["scene_status"],
                "message": stream_state["scene_message"],
                "last_checked": ts,
                "anomaly_type": shown.get("anomaly_type", "NONE"),
                "threat_level": shown.get("threat_level", "NONE"),
            },
        }
    )


async def run_target_vlm_worker(frame_copy, crop_copy, track_id: int, label: str, behavior_note: str, source: str):
    stream_state["vlm_busy"] = True
    try:
        t0 = time.time()
        report = await analyze_threat_with_vlm(frame_copy, track_id, label, behavior_note)
        await publish_assessment(report, crop_copy, track_id, label, round(time.time() - t0, 2), source)
    except Exception as exc:
        await broadcast_ws(
            {"type": "SYSTEM_NOTICE", "payload": {"level": "WARNING", "message": f"VLM error (verify Ollama is running {VLM_MODEL}): {exc}"}}
        )
    finally:
        stream_state["vlm_busy"] = False


async def run_scene_sweep_worker(frame_copy, source: str):
    stream_state["vlm_busy"] = True
    try:
        t0 = time.time()
        report = await analyze_full_scene_with_vlm(frame_copy)
        await publish_assessment(report, frame_copy, 0, "FULL_SCENE_SWEEP", round(time.time() - t0, 2), source)
    except Exception as exc:
        await broadcast_ws(
            {"type": "SYSTEM_NOTICE", "payload": {"level": "WARNING", "message": f"VLM sweep error (verify Ollama is running {VLM_MODEL}): {exc}"}}
        )
    finally:
        stream_state["vlm_busy"] = False


def video_worker():
    global latest_jpeg, latest_raw_frame, detector

    detector = YOLOE(YOLO_MODEL_PATH)
    detector.set_classes(DETECTION_CLASSES)

    current_source = stream_state["source"]
    cap = cv2.VideoCapture(resolve_source(current_source))
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    last_vlm_eval = {}
    track_first_seen = {}
    last_scene_sweep = 0.0
    last_detection_time = time.time()
    prev_t = time.time()

    while stream_state["running"]:
        # Switch video/camera source dynamically
        if stream_state["source"] != current_source:
            cap.release()
            current_source = stream_state["source"]
            cap = cv2.VideoCapture(resolve_source(current_source))
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            last_vlm_eval.clear()
            track_first_seen.clear()
            recent_verdicts.clear()
            last_scene_sweep = 0.0
            stream_state["paused"] = False
            stream_state["scene_status"] = "SAFE"
            stream_state["scene_message"] = f"Scanning new feed: {current_source}"

        # Restart local video from frame 0
        if stream_state["restart_requested"]:
            stream_state["restart_requested"] = False
            if is_local_video(current_source):
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                last_vlm_eval.clear()
                track_first_seen.clear()
                last_scene_sweep = 0.0
                stream_state["paused"] = False

        # Hold current frame when paused
        if stream_state["paused"]:
            if latest_raw_frame is not None:
                paused_view = draw_tactical_hud(
                    latest_raw_frame.copy(), stream_state["fps"], stream_state["active_tracks"], "PAUSED"
                )
                ok, jpeg = cv2.imencode(".jpg", paused_view, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                if ok:
                    with frame_lock:
                        latest_jpeg = jpeg.tobytes()
            time.sleep(0.08)
            continue

        ret, frame = cap.read()
        if not ret:
            if is_local_video(current_source):
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue
            stream_state["stream_connected"] = False
            time.sleep(0.1)
            continue

        stream_state["stream_connected"] = True
        now = time.time()
        dt = max(now - prev_t, 1e-4)
        stream_state["fps"] = 0.85 * stream_state["fps"] + 0.15 * (1.0 / dt)
        prev_t = now

        if stream_state["clahe_night"]:
            frame = apply_night_clahe(frame)

        display_frame = frame.copy()
        mode_label = "OPTICAL"
        if stream_state["thermal"]:
            gray = cv2.cvtColor(display_frame, cv2.COLOR_BGR2GRAY)
            display_frame = cv2.applyColorMap(gray, cv2.COLORMAP_INFERNO)
            mode_label = "THERMAL-IR"
        elif stream_state["clahe_night"]:
            mode_label = "NIGHT-CLAHE"

        results = detector.track(
            frame,
            persist=True,
            tracker="bytetrack.yaml",
            conf=stream_state["conf"],
            device=0 if USE_CUDA else "cpu",
            verbose=False,
        )

        active_tracks = 0
        if results and results[0].boxes is not None and results[0].boxes.id is not None:
            boxes = results[0].boxes.xyxy.cpu().numpy().astype(int)
            ids = results[0].boxes.id.cpu().numpy().astype(int)
            clss = results[0].boxes.cls.cpu().numpy().astype(int)
            confs = results[0].boxes.conf.cpu().numpy()
            active_tracks = len(ids)
            last_detection_time = now

            h_img, w_img = frame.shape[:2]
            for (x1, y1, x2, y2), track_id, cls_id, score in zip(boxes, ids, clss, confs):
                tid = int(track_id)
                label = detector.names[int(cls_id)]
                track_first_seen.setdefault(tid, now)
                dwell_sec = now - track_first_seen[tid]

                is_hazard_cls = label in {"fire", "smoke", "explosion", "backpack"}
                is_mil_cls = label in {
                    "tank", "soldier", "armored vehicle", "military truck",
                    "military vehicle", "rifle", "gun", "drone", "helicopter",
                }
                box_color = (0, 60, 255) if is_mil_cls else ((0, 180, 255) if is_hazard_cls else (0, 220, 120))

                tag = f"ID:{tid} {label.upper()} {score:.2f}"
                behavior_note = ""
                if dwell_sec >= LOITERING_SECONDS:
                    tag += f" [LOITERING {int(dwell_sec)}s]"
                    behavior_note = f"Target has lingered in the scene for {int(dwell_sec)} seconds (possible loitering anomaly)"
                    box_color = (0, 180, 255)

                cv2.rectangle(display_frame, (x1, y1), (x2, y2), box_color, 2)
                cv2.putText(
                    display_frame, tag, (x1, max(22, y1 - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, box_color, 2, cv2.LINE_AA
                )

                if (
                    not stream_state["vlm_busy"]
                    and (now - last_vlm_eval.get(tid, 0) > VLM_COOLDOWN)
                    and main_loop is not None
                ):
                    last_vlm_eval[tid] = now
                    vlm_frame = frame.copy()
                    cv2.rectangle(vlm_frame, (x1, y1), (x2, y2), (0, 0, 255), 3)
                    pad = 16
                    crop = frame[
                        max(0, y1 - pad):min(h_img, y2 + pad),
                        max(0, x1 - pad):min(w_img, x2 + pad),
                    ].copy()
                    asyncio.run_coroutine_threadsafe(
                        run_target_vlm_worker(vlm_frame, crop, tid, label, behavior_note, current_source),
                        main_loop,
                    )
        else:
            # No YOLO targets detected -> periodic full-scene VLM sweep to detect subtle anomalies OR confirm NO DANGER
            if (
                not stream_state["vlm_busy"]
                and (now - last_scene_sweep > SCENE_SWEEP_INTERVAL)
                and (now - last_detection_time > 2.5)
                and main_loop is not None
            ):
                last_scene_sweep = now
                asyncio.run_coroutine_threadsafe(
                    run_scene_sweep_worker(frame.copy(), current_source),
                    main_loop,
                )

        stream_state["active_tracks"] = active_tracks
        display_frame = draw_tactical_hud(display_frame, stream_state["fps"], active_tracks, mode_label)

        ok, jpeg = cv2.imencode(".jpg", display_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if ok:
            with frame_lock:
                latest_jpeg = jpeg.tobytes()
                latest_raw_frame = frame.copy()

        # Pace local video files slightly so high FPS doesn't play in fast-forward
        if is_local_video(current_source):
            time.sleep(0.025)

    cap.release()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global main_loop
    init_db()
    main_loop = asyncio.get_running_loop()
    threading.Thread(target=video_worker, daemon=True).start()
    yield
    stream_state["running"] = False


app = FastAPI(title="AEGIS-VLM Military & Anomaly C2 API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def mjpeg_generator():
    while stream_state["running"]:
        with frame_lock:
            frame_bytes = latest_jpeg
        if frame_bytes:
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame_bytes + b"\r\n"
        time.sleep(0.03)


@app.get("/video_feed")
def video_feed():
    return StreamingResponse(
        mjpeg_generator(), media_type="multipart/x-mixed-replace; boundary=frame"
    )


@app.get("/api/health")
def health():
    return {
        "status": "online",
        "cuda_available": USE_CUDA,
        "gpu_name": torch.cuda.get_device_name(0) if USE_CUDA else "CPU",
        "yolo_model": YOLO_MODEL_PATH,
        "vlm_model": VLM_MODEL,
        "stream": stream_state,
    }


@app.get("/api/videos")
def get_videos():
    return {"videos": list_local_videos()}


@app.post("/api/videos/upload")
async def upload_video(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename.")
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format '{ext}'. Upload .mp4, .avi, .mov, .mkv, or .webm.",
        )

    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(file.filename).stem).strip("_") or "video"
    safe_name = f"{safe_stem}{ext}"
    dest = DATA_DIR / safe_name

    with dest.open("wb") as out_f:
        shutil.copyfileobj(file.file, out_f)

    rel_path = f"data/{safe_name}"
    stream_state["source"] = rel_path
    stream_state["paused"] = False
    return {"status": "uploaded", "path": rel_path, "videos": list_local_videos()}


@app.post("/api/drone/config")
def update_drone_config(cfg: StreamConfigUpdate):
    stream_state["source"] = cfg.source
    stream_state["thermal"] = cfg.thermal
    stream_state["clahe_night"] = cfg.clahe_night
    stream_state["conf"] = cfg.conf
    stream_state["paused"] = False
    return {"status": "updated", "config": stream_state}


@app.post("/api/drone/playback")
def control_playback(req: PlaybackRequest):
    act = req.action.lower()
    if act == "pause":
        stream_state["paused"] = True
    elif act == "play":
        stream_state["paused"] = False
    elif act == "toggle":
        stream_state["paused"] = not stream_state["paused"]
    elif act == "restart":
        stream_state["restart_requested"] = True
        stream_state["paused"] = False
    else:
        raise HTTPException(status_code=400, detail="Invalid playback action.")
    return {"paused": stream_state["paused"]}


@app.get("/api/alerts")
def list_alerts(limit: int = 50):
    return {"alerts": get_recent_alerts(limit=limit)}


@app.post("/api/vlm/chat")
async def tactical_chat(req: ChatRequest):
    with frame_lock:
        frame = None if latest_raw_frame is None else latest_raw_frame.copy()
    if frame is None:
        raise HTTPException(status_code=503, detail="No live video frame available yet.")
    try:
        answer = await chat_about_live_frame(frame, req.question)
        return {
            "question": req.question,
            "answer": answer,
            "timestamp": time.strftime("%H:%M:%S"),
            "model": VLM_MODEL,
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"VLM chat failed: {exc}")


@app.websocket("/ws/alerts")
async def websocket_alerts(websocket: WebSocket):
    await websocket.accept()
    ws_clients.append(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        if websocket in ws_clients:
            ws_clients.remove(websocket)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host=os.getenv("BACKEND_HOST", "0.0.0.0"),
        port=int(os.getenv("BACKEND_PORT", "8000")),
        reload=False,
    )
