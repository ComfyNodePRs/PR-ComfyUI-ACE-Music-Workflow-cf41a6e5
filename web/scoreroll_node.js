// Score Roll node UI: the roll, a play button, key / tempo buttons and a minor/major switch per section.
// Edits are applied by the server (/janrt/scoreroll/apply), the same code the node runs, so the preview plays the
// score Generate Music will get. The buttons write the hidden `edits` widget; Run sends it.
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import "./scoreroll.js";

const NODE = "JanRTScoreRoll";
const CSS = `
.jsr { display: flex; flex-direction: column; gap: 6px; width: 100%; height: 100%; box-sizing: border-box;
  font: 12px/1.3 "Inter", "Segoe UI", system-ui, sans-serif; color: #d8d4e4; }
.jsr-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.jsr button { background: #2a2733; color: #e8e4f2; border: 1px solid #3b3746; border-radius: 6px; padding: 3px 9px;
  font: inherit; cursor: pointer; }
.jsr button:hover { background: #363242; }
.jsr button:disabled { opacity: .4; cursor: default; }
.jsr .jsr-play { min-width: 62px; background: #3a3156; border-color: #5a4c86; }
.jsr .jsr-close-gaps.ready { background: #45351f; border-color: #b8853f; color: #ffdfb0; }
.jsr .jsr-grp { display: flex; align-items: center; gap: 3px; padding: 2px 6px; border-radius: 7px; background: #1d1b23; }
.jsr .jsr-lab { color: #8d879c; margin-right: 2px; }
.jsr .jsr-val { min-width: 64px; text-align: center; color: #fff; font-variant-numeric: tabular-nums; }
.jsr select.jsr-sel { background: #2a2733; color: #fff; border: 1px solid #3b3746; border-radius: 5px;
  padding: 2px 4px; font: inherit; font-variant-numeric: tabular-nums; cursor: pointer; }
.jsr select.jsr-sel.jsr-changed { color: #ffbe76; border-color: #b8853f; }
.jsr .jsr-changed { color: #ffbe76; }
.jsr .jsr-time { color: #8d879c; font-variant-numeric: tabular-nums; margin-left: auto; }
.jsr canvas { flex: 1 1 0; height: 0; min-height: 160px; width: 100%; display: block; border-radius: 8px; background: #0e0d12;
  border: 1px solid #24222a; cursor: pointer; }
.jsr .jsr-secs button { padding: 2px 8px; }
.jsr .jsr-secs button.minor { background: #2c2a4a; border-color: #6c63b5; }
.jsr .jsr-secs button.major { background: #45351f; border-color: #b8853f; }
.jsr .jsr-note { color: #8d879c; min-height: 15px; }
.jsr .jsr-seg.on { background: #3a3156; border-color: #7d6cc0; color: #fff; }
.jsr .jsr-seg.stale::after { content: ""; display: inline-block; width: 7px; height: 7px; border-radius: 50%;
  background: #ffbe76; margin-left: 6px; vertical-align: 1px; }
.jsr .jsr-pend { color: #6ee7c4; }
.jsr .jsr-warn { color: #ffbe76; }
`;

const fmt = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
function hash(s) { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0; return h; }
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

