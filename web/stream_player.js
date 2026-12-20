// Live streaming PCM audio player for AceStudioNativeStream and AceStudioStreamGenerate.
// Plays 48 kHz stereo float32 chunks in real time via Web Audio API.
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const NODES = new Set(["AceStudioStreamGenerate", "AceStudioNativeStream"]);
const CSS = `
.ams-stream { display: flex; flex-direction: column; gap: 6px; padding: 8px; border-radius: 8px;
  background: #141720; border: 1px solid #2d3345; color: #e2e8f0;
  font: 12px/1.35 "Inter", "Segoe UI", system-ui, sans-serif; box-sizing: border-box; }
.ams-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ams-dot { width: 8px; height: 8px; border-radius: 50%; background: #64748b; flex-shrink: 0; }
.ams-dot.live { background: #22c55e; box-shadow: 0 0 8px #22c55e; }
.ams-dot.err { background: #ef4444; }
.ams-status { flex: 1; min-width: 140px; font-variant-numeric: tabular-nums; color: #cbd5e1; }
.ams-stream button { background: #252b3b; color: #f1f5f9; border: 1px solid #3b445e;
  border-radius: 6px; padding: 3px 9px; font: inherit; cursor: pointer; }
.ams-stream button:hover { background: #31394f; }
.ams-stream button:disabled { opacity: 0.45; cursor: default; }
.ams-vol { width: 80px; accent-color: #38bdf8; }
.ams-hint { font-size: 11px; color: #94a3b8; }
`;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}

class StreamPlayerUI {
  constructor(node) {
    this.node = node;
    this.ctx = null;
    this.gain = null;
    this.nextTime = 0;
    this.sessionId = null;
    this.port = 23765;
    this.source = "acemusic";
    this.muted = false;
    this.sources = new Set();
    this.fetchChain = Promise.resolve();
    this.lastEnd = 0;

    this.root = el("div", "ams-stream");
    const row = el("div", "ams-row");
    this.dot = el("span", "ams-dot");
    const isNative = node?.type === "AceStudioNativeStream";
    this.status = el("span", "ams-status", isNative
      ? "Idle — ready to stream inside ComfyUI"
      : "Idle — ready to stream from ACE Music.app");
    this.btnMute = el("button", null, "Mute");
    this.btnMute.onclick = () => this.toggleMute();
    this.btnStop = el("button", null, "Stop");
    this.btnStop.disabled = true;
    this.btnStop.onclick = () => this.requestStop();
    this.vol = el("input", "ams-vol");
    this.vol.type = "range";
    this.vol.min = "0";
    this.vol.max = "1";
    this.vol.step = "0.05";
    this.vol.value = "0.85";
    this.vol.oninput = () => {
      if (this.gain) this.gain.gain.value = this.muted ? 0 : parseFloat(this.vol.value);
    };
    row.append(this.dot, this.status, this.btnMute, this.btnStop, this.vol);
    this.hint = el("div", "ams-hint", isNative
      ? "In-process streaming from ComfyUI's loaded ACE Music Flash checkpoint (no external app)."
      : "Requires ACE Music.app (or `acemusic serve`) on 127.0.0.1:23765.");
    this.root.append(row, this.hint);
  }

