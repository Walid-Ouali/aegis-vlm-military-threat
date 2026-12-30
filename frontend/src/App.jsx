import { useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Download,
  Flame,
  History,
  MessageSquare,
  Moon,
  Pause,
  Play,
  Radio,
  RotateCcw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Upload,
  Video,
  Wifi,
} from "lucide-react";

const API_BASE = "http://localhost:8000";
const WS_URL = "ws://localhost:8000/ws/alerts";

const STATUS_BANNER = {
  SAFE: {
    box: "border-emerald-500/60 bg-emerald-950/40 text-emerald-200",
    title: "ALL CLEAR — NO DANGER DETECTED",
    Icon: ShieldCheck,
    iconColor: "text-emerald-400",
  },
  ANOMALY: {
    box: "border-amber-500/70 bg-amber-950/40 text-amber-100",
    title: "ANOMALY DETECTED — INVESTIGATE SECTOR",
    Icon: AlertTriangle,
    iconColor: "text-amber-400",
  },
  THREAT: {
    box: "border-red-500 bg-red-950/60 text-red-100",
    title: "DANGER — ACTIVE THREAT DETECTED",
    Icon: ShieldAlert,
    iconColor: "text-red-400 animate-pulse",
  },
};

const LEVEL_STYLES = {
  NONE: "border-emerald-500/40 bg-emerald-950/20 text-emerald-200",
  LOW: "border-teal-500/40 bg-teal-950/25 text-teal-200",
  MEDIUM: "border-amber-500/50 bg-amber-950/30 text-amber-200",
  HIGH: "border-orange-500/60 bg-orange-950/35 text-orange-100",
  CRITICAL: "border-red-500 bg-red-950/55 text-red-100",
};

const BADGE_STYLES = {
  NONE: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40",
  LOW: "bg-teal-500/20 text-teal-300 border-teal-500/40",
  MEDIUM: "bg-amber-500/20 text-amber-300 border-amber-500/40",
  HIGH: "bg-orange-500/20 text-orange-300 border-orange-500/40",
  CRITICAL: "bg-red-500/30 text-red-200 border-red-500",
};

