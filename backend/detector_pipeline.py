import asyncio
import os
import time

import cv2
import torch
from dotenv import load_dotenv
from ultralytics import YOLOE

try:
    from backend.vlm_analyzer import analyze_full_scene_with_vlm, analyze_threat_with_vlm
except ImportError:
    from vlm_analyzer import analyze_full_scene_with_vlm, analyze_threat_with_vlm

load_dotenv()
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"

DETECTION_CLASSES = [
    "tank", "soldier", "armored vehicle", "military truck", "military vehicle",
    "rifle", "gun", "drone", "helicopter", "fire", "smoke", "explosion",
    "backpack", "person",
]


class StandaloneThreatPipeline:
    """Quick local OpenCV test runner without launching the website."""

    def __init__(self):
        self.use_cuda = torch.cuda.is_available()
        self.detector = YOLOE(os.getenv("YOLOE_MODEL", "yoloe-26s-seg.pt"))
        self.detector.set_classes(DETECTION_CLASSES)
        self.conf = float(os.getenv("CONFIDENCE_THRESHOLD", "0.25"))
        self.cooldown = float(os.getenv("VLM_COOLDOWN_SECONDS", "6"))
        self.last_eval = {}
        self.last_sweep = 0.0
        self.vlm_busy = False
        self.thermal = False

    async def trigger_target_vlm(self, frame_copy, track_id: int, label: str):
        self.vlm_busy = True
        try:
            t0 = time.time()
            report = await analyze_threat_with_vlm(frame_copy, track_id, label)
            dt = time.time() - t0
            print(
                f"[{report['status']} | {dt:.2f}s] Track #{track_id} ({label}) | "
                f"Level: {report['threat_level']} | {report['tactical_summary']}"
            )
        except Exception as exc:
            print(f"[VLM ERROR] {exc}")
        finally:
            self.vlm_busy = False

    async def trigger_sweep_vlm(self, frame_copy):
        self.vlm_busy = True
        try:
            t0 = time.time()
            report = await analyze_full_scene_with_vlm(frame_copy)
            dt = time.time() - t0
            print(
                f"[{report['status']} SWEEP | {dt:.2f}s] "
                f"Level: {report['threat_level']} | {report['tactical_summary']}"
            )
        except Exception as exc:
            print(f"[VLM SWEEP ERROR] {exc}")
        finally:
            self.vlm_busy = False

    async def run(self, source=0):
        src = int(source) if str(source).isdigit() else source
        cap = cv2.VideoCapture(src)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        print("[AEGIS-VLM] Press 't' to toggle Thermal IR simulation, 'q' to quit.")

        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                if isinstance(src, str) and src.lower().endswith((".mp4", ".avi", ".mov")):
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                break

            display = frame.copy()
            if self.thermal:
                gray = cv2.cvtColor(display, cv2.COLOR_BGR2GRAY)
                display = cv2.applyColorMap(gray, cv2.COLORMAP_INFERNO)

            results = self.detector.track(
                frame,
                persist=True,
                tracker="bytetrack.yaml",
                conf=self.conf,
                device=0 if self.use_cuda else "cpu",
                verbose=False,
            )

            now = time.time()
            if results and results[0].boxes is not None and results[0].boxes.id is not None:
                boxes = results[0].boxes.xyxy.cpu().numpy().astype(int)
                ids = results[0].boxes.id.cpu().numpy().astype(int)
                clss = results[0].boxes.cls.cpu().numpy().astype(int)

                for (x1, y1, x2, y2), tid, cid in zip(boxes, ids, clss):
                    label = self.detector.names[int(cid)]
                    cv2.rectangle(display, (x1, y1), (x2, y2), (0, 0, 255), 2)
                    cv2.putText(
                        display,
                        f"ID:{tid} {label}",
                        (x1, max(20, y1 - 8)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.55,
                        (0, 0, 255),
                        2,
                    )

                    if not self.vlm_busy and now - self.last_eval.get(int(tid), 0) > self.cooldown:
                        self.last_eval[int(tid)] = now
                        vlm_frame = frame.copy()
                        cv2.rectangle(vlm_frame, (x1, y1), (x2, y2), (0, 0, 255), 3)
                        asyncio.create_task(self.trigger_target_vlm(vlm_frame, int(tid), label))
            elif not self.vlm_busy and now - self.last_sweep > 8.0:
                self.last_sweep = now
                asyncio.create_task(self.trigger_sweep_vlm(frame.copy()))

            cv2.imshow("AEGIS-VLM Standalone Feed", display)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord("t"):
                self.thermal = not self.thermal
            await asyncio.sleep(0.001)

        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    source = os.getenv("DEFAULT_VIDEO_SOURCE", "0")
    asyncio.run(StandaloneThreatPipeline().run(source))