class RollUI {
  constructor(node) {
    this.node = node;
    this.src = null;      // { abc, lyrics, info } from the last run (or the saved workflow)
    this.info = null;     // info of the edited score
    this.edits = { semitones: 0, bpm: null, meter: null, sections: {}, notes: {}, durations: {}, gaps: {} };
    this.root = el("div", "jsr");
    const bar = el("div", "jsr-bar");
    this.play = el("button", "jsr-play", "Play");
    this.play.onclick = () => this.toggle();
    const key = el("div", "jsr-grp");
    key.append(el("span", "jsr-lab", "Key"));
    this.keyDown = el("button", null, "−"); this.keyVal = el("span", "jsr-val", "–"); this.keyUp = el("button", null, "+");
    this.keyDown.title = "Down a semitone"; this.keyUp.title = "Up a semitone";
    this.keyDown.onclick = () => this.set({ semitones: Math.max(-12, this.edits.semitones - 1) });
    this.keyUp.onclick = () => this.set({ semitones: Math.min(12, this.edits.semitones + 1) });
    key.append(this.keyDown, this.keyVal, this.keyUp);
    const tempo = el("div", "jsr-grp");
    tempo.append(el("span", "jsr-lab", "Tempo"));
    this.bpmDown = el("button", null, "−"); this.bpmVal = el("span", "jsr-val", "–"); this.bpmUp = el("button", null, "+");
    this.bpmDown.onclick = () => this.stepBpm(-5); this.bpmUp.onclick = () => this.stepBpm(5);
    tempo.append(this.bpmDown, this.bpmVal, this.bpmUp);
    const meter = el("div", "jsr-grp");
    meter.append(el("span", "jsr-lab", "Meter"));
    this.meterDown = el("button", null, "−"); this.meterDown.title = "Decrease beats per bar";
    this.meterSel = el("select", "jsr-sel");
    this.meterSel.title = "Time signature / tala (e.g. 3/4 Rupaka, 5/8 Khanda, 7/8 Misra, 4/4 Adi)";
    for (const m of ["2/4", "3/4", "4/4", "5/4", "6/4", "7/4", "3/8", "5/8", "6/8", "7/8", "9/8", "10/8", "12/8", "Custom…"]) {
      const o = el("option", null, m); o.value = m; this.meterSel.append(o);
    }
    this.meterUp = el("button", null, "+"); this.meterUp.title = "Increase beats per bar";
    this.meterDown.onclick = () => this.stepMeter(-1);
    this.meterUp.onclick = () => this.stepMeter(1);
    this.meterSel.onchange = () => this.pickMeter(this.meterSel.value);
    meter.append(this.meterDown, this.meterSel, this.meterUp);
    this.closeGapsBtn = el("button", "jsr-close-gaps", "Close gaps");
    this.closeGapsBtn.title = "Drag a rectangle around 2+ notes on the roll, then click to remove all gaps between them.";
    this.closeGapsBtn.disabled = true;
    this.closeGapsBtn.onclick = () => this.closeSelectedGaps();
    this.reset = el("button", null, "Reset");
    this.reset.title = "Back to the score as written";
    this.reset.onclick = () => { this.clearSelection(); this.set({ semitones: 0, bpm: null, meter: null, sections: {}, notes: {}, durations: {}, gaps: {} }); };
    const snd = el("div", "jsr-grp");
    snd.append(el("span", "jsr-lab", "Sound"));
    this.bPiano = el("button", "jsr-seg on", "Piano"); this.bSong = el("button", "jsr-seg", "Song");
    this.bPiano.title = "A simple piano: hear the notes and your edits right away.";
    this.bSong.title = "Run with stop_at_this_node off: the finished song plays here, in time with the roll.";
    this.bSong.disabled = true;
    this.bPiano.onclick = () => this.setMode("piano"); this.bSong.onclick = () => this.setMode("song");
    snd.append(this.bPiano, this.bSong);
    this.mode = "piano";
    this.song = null;     // { ref, map, edits, abc, buf }: the finished song of the last run and the score it was made from
    this.time = el("span", "jsr-time", "0:00 / 0:00");
    bar.append(this.play, snd, key, tempo, meter, this.closeGapsBtn, this.reset, this.time);
    this.cv = el("canvas");
    this.secs = el("div", "jsr-bar jsr-secs");
    this.note = el("div", "jsr-note");
    this.root.append(bar, this.cv, this.secs, this.note);

    this.P = new window.ScoreRoll.Player(this.cv);
    this.P.onTime = t => { this.time.textContent = `${fmt(t)} / ${fmt(this.P.synth.end(this.P.roll.duration || 0))}`; };
    // Drag a note up/down to change its pitch (you hear each step); a click elsewhere jumps there;
    // double-click a moved note to put it back. Notes can be moved while stopped; while playing a click only jumps.
    const at = e => { const r = this.cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    this.cv.addEventListener("pointerdown", e => {
      if (!this.P.score) return;
      e.stopPropagation(); e.preventDefault();
      const [x, y] = at(e);
      const h = this.P.playing ? null : this.P.roll.hit(x, y);
      if (!h) {
        if (this.P.playing) { this.P.seekX(x); return; }
        this.cv.setPointerCapture(e.pointerId);
        this.marquee = { x0: x, y0: y, x1: x, y1: y, moved: false };
        this.P.roll.selectBox = null;
        return;
      }
      this.cv.setPointerCapture(e.pointerId);
      const edge = h.edge || "body";
      const idx = h.tr.notes.indexOf(h.n);
      const minS = idx > 0 ? h.tr.notes[idx - 1].e : 0;
      this.drag = { h, edge, minS, y0: y, x0: x, dp: 0, dt: 0, du: 0, moved: false };
      this.P.roll.drag = { n: h.n, edge, minS, dp: 0, dt: 0, du: 0 };
      this.P.synth.ping(h.n.p, h.tr.lead ? "lead" : "pluck");
      this.P.render();
    });
    this.cv.addEventListener("pointermove", e => {
      const [x, y] = at(e);
      if (this.marquee) {
        e.stopPropagation();
        this.marquee.x1 = x; this.marquee.y1 = y;
        if (Math.hypot(x - this.marquee.x0, y - this.marquee.y0) > 4) {
          this.marquee.moved = true;
          this.P.roll.selectBox = { x0: this.marquee.x0, y0: this.marquee.y0, x1: x, y1: y };
          this.updateMarqueeSelection(this.P.roll.selectBox);
          this.P.render();
        }
        return;
      }
      if (!this.drag) {
        if (this.P.score && !this.P.playing) {
          const hit = this.P.roll.hit(x, y);
          this.cv.style.cursor = !hit ? "pointer" : (hit.edge === "end" || hit.edge === "start") ? "ew-resize" : "ns-resize";
        }
        return;
      }
      e.stopPropagation();
      if (this.drag.edge === "start") {
        const dx = x - this.drag.x0;
        if (Math.abs(dx) > 3) this.drag.moved = true;
        const unitQ = this.P.score?.unitQ || 0.125;
        const secPerQ = this.P.score?.secPerQ || 0.5;
        const unitS = unitQ * secPerQ;
        const rawDu = (dx / (this.P.roll.pps || 120)) / Math.max(1e-4, unitS);
        const step = e.shiftKey ? 1 : Math.max(1, Math.round(0.25 / Math.max(0.03125, unitQ)));
        const curGapU = Math.max(0, (this.drag.h.n.s - this.drag.minS) / Math.max(1e-4, unitS));
        let du = Math.round(rawDu / step) * step;
        if (du < -curGapU) du = -Math.round(curGapU);
        const dt = du * unitS;
        if (du !== this.drag.du) {
          this.drag.du = du; this.drag.dt = dt;
          this.P.roll.drag.du = du; this.P.roll.drag.dt = dt;
          this.P.render();
        }
      } else if (this.drag.edge === "end") {
        const dx = x - this.drag.x0;
        if (Math.abs(dx) > 3) this.drag.moved = true;
        const unitQ = this.P.score?.unitQ || 0.125;
        const secPerQ = this.P.score?.secPerQ || 0.5;
        const unitS = unitQ * secPerQ;
        const rawDu = (dx / (this.P.roll.pps || 120)) / Math.max(1e-4, unitS);
        // Snap to 1/16 note (2 units on L:1/32) unless Shift is held for fine 1-unit snapping.
        const step = e.shiftKey ? 1 : Math.max(1, Math.round(0.25 / Math.max(0.03125, unitQ)));
        const curU = Math.max(1, (this.drag.h.n.e - this.drag.h.n.s) / Math.max(1e-4, unitS));
        const du = Math.max(-(curU - 1), Math.round(rawDu / step) * step);
        const dt = du * unitS;
        if (du !== this.drag.du) {
          this.drag.du = du; this.drag.dt = dt;
          this.P.roll.drag.du = du; this.P.roll.drag.dt = dt;
          this.P.render();
        }
      } else {
        const lane = this.P.roll.lane || 8;
        const dp = Math.max(-24, Math.min(24, Math.round((this.drag.y0 - y) / Math.max(4, lane))));
        if (Math.abs(y - this.drag.y0) > 3) this.drag.moved = true;
        if (dp !== this.drag.dp) {
          this.drag.dp = dp; this.P.roll.drag.dp = dp;
          this.P.synth.ping(this.drag.h.n.p + dp, this.drag.h.tr.lead ? "lead" : "pluck");
          this.P.render();
        }
      }
    });
    const end = e => {
      if (this.marquee) {
        e.stopPropagation();
        const mq = this.marquee;
        this.marquee = null;
        this.P.roll.selectBox = null;
        if (!mq.moved) {
          this.clearSelection();
          this.P.seekX(mq.x0);
        } else {
          this.show();
        }
        this.P.render();
        return;
      }
      if (!this.drag) return;
      e.stopPropagation();
      const { h, edge, dp, du, moved, x0 } = this.drag;
      this.drag = null; this.P.roll.drag = null;
      const key = h.n.srcKey || h.n.key;
      if (edge === "start" && du) this.resizeGap(key, du);
      else if (edge === "end" && du) this.resizeNote(key, du);
      else if (edge === "body" && dp) this.moveNote(key, dp);
      else { if (!moved) this.P.seekX(x0); this.P.render(); }
    };
    this.cv.addEventListener("pointerup", end);
    this.cv.addEventListener("pointercancel", end);
    this.cv.addEventListener("dblclick", e => {
      e.stopPropagation();
      const h = this.P.playing ? null : this.P.roll.hit(...at(e));
      if (!h) return;
      const key = h.n.srcKey || h.n.key;
      if (this.edits.notes?.[key] || this.edits.durations?.[key] || this.edits.gaps?.[key]) {
        const notes = { ...this.edits.notes }; delete notes[key];
        const durations = { ...this.edits.durations }; delete durations[key];
        const gaps = { ...this.edits.gaps }; delete gaps[key];
        this.set({ notes, durations, gaps });
      }
    });
    // Nodes 2.0 zooms the graph on any wheel over a node unless the element marked data-capture-wheel holds the focus:
    // the roll takes the focus on hover (unless a text box has it) and on press, so the wheel scrolls the roll
    this.cv.dataset.captureWheel = "true"; this.cv.tabIndex = -1; this.cv.style.outline = "none";
    const grab = () => {
      const a = document.activeElement;
      if (a !== this.cv && !(a && (a.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)))) this.cv.focus({ preventScroll: true });
    };
    this.cv.addEventListener("pointerenter", grab);
    this.cv.addEventListener("keydown", e => { if (e.key === "Escape" && this.selected?.size) { this.clearSelection(); this.P.render(); this.show(); } });
    this.cv.addEventListener("pointerdown", () => this.cv.focus({ preventScroll: true }), true);
    this.cv.addEventListener("wheel", e => {
      if (!this.P.score || this.P.playing) return;
      e.preventDefault(); e.stopPropagation(); this.P.scrollBy(e.deltaY + e.deltaX);
    }, { passive: false });
    new ResizeObserver(() => { if (this.P.score && !this.P.playing) this.P.render(); }).observe(this.cv);
    this.enable(false);
    this.say("Run once to see the score here.");
  }

