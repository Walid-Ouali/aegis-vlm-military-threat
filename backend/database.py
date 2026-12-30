import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "alerts.db"


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                track_id INTEGER NOT NULL,
                detected_class TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'SAFE',
                is_real_threat INTEGER NOT NULL,
                anomaly_detected INTEGER NOT NULL DEFAULT 0,
                anomaly_type TEXT NOT NULL DEFAULT 'NONE',
                threat_level TEXT NOT NULL,
                subject_classification TEXT NOT NULL,
                detected_weapons_or_gear TEXT NOT NULL,
                tactical_summary TEXT NOT NULL,
                recommended_action TEXT NOT NULL,
                snapshot_b64 TEXT
            )
            """
        )
        # Safe migration for existing alerts.db files
        existing_cols = {
            row[1] for row in conn.execute("PRAGMA table_info(alerts)").fetchall()
        }
        migrations = [
            ("status", "TEXT NOT NULL DEFAULT 'SAFE'"),
            ("anomaly_detected", "INTEGER NOT NULL DEFAULT 0"),
            ("anomaly_type", "TEXT NOT NULL DEFAULT 'NONE'"),
        ]
        for col_name, col_def in migrations:
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE alerts ADD COLUMN {col_name} {col_def}")
        conn.commit()


def save_alert(alert: Dict[str, Any]) -> int:
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute(
            """
            INSERT INTO alerts (
                timestamp, track_id, detected_class, status, is_real_threat,
                anomaly_detected, anomaly_type, threat_level,
                subject_classification, detected_weapons_or_gear,
                tactical_summary, recommended_action, snapshot_b64
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                alert.get("timestamp", ""),
                int(alert.get("track_id", -1)),
                alert.get("detected_class", "scene"),
                alert.get("status", "SAFE"),
                1 if alert.get("is_real_threat") else 0,
                1 if alert.get("anomaly_detected") else 0,
                alert.get("anomaly_type", "NONE"),
                alert.get("threat_level", "NONE"),
                alert.get("subject_classification", "NO_TARGET"),
                json.dumps(alert.get("detected_weapons_or_gear", [])),
                alert.get("tactical_summary", ""),
                alert.get("recommended_action", ""),
                alert.get("snapshot_b64", ""),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_recent_alerts(limit: int = 50) -> List[Dict[str, Any]]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    results = []
    for row in rows:
        item = dict(row)
        item["is_real_threat"] = bool(item["is_real_threat"])
        item["anomaly_detected"] = bool(item.get("anomaly_detected", 0))
        try:
            item["detected_weapons_or_gear"] = json.loads(
                item["detected_weapons_or_gear"]
            )
        except Exception:
            item["detected_weapons_or_gear"] = []
        results.append(item)
    return results