  ensureAudio(sampleRate) {
    if (!this.ctx) {
      this.ctx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate });
      this.gain = this.ctx.createGain();
      this.gain.gain.value = this.muted ? 0 : parseFloat(this.vol.value);
      this.gain.connect(this.ctx.destination);
    }
    if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
  }

  toggleMute() {
    this.muted = !this.muted;
    this.btnMute.textContent = this.muted ? "Unmute" : "Mute";
    if (this.gain) this.gain.gain.value = this.muted ? 0 : parseFloat(this.vol.value);
  }

  stopLocalAudio() {
    for (const s of this.sources) {
      try { s.stop(); } catch { /* already ended */ }
    }
    this.sources.clear();
    this.nextTime = 0;
  }

  async requestStop() {
    const sid = this.sessionId;
    this.stopLocalAudio();
    this.btnStop.disabled = true;
    if (!sid) return;
    try {
      const stopUrl = this.source === "native" ? "/ace_studio/native_stop" : "/ace_studio/stream_stop";
      await api.fetchApi(stopUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(this.source === "native" ? { session_id: sid } : { session_id: sid, port: this.port }),
      });
      this.setState("Stopping stream…", false, false);
    } catch (e) {
      this.setState(`Stop failed: ${e.message}`, false, true);
    }
  }

  setState(text, live, err) {
    this.status.textContent = text;
    this.dot.className = "ams-dot" + (live ? " live" : err ? " err" : "");
  }

  onStart(detail) {
    this.stopLocalAudio();
    this.sessionId = detail.session_id;
    this.source = detail.source || "acemusic";
    this.port = detail.port || 23765;
    this.lastEnd = 0;
    this.fetchChain = Promise.resolve();
    this.btnStop.disabled = false;
    this.setState(
      this.source === "native" ? "Native stream started — generating first chunk…" : "Connected — waiting for first audio…",
      true,
      false,
    );
    if (detail.live_listen !== false) this.ensureAudio(detail.sample_rate || 48000);
  }

  onChunk(detail) {
    if (detail.session_id !== this.sessionId) return;
    const start = detail.start;
    const end = detail.end;
    const sr = detail.sample_rate || 48000;
    if (end <= this.lastEnd) return;
    const fetchStart = Math.max(start, this.lastEnd);
    this.lastEnd = end;
    const sec = (end / sr).toFixed(1);
    this.setState(`Streaming live: ${sec}s generated`, true, false);

    if (detail.live_listen === false) return;
    this.fetchChain = this.fetchChain.then(() => this.playChunk(detail.session_id, fetchStart, end, sr, this.port));
  }

  async playChunk(sessionId, start, end, sr, port) {
    try {
      const pcmUrl = this.source === "native" ? "/ace_studio/native_pcm?" : "/ace_studio/stream_pcm?";
      const q = new URLSearchParams(
        this.source === "native"
          ? { session_id: sessionId, start: String(start), end: String(end) }
          : { session_id: sessionId, start: String(start), end: String(end), port: String(port) },
      );
      const resp = await api.fetchApi(pcmUrl + q.toString());
      if (!resp.ok) return;
      const buf = await resp.arrayBuffer();
      const f32 = new Float32Array(buf);
      const frames = Math.floor(f32.length / 2);
      if (frames <= 0 || sessionId !== this.sessionId) return;
      this.ensureAudio(sr);
      const audioBuf = this.ctx.createBuffer(2, frames, sr);
      const left = audioBuf.getChannelData(0);
      const right = audioBuf.getChannelData(1);
      for (let i = 0; i < frames; i++) {
        left[i] = f32[i * 2];
        right[i] = f32[i * 2 + 1];
      }
      const src = this.ctx.createBufferSource();
      src.buffer = audioBuf;
      src.connect(this.gain);
      const now = this.ctx.currentTime;
      const when = Math.max(now + 0.06, this.nextTime || now + 0.06);
      this.nextTime = when + audioBuf.duration;
      this.sources.add(src);
      src.onended = () => this.sources.delete(src);
      src.start(when);
    } catch {
      /* stream ended or interrupted */
    }
  }

  onDone(detail) {
    if (detail.session_id && detail.session_id !== this.sessionId) return;
    this.btnStop.disabled = true;
    const sec = detail.seconds != null ? `${Number(detail.seconds).toFixed(1)}s` : "";
    this.setState(`Complete ${sec ? `(${sec})` : ""} — audio passed to Save node`, false, false);
  }

  onError(detail) {
    this.btnStop.disabled = true;
    this.stopLocalAudio();
    this.setState(detail.message || "Stream error", false, true);
  }
}

function findNodeUI(nodeId) {
  for (const n of app.graph?._nodes || []) {
    if (String(n.id) === String(nodeId) && n._amsStreamUI) return n._amsStreamUI;
  }
  return null;
}

app.registerExtension({
  name: "AceMusicStudio.StreamPlayer",
  setup() {
    const style = document.createElement("style");
    style.textContent = CSS;
    document.head.append(style);

    api.addEventListener("ace_studio.stream_start", (e) => findNodeUI(e.detail?.node_id)?.onStart(e.detail));
    api.addEventListener("ace_studio.stream_chunk", (e) => findNodeUI(e.detail?.node_id)?.onChunk(e.detail));
    api.addEventListener("ace_studio.stream_done", (e) => findNodeUI(e.detail?.node_id)?.onDone(e.detail));
    api.addEventListener("ace_studio.stream_error", (e) => findNodeUI(e.detail?.node_id)?.onError(e.detail));
  },
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (!NODES.has(nodeData.name)) return;
    const created = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = created?.apply(this, arguments);
      const ui = (this._amsStreamUI = new StreamPlayerUI(this));
      this.addDOMWidget("stream_player", "stream_player", ui.root, {
        serialize: false,
        hideOnZoom: false,
        getMinHeight: () => 86,
      });
      this.setSize([Math.max(this.size[0], 420), Math.max(this.size[1], 360)]);
      return r;
    };
    const removed = nodeType.prototype.onRemoved;
    nodeType.prototype.onRemoved = function () {
      this._amsStreamUI?.stopLocalAudio();
      return removed?.apply(this, arguments);
    };
  },
});