  enable(on) {
    for (const b of [this.play, this.keyDown, this.keyUp, this.bpmDown, this.bpmUp, this.meterDown, this.meterSel, this.meterUp, this.reset]) b.disabled = !on;
  }
  say(text, warn) { this.note.textContent = text; this.note.className = "jsr-note" + (warn ? " jsr-warn" : ""); }

  toggle() {
    if (!this.P.score) return;
    if (this.P.playing) { this.P.pause(); this.play.textContent = "Play"; }
    else { this.P.play(); this.play.textContent = "Pause"; this.watchEnd(); }
  }
  watchEnd() {   // flip the button back when the player stops at the end (no timers: poll on frames while playing)
    const tick = () => { if (this.P.playing) requestAnimationFrame(tick); else this.play.textContent = "Play"; };
    requestAnimationFrame(tick);
  }
  moveNote(key, dp) {
    const notes = { ...(this.edits.notes || {}) };
    const v = (notes[key] || 0) + dp;
    if (v) notes[key] = v; else delete notes[key];
    this.set({ notes });
  }
  resizeNote(key, du) {
    const durations = { ...(this.edits.durations || {}) };
    const v = Math.round(((durations[key] || 0) + du) * 100) / 100;
    if (Math.abs(v) > 1e-4) durations[key] = v; else delete durations[key];
    this.set({ durations });
  }
  resizeGap(key, du) {
    const gaps = { ...(this.edits.gaps || {}) };
    const v = Math.round(((gaps[key] || 0) + du) * 100) / 100;
    if (Math.abs(v) > 1e-4) gaps[key] = v; else delete gaps[key];
    this.set({ gaps });
  }
  clearSelection() {
    this.selected = new Set();
    this.P.roll.selected = null;
    this.updateCloseGapsBtn();
  }
  updateMarqueeSelection(box) {
    const xMin = Math.min(box.x0, box.x1), xMax = Math.max(box.x0, box.x1);
    const yMin = Math.min(box.y0, box.y1), yMax = Math.max(box.y0, box.y1);
    const nh = Math.max(2, (this.P.roll.lane || 8) * 0.8);
    const sel = new Set();
    for (const tr of this.P.roll.tracks || []) {
      for (const n of tr.notes) {
        const xa = this.P.roll.x(n.s), xb = this.P.roll.x(n.e) - 1.5;
        const ya = this.P.roll.y(n.p) - nh / 2, yb = ya + nh;
        if (xb >= xMin && xa <= xMax && yb >= yMin && ya <= yMax) {
          sel.add(n.srcKey || n.key);
        }
      }
    }
    this.selected = sel;
    this.P.roll.selected = sel.size ? sel : null;
    this.updateCloseGapsBtn();
  }
  updateCloseGapsBtn() {
    const n = this.selected ? this.selected.size : 0;
    this.closeGapsBtn.textContent = n >= 2 ? `Close gaps (${n})` : "Close gaps";
    this.closeGapsBtn.disabled = n < 2;
    this.closeGapsBtn.classList.toggle("ready", n >= 2);
  }
  closeSelectedGaps() {
    if (!this.selected || this.selected.size < 2 || !this.P.score) return;
    const unitQ = this.P.score.unitQ || 0.125;
    const secPerQ = this.P.score.secPerQ || 0.5;
    const unitS = unitQ * secPerQ;
    const gaps = { ...(this.edits.gaps || {}) };
    let closed = 0;
    for (const tr of this.P.roll.tracks || []) {
      let prev = null;
      for (const n of tr.notes) {
        const k = n.srcKey || n.key;
        if (!this.selected.has(k)) { prev = null; continue; }
        if (prev) {
          const gapS = n.s - prev.e;
          const gapU = Math.round(gapS / Math.max(1e-4, unitS));
          if (gapU > 0) {
            const v = Math.round(((gaps[k] || 0) - gapU) * 100) / 100;
            if (Math.abs(v) > 1e-4) gaps[k] = v; else delete gaps[k];
            closed++;
          }
        }
        prev = n;
      }
    }
    this.clearSelection();
    if (closed) {
      this.say(`Closed ${closed} gap${closed > 1 ? "s" : ""} between the selected notes.`);
      this.keepWarn = true;
      this.set({ gaps });
    } else {
      this.say("No gaps found between the selected notes.");
      this.P.render();
    }
  }
  stepBpm(d) {
    const base = this.src?.info?.bpm || 120;
    const cur = this.edits.bpm || base;
    const next = Math.max(40, Math.min(220, Math.round((cur + d) / 5) * 5));
    this.set({ bpm: next === Math.round(base) ? null : next });
  }
  stepMeter(d) {
    const base = this.src?.info?.meter || "4/4";
    const cur = this.edits.meter || base;
    const m = /^(\d+)\/(\d+)$/.exec(cur) || [0, "4", "4"];
    const nextNum = Math.max(1, Math.min(16, Number(m[1]) + d));
    const next = `${nextNum}/${m[2]}`;
    this.set({ meter: next === base ? null : next });
  }
  pickMeter(val) {
    const base = this.src?.info?.meter || "4/4";
    if (val === "Custom…") {
      const typed = window.prompt("Enter time signature (e.g. 5/8, 7/8, 11/8, 3/4):", this.edits.meter || base);
      if (!typed) { this.show(); return; }
      const m = /^\s*(\d{1,2})\s*\/\s*(1|2|4|8|16|32)\s*$/.exec(typed);
      if (!m || Number(m[1]) < 1 || Number(m[1]) > 32) {
        this.say("Use numerator/denominator like 3/4, 5/8, 7/8, or 12/8 (den: 1,2,4,8,16,32).", true);
        this.show(); return;
      }
      const clean = `${Number(m[1])}/${m[2]}`;
      this.set({ meter: clean === base ? null : clean });
      return;
    }
    this.set({ meter: val === base ? null : val });
  }