export default function App() {
  const [activeTab, setActiveTab] = useState("command");
  const [droneUrl, setDroneUrl] = useState("0");
  const [thermal, setThermal] = useState(false);
  const [claheNight, setClaheNight] = useState(false);
  const [paused, setPaused] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);
  const [health, setHealth] = useState(null);
  const [videos, setVideos] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [alerts, setAlerts] = useState([]);
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [statusMsg, setStatusMsg] = useState("");
  const fileInputRef = useRef(null);

  const [sceneBanner, setSceneBanner] = useState({
    status: "SAFE",
    message: "Sector clear — No danger or anomalies detected.",
    last_checked: "--:--:--",
    anomaly_type: "NONE",
  });

  // Tactical VLM Chat
  const [chatInput, setChatInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [chatHistory, setChatHistory] = useState([
    {
      role: "assistant",
      text: "AEGIS-VLM online. Upload a video or link your phone drone, then ask any question about threats, anomalies, or whether the area is safe.",
      time: "--:--:--",
    },
  ]);

  const loadVideos = () => {
    fetch(`${API_BASE}/api/videos`)
      .then((r) => r.json())
      .then((data) => {
        if (Array.isArray(data.videos)) setVideos(data.videos);
      })
      .catch(() => {});
  };

  useEffect(() => {
    loadVideos();

    fetch(`${API_BASE}/api/health`)
      .then((r) => r.json())
      .then((data) => {
        setHealth(data);
        if (data?.stream) {
          setDroneUrl(String(data.stream.source));
          setPaused(Boolean(data.stream.paused));
          setSceneBanner({
            status: data.stream.scene_status || "SAFE",
            message: data.stream.scene_message || "Sector clear — No danger detected.",
            last_checked: data.stream.last_checked || "--:--:--",
            anomaly_type: "NONE",
          });
        }
      })
      .catch(() => {});

    fetch(`${API_BASE}/api/alerts?limit=50`)
      .then((r) => r.json())
      .then((data) => {
        if (Array.isArray(data.alerts)) setAlerts(data.alerts);
      })
      .catch(() => {});

    const ws = new WebSocket(WS_URL);
    ws.onopen = () => setWsConnected(true);
    ws.onclose = () => setWsConnected(false);
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.type === "VLM_ALERT") {
        setAlerts((prev) => [msg.payload, ...prev].slice(0, 100));
      } else if (msg.type === "STATUS_UPDATE") {
        setSceneBanner(msg.payload);
      } else if (msg.type === "SYSTEM_NOTICE") {
        setStatusMsg(msg.payload.message);
      }
    };
    return () => ws.close();
  }, []);

  const applyDroneConfig = async (
    nextSource = droneUrl,
    nextThermal = thermal,
    nextNight = claheNight
  ) => {
    try {
      const res = await fetch(`${API_BASE}/api/drone/config`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source: nextSource,
          thermal: nextThermal,
          clahe_night: nextNight,
        }),
      });
      if (res.ok) {
        setPaused(false);
        setStatusMsg(`Playing source -> ${nextSource}`);
      }
    } catch {
      setStatusMsg("Backend unreachable on localhost:8000.");
    }
  };

  const handlePlayback = async (action) => {
    try {
      const res = await fetch(`${API_BASE}/api/drone/playback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action }),
      });
      const data = await res.json();
      if (res.ok) setPaused(Boolean(data.paused));
    } catch {
      setStatusMsg("Playback control failed.");
    }
  };

  const handleVideoUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setStatusMsg(`Uploading ${file.name}...`);

    const formData = new FormData();
    formData.append("file", file);

    try {
      const res = await fetch(`${API_BASE}/api/videos/upload`, {
        method: "POST",
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Upload failed");

      setVideos(data.videos || []);
      setDroneUrl(data.path);
      setPaused(false);
      setStatusMsg(`Uploaded & playing: ${data.path}`);
    } catch (err) {
      setStatusMsg(`Upload error: ${err.message}`);
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const sendTacticalQuestion = async (e) => {
    e.preventDefault();
    const q = chatInput.trim();
    if (!q || chatLoading) return;

    setChatHistory((prev) => [
      ...prev,
      { role: "user", text: q, time: new Date().toLocaleTimeString() },
    ]);
    setChatInput("");
    setChatLoading(true);

    try {
      const res = await fetch(`${API_BASE}/api/vlm/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: q }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "VLM request failed");

      setChatHistory((prev) => [
        ...prev,
        { role: "assistant", text: data.answer, time: data.timestamp },
      ]);
    } catch (err) {
      setChatHistory((prev) => [
        ...prev,
        { role: "assistant", text: `Error: ${err.message}`, time: new Date().toLocaleTimeString() },
      ]);
    } finally {
      setChatLoading(false);
    }
  };

  const exportAlertsJson = () => {
    const blob = new Blob([JSON.stringify(alerts, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `aegis-sitrep-${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const bannerCfg = STATUS_BANNER[sceneBanner.status] || STATUS_BANNER.SAFE;
  const BannerIcon = bannerCfg.Icon;

  const filteredAlerts =
    statusFilter === "ALL"
      ? alerts
      : alerts.filter((a) => (a.status || "SAFE") === statusFilter);

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 font-mono flex flex-col">
      {/* Top C2 Header */}
      <header className="border-b border-slate-800 bg-slate-900/70 px-4 py-3 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="p-2 rounded bg-emerald-500/15 border border-emerald-500/40">
            <Radio className="w-5 h-5 text-emerald-400" />
          </div>
          <div>
            <h1 className="text-base font-bold tracking-wider text-white">
              AEGIS-VLM // MILITARY THREAT & ANOMALY C2
            </h1>
            <p className="text-[11px] text-slate-400">
              EMSI Orangers 5IADO-G1 · {health?.yolo_model || "YOLOE-26"} +{" "}
              {health?.vlm_model || "Qwen3-VL"} · {health?.gpu_name || "Local Node"}
            </p>
          </div>
        </div>

        {/* Source Input + Filters */}
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={droneUrl}
            onChange={(e) => setDroneUrl(e.target.value)}
            placeholder="Phone URL, data/video.mp4, or 0"
            className="bg-slate-950 border border-slate-700 rounded px-3 py-1.5 text-xs w-60 sm:w-72 focus:outline-none focus:border-emerald-500"
          />
          <button
            onClick={() => applyDroneConfig(droneUrl, thermal, claheNight)}
            className="bg-emerald-600 hover:bg-emerald-500 text-xs font-bold px-3 py-1.5 rounded cursor-pointer"
          >
            PLAY / LINK
          </button>
          <button
            onClick={() => {
              const next = !thermal;
              setThermal(next);
              applyDroneConfig(droneUrl, next, claheNight);
            }}
            className={`flex items-center gap-1 text-xs font-bold px-2.5 py-1.5 rounded border cursor-pointer ${
              thermal
                ? "bg-orange-600 border-orange-400 text-white"
                : "bg-slate-900 border-slate-700 text-slate-300"
            }`}
          >
            <Flame className="w-3.5 h-3.5" /> {thermal ? "IR ON" : "IR"}
          </button>
          <button
            onClick={() => {
              const next = !claheNight;
              setClaheNight(next);
              applyDroneConfig(droneUrl, thermal, next);
            }}
            className={`flex items-center gap-1 text-xs font-bold px-2.5 py-1.5 rounded border cursor-pointer ${
              claheNight
                ? "bg-indigo-600 border-indigo-400 text-white"
                : "bg-slate-900 border-slate-700 text-slate-300"
            }`}
          >
            <Moon className="w-3.5 h-3.5" /> NIGHT
          </button>
          <span
            className={`flex items-center gap-1 text-xs px-2 py-1 rounded border ${
              wsConnected
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-400"
                : "border-red-500/40 bg-red-500/10 text-red-400"
            }`}
          >
            <Wifi className="w-3.5 h-3.5" /> {wsConnected ? "LIVE" : "OFFLINE"}
          </span>
        </div>
      </header>

      {/* Navigation + Video Library Bar */}
      <div className="px-4 py-2 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2 bg-slate-950">
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => setActiveTab("command")}
            className={`flex items-center gap-1.5 text-xs font-bold px-3 py-1.5 rounded cursor-pointer ${
              activeTab === "command"
                ? "bg-slate-800 text-emerald-400 border border-emerald-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Video className="w-3.5 h-3.5" /> LIVE COMMAND ROOM
          </button>
          <button
            onClick={() => setActiveTab("archive")}
            className={`flex items-center gap-1.5 text-xs font-bold px-3 py-1.5 rounded cursor-pointer ${
              activeTab === "archive"
                ? "bg-slate-800 text-emerald-400 border border-emerald-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <History className="w-3.5 h-3.5" /> INCIDENT ARCHIVE ({alerts.length})
          </button>

          <span className="text-slate-700">|</span>

          {/* Upload Video Button */}
          <input
            ref={fileInputRef}
            type="file"
            accept="video/mp4,video/x-msvideo,video/quicktime,video/webm,.mp4,.avi,.mov,.mkv"
            onChange={handleVideoUpload}
            className="hidden"
          />
          <button
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
            className="flex items-center gap-1.5 bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-xs font-bold px-3 py-1.5 rounded cursor-pointer"
          >
            <Upload className="w-3.5 h-3.5" />
            {uploading ? "UPLOADING..." : "ADD VIDEO"}
          </button>

          {/* Webcam Button */}
          <button
            onClick={() => {
              setDroneUrl("0");
              applyDroneConfig("0", thermal, claheNight);
            }}
            className={`text-[11px] font-bold px-2.5 py-1 rounded border cursor-pointer ${
              droneUrl === "0"
                ? "bg-emerald-600/30 border-emerald-400 text-emerald-300"
                : "bg-slate-900 border-slate-700 text-slate-400 hover:text-white"
            }`}
          >
            WEBCAM
          </button>

          {/* Uploaded / Local Video Playlist */}
          {videos.map((v) => (
            <button
              key={v.path}
              onClick={() => {
                setDroneUrl(v.path);
                applyDroneConfig(v.path, thermal, claheNight);
              }}
              className={`text-[11px] font-bold px-2.5 py-1 rounded border cursor-pointer ${
                droneUrl === v.path
                  ? "bg-emerald-600/30 border-emerald-400 text-emerald-300"
                  : "bg-slate-900 border-slate-700 text-slate-300 hover:text-white"
              }`}
              title={`${v.name} (${v.size_mb} MB)`}
            >
              ▶ {v.name}
            </button>
          ))}
        </div>

        {statusMsg && (
          <div className="text-[11px] text-amber-300 flex items-center gap-1.5">
            <Activity className="w-3.5 h-3.5" /> {statusMsg}
          </div>
        )}
      </div>

      {/* Live Safety / Anomaly / Danger Status Banner */}
      <div className="px-4 pt-3">
        <div
          className={`rounded-lg border px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 ${bannerCfg.box}`}
        >
          <div className="flex items-center gap-3">
            <BannerIcon className={`w-6 h-6 shrink-0 ${bannerCfg.iconColor}`} />
            <div>
              <div className="text-xs font-bold tracking-wider">
                {bannerCfg.title}
                {sceneBanner.anomaly_type && sceneBanner.anomaly_type !== "NONE"
                  ? ` · [${sceneBanner.anomaly_type}]`
                  : ""}
              </div>
              <div className="text-xs opacity-90">{sceneBanner.message}</div>
            </div>
          </div>
          <div className="text-[11px] opacity-75">
            LAST VLM CHECK: {sceneBanner.last_checked}
          </div>
        </div>
      </div>

      {/* Main Content */}
      {activeTab === "command" ? (
        <main className="p-4 grid grid-cols-1 xl:grid-cols-3 gap-4 flex-1">
          <div className="xl:col-span-2 flex flex-col gap-4">
            {/* Video Player Panel */}
            <section className="bg-slate-900 border border-slate-800 rounded-lg overflow-hidden">
              <div className="flex flex-wrap justify-between items-center gap-2 px-4 py-2 border-b border-slate-800 text-xs">
                <span className="text-emerald-400 font-semibold">
                  ● ACTIVE FEED: {droneUrl}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => handlePlayback("toggle")}
                    className="flex items-center gap-1 bg-slate-800 hover:bg-slate-700 border border-slate-700 px-2.5 py-1 rounded text-[11px] font-bold cursor-pointer"
                  >
                    {paused ? <Play className="w-3.5 h-3.5 text-emerald-400" /> : <Pause className="w-3.5 h-3.5 text-amber-400" />}
                    {paused ? "PLAY" : "PAUSE"}
                  </button>
                  <button
                    onClick={() => handlePlayback("restart")}
                    className="flex items-center gap-1 bg-slate-800 hover:bg-slate-700 border border-slate-700 px-2.5 py-1 rounded text-[11px] font-bold cursor-pointer"
                  >
                    <RotateCcw className="w-3.5 h-3.5" /> RESTART
                  </button>
                </div>
              </div>
              <div className="relative bg-black aspect-video flex items-center justify-center">
                <img
                  src={`${API_BASE}/video_feed`}
                  alt="Live Surveillance Feed"
                  className="w-full h-full object-contain"
                />
              </div>
            </section>

            {/* Tactical VLM Chat */}
            <section className="bg-slate-900 border border-slate-800 rounded-lg flex flex-col">
              <div className="flex items-center gap-2 px-4 py-2 border-b border-slate-800 text-xs font-bold text-emerald-300">
                <MessageSquare className="w-4 h-4" />
                TACTICAL VLM ASSISTANT (ASK ABOUT CURRENT FRAME)
              </div>
              <div className="p-3 space-y-2 max-h-48 overflow-y-auto text-xs">
                {chatHistory.map((m, idx) => (
                  <div
                    key={idx}
                    className={`p-2 rounded ${
                      m.role === "user"
                        ? "bg-slate-800 text-emerald-200 ml-8"
                        : "bg-slate-950 border border-slate-800 text-slate-200 mr-8"
                    }`}
                  >
                    <div className="text-[10px] text-slate-500 mb-0.5">
                      {m.role === "user" ? "OPERATOR" : "AEGIS-VLM"} · {m.time}
                    </div>
                    <p>{m.text}</p>
                  </div>
                ))}
              </div>
              <form onSubmit={sendTacticalQuestion} className="p-2 border-t border-slate-800 flex gap-2">
                <input
                  type="text"
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  placeholder="Ask: Is there any danger or anomaly in this video right now?"
                  className="flex-1 bg-slate-950 border border-slate-700 rounded px-3 py-1.5 text-xs focus:outline-none focus:border-emerald-500"
                />
                <button
                  type="submit"
                  disabled={chatLoading}
                  className="bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 px-3 py-1.5 rounded text-xs font-bold flex items-center gap-1 cursor-pointer"
                >
                  <Send className="w-3.5 h-3.5" /> {chatLoading ? "ANALYZING..." : "ASK VLM"}
                </button>
              </form>
            </section>
          </div>

          {/* Right Panel: Live SITREP & No-Danger Feed */}
          <section className="bg-slate-900 border border-slate-800 rounded-lg flex flex-col h-[700px]">
            <div className="flex items-center justify-between px-4 py-2.5 border-b border-slate-800 text-xs font-bold">
              <span className="flex items-center gap-2 text-slate-100">
                <ShieldAlert className="w-4 h-4 text-emerald-400" />
                LIVE VLM ASSESSMENTS ({alerts.length})
              </span>
              <span className="text-[10px] text-slate-400">SAFE / ANOMALY / THREAT</span>
            </div>
            <div className="p-3 space-y-3 overflow-y-auto flex-1">
              {alerts.length === 0 ? (
                <div className="text-xs text-slate-500 text-center mt-16 space-y-2">
                  <p>Waiting for first VLM scan (~6–8 seconds)...</p>
                  <p className="text-[11px]">
                    Click ADD VIDEO above to upload an .mp4 file and test threat, anomaly, or calm scenes.
                  </p>
                </div>
              ) : (
                alerts.map((alert, i) => (
                  <div
                    key={alert.id || i}
                    className={`p-3 rounded border text-xs space-y-2 ${
                      LEVEL_STYLES[alert.threat_level] || LEVEL_STYLES.NONE
                    }`}
                  >
                    <div className="flex justify-between items-center font-bold gap-2">
                      <span>
                        {alert.status === "SAFE" ? "✓ NO DANGER" : alert.status} ·{" "}
                        {alert.anomaly_type && alert.anomaly_type !== "NONE"
                          ? alert.anomaly_type
                          : alert.subject_classification}
                      </span>
                      <span
                        className={`px-1.5 py-0.5 rounded border text-[10px] ${
                          BADGE_STYLES[alert.threat_level] || BADGE_STYLES.NONE
                        }`}
                      >
                        {alert.threat_level}
                      </span>
                    </div>

                    <div className="flex gap-2.5 items-start">
                      {alert.snapshot_b64 && (
                        <img
                          src={`data:image/jpeg;base64,${alert.snapshot_b64}`}
                          alt={`Check ${i}`}
                          className="w-16 h-16 object-cover rounded border border-slate-700 shrink-0"
                        />
                      )}
                      <div className="space-y-1 flex-1">
                        <p className="text-slate-100 leading-snug">{alert.tactical_summary}</p>
                        {Array.isArray(alert.detected_weapons_or_gear) &&
                          alert.detected_weapons_or_gear.length > 0 && (
                            <div className="flex flex-wrap gap-1 pt-0.5">
                              {alert.detected_weapons_or_gear.map((gear, gIdx) => (
                                <span
                                  key={gIdx}
                                  className="px-1.5 py-0.5 rounded bg-slate-950/70 border border-slate-700 text-[10px]"
                                >
                                  {gear}
                                </span>
                              ))}
                            </div>
                          )}
                      </div>
                    </div>

                    <div className="flex justify-between items-center text-[11px] opacity-80 pt-1 border-t border-white/10">
                      <span>Action: {alert.recommended_action}</span>
                      <span>{alert.timestamp}</span>
                    </div>
                  </div>
                ))
              )}
            </div>
          </section>
        </main>
      ) : (
        /* Incident Archive Tab */
        <main className="p-4 flex-1">
          <div className="bg-slate-900 border border-slate-800 rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs">
                <span className="font-bold text-slate-200">FILTER STATUS:</span>
                {["ALL", "THREAT", "ANOMALY", "SAFE"].map((st) => (
                  <button
                    key={st}
                    onClick={() => setStatusFilter(st)}
                    className={`px-2.5 py-1 rounded text-[11px] font-bold cursor-pointer ${
                      statusFilter === st
                        ? "bg-emerald-600 text-white"
                        : "bg-slate-800 text-slate-400 hover:text-white"
                    }`}
                  >
                    {st}
                  </button>
                ))}
              </div>
              <button
                onClick={exportAlertsJson}
                className="flex items-center gap-1.5 bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-bold px-3 py-1.5 rounded cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" /> EXPORT LOGS (JSON)
              </button>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-950 text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="p-3">Time</th>
                    <th className="p-3">Status</th>
                    <th className="p-3">Anomaly Type</th>
                    <th className="p-3">Threat Level</th>
                    <th className="p-3">Summary</th>
                    <th className="p-3">Recommended Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {filteredAlerts.map((a, i) => (
                    <tr key={a.id || i} className="hover:bg-slate-800/40">
                      <td className="p-3 text-slate-400">{a.timestamp}</td>
                      <td className="p-3 font-bold">{a.status || "SAFE"}</td>
                      <td className="p-3">{a.anomaly_type || "NONE"}</td>
                      <td className="p-3">
                        <span
                          className={`px-2 py-0.5 rounded border text-[10px] font-bold ${
                            BADGE_STYLES[a.threat_level] || BADGE_STYLES.NONE
                          }`}
                        >
                          {a.threat_level}
                        </span>
                      </td>
                      <td className="p-3 max-w-md">{a.tactical_summary}</td>
                      <td className="p-3 text-emerald-300">{a.recommended_action}</td>
                    </tr>
                  ))}
                  {filteredAlerts.length === 0 && (
                    <tr>
                      <td colSpan="6" className="p-8 text-center text-slate-500">
                        No logs matching filter "{statusFilter}".
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </main>
      )}
    </div>
  );
}
