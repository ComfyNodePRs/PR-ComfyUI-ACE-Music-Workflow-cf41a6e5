// ScoreRoll: parse an ACE Music ABC score, draw it as a glowing piano roll, play a light preview.
// Plain script (no imports) so it runs from file:// in the prototype and as a side-effect import in ComfyUI.
// draw(t) is a pure function of the time t (seconds), so the same code can render video frames.
(function (G) {
  'use strict';

  // ---------------------------------------------------------------- ABC parsing
  const LETTER = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
  const LETTER_FIFTHS = { F: -1, C: 0, G: 1, D: 2, A: 3, E: 4, B: 5 };
  const MODE_SHIFT = { '': 0, maj: 0, ion: 0, m: -3, min: -3, aeo: -3, dor: -2, phr: -4, lyd: 1, mix: -1, loc: -5 };

  function keySig(text) {
    const m = /^\s*([A-G])([#b]?)\s*([A-Za-z]*)/.exec(text || 'C');
    const acc = {};
    if (!m) return { acc, tonic: 0, minor: false, name: 'C' };
    const mode = (m[3] || '').toLowerCase().slice(0, 3);
    const shift = MODE_SHIFT[mode] ?? 0;
    let fifths = LETTER_FIFTHS[m[1]] + (m[2] === '#' ? 7 : m[2] === 'b' ? -7 : 0) + shift;
    fifths = Math.max(-7, Math.min(7, fifths));
    if (fifths > 0) for (const L of 'FCGDAEB'.slice(0, fifths)) acc[L] = 1;
    if (fifths < 0) for (const L of 'BEADGCF'.slice(0, -fifths)) acc[L] = -1;
    const tonic = (LETTER[m[1]] + (m[2] === '#' ? 1 : m[2] === 'b' ? -1 : 0) + 12) % 12;
    return { acc, tonic, minor: shift === -3, name: m[1] + m[2] + (shift === -3 ? 'm' : '') };
  }

  function frac(s, dflt) {
    const m = /^\s*(\d+)\s*\/\s*(\d+)/.exec(s || '');
    return m ? +m[1] / +m[2] : dflt;
  }

  function readLength(s, i) {          // returns [multiplier, nextIndex]
    let j = i, num = '', den = '', slashes = 0;
    while (j < s.length && s[j] >= '0' && s[j] <= '9') num += s[j++];
    while (j < s.length && s[j] === '/') { slashes++; j++; }
    while (slashes && j < s.length && s[j] >= '0' && s[j] <= '9') den += s[j++];
    let v = num ? +num : 1;
    if (slashes) v /= den ? +den : Math.pow(2, slashes);
    return [v, j];
  }

  function parseABC(text) {
    const lines = String(text || '').replace(/\r/g, '').split('\n');
    const head = { M: '4/4', L: '', Q: '', K: 'C' };
    let i = 0;
    for (; i < lines.length; i++) {
      const m = /^([A-Za-z]):\s*(.*)$/.exec(lines[i]);
      if (!m) continue;
      if (m[1] === 'V') continue;            // voice declarations: names come from body V: lines
      head[m[1]] = m[2].trim();
      if (m[1] === 'K') { i++; break; }
    }
    const M = head.M === 'C' ? '4/4' : head.M === 'C|' ? '2/2' : head.M;
    const meter = (/^(\d+)\/(\d+)/.exec(M) || [0, 4, 4]).slice(1).map(Number);
    const barQ = meter[0] / meter[1] * 4;                       // bar length in quarter notes
    const unitQ = frac(head.L, meter[0] / meter[1] < 0.75 ? 1 / 16 : 1 / 8) * 4;
    let bpm = 120, beatQ = 1;
    const q = /(?:(\d+\/\d+)\s*=\s*)?(\d+(?:\.\d+)?)/.exec(head.Q || '');
    if (q) { bpm = +q[2]; beatQ = q[1] ? frac(q[1], 0.25) * 4 : 1; }
    const secPerQ = 60 / bpm / beatQ;
    let key = keySig(head.K);

    const voices = {}, order = [], chords = [], sections = [];
    let cur = null;
    const voice = name => {
      if (!voices[name]) { voices[name] = { t: 0, notes: [], tie: null, barAcc: {}, key }; order.push(name); }
      return voices[name];
    };
    const now = () => Math.max(0, ...order.map(n => voices[n].t));

    for (; i < lines.length; i++) {
      const line = lines[i];
      const t = line.trim();
      if (!t) continue;
      if (t.startsWith('%%')) continue;
      if (t[0] === '%') {
        const name = t.slice(1).trim();
        if (name) sections.push({ name, t: now() });
        continue;
      }
      const f = /^([A-Za-z]):\s*(.*)$/.exec(t);
      if (f) {
        if (f[1] === 'V') cur = voice(f[2].trim().split(/\s+/)[0]);
        else if (f[1] === 'K') { key = keySig(f[2]); if (cur) cur.key = key; }
        continue;                                               // w:, T:, etc. ignored
      }
      if (!cur) cur = voice('Vocal');
      parseMusic(t, cur);
    }

    function parseMusic(s, v) {
      let k = 0, tuplet = null, broken = 1;
      const addNote = (pitch, letterKey, len) => {
        let d = len * unitQ;
        if (tuplet) { d *= tuplet.r; if (--tuplet.n <= 0) tuplet = null; }
        d *= broken; broken = 1;
        if (v.tie && v.tie.letterKey === letterKey && Math.abs(v.tie.t + v.tie.d - v.t) < 1e-6) {
          v.tie.d += d;                                         // tied continuation: extend
          v.tie.tieOut = false;
          v.last = v.tie;
        } else {
          const n = { t: v.t, d, pitch, letterKey };
          v.notes.push(n);
          v.last = n;
        }
        v.tie = null;
        v.t += d;
      };
      while (k < s.length) {
        const c = s[k];
        if (c === '"') {                                        // chord symbol or annotation
          const e = s.indexOf('"', k + 1);
          const name = s.slice(k + 1, e < 0 ? s.length : e);
          if (/^[A-G]/.test(name) && !chords.some(x => Math.abs(x.t - v.t) < 1e-6)) chords.push({ t: v.t, name });
          k = e < 0 ? s.length : e + 1; continue;
        }
        if (c === '!' || c === '+') { const e = s.indexOf(c, k + 1); k = e < 0 ? s.length : e + 1; continue; }
        if (c === '{') { const e = s.indexOf('}', k + 1); k = e < 0 ? s.length : e + 1; continue; }
        if (c === '|' || c === ':') { v.barAcc = {}; k++; continue; }
        if (c === '[') {
          const inl = /^\[([A-Za-z]):([^\]]*)\]/.exec(s.slice(k));
          if (inl) {
            if (inl[1] === 'K') { v.key = keySig(inl[2]); }
            else if (inl[1] === 'V') { v = voice(inl[2].trim().split(/\s+/)[0]); cur = v; }
            k += inl[0].length; continue;
          }
          if (/\d/.test(s[k + 1] || '')) { k += 2; continue; }  // [1 [2 endings
          // chord of notes: keep the top note as the line, advance by the first note's length
          const e = s.indexOf(']', k);
          const inner = s.slice(k + 1, e < 0 ? s.length : e);
          const ns = [...inner.matchAll(/([\^=_]*)([A-Ga-g])([',]*)(\d*\/*\d*)/g)];
          k = e < 0 ? s.length : e + 1;
          const [mul, k2] = readLength(s, k); k = k2;
          if (ns.length) {
            let best = null;
            for (const n of ns) { const p = pitchOf(n[1], n[2], n[3], v); if (!best || p.pitch > best.pitch) best = p; }
            addNote(best.pitch, best.letterKey, readLength(ns[0][4], 0)[0] * mul);
          }
          continue;
        }
        if (c === '(') {
          const m = /^\((\d)(?::(\d)?)?(?::(\d)?)?/.exec(s.slice(k));
          if (m) {
            const p = +m[1];
            const qq = m[2] ? +m[2] : ({ 2: 3, 3: 2, 4: 3, 6: 2, 8: 3 }[p] || 2);
            tuplet = { n: m[3] ? +m[3] : p, r: qq / p };
            k += m[0].length; continue;
          }
          k++; continue;
        }
        if (c === '-') { if (v.last) v.tie = v.last; k++; continue; }
        if (c === '>' || c === '<') {
          let n = 1; while (s[k + n] === c) n++;
          const f = 1 - Math.pow(0.5, n);
          if (v.last) {
            const dd = v.last.d * f * (c === '>' ? 1 : -1);
            v.last.d += dd; v.t += dd;
            broken = c === '>' ? 1 - f : 1 + f;
          }
          k += n; continue;
        }
        const nm = /^([\^=_]*)([A-Ga-g])([',]*)/.exec(s.slice(k));
        if (nm) {
          k += nm[0].length;
          const [len, k2] = readLength(s, k); k = k2;
          const p = pitchOf(nm[1], nm[2], nm[3], v);
          addNote(p.pitch, p.letterKey, len);
          continue;
        }
        if (c === 'z' || c === 'x') {
          const [len, k2] = readLength(s, k + 1); k = k2;
          let d = len * unitQ;
          if (tuplet) { d *= tuplet.r; if (--tuplet.n <= 0) tuplet = null; }
          d *= broken; broken = 1;
          v.t += d; v.tie = null; v.last = null;
          continue;
        }
        if (c === 'Z' || c === 'X') {
          let j = k + 1, num = '';
          while (j < s.length && s[j] >= '0' && s[j] <= '9') num += s[j++];
          v.t += (num ? +num : 1) * barQ; v.tie = null; v.last = null;
          k = j; continue;
        }
        k++;                                                    // spaces, decorations, anything unknown
      }
    }

    function pitchOf(accStr, letter, oct, v) {
      const up = letter.toUpperCase();
      let p = 60 + LETTER[up] + (letter !== up ? 12 : 0);
      for (const o of oct) p += o === "'" ? 12 : -12;
      const letterKey = letter + oct;
      let a;
      if (accStr) {
        a = accStr === '=' ? 0 : (accStr.match(/\^/g) || []).length - (accStr.match(/_/g) || []).length;
        v.barAcc[letterKey] = a;
      } else if (letterKey in v.barAcc) a = v.barAcc[letterKey];
      else if (v.tie && v.tie.letterKey === letterKey) a = v.tie.pitch - p;   // tie keeps its accidental
      else a = v.key.acc[up] || 0;
      return { pitch: p + a, letterKey };
    }

    const total = now();
    sections.forEach((s, j) => { s.end = j + 1 < sections.length ? sections[j + 1].t : total; });
    chords.sort((a, b) => a.t - b.t);
    for (let j = chords.length - 1; j > 0; j--) if (chords[j].name === chords[j - 1].name) chords.splice(j, 1);  // show changes only
    chords.forEach((c, j) => { c.end = j + 1 < chords.length ? chords[j + 1].t : total; });
    const out = { meter, barQ, unitQ, secPerQ, bpm, key: head.K, voices: {}, order, chords, sections, total };
    for (const n of order) out.voices[n] = voices[n].notes.filter(x => x.d > 1e-6).sort((a, b) => a.t - b.t);
    return out;
  }

  // ---------------------------------------------------------------- lyrics
  function lyricSections(text) {
    const out = [];
    let cur = null;
    for (const raw of String(text || '').replace(/\r/g, '').split('\n')) {
      const line = raw.trim();
      if (!line) continue;
      const tag = /^\[([^\]]*)\]$/.exec(line);
      if (tag) { cur = { name: tag[1].split(' - ')[0].trim(), lines: [] }; out.push(cur); continue; }
      if (!cur) { cur = { name: '', lines: [] }; out.push(cur); }
      cur.lines.push(line);
    }
    return out.filter(s => s.lines.length);
  }

  function syllables(word) {
    const core = word.replace(/^[^A-Za-z']+|[^A-Za-z']+$/g, '');
    if (!core) return [];
    const w = core.toLowerCase();
    if (w.length <= 3) return [core];
    const groups = [];
    const re = /[aeiouy]+/g;
    let m;
    while ((m = re.exec(w))) {
      if (m.index === 0 && m[0] === 'y' && w.length > 1) continue;
      const a = m.index, b = a + m[0].length;
      const hi = /i[ao]/.exec(m[0]);                           // ra-di-o, pi-a-no; not -tion, -cial, -sion
      if (hi && !/[tcsx]/.test(w[a + hi.index - 1] || '') && hi.index + 2 === m[0].length) {
        groups.push([a, a + hi.index + 1]); groups.push([a + hi.index + 1, b]);
      } else groups.push([a, b]);
    }
    if (groups.length > 1) {
      const last = groups[groups.length - 1];
      if (last[0] === w.length - 1 && w.endsWith('e') && !/[^aeiou]le$/.test(w)) groups.pop();
      else if (/e[sd]$/.test(w) && last[1] === w.length - 1 && !/[td]ed$/.test(w) && !/(s|x|z|ch|sh|ce|ge)s$/.test(w)) groups.pop();
    }
    if (groups.length < 2) return [core];
    const parts = [];
    let from = 0;
    for (let g = 1; g < groups.length; g++) {
      const cons = groups[g][0] - groups[g - 1][1];
      const end = groups[g - 1][1];
      let cut = end + (cons >= 2 ? cons - 1 : 0);              // VC-CV: one consonant opens the next syllable
      const pair = w.slice(cut - 1, cut + 1);
      if (cons >= 2 && /^(th|sh|ch|ph|wh|gh)$/.test(pair)) cut -= 1;   // keep digraphs together: wea-ther
      if (cons >= 2 && /^(ck|ng)$/.test(pair)) cut += 1;              // pick-et, sing-er
      parts.push(core.slice(from, cut)); from = cut;
    }
    parts.push(core.slice(from));
    return parts.filter(Boolean);
  }

  // The plan's "% section" markers don't always fall where the sung section starts: a pickup bar written before
  // "% chorus" is sung with the chorus's first words, and a section's held last word can come after the next marker
  // (2026-12-16, checked with Whisper: tests/lyrics_pickup.json). So each boundary moves to a phrase boundary. A phrase
  // is vocal notes with no rest between them. One that crosses a marker and sings a note after it goes to the next
  // section if at most one bar of it lies before the marker (a pickup); otherwise it stays where it started (a tail).
  function sungBounds(score, notes, secs) {
    const phrases = [];
    notes.forEach((n, i) => {
      const p = phrases[phrases.length - 1];
      if (!p || n.t > p.end + 1e-6) phrases.push({ t: n.t, end: n.t + n.d, last: n.t });
      else { p.end = Math.max(p.end, n.t + n.d); p.last = n.t; }
    });
    const starts = secs.map(s => s.t);
    for (let j = 1; j < secs.length; j++) {
      const B = secs[j].t;
      const p = phrases.find(q => q.t < B - 1e-6 && q.end > B + 1e-6);
      if (p) starts[j] = p.last >= B - 1e-6 && B - p.t <= score.barQ + 1e-6 ? p.t : p.end;
    }
    return secs.map((s, j) => ({ name: s.name, t: starts[j], end: j + 1 < secs.length ? starts[j + 1] : Infinity }));
  }

  // Lyric syllables onto vocal note onsets, section by section, in order (approximate: the model may sing otherwise).
  function attachLyrics(score, text) {
    const vocalName = score.order.find(n => /voc/i.test(n)) || score.order[0];
    const notes = vocalName ? score.voices[vocalName] : [];
    notes.forEach(n => { n.syl = null; });
    const lyr = lyricSections(text);
    if (!lyr.length || !notes.length) return;
    const secs = score.sections.length ? sungBounds(score, notes, score.sections) : [{ t: 0, end: score.total, name: '' }];
    const sung = secs.filter(s => notes.some(n => n.t >= s.t - 1e-6 && n.t < s.end - 1e-6));
    sung.forEach((s, j) => {
      const L = lyr[j];
      if (!L) return;
      const lines = L.lines.map(line => {
        const syl = [];
        line.split(/\s+/).filter(Boolean).forEach((wd, wi) => {
          const parts = syllables(wd);
          parts.forEach((p, pi) => syl.push({ text: p + (pi < parts.length - 1 ? '-' : ''), lineStart: wi === 0 && pi === 0 }));
        });
        return syl;
      }).filter(l => l.length);
      const ns = notes.filter(n => n.t >= s.t - 1e-6 && n.t < s.end - 1e-6);
      fitLines(lines, ns);
    });
  }

  // A sung line starts on a new phrase (2026-12-16: in order, one extra syllable pushed every later word a note off).
  // Lines go onto runs of phrases (no rest inside a phrase): one line over one or more phrases, or several short lines
  // in one phrase, whichever best matches syllables to notes (DP over the section). Inside a run, syllables go in order.
  function fitLines(lines, ns) {
    const ph = [];
    ns.forEach((n, i) => { if (!i || n.t > ns[i - 1].t + ns[i - 1].d + 1e-6) ph.push([]); ph[ph.length - 1].push(n); });
    const K = lines.length, M = ph.length;
    if (!K || !M) return;
    const sylN = [0], noteN = [0];
    lines.forEach(l => sylN.push(sylN[sylN.length - 1] + l.length));
    ph.forEach(p => noteN.push(noteN[noteN.length - 1] + p.length));
    const cost = Array.from({ length: K + 1 }, () => new Array(M + 1).fill(Infinity));
    const from = Array.from({ length: K + 1 }, () => new Array(M + 1).fill(null));
    cost[0][0] = 0;
    for (let i = 0; i <= K; i++) for (let m = 0; m <= M; m++) {
      if (!isFinite(cost[i][m])) continue;
      const step = (i2, m2) => {
        const c = cost[i][m] + Math.abs((sylN[i2] - sylN[i]) - (noteN[m2] - noteN[m]));
        if (c < cost[i2][m2]) { cost[i2][m2] = c; from[i2][m2] = [i, m]; }
      };
      if (i < K) for (let m2 = m + 1; m2 <= M; m2++) step(i + 1, m2);      // one line over phrases m..m2
      if (m < M) for (let i2 = i + 2; i2 <= K; i2++) step(i2, m + 1);      // several lines in one phrase
      if (i < K && m === M) step(i + 1, M);                                 // more lines than phrases left: unsung
    }
    for (let i = K, m = M; i > 0 || m > 0;) {
      const [i0, m0] = from[i][m];
      const syl = lines.slice(i0, i).flat(), nts = ph.slice(m0, m).flat();
      nts.forEach((n, k) => { n.syl = syl[k] || null; });
      i = i0; m = m0;
    }
  }

  // ---------------------------------------------------------------- preview synth (light, scheduled ahead)
  const CHORD_Q = s => {
    const m = /^([A-G])([#b]?)(.*)$/.exec(s);
    if (!m) return null;
    const root = (LETTER[m[1]] + (m[2] === '#' ? 1 : m[2] === 'b' ? -1 : 0) + 12) % 12;
    const q = m[3];
    const iv = /^dim|^o/.test(q) ? [0, 3, 6] : /^aug|^\+/.test(q) ? [0, 4, 8] : /^sus4/.test(q) ? [0, 5, 7]
      : /^sus2/.test(q) ? [0, 2, 7] : /^m(?!aj)/.test(q) ? [0, 3, 7] : [0, 4, 7];
    return { root, iv };
  };
  const hz = p => 440 * Math.pow(2, (p - 69) / 12);

  class Synth {
    constructor() { this.ctx = null; this.events = []; this.next = 0; this.song = null; this.useSong = false; }
    // The finished song instead of the piano: buffer + line-up map (song_time = start + speed * score_time).
    setSong(buffer, map) { this.song = buffer ? { buffer, start: map?.start || 0, speed: map?.speed || 1 } : null; if (!buffer) this.useSong = false; }
    end(scoreEnd) { return this.useSong && this.song ? Math.max(scoreEnd, (this.song.buffer.duration - this.song.start) / this.song.speed) : scoreEnd; }
    audioCtx() { if (!this.ctx) this.ctx = new (G.AudioContext || G.webkitAudioContext)(); return this.ctx; }
    load(score, transpose = 0) {
      const ev = [];
      const sp = score.secPerQ;
      score.order.forEach((name, vi) => {
        const lead = /voc/i.test(name) || vi === 0;
        for (const n of score.voices[name]) ev.push({ s: n.t * sp, d: n.d * sp, p: n.pitch + transpose, kind: lead ? 'lead' : 'pluck' });
      });
      for (const c of score.chords) {
        const q = CHORD_Q(c.name);
        if (!q) continue;
        const s = c.t * sp, d = (c.end - c.t) * sp;
        const base = 48 + ((q.root + transpose) % 12 + 12) % 12;
        ev.push({ s, d, p: base - 12, kind: 'bass' });
        for (const i of q.iv) ev.push({ s, d, p: base + 12 + i, kind: 'pad' });
      }
      ev.sort((a, b) => a.s - b.s);
      this.events = ev;
    }
    start(offset) {
      if (!this.ctx) this.ctx = new (G.AudioContext || G.webkitAudioContext)();
      const ctx = this.ctx;
      if (ctx.state === 'suspended') ctx.resume();
      this.stop();
      const out = ctx.createGain(); out.gain.value = 0.9;
      const comp = ctx.createDynamicsCompressor(); comp.threshold.value = -18; comp.ratio.value = 3;
      out.connect(comp).connect(ctx.destination);
      this.out = out;
      this.t0 = ctx.currentTime + 0.08 - offset;
      this.src = null;
      if (this.useSong && this.song) {                             // the song: start it at the mapped position
        const S = this.song, when = ctx.currentTime + 0.08, pos = S.start + S.speed * offset;
        const src = ctx.createBufferSource(); src.buffer = S.buffer; src.connect(out);
        if (pos < 0) src.start(when - pos, 0); else if (pos < S.buffer.duration) src.start(when, pos);
        this.src = src; this.when = when; this.pos0 = pos;
        this.next = this.events.length;                            // no piano notes
        this.offset = offset;
        return;
      }
      this.next = this.events.findIndex(e => e.s + e.d > offset);
      if (this.next < 0) this.next = this.events.length;
      this.offset = offset;
    }
    time() {
      if (!this.ctx || !this.out) return null;
      if (this.src) { const S = this.song; return (this.pos0 + (this.ctx.currentTime - this.when) - S.start) / S.speed; }
      return this.ctx.currentTime - this.t0;
    }
    ping(p, kind = 'lead') {                                     // one short note now (dragging a note)
      if (!this.ctx) this.ctx = new (G.AudioContext || G.webkitAudioContext)();
      const ctx = this.ctx;
      if (ctx.state === 'suspended') ctx.resume();
      const out = ctx.createGain(); out.gain.value = 0.9; out.connect(ctx.destination);
      const keep = [this.out, this.t0];
      this.out = out; this.t0 = ctx.currentTime + 0.01;
      this.voice({ s: 0, d: 0.35, p, kind });
      [this.out, this.t0] = keep;
    }
    async renderOffline(from = 0, dur = 20, rate = 44100) {        // same sound into a buffer (WAV checks, video audio)
      const live = this.ctx, ctx = new (G.OfflineAudioContext || G.webkitOfflineAudioContext)(2, Math.ceil(dur * rate), rate);
      this.ctx = ctx; this.out = null;
      const out = ctx.createGain(); out.gain.value = 0.9;
      const comp = ctx.createDynamicsCompressor(); comp.threshold.value = -18; comp.ratio.value = 3;
      out.connect(comp).connect(ctx.destination);
      this.out = out; this.t0 = -from;
      for (const e of this.events) if (e.s + e.d > from && e.s < from + dur) this.voice(e);
      const buf = await ctx.startRendering();
      this.ctx = live; this.out = null;
      return buf;
    }
    pump(ahead = 1.5) {                                          // called every animation frame while playing
      if (!this.out) return;
      const now = this.time();
      while (this.next < this.events.length && this.events[this.next].s < now + ahead) this.voice(this.events[this.next++]);
    }
    stop() {
      if (!this.out) return;
      const o = this.out, ctx = this.ctx;
      if (this.src) { const src = this.src; this.src = null; try { src.stop(ctx.currentTime + 0.1); } catch (e) { /* not started */ } }
      o.gain.setTargetAtTime(0, ctx.currentTime, 0.02);
      setTimeout(() => o.disconnect(), 200);
      this.out = null;
    }
    // Piano voice: additive string partials, each decaying on its own (high partials and high notes faster),
    // slight inharmonicity, two detuned strings for the low partials, a short hammer knock, damper on release.
    // The decay is what makes it a piano: the old sustained oscillators sounded like an organ (user, 2026-12-13).
    noiseBuf(ctx) {
      if (this._nb && this._nbCtx === ctx) return this._nb;
      const n = Math.floor(ctx.sampleRate * 0.05), b = ctx.createBuffer(1, n, ctx.sampleRate), d = b.getChannelData(0);
      let s = 12345;                                             // fixed noise, no Math.random()
      for (let i = 0; i < n; i++) { s = (s * 1103515245 + 12345) & 0x7fffffff; d[i] = (s / 0x3fffffff - 1) * (1 - i / n); }
      this._nb = b; this._nbCtx = ctx; return b;
    }
    voice(e) {
      const ctx = this.ctx, t = Math.max(ctx.currentTime, this.t0 + e.s), end = this.t0 + e.s + e.d;
      if (end <= t) return;
      const vel = { lead: 0.21, pluck: 0.11, bass: 0.10, pad: 0.05 }[e.kind] || 0.1;
      const f = hz(e.p);
      const tau = clamp(2.6 * Math.pow(2, -(e.p - 60) / 18), 0.25, 6);   // ~2.6s at middle C, shorter up high
      const B = 0.00012 * Math.pow(2, (e.p - 60) / 24);                  // string stiffness
      const damp = ctx.createGain(); damp.gain.value = 1;
      damp.connect(this.out);
      const rel = Math.max(t + 0.04, end);
      damp.gain.setTargetAtTime(0, rel, e.kind === 'pad' ? 0.12 : 0.07);
      const stopAt = rel + 0.6;
      const N = clamp(Math.floor(5000 / f), 2, e.kind === 'lead' ? 9 : 7);
      const amps = [1, 0.55, 0.32, 0.22, 0.14, 0.1, 0.07, 0.05, 0.035];
      const oscs = [];
      for (let k = 1; k <= N; k++) {
        const fk = f * k * Math.sqrt(1 + B * k * k);
        const strings = k <= 2 ? [-1.2, 1.2] : [0];                       // two strings share one envelope
        const a = vel * amps[k - 1] / strings.length, tk = tau / (1 + 0.45 * (k - 1));
        const g = ctx.createGain(); g.gain.value = 0; g.connect(damp);
        g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(a, t + 0.004);
        g.gain.setTargetAtTime(a * 0.35, t + 0.004, tk * 0.12);           // fast first drop after the strike
        g.gain.setTargetAtTime(0, t + 0.004 + tk * 0.25, tk);             // long tail
        for (const det of strings) {
          const o = ctx.createOscillator(); o.type = 'sine'; o.frequency.value = fk; o.detune.value = det;
          o.connect(g); oscs.push(o);
        }
      }
      if (e.kind !== 'pad') {                                      // hammer knock
        const n = ctx.createBufferSource(); n.buffer = this.noiseBuf(ctx);
        const bp = ctx.createBiquadFilter(); bp.type = 'bandpass'; bp.frequency.value = clamp(f * 4, 800, 5000); bp.Q.value = 1.2;
        const ng = ctx.createGain(); ng.gain.value = vel * 0.25;
        n.connect(bp).connect(ng).connect(damp); n.start(t); n.stop(t + 0.05);
      }
      oscs.forEach(o => { o.start(t); o.stop(stopAt); });
      oscs[0].onended = () => damp.disconnect();
    }
  }

  // ---------------------------------------------------------------- renderer
  const COOL = [206, 198, 255], WARM = [255, 190, 118];
  const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
  const ease = u => 0.5 - 0.5 * Math.cos(Math.PI * clamp(u, 0, 1));

  function sprite(color, size, hard) {                          // pre-rendered glow, reused every frame
    const c = (G.OffscreenCanvas ? new OffscreenCanvas(size, size) : Object.assign(document.createElement('canvas'), { width: size, height: size }));
    const x = c.getContext('2d'), r = size / 2;
    const g = x.createRadialGradient(r, r, 0, r, r, r);
    if (hard) {
      g.addColorStop(0, 'rgba(255,255,255,1)'); g.addColorStop(0.12, rgba(color, 0.95));
      g.addColorStop(0.3, rgba(color, 0.35)); g.addColorStop(1, rgba(color, 0));
    } else {
      g.addColorStop(0, rgba(color, 0.55)); g.addColorStop(0.4, rgba(color, 0.16)); g.addColorStop(1, rgba(color, 0));
    }
    x.fillStyle = g; x.fillRect(0, 0, size, size);
    return c;
  }

  // A note's id for edits: voice name and onset in quarter notes (the server's abc_tools uses the same key).
  const noteKey = (voice, q) => `${voice}@${q.toFixed(3)}`;
  const NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];
  const pitchName = p => NAMES[((p % 12) + 12) % 12] + (Math.floor(p / 12) - 1);

  class Roll {
    constructor(canvas, opts = {}) {
      this.cv = canvas; this.cx = canvas.getContext('2d');
      this.pps = opts.pps || 130;                                 // pixels per second
      this.fixSize = opts.size || null; this.fixDpr = opts.dpr || null;
      this.scroll = 0;
      this.font = opts.font || '"Inter", "Segoe UI", system-ui, sans-serif';
      this.spr = { coolOrb: sprite(COOL, 96, true), warmOrb: sprite(WARM, 96, true), cool: sprite(COOL, 256), warm: sprite(WARM, 256) };
      this.score = null;
      this.marked = null;     // Set of note keys moved by hand: drawn with a small mark
      this.markedDur = null;  // Set of note keys resized horizontally: drawn with a right-edge tick
      this.markedGap = null;  // Set of note keys whose preceding gap was edited: drawn with an amber left tick
      this.selected = null;   // Set of selected note srcKeys (rectangle marquee selection)
      this.selectBox = null;  // { x0, y0, x1, y1 } while drawing a marquee selection rectangle
      this.drag = null;       // { n, dp, dt, edge } while a note is dragged or resized
      this.pending = null;    // Map note key -> pitch: edits not in the song yet, drawn as dashed outlines
    }
    setPending(map) {         // call after setScore: also widens the pitch range so every outline is on screen
      this.pending = map && map.size ? map : null;
      if (this.pending) for (const p of this.pending.values()) { this.pmin = Math.min(this.pmin, p - 2); this.pmax = Math.max(this.pmax, p + 2); }
    }
    hit(px, py) {             // the note under a point (canvas CSS pixels), or null; returns edge: "end" | "body"
      if (!this.score || this.view == null) return null;
      const t = (px + this.view) / this.pps, tol = Math.max(this.lane / 2, 5);
      let best = null, bd = 1e9;
      for (const tr of this.tracks) for (const n of tr.notes) {
        const xa = this.x(n.s), xb = this.x(n.e) - 1.5;
        if (px < xa - 6 || px > xb + 6) continue;
        const d = Math.abs(py - this.y(n.p));
        if (d <= tol && d < bd) {
          bd = d;
          const w = Math.max(2, xb - xa);
          const edgeZone = w >= 18 ? 7 : w >= 6 ? Math.max(3, w * 0.3) : 0;
          let edge = "body";
          if (edgeZone > 0 && px <= xa + edgeZone) edge = "start";
          else if (edgeZone > 0 && px >= xb - edgeZone) edge = "end";
          best = { tr, n, edge };
        }
      }
      return best;
    }
    setScore(score, lyrics) {
      this.score = score;
      if (lyrics != null) attachLyrics(score, lyrics);
      const all = score.order.flatMap(n => score.voices[n]);
      const ps = all.map(n => n.pitch);
      this.pmin = ps.length ? Math.min(...ps) - 2 : 55; this.pmax = ps.length ? Math.max(...ps) + 2 : 79;
      const sp = score.secPerQ;
      this.tracks = score.order.map((name, vi) => {
        const lead = /voc/i.test(name) || vi === 0;
        const notes = score.voices[name].map(n => ({ s: n.t * sp, e: (n.t + n.d) * sp, p: n.pitch, syl: n.syl, key: noteKey(name, n.t) }));
        return { name, lead, color: lead ? COOL : WARM, notes };
      });
      this.duration = score.total * sp;
    }
    size() {
      // opts.size [w, h] and opts.dpr fix the layout and the pixel density (a video frame: the same at any preview scale)
      const dpr = this.fixDpr || G.devicePixelRatio || 1, r = this.fixSize ? { width: this.fixSize[0], height: this.fixSize[1] } : this.cv.getBoundingClientRect();
      const w = Math.max(50, Math.round(r.width)), h = Math.max(50, Math.round(r.height));
      if (this.cv.width !== Math.round(w * dpr) || this.cv.height !== Math.round(h * dpr)) {
        this.cv.width = Math.round(w * dpr); this.cv.height = Math.round(h * dpr);
      }
      this.W = w; this.H = h; this.dpr = dpr;
      const top = 44, bottom = 46;
      this.rollTop = top; this.rollH = h - top - bottom;
      this.lane = clamp(this.rollH / Math.max(1, this.pmax - this.pmin + 1), 3, 18);
      const used = this.lane * (this.pmax - this.pmin + 1);
      this.rollTop = top + (this.rollH - used) / 2;
    }
    layoutLyrics(lead) {                                        // greedy: row 0 unless the previous word there would collide
      if (this._lyrPps === this.pps && this._lyrTracks === this.tracks) return;
      this._lyrPps = this.pps; this._lyrTracks = this.tracks;
      const c = this.cx; c.font = `500 13px ${this.font}`;
      const endX = [-1e9, -1e9];
      for (const n of lead.notes) {
        if (!n.syl) continue;
        const x = n.s * this.pps, w = c.measureText(n.syl.text).width + 6;
        n.row = x >= endX[0] ? 0 : x >= endX[1] ? 1 : (endX[0] <= endX[1] ? 0 : 1);
        endX[n.row] = x + w;
      }
    }
    y(p) { return this.rollTop + (this.pmax - p) * this.lane + this.lane / 2; }
    x(t) { return t * this.pps - this.view; }
    camera(t, follow) {
      const maxV = Math.max(0, this.duration * this.pps - this.W + 40);
      return follow ? clamp(t * this.pps - this.W * 0.32, 0, maxV) : clamp(this.scroll, 0, maxV);
    }
    timeAtX(px) { return clamp((px + this.view) / this.pps, 0, this.duration); }

    // orb position for a track at time t: rides the playhead, hops in an arc between notes
    orb(tr, t) {
      const ns = tr.notes;
      let lo = 0, hi = ns.length - 1, k = -1;
      while (lo <= hi) { const m = (lo + hi) >> 1; if (ns[m].s <= t) { k = m; lo = m + 1; } else hi = m - 1; }
      const X = this.x(t);
      if (k < 0) {
        if (!ns.length) return null;
        const a = clamp(1 - (ns[0].s - t) / 0.3, 0, 1);
        return a > 0 ? { x: X, y: this.y(ns[0].p), a, k: -1 } : null;
      }
      const n = ns[k], nx = ns[k + 1];
      if (t < n.e) {
        if (nx) {
          const w = Math.min(0.16, 0.4 * (n.e - n.s));
          if (nx.s - n.e < 0.05 && t > nx.s - w) return this.hop(n, nx, t, nx.s - w, nx.s, X, k);
        }
        return { x: X, y: this.y(n.p), a: 1, k, on: true };
      }
      const gap = nx ? nx.s - n.e : Infinity;
      if (gap > 1.2) {                                         // long rest: fade out here, fade in at the next note
        const out = clamp(1 - (t - n.e) / 0.4, 0, 1);
        if (out > 0) return { x: X, y: this.y(n.p), a: out, k };
        if (nx && nx.s - t < 0.3) return { x: X, y: this.y(nx.p), a: clamp(1 - (nx.s - t) / 0.3, 0, 1), k };
        return null;
      }
      const a0 = Math.max(n.e, nx.s - 0.45);
      if (t < a0) return { x: X, y: this.y(n.p), a: 1, k };
      return this.hop(n, nx, t, a0, nx.s, X, k);
    }
    hop(n, nx, t, a, b, X, k) {
      const u = ease((t - a) / Math.max(1e-3, b - a));
      const y0 = this.y(n.p), y1 = this.y(nx.p);
      const h = 8 + 0.35 * Math.abs(y1 - y0);
      return { x: X, y: y0 + (y1 - y0) * u - h * Math.sin(Math.PI * u), a: 1, k, hop: true };
    }

    draw(t, follow = true) {
      if (!this.score) return;
      this.size();
      const c = this.cx, W = this.W, H = this.H, F = this.font;
      c.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      this.view = this.camera(t, follow);
      const t0 = this.view / this.pps, t1 = (this.view + W) / this.pps;
      const sp = this.score.secPerQ;

      // background
      c.globalCompositeOperation = 'source-over';
      const bg = c.createLinearGradient(0, 0, 0, H);
      bg.addColorStop(0, '#17161b'); bg.addColorStop(1, '#111014');
      c.fillStyle = bg; c.fillRect(0, 0, W, H);

      // bar and beat lines
      const barS = this.score.barQ * sp, beatS = sp * 4 / this.score.meter[1];
      c.lineWidth = 1;
      for (let b = Math.floor(t0 / beatS) * beatS; b <= t1; b += beatS) {
        const isBar = Math.abs(b / barS - Math.round(b / barS)) < 1e-4;
        c.strokeStyle = isBar ? 'rgba(255,255,255,0.075)' : 'rgba(255,255,255,0.025)';
        const X = Math.round(this.x(b)) + 0.5;
        c.beginPath(); c.moveTo(X, 40); c.lineTo(X, H - 44); c.stroke();
      }
      // octave C rows
      c.fillStyle = 'rgba(255,255,255,0.03)';
      for (let p = Math.ceil(this.pmin / 12) * 12; p <= this.pmax; p += 12) c.fillRect(0, Math.round(this.y(p) + this.lane / 2), W, 1);

      // sections (top band)
      c.font = `600 12px ${F}`; c.textBaseline = 'middle';
      for (const s of this.score.sections) {
        const a = s.t * sp, b = s.end * sp;
        if (b < t0 || a > t1) continue;
        const on = t >= a && t < b;
        const xa = this.x(a), xb = this.x(b);
        c.fillStyle = on ? 'rgba(245,166,35,0.10)' : 'rgba(255,255,255,0.03)';
        c.fillRect(xa + 1, 4, xb - xa - 2, 18);
        c.fillStyle = on ? 'rgba(245,166,35,0.9)' : 'rgba(255,255,255,0.14)';
        c.fillRect(xa + 1, 4, 2, 18);
        c.fillStyle = on ? 'rgba(255,240,220,0.95)' : 'rgba(255,255,255,0.4)';
        const label = s.name.charAt(0).toUpperCase() + s.name.slice(1);
        c.fillText(label, Math.max(xa + 9, Math.min(8, xb - 80)), 13.5);
      }
      // chords
      c.font = `500 11px ${F}`;
      for (const ch of this.score.chords) {
        const a = ch.t * sp, b = ch.end * sp;
        if (b < t0 || a > t1) continue;
        const on = t >= a && t < b;
        c.fillStyle = on ? 'rgba(255,255,255,0.85)' : 'rgba(255,255,255,0.28)';
        c.fillText(ch.name, this.x(a) + 3, 32);
      }

      // notes
      const r = Math.min(3.5, this.lane * 0.4), nh = Math.max(2, this.lane * 0.8);
      const lit = [];
      for (const tr of this.tracks) {
        for (const n of tr.notes) {
          if (n.e < t0 - 0.1 || n.s > t1 + 0.1) continue;
          const xa = this.x(n.s), xb = this.x(n.e) - 1.5, yy = this.y(n.p) - nh / 2;
          let a = 0.26;
          const on = t >= n.s && t < n.e;
          if (on) a = 0.92;
          else if (t >= n.e) a = 0.42 + 0.58 * Math.exp(-(t - n.e) / 0.5);  // played: afterglow settles to a brighter rest
          const dragged = this.drag && this.drag.n === n;
          c.fillStyle = rgba(tr.color, dragged ? 0.15 : a);
          roundRect(c, xa, yy, Math.max(2, xb - xa), nh, r); c.fill();
          const nk = n.srcKey || n.key;
          if (this.marked && this.marked.has(nk)) {                 // pitch moved by hand: bright left tick
            c.fillStyle = 'rgba(255,255,255,0.85)'; c.fillRect(xa, yy - 1, 2, nh + 2);
          }
          if (this.selected && this.selected.has(nk)) {             // selected by marquee box
            c.save(); c.strokeStyle = 'rgba(196,181,253,0.95)'; c.lineWidth = 1.5;
            roundRect(c, xa - 0.5, yy - 0.5, Math.max(3, xb - xa) + 1, nh + 1, r); c.stroke(); c.restore();
          }
          if (this.markedGap && this.markedGap.has(nk)) {           // preceding gap adjusted: amber left tick
            c.fillStyle = 'rgba(255,190,118,0.95)'; c.fillRect(xa, yy - 1, 2, nh + 2);
          }
          if (this.markedDur && this.markedDur.has(nk)) {           // duration resized by hand: teal right tick
            const rw = Math.max(2, xb - xa);
            c.fillStyle = 'rgba(110,231,196,0.95)'; c.fillRect(xa + rw - 2, yy - 1, 2, nh + 2);
          }
          const pend = this.pending && this.pending.get(n.key);
          if (pend != null) {                                       // your edit, not in the song yet
            const py = this.y(pend) - nh / 2;
            c.save(); c.setLineDash([4, 3]); c.lineWidth = 1.5; c.strokeStyle = 'rgba(110,231,196,0.95)';
            roundRect(c, xa + 0.5, py + 0.5, Math.max(2, xb - xa) - 1, nh - 1, r); c.stroke(); c.restore();
          }
          if (dragged) {
            if (this.drag.edge === "start") {
              const dt = this.drag.dt || 0, du = this.drag.du || 0;
              const newS = Math.max(this.drag.minS || 0, n.s + dt);
              const shiftX = this.x(newS);
              const gw = Math.max(2, xb - xa);
              const anchorX = this.x(this.drag.minS || 0);
              if (shiftX > anchorX + 1) {
                c.save(); c.fillStyle = 'rgba(255,190,118,0.16)';
                c.fillRect(anchorX, yy, shiftX - anchorX, nh);
                c.strokeStyle = 'rgba(255,190,118,0.7)'; c.setLineDash([3, 3]); c.lineWidth = 1;
                c.strokeRect(anchorX + 0.5, yy + 0.5, Math.max(1, shiftX - anchorX - 1), nh - 1);
                c.restore();
              }
              c.fillStyle = rgba([255, 190, 118], 0.95);
              roundRect(c, shiftX, yy, gw, nh, r); c.fill();
              c.strokeStyle = 'rgba(255,255,255,0.92)'; c.lineWidth = 1; c.stroke();
              c.font = `600 12px ${F}`; c.textBaseline = 'middle';
              const g0 = Math.max(0, n.s - (this.drag.minS || 0));
              const g1 = Math.max(0, newS - (this.drag.minS || 0));
              const label = g1 < 0.005 ? `Gap ${g0.toFixed(2)}s → 0.00s (flush)` : `Gap ${g0.toFixed(2)}s → ${g1.toFixed(2)}s (${du >= 0 ? "+" : ""}${du}u)`;
              const lw = c.measureText(label).width + 10, ly = yy - 12;
              c.fillStyle = 'rgba(14,13,18,0.88)'; roundRect(c, shiftX, ly - 9, lw, 18, 4); c.fill();
              c.fillStyle = '#ffbe76'; c.fillText(label, shiftX + 5, ly + 0.5);
            } else if (this.drag.edge === "end") {
              const newE = Math.max(n.s + 0.04, n.e + (this.drag.dt || 0));
              const gw = Math.max(4, this.x(newE) - 1.5 - xa);
              c.fillStyle = rgba([110, 231, 196], 0.92);
              roundRect(c, xa, yy, gw, nh, r); c.fill();
              c.strokeStyle = 'rgba(255,255,255,0.92)'; c.lineWidth = 1; c.stroke();
              c.font = `600 12px ${F}`; c.textBaseline = 'middle';
              const d0 = n.e - n.s, d1 = newE - n.s, du = this.drag.du || 0;
              const label = `${d0.toFixed(2)}s → ${d1.toFixed(2)}s (${du >= 0 ? "+" : ""}${du}u)`;
              const lw = c.measureText(label).width + 10, ly = yy - 12;
              c.fillStyle = 'rgba(14,13,18,0.88)'; roundRect(c, xa, ly - 9, lw, 18, 4); c.fill();
              c.fillStyle = '#6ee7c4'; c.fillText(label, xa + 5, ly + 0.5);
            } else {
              const gy = this.y(n.p + this.drag.dp) - nh / 2;
              c.fillStyle = rgba(tr.color, 1);
              roundRect(c, xa, gy, Math.max(2, xb - xa), nh, r); c.fill();
              c.strokeStyle = 'rgba(255,255,255,0.9)'; c.lineWidth = 1; c.stroke();
              c.font = `600 12px ${F}`; c.textBaseline = 'middle';
              const label = this.drag.dp ? `${pitchName(n.p)} → ${pitchName(n.p + this.drag.dp)}` : pitchName(n.p);
              const lw = c.measureText(label).width + 10, ly = gy + nh / 2 + (this.drag.dp >= 0 ? -16 : 16);
              c.fillStyle = 'rgba(14,13,18,0.85)'; roundRect(c, xa, ly - 9, lw, 18, 4); c.fill();
              c.fillStyle = '#fff'; c.fillText(label, xa + 5, ly + 0.5);
            }
          }
          if (on) lit.push({ tr, n, xa, yy, nh });
        }
      }

      // marquee selection rectangle
      if (this.selectBox) {
        const b = this.selectBox;
        const bx = Math.min(b.x0, b.x1), by = Math.min(b.y0, b.y1);
        const bw = Math.abs(b.x1 - b.x0), bh = Math.abs(b.y1 - b.y0);
        c.save();
        c.fillStyle = 'rgba(125,108,192,0.18)';
        c.fillRect(bx, by, bw, bh);
        c.strokeStyle = 'rgba(196,181,253,0.9)';
        c.setLineDash([4, 3]);
        c.lineWidth = 1.25;
        c.strokeRect(bx + 0.5, by + 0.5, Math.max(1, bw - 1), Math.max(1, bh - 1));
        c.restore();
      }

      // lyrics lane: two staggered rows so short notes don't overlap
      c.font = `500 13px ${F}`; c.textBaseline = 'alphabetic';
      const lead = this.tracks.find(tr => tr.lead);
      if (lead) {
        this.layoutLyrics(lead);
        for (const n of lead.notes) {
          if (!n.syl) continue;
          const myRow = n.row;
          if (n.e < t0 - 1 || n.s > t1) continue;
          const on = t >= n.s && t < n.e, past = t >= n.e;
          c.fillStyle = on ? 'rgba(255,255,255,1)' : past ? 'rgba(220,214,255,0.55)' : 'rgba(255,255,255,0.3)';
          c.fillText(n.syl.text, this.x(n.s), H - 26 + myRow * 16);
        }
      }

      // light: pools, note glow, trails, orbs (additive)
      c.globalCompositeOperation = 'lighter';
      for (const L of lit) {                                    // lit note: soft bloom over its body
        const s = L.tr.lead ? this.spr.cool : this.spr.warm;
        c.globalAlpha = 0.3;
        c.drawImage(s, L.xa - 20, L.yy + L.nh / 2 - 20, 40, 40);
      }
      for (const tr of this.tracks) {
        const o = this.orb(tr, t);
        if (!o) continue;
        const pool = tr.lead ? this.spr.cool : this.spr.warm, orb = tr.lead ? this.spr.coolOrb : this.spr.warmOrb;
        c.globalAlpha = 0.42 * o.a;
        c.drawImage(pool, o.x - 110, o.y - 110, 220, 220);
        // trail: sampled from the same pure position function
        c.lineCap = 'round';
        c.strokeStyle = rgba(tr.color, 1);
        let px0 = o.x, py0 = o.y;
        for (let i = 1; i <= 12; i++) {
          const q = this.orb(tr, t - i * 0.022);
          if (!q) break;
          const qx = o.x - i * 0.022 * this.pps * 0.35;          // compressed in x: reads as motion, not a second line
          c.globalAlpha = o.a * q.a * (1 - i / 13) * 0.7;
          c.lineWidth = 2.4 * (1 - i / 14);
          c.beginPath(); c.moveTo(px0, py0); c.lineTo(qx, q.y); c.stroke();
          px0 = qx; py0 = q.y;
        }
        c.globalAlpha = o.a;
        c.drawImage(orb, o.x - 20, o.y - 20, 40, 40);
      }
      c.globalAlpha = 1; c.globalCompositeOperation = 'source-over';

      // playhead
      const px = Math.round(this.x(t)) + 0.5;
      c.strokeStyle = 'rgba(255,255,255,0.12)'; c.lineWidth = 1;
      c.beginPath(); c.moveTo(px, 40); c.lineTo(px, H - 44); c.stroke();
    }
  }

  function roundRect(c, x, y, w, h, r) {
    c.beginPath();
    c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r);
    c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath();
  }

  // ---------------------------------------------------------------- player: roll + synth + one rAF loop while playing
  class Player {
    constructor(canvas, opts) {
      this.roll = new Roll(canvas, opts); this.synth = new Synth();
      this.t = 0; this.playing = false; this.raf = 0; this.onTime = null;
      this.transpose = 0;
    }
    load(abc, lyrics) {
      const was = this.playing; if (was) this.pause();
      this.score = parseABC(abc);
      this.roll.setScore(this.score, lyrics);
      this.synth.load(this.score, this.transpose);
      this.t = Math.min(this.t, this.roll.duration);
      this.render();
      return this.score;
    }
    render() { this.roll.draw(this.t, this.playing); if (this.onTime) this.onTime(this.t); }
    play() {
      if (!this.score) return;
      if (this.t >= this.roll.duration - 0.05) this.t = 0;
      this.synth.start(this.t); this.playing = true;
      const loop = () => {
        if (!this.playing) return;
        const t = this.synth.time();
        this.t = Math.max(0, t);
        this.synth.pump();
        const endT = this.synth.end(this.roll.duration);
        if (this.t >= endT + 0.5) { this.pause(); this.t = this.roll.duration; this.render(); return; }
        this.render();
        this.raf = requestAnimationFrame(loop);
      };
      this.raf = requestAnimationFrame(loop);
    }
    pause() {
      this.playing = false; cancelAnimationFrame(this.raf); this.synth.stop();
      this.roll.scroll = this.roll.view || 0;
      this.render();
    }
    seek(t) {
      this.t = clamp(t, 0, this.roll.duration);
      if (this.playing) { this.synth.start(this.t); } else this.render();
    }
    seekX(px) { this.seek(this.roll.timeAtX(px)); }
    scrollBy(dx) { if (this.playing) return; this.roll.scroll = clamp((this.roll.scroll || 0) + dx, 0, 1e9); this.render(); }
  }

  G.ScoreRoll = { parseABC, keySig, syllables, attachLyrics, lyricSections, Roll, Synth, Player, noteKey, pitchName };
})(typeof window !== 'undefined' ? window : globalThis);