  // A new score from a run (or from the saved workflow).
  setSource(src, fromRun) {
    const changed = !this.src || hash(this.src.abc) !== hash(src.abc);
    const hadSections = Object.keys(this.edits.sections || {}).length + Object.keys(this.edits.notes || {}).length + Object.keys(this.edits.durations || {}).length + Object.keys(this.edits.gaps || {}).length > 0;
    this.src = src;
    this.node.properties = this.node.properties || {};
    this.node.properties.scoreroll_source = src;
    if (changed && fromRun && hadSections && this.lastHash != null && this.lastHash !== hash(src.abc)) {
      this.edits.sections = {}; this.edits.notes = {}; this.edits.durations = {}; this.edits.gaps = {}; this.clearSelection();
      this.writeWidget();
      this.say("A new score arrived, so the section switches and moved notes were reset. Key and tempo are kept.", true);
      this.keepWarn = true;
    }
    this.lastHash = hash(src.abc);
    this.node.properties.scoreroll_hash = this.lastHash;
    this.enable(!!src.abc);
    this.refresh();
  }

  set(patch) {
    if (this.mode === "song") this.setMode("piano", true);    // an edit: the song no longer matches, hear the piano
    this.edits = { ...this.edits, ...patch };
    this.writeWidget();
    this.refresh();
  }

