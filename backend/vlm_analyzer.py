import base64
import os
from typing import Annotated, List, Literal

import cv2
import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv()

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
OLLAMA_URL = f"{OLLAMA_HOST}/api/chat"
VLM_MODEL = os.getenv("VLM_MODEL", "qwen3-vl:4b")
VLM_THINK = os.getenv("VLM_THINK", "false").lower() == "true"
VLM_NUM_CTX = int(os.getenv("VLM_NUM_CTX", "2048"))
MAX_SIZE = int(os.getenv("MAX_IMAGE_SIZE", "640"))


# Length limits matter: without them the model can repeat itself until num_ctx is full,
# which cuts the JSON and loses the whole verdict.
class TacticalAssessment(BaseModel):
    status: Literal["SAFE", "ANOMALY", "THREAT"] = Field(
        description="SAFE if there is no danger, ANOMALY if unusual/suspicious event, THREAT if clear military or weapon danger"
    )
    is_real_threat: bool = Field(
        description="True only if there is an active security/military threat; False if calm or benign"
    )
    anomaly_detected: bool = Field(
        description="True if any anomaly is present (fire, smoke, intrusion, loitering, abandoned item, camouflage, unusual movement)"
    )
    anomaly_type: Literal[
        "NONE",
        "WEAPON_OR_COMBAT",
        "MILITARY_MOVEMENT",
        "UNAUTHORIZED_INTRUSION",
        "LOITERING",
        "FIRE_OR_SMOKE",
        "ABANDONED_OBJECT",
        "SUSPICIOUS_BEHAVIOR",
    ]
    threat_level: Literal["NONE", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
    subject_classification: Literal[
        "NO_TARGET",
        "CIVILIAN",
        "ARMED_PERSONNEL",
        "MILITARY_VEHICLE",
        "SUSPICIOUS_OBJECT",
        "UAV_DRONE",
        "HAZARD_FIRE_SMOKE",
        "UNKNOWN",
    ]
    detected_weapons_or_gear: List[Annotated[str, Field(max_length=60)]] = Field(
        default_factory=list,
        max_length=8,
        description="Visible weapons, armor, camouflage, smoke/fire, or tactical gear (empty list if none)",
    )
    tactical_summary: str = Field(
        max_length=300,
        description="Concise 1-sentence report. If safe, clearly state there is no danger."
    )
    recommended_action: str = Field(
        max_length=200,
        description="Operator instruction (e.g., 'All clear - continue routine monitoring', 'Investigate anomaly', 'Alert defense unit')"
    )


def encode_frame_b64(frame, max_dim: int = MAX_SIZE, quality: int = 85) -> str:
    """Resize frame to respect 8 GB VRAM budget and encode as base64 JPEG."""
    h, w = frame.shape[:2]
    if max(h, w) > max_dim:
        scale = max_dim / float(max(h, w))
        frame = cv2.resize(
            frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA
        )
    ok, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("Failed to JPEG-encode frame for VLM analysis.")
    return base64.b64encode(buffer).decode("utf-8")


def drop_cut_sentence(text: str) -> str:
    """Remove an unfinished last sentence, left when the model hits a length limit."""
    end = text.rfind(". ")
    return text if text.endswith((".", "!", "?")) or end < 0 else text[: end + 1]


async def _call_vlm_structured(b64_img: str, prompt: str) -> dict:
    payload = {
        "model": VLM_MODEL,
        "messages": [{"role": "user", "content": prompt, "images": [b64_img]}],
        "format": TacticalAssessment.model_json_schema(),
        "stream": False,
        "options": {"temperature": 0.1, "num_ctx": VLM_NUM_CTX},
    }
    async with httpx.AsyncClient(timeout=90.0) as client:
        response = await client.post(OLLAMA_URL, json=payload)
        response.raise_for_status()
        content = response.json()["message"]["content"]
        report = TacticalAssessment.model_validate_json(content).model_dump()
        report["tactical_summary"] = drop_cut_sentence(report["tactical_summary"])
        return report


async def analyze_threat_with_vlm(
    annotated_frame, track_id: int, detected_class: str, behavior_note: str = ""
) -> dict:
    """Analyze a specific detected target for military threats, anomalies, or safe status."""
    b64_img = encode_frame_b64(annotated_frame, max_dim=MAX_SIZE, quality=85)
    extra = f" Behavioral note: {behavior_note}." if behavior_note else ""

    prompt = (
        f"You are an AI Military & Anomaly Surveillance Analyst. "
        f"Target Track #{track_id} (detected as '{detected_class}') is inside the red box.{extra} "
        f"Determine objectively whether this is: "
        f"1) SAFE (no danger, ordinary civilian or harmless scene -> status='SAFE', threat_level='NONE', is_real_threat=false, anomaly_detected=false), "
        f"2) ANOMALY (unusual event like fire, smoke, loitering, unattended bag, or suspicious posture -> status='ANOMALY'), or "
        f"3) THREAT (weapons, armed soldiers, tanks, military convoy, combat -> status='THREAT'). "
        f"Do not exaggerate harmless scenes. Return strict JSON."
    )
    return await _call_vlm_structured(b64_img, prompt)


async def analyze_full_scene_with_vlm(frame) -> dict:
    """Periodic full-frame sweep when YOLO finds no objects: detects subtle anomalies or confirms NO DANGER."""
    b64_img = encode_frame_b64(frame, max_dim=MAX_SIZE, quality=85)

    prompt = (
        "You are an AI Military & Anomaly Surveillance Analyst performing a routine area sweep. "
        "The fast object detector may have missed something, so judge only what you see in the image. "
        "First look for people, vehicles, aircraft, weapons, fire and smoke, then decide objectively: "
        "1) THREAT (weapons, armed soldiers, tanks, military vehicles or aircraft, combat -> status='THREAT'), "
        "2) ANOMALY (fire, smoke, explosion, camouflaged person, abandoned object, damaged infrastructure -> status='ANOMALY'), or "
        "3) SAFE (ordinary civilian or empty scene -> status='SAFE', threat_level='NONE', is_real_threat=false, "
        "anomaly_detected=false, anomaly_type='NONE'). "
        "Do not exaggerate harmless scenes. Write one short sentence in tactical_summary. Return strict JSON."
    )
    return await _call_vlm_structured(b64_img, prompt)


async def chat_about_live_frame(frame, question: str) -> str:
    """Interactive C2 operator Q&A grounded in the current live UAV frame."""
    b64_img = encode_frame_b64(frame, max_dim=MAX_SIZE, quality=85)

    system_prompt = (
        "You are AEGIS-VLM, a concise military surveillance and anomaly assistant. "
        "Answer strictly based on what is visible in the live frame. "
        "If there is no danger or anomaly visible, state that clearly."
    )
    payload = {
        "model": VLM_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": question, "images": [b64_img]},
        ],
        "stream": False,
        "options": {"temperature": 0.2, "num_ctx": VLM_NUM_CTX},
    }
    async with httpx.AsyncClient(timeout=90.0) as client:
        response = await client.post(OLLAMA_URL, json=payload)
        response.raise_for_status()
        return response.json()["message"]["content"].strip()