  readWidget() {
    const w = this.node.widgets?.find(w => w.name === "edits");
    try { const e = JSON.parse(w?.value || "{}"); this.edits = { semitones: e.semitones || 0, bpm: e.bpm || null, meter: e.meter || null, sections: e.sections || {}, notes: e.notes || {}, durations: e.durations || {}, gaps: e.gaps || {} }; }
    catch { /* keep defaults */ }
  }
  writeWidget() {
    const w = this.node.widgets?.find(w => w.name === "edits");
    const e = {};
    if (this.edits.semitones) e.semitones = this.edits.semitones;
    if (this.edits.bpm) e.bpm = this.edits.bpm;
    if (this.edits.meter) e.meter = this.edits.meter;
    const secs = Object.fromEntries(Object.entries(this.edits.sections || {}).filter(([, v]) => v));
    if (Object.keys(secs).length) e.sections = secs;
    if (Object.keys(this.edits.notes || {}).length) e.notes = this.edits.notes;
    if (Object.keys(this.edits.durations || {}).length) e.durations = this.edits.durations;
    if (Object.keys(this.edits.gaps || {}).length) e.gaps = this.edits.gaps;
    if (w) { w.value = JSON.stringify(e); w.callback?.(w.value); }
    this.node.setDirtyCanvas?.(true, true);
  }

  // ---- Piano / Song
  stale() {     // the song was made before the current edits (or from another score)
    if (!this.song) return false;
    const w = this.node.widgets?.find(w => w.name === "edits");
    return (w?.value || "{}") !== this.song.edits || (this.song.srcHash != null && this.src && this.song.srcHash !== hash(this.src.abc));
  }
  async setMode(mode, quiet) {
    if (mode === "song" && !this.song) return;
    this.mode = mode;
    this.bPiano.classList.toggle("on", mode === "piano"); this.bSong.classList.toggle("on", mode === "song");
    if (quiet) { this.P.synth.useSong = false; return; }
    if (mode === "piano") { this.P.synth.useSong = false; return this.refresh(); }
    const was = this.P.playing; if (was) this.P.pause();
    if (!this.song.buf) {
      try { this.say("Loading the song…"); this.song.buf = await this.decode(this.song.ref); }
      catch (e) { this.say("Could not load the song: " + e.message, true); this.setMode("piano"); return; }
    }
    this.P.roll.marked = new Set(Object.keys(JSON.parse(this.song.edits || "{}").notes || {}));
    this.P.load(this.song.abc, this.src?.lyrics || "");      // the score the song was made from: what you hear
    // newer edits that are not in the song: dashed outlines at their new pitch
    const pend = new Map();
    if (this.stale() && this.curAbc) {
      try {
        const cur = window.ScoreRoll.parseABC(this.curAbc), now = new Map();
        for (const v of cur.order) for (const n of cur.voices[v]) now.set(window.ScoreRoll.noteKey(v, n.t), n.pitch);
        for (const tr of this.P.roll.tracks) for (const n of tr.notes) { const p = now.get(n.key); if (p != null && p !== n.p) pend.set(n.key, p); }
      } catch { /* outlines are a hint only */ }
    }
    this.P.roll.setPending(pend);
    this.P.synth.setSong(this.song.buf, this.song.map); this.P.synth.useSong = true;
    if (was) { this.P.play(); this.watchEnd(); } else { this.play.textContent = "Play"; this.P.render(); }
    this.show();
  }
  async decode(ref) {
    const q = new URLSearchParams({ filename: ref.filename, subfolder: ref.subfolder || "", type: ref.type || "output" });
    const r = await api.fetchApi("/view?" + q.toString());
    if (!r.ok) throw new Error(`song file ${r.status}`);
    return await this.P.synth.audioCtx().decodeAudioData(await r.arrayBuffer());
  }
  // A run finished: if it made a song from this node's score, line it up and offer it as Song.
  async runDone(pid) {
    let run;
    try { run = (await (await api.fetchApi(`/history/${encodeURIComponent(pid)}`)).json())[pid]; } catch { return; }
    const prompt = run?.prompt?.[2], me = prompt?.[String(this.node.id)];
    if (!me || me.class_type !== NODE || me.inputs?.stop_at_this_node || !this.src?.abc) return;
    const down = new Set([String(this.node.id)]);
    for (let grew = true; grew;) {
      grew = false;
      for (const [id, n] of Object.entries(prompt)) {
        if (down.has(id)) continue;
        if (Object.values(n.inputs || {}).some(v => Array.isArray(v) && down.has(String(v[0])))) { down.add(id); grew = true; }
      }
    }
    const hit = Object.entries(run.outputs || {}).find(([id, o]) => down.has(id) && o.audio?.length);
    if (!hit) return;
    const ref = hit[1].audio[0], edits = me.inputs.edits || "{}";
    try {
      this.say("Lining the song up with the score…");
      const r = await api.fetchApi("/janrt/scoreroll/apply", { method: "POST", body: JSON.stringify({ abc: this.src.abc, edits: JSON.parse(edits) }) });
      const res = await r.json(); if (res.error) throw new Error(res.error);
      const sc = window.ScoreRoll.parseABC(res.abc), sp = sc.secPerQ;
      const notes = sc.order.flatMap((n, vi) => sc.voices[n].map(x => [x.t * sp, x.d * sp, x.pitch, (/voc/i.test(n) || vi === 0) ? 1 : 0.6]));
      const [map, buf] = await Promise.all([
        api.fetchApi("/janrt/scoreroll/align", { method: "POST", body: JSON.stringify({ audio: ref, notes }) }).then(r => r.json()),
        this.decode(ref)]);
      if (map.error) throw new Error(map.error);
      const srcHash = hash(this.src.abc);
      this.song = { ref, map, edits, abc: res.abc, buf, srcHash };
      this.node.properties.scoreroll_song = { ref, map, edits, abc: res.abc, srcHash };
      this.bSong.disabled = false;
      if (!this.P.playing) this.setMode("song"); else this.show();
    } catch (e) { this.say("Could not line the song up: " + e.message, true); }
  }

  async refresh() {
    if (!this.src?.abc) return;
    const ticket = (this.ticket = (this.ticket || 0) + 1);
    let res;
    try {
      const r = await api.fetchApi("/janrt/scoreroll/apply", { method: "POST", body: JSON.stringify({ abc: this.src.abc, edits: this.edits }) });
      res = await r.json();
      if (res.error) throw new Error(res.error);
    } catch (e) { this.say("Could not apply the edits: " + e.message, true); return; }
    if (ticket !== this.ticket) return;   // a newer click won
    this.info = res.info;
    this.curAbc = res.abc;
    if (this.mode === "song" && this.song) return this.setMode("song");
    const was = this.P.playing;
    this.P.roll.marked = new Set(Object.keys(this.edits.notes || {}));
    this.P.roll.markedDur = new Set(Object.keys(this.edits.durations || {}));
    this.P.roll.markedGap = new Set(Object.keys(this.edits.gaps || {}));
    try {
      this.P.load(res.abc, this.src.lyrics || "");
      const srcParsed = window.ScoreRoll.parseABC(this.src.abc);
      for (const tr of this.P.roll.tracks || []) {
        const sv = srcParsed.voices[tr.name] || [];
        tr.notes.forEach((n, idx) => {
          n.srcKey = idx < sv.length ? window.ScoreRoll.noteKey(tr.name, sv[idx].t) : n.key;
        });
      }
    }
    catch (e) { this.say("Could not read this score: " + e.message, true); return; }
    if (was) { this.P.play(); this.watchEnd(); } else this.play.textContent = "Play";
    this.show();
  }

  show() {
    const src = this.src.info || {}, cur = this.info || {};
    const s = this.edits.semitones;
    this.keyVal.textContent = s ? `${src.key} → ${cur.key}` : (src.key || "–");
    this.keyVal.title = s ? `${s > 0 ? "+" : ""}${s} semitones` : "As written";
    this.keyVal.classList.toggle("jsr-changed", !!s);
    this.bpmVal.textContent = `${Math.round(cur.bpm || src.bpm || 0)} bpm`;
    this.bpmVal.classList.toggle("jsr-changed", !!this.edits.bpm);
    const activeMeter = cur.meter || this.edits.meter || src.meter || "4/4";
    if (![...this.meterSel.options].some(o => o.value === activeMeter)) {
      const opt = el("option", null, activeMeter); opt.value = activeMeter;
      this.meterSel.insertBefore(opt, this.meterSel.lastChild);
    }
    this.meterSel.value = activeMeter;
    this.meterSel.classList.toggle("jsr-changed", !!this.edits.meter);
    // one switch per section: as written <-> the other mode
    this.secs.replaceChildren(el("span", "jsr-lab", "Sections"));
    const other = src.minor ? "major" : src.major ? "minor" : null;
    (src.sections || []).forEach((name, i) => {
      const on = this.edits.sections?.[i];
      const b = el("button", on || "", on ? `${name} · ${on}` : name);
      b.title = other ? (on ? "Back to the score as written" : `Make this ${name} ${other}`) : "Key is neither major nor minor";
      b.disabled = !other;
      b.onclick = () => this.set({ sections: { ...this.edits.sections, [i]: on ? null : other } });
      this.secs.append(b);
    });
    const stale = this.stale();
    this.bSong.classList.toggle("stale", stale);
    this.bSong.title = !this.song ? "Run with stop_at_this_node off: the finished song plays here, in time with the roll."
      : stale ? "The song from the last Run. Your newer edits are not in it: Run to make it again."
      : "The song from the last Run, with all your edits.";
    if (this.mode === "song" && this.song) {
      const m = this.song.map || {};
      const line = m.ok ? `lined up with its score (starts ${m.start >= 0 ? "+" : ""}${m.start.toFixed(2)}s, speed ${(m.speed * 100).toFixed(1)}%)`
                        : "the line-up is unsure for this song, so the ball may run early or late";
      const nPend = this.P.roll.pending ? this.P.roll.pending.size : 0;
      this.note.replaceChildren();
      this.note.className = "jsr-note" + (stale || !m.ok ? " jsr-warn" : "");
      this.note.append(`Song: the last Run, ${line}. `);
      if (stale) {
        this.note.append("Your newer edits are not in it yet");
        if (nPend) { const sp = el("span", "jsr-pend", ` (dashed: ${nPend} note${nPend > 1 ? "s" : ""} you changed)`); this.note.append(sp); }
        this.note.append(". Run to make the song again.");
      } else this.note.append("Any edit switches back to Piano.");
      this.P.onTime?.(this.P.t);
      return;
    }
    const go = !this.node.widgets?.find(w => w.name === "stop_at_this_node")?.value;
    const len = cur.seconds || 0;
    const moved = Object.keys(this.edits.notes || {}).length;
    const resized = Object.keys(this.edits.durations || {}).length;
    const gapped = Object.keys(this.edits.gaps || {}).length;
    const editSummary = [moved ? `${moved} pitch` : "", resized ? `${resized} duration` : "", gapped ? `${gapped} gap` : ""].filter(Boolean).join(" + ");
    const tip = (stale ? " Song is from before these edits: Run to make it again." : "")
      + (this.selected?.size >= 2 ? ` ${this.selected.size} notes selected — click Close gaps to remove spaces between them.`
        : editSummary ? ` Edited: ${editSummary} (double-click a note to reset).`
        : " Left edge = gap, right edge = length, body = pitch, drag empty area to box-select.");
    if (this.keepWarn) this.keepWarn = false;
    else this.say((go ? `Score length ${fmt(len)}. Generate Music gets this edited score.`
                   : `Score length ${fmt(len)}. Preview only: set stop_at_this_node to no and Run to make the song.`) + tip);
    this.P.onTime?.(this.P.t);
  }

  stop() { if (this.P.playing) this.P.pause(); }
}

if (!window.__AMS_SCOREROLL_EXT) {
window.__AMS_SCOREROLL_EXT = true;
app.registerExtension({
  name: "JanRT.ScoreRoll",
  setup() {
    const st = document.createElement("style"); st.textContent = CSS; document.head.append(st);
    api.addEventListener("execution_success", e => {
      const pid = e.detail?.prompt_id;
      if (!pid) return;
      for (const n of app.graph?._nodes || []) if (n.scoreroll) n.scoreroll.runDone(pid);
    });
  },
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE) return;

    const created = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = created?.apply(this, arguments);
      const ui = (this.scoreroll = new RollUI(this));
      const w = this.widgets?.find(w => w.name === "edits");
      if (w) { w.hidden = true; w.computeSize = () => [0, -4]; }
      this.addDOMWidget("scoreroll", "scoreroll", ui.root, { serialize: false, hideOnZoom: false, getMinHeight: () => 300 });
      const go = this.widgets?.find(w => w.name === "stop_at_this_node");
      if (go) { const cb = go.callback; go.callback = function () { const v = cb?.apply(this, arguments); if (ui.src) ui.show(); return v; }; }
      this.setSize([Math.max(this.size[0], 760), Math.max(this.size[1], 640)]);   // < ~620 the roll is cut off in Nodes 2.0
      return r;
    };

    const configure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {   // a saved workflow: show its last score without a run
      const r = configure?.apply(this, arguments);
      const ui = this.scoreroll;
      if (ui) {
        ui.readWidget();
        ui.lastHash = this.properties?.scoreroll_hash ?? null;
        const src = this.properties?.scoreroll_source;
        const song = this.properties?.scoreroll_song;
        if (song?.ref) { ui.song = { ...song, buf: null }; ui.bSong.disabled = false; }
        if (src?.abc) ui.setSource(src, false);
      }
      return r;
    };

    const executed = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (msg) {
      const r = executed?.apply(this, arguments);
      const src = msg?.scoreroll?.[0];
      if (src && this.scoreroll) { this.scoreroll.readWidget(); this.scoreroll.setSource(src, true); }
      return r;
    };

    const removed = nodeType.prototype.onRemoved;
    nodeType.prototype.onRemoved = function () { this.scoreroll?.stop(); return removed?.apply(this, arguments); };
  },
});
}
