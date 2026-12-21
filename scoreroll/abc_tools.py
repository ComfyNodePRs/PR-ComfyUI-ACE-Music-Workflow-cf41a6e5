"""Score edits for ACE Music ABC scores: key (semitones), tempo, and minor/major per section.

One implementation, used by the node and by the live preview route, so what you hear in the roll is what Generate Music
gets. Notes are read to real pitches (key signature, bar accidentals, ties), changed, then written back with the fewest
accidentals the new key needs. Letters move diatonically, so spellings stay readable (C -> D: E becomes F#, not Gb).

Single notes: "notes": {"Vocal@12.500": 2} moves the note of voice Vocal that starts at quarter 12.5 up 2 semitones
(after key and minor/major). The key is the voice name and the onset in quarter notes, as the roll reads them; a tied
note moves as one, a bracket chord moves together. A moved note is spelled from the key (D#/Eb by scale step).

Sections are the score's own "% verse" / "% chorus" comment lines, numbered in order from 0.
Minor/major is the parallel key (C major <-> C minor): scale steps 3, 6 and 7 move a semitone; chords follow the
target mode's own triads and sevenths. Chords that are not in the source key are left as written.
"""
import json
import re
from fractions import Fraction

ALLOWED_METER_DENS = (1, 2, 4, 8, 16, 32)


def _parse_meter(value):
    if not value:
        return None
    s = {"C": "4/4", "C|": "2/2"}.get(str(value).strip(), str(value).strip())
    m = re.match(r"^(\d{1,2})\s*/\s*(\d{1,2})$", s)
    if not m:
        return None
    num, den = int(m.group(1)), int(m.group(2))
    if not (1 <= num <= 32) or den not in ALLOWED_METER_DENS:
        return None
    return (num, den)


def _format_abc_len(units):
    fr = Fraction(units).limit_denominator(16)
    if fr <= 0:
        return "1"
    if fr.denominator == 1:
        return "" if fr.numerator == 1 else str(fr.numerator)
    if fr.numerator == 1 and fr.denominator == 2:
        return "/"
    return f"{fr.numerator}/{fr.denominator}"


def _rebar_abc(abc, num, den, gap_offsets=None, note_keys=None):
    """Apply optional per-note preceding rest (`gap_offsets` keyed by `note_keys` in score order)
    and safely re-bar simple monophonic L:-unit ABC voices onto M:num/den bar grid.
    Falls back untouched when tuplets, broken rhythms, chords, or grace groups are present."""
    gap_offsets = gap_offsets or {}
    note_keys = note_keys or []
    lines = abc.replace("\r", "").split("\n")
    head_lines = []
    body_start = len(lines)
    l_str = ""
    for i, line in enumerate(lines):
        head_lines.append(line)
        f = FIELD.match(line.strip())
        if f:
            if f.group(1) == "L":
                l_str = f.group(2).strip()
            if f.group(1) == "K":
                body_start = i + 1
                break
    lm = re.match(r"\s*(\d+)\s*/\s*(\d+)", l_str or "")
    unit_q = (int(lm.group(1)) / int(lm.group(2)) if lm else (1 / 16 if num / den < 0.75 else 1 / 8)) * 4
    bar_units_f = (num / den * 4.0) / unit_q
    bar_units = int(round(bar_units_f))
    if bar_units <= 0 or abs(bar_units - bar_units_f) > 1e-4:
        return abc  # non-integer bar grid: keep existing barlines, M: header is already updated

    body_lines = lines[body_start:]
    # Abort rebar cleanly if polyphonic chords, tuplets, grace groups, or broken rhythms exist.
    for bl in body_lines:
        bs = bl.strip()
        if not bs or bs.startswith("%") or FIELD.match(bs):
            continue
        if any(ch in bs for ch in ("(", "{", "}", "<", ">", '"')) or re.search(r"\[[A-Ga-g^=_]", bs):
            return abc

    # Parse body into ordered events per section/voice, preserving w: words 1:1 with non-tied notes.
    tok_re = re.compile(r"(\^\^|__|\^|_|=)?([A-Ga-gzxZX])([,']*)(\d*/*\d*)(-?)")
    out = list(head_lines)
    w_queue = []
    cur_sec_tokens = []
    note_cursor = [0]

    def flush_tokens(tokens, words):
        if not tokens:
            return
        # Merge consecutive tied notes of identical pitch before splitting at new barlines.
        merged = []
        pending_tie = False
        for is_rest, pitch_tok, units, has_tie, raw_tok in tokens:
            if not is_rest and pending_tie and merged and not merged[-1][0] and merged[-1][1] == pitch_tok:
                merged[-1][2] += units
                merged[-1][3] = has_tie
            else:
                merged.append([is_rest, pitch_tok, units, has_tie, raw_tok])
            pending_tie = has_tie and not is_rest
        # Collapse consecutive rests and apply preceding-gap deltas keyed by each non-tied note's source key.
        if gap_offsets:
            adjusted = []
            for item in merged:
                is_rest, pitch_tok, units, has_tie, raw_tok = item
                if is_rest:
                    if adjusted and adjusted[-1][0]:
                        adjusted[-1][2] += units
                    else:
                        adjusted.append([True, "z", units, False, "z"])
                    continue
                nk = note_keys[note_cursor[0]] if note_cursor[0] < len(note_keys) else None
                note_cursor[0] += 1
                delta = float(gap_offsets.get(nk, 0.0)) if nk else 0.0
                if abs(delta) > 1e-6:
                    if adjusted and adjusted[-1][0]:
                        new_u = adjusted[-1][2] + delta
                        if new_u > 1e-6:
                            adjusted[-1][2] = new_u
                        else:
                            adjusted.pop()
                    elif delta > 1e-6:
                        adjusted.append([True, "z", delta, False, "z"])
                adjusted.append(item)
            merged = adjusted
        w_idx = 0
        bar_pos = 0
        bars_in_line = 0
        line_buf = []
        line_words = []

        def emit_line():
            nonlocal bars_in_line, line_buf, line_words
            if line_buf:
                out.append(" ".join(line_buf))
                if line_words:
                    out.append("w: " + " ".join(line_words))
                line_buf = []
                line_words = []
                bars_in_line = 0

        for is_rest, pitch_tok, total_u, _tie, _raw in merged:
            rem = total_u
            first_piece = True
            while rem > 1e-6:
                room = bar_units - bar_pos
                chunk = min(rem, room)
                ln_txt = _format_abc_len(chunk)
                tie = "-" if (not is_rest and rem - chunk > 1e-6) else ""
                line_buf.append(f"{pitch_tok}{ln_txt}{tie}")
                if not is_rest and first_piece and w_idx < len(words):
                    line_words.append(words[w_idx])
                    w_idx += 1
                first_piece = False
                bar_pos += chunk
                rem -= chunk
                if bar_pos >= bar_units - 1e-6:
                    line_buf.append("|")
                    bar_pos = 0
                    bars_in_line += 1
                    if bars_in_line >= 4:
                        emit_line()
        if bar_pos > 1e-6:
            pad = bar_units - bar_pos
            line_buf.append(f"z{_format_abc_len(pad)} |")
        emit_line()

    def parse_len(ls):
        if not ls:
            return 1.0
        m = re.match(r"^(\d*)(/*)(\d*)$", ls)
        if not m:
            return 1.0
        n_s, sl, d_s = m.groups()
        v = float(int(n_s)) if n_s else 1.0
        if sl:
            v /= float(int(d_s)) if d_s else float(2 ** len(sl))
        return v

    for bl in body_lines:
        bs = bl.strip()
        if not bs:
            continue
        f = FIELD.match(bs)
        if f and f.group(1) == "w":
            w_queue.extend(f.group(2).split())
            continue
        if bs.startswith("%") or (f and f.group(1) in "VKQ"):
            flush_tokens(cur_sec_tokens, w_queue)
            cur_sec_tokens = []
            w_queue = []
            out.append(bl)
            continue
        if f:
            out.append(bl)
            continue
        i = 0
        while i < len(bs):
            c = bs[i]
            if c.isspace() or c in "|:":
                i += 1
                continue
            m = tok_re.match(bs, i)
            if m:
                acc, letter, marks, ls, tie = m.groups()
                is_rest = letter in "zxZX"
                if letter in "ZX":
                    units = parse_len(ls) * bar_units
                    ptok = "z"
                else:
                    ptok = f"{acc or ''}{letter}{marks}"
                    units = parse_len(ls)
                if not is_rest or units > 0:
                    cur_sec_tokens.append((is_rest, ptok, units, bool(tie), m.group(0)))
                i = m.end()
                continue
            i += 1
    flush_tokens(cur_sec_tokens, w_queue)
    return "\n".join(out)

LETTERS = "CDEFGAB"
LETTER_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
LETTER_FIFTHS = {"F": -1, "C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5}
MODE_SHIFT = {"": 0, "maj": 0, "ion": 0, "m": -3, "min": -3, "aeo": -3, "dor": -2, "phr": -4, "lyd": 1, "mix": -1, "loc": -5}
# Spelling of a key reached by transposing: fewest accidentals, flats on ties (Db not C#, F# not Gb for major).
MAJOR_NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
MINOR_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B"]
MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]
MAJOR_TRIADS = ["M", "m", "m", "M", "M", "m", "d"]
MINOR_TRIADS = ["m", "d", "M", "m", "m", "M", "M"]
DEGREE_OF = {0: 0, 1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3, 7: 4, 8: 5, 9: 5, 10: 6, 11: 6}  # b2 b3 #4 b6 b7 spellings
MAJOR_SEVENTHS = ["maj7", "m7", "m7", "maj7", "7", "m7", "m7b5"]
MINOR_SEVENTHS = ["m7", "m7b5", "maj7", "m7", "m7", "maj7", "7"]

FIELD = re.compile(r"^([A-Za-z]):\s*(.*)$")
INLINE = re.compile(r"\[([A-Za-z]):([^\]]*)\]")
NOTE = re.compile(r"(\^\^|__|\^|_|=)?([A-Ga-g])([,']*)")
# Pieces of a music line that are not notes: chord symbols, decorations, grace groups, inline fields, comments.
SPLIT = re.compile(r'("[^"]*"|![^!]*!|\+[^+]*\+|\[[A-Za-z]:[^\]]*\]|%.*$)')


class Key:
    def __init__(self, text):
        m = re.match(r"\s*([A-G])([#b]?)\s*([A-Za-z]*)", text or "C")
        if not m:
            m = re.match(r"(C)()()", "C")
        self.letter, self.alt_text, mode = m.group(1), m.group(2), m.group(3).lower()[:3]
        self.mode = mode if mode in MODE_SHIFT else ""
        shift = MODE_SHIFT[self.mode]
        fifths = LETTER_FIFTHS[self.letter] + {"#": 7, "b": -7}.get(self.alt_text, 0) + shift
        fifths = max(-7, min(7, fifths))
        self.acc = {}
        if fifths > 0:
            for L in "FCGDAEB"[:fifths]:
                self.acc[L] = 1
        if fifths < 0:
            for L in "BEADGCF"[:-fifths]:
                self.acc[L] = -1
        self.tonic = (LETTER_PC[self.letter] + {"#": 1, "b": -1}.get(self.alt_text, 0)) % 12
        self.minor = shift == -3
        self.major = shift == 0
        self.rest = (text or "")[m.end():] if m.string == (text or "") else ""

    @property
    def name(self):
        return self.letter + self.alt_text + ("m" if self.minor else "" if self.major else self.mode)


def _key_text(tonic_pc, like):
    """Name for the key a semitone shift lands on, keeping the mode text of `like` (a Key)."""
    if like.minor:
        return MINOR_NAMES[tonic_pc % 12] + "m"
    name = MAJOR_NAMES[tonic_pc % 12]
    return name + ("" if like.major else like.mode)


def _diatonic_steps(old_letter, new_letter, semis):
    base = (LETTERS.index(new_letter) - LETTERS.index(old_letter)) % 7
    return min((base + 7 * k for k in range(-3, 4)), key=lambda st: abs(st - semis * 7 / 12))


def _acc_text(a):
    return {-2: "__", -1: "_", 0: "=", 1: "^", 2: "^^"}[a]


def _base_pitch(d):
    """MIDI pitch of the natural note at diatonic index d (0 = middle C)."""
    o, i = divmod(d, 7)
    return 60 + 12 * o + LETTER_PC[LETTERS[i]]


def _note_text(d):
    o, i = divmod(d, 7)
    L = LETTERS[i]
    if o >= 1:
        return L.lower() + "'" * (o - 1)
    return L + "," * (-o)


def _alt_of(acc):
    return {"^^": 2, "^": 1, "=": 0, "_": -1, "__": -2}[acc]


# ------------------------------------------------------------------------------------------------ chord symbols
def _parse_chord(sym):
    m = re.match(r"([A-G])([#b]?)([^/]*)(?:/([A-G])([#b]?))?(.*)$", sym)
    if not m:
        return None
    return m


def _triad_class(suffix):
    s = suffix
    if s.startswith("maj") or s.startswith("M"):
        return "M"
    if s.startswith("m7b5") or s.startswith("dim") or s.startswith("o") or s.startswith("ø"):
        return "d"
    if s.startswith("m") or s.startswith("min"):
        return "m"
    if s.startswith("aug") or s.startswith("+"):
        return "aug"
    if s.startswith("sus"):
        return "sus"
    return "M"


def _chord_suffix(triad, has7, old_suffix, seventh):
    if has7:
        return seventh
    extra = "add9" if "add9" in old_suffix else ("6" if re.search(r"(^|[^1])6", old_suffix) else "")
    if triad == "d":
        return "dim"
    return ("m" if triad == "m" else "") + extra


class Editor:
    """Applies one set of edits to a score. Pitches go through pitch_fn; letters through `steps`."""

    def __init__(self, abc, edits):
        self.abc = abc.replace("\r", "")
        self.edits = edits or {}
        self.semis = int(self.edits.get("semitones") or 0)
        self.bpm = self.edits.get("bpm")
        self.section_modes = {int(k): v for k, v in (self.edits.get("sections") or {}).items() if v in ("minor", "major")}
        self.note_offsets = {k: int(v) for k, v in (self.edits.get("notes") or {}).items() if v and int(v)}
        self.dur_offsets = {k: float(v) for k, v in (self.edits.get("durations") or {}).items() if v and abs(float(v)) > 1e-6}
        self.gap_offsets = {k: float(v) for k, v in (self.edits.get("gaps") or {}).items() if v and abs(float(v)) > 1e-6}
        self.meter_override = _parse_meter(self.edits.get("meter"))
        self.unit_q, self.bar_q = 0.5, 4.0
        self.meter = (4, 4)
        self.seen = []                      # note keys in score order (tests, and the node's hit check)

    # ---- note mapping
    def map_note(self, d, alt, src_key, dst_key, flip, off=0):
        """Diatonic index + alteration in the source -> the same in the target (+ a moved note's offset)."""
        pitch = _base_pitch(d) + alt + self.semis
        d2 = d + self.steps
        if flip:
            rel = (pitch - dst_key.tonic) % 12
            if flip == "minor" and rel in (4, 9, 11):
                pitch -= 1
            elif flip == "major" and rel in (3, 8, 10):
                pitch += 1
        if off:
            pitch += off
            rel = (pitch - dst_key.tonic) % 12
            li = (LETTERS.index(dst_key.letter) + DEGREE_OF[rel]) % 7
            d2 = min((x for x in range(d2 - 9, d2 + 10) if x % 7 == li), key=lambda x: abs(pitch - _base_pitch(x)))
        alt2 = pitch - _base_pitch(d2)
        if alt2 > 2 or alt2 < -2:  # cannot spell on this letter (should not happen): respell on the nearest letter
            d2 += 1 if alt2 > 0 else -1
            alt2 = pitch - _base_pitch(d2)
        return d2, alt2

    def map_chord(self, sym, src_key, dst_key, flip):
        m = _parse_chord(sym)
        if not m:
            return sym
        root_letter, root_acc, suffix, bass_letter, bass_acc, tail = m.groups()

        def move(letter, acc):
            alt = {"#": 1, "b": -1}.get(acc, 0)
            d = LETTERS.index(letter) + self.steps
            pitch = (LETTER_PC[letter] + alt + self.semis) % 12
            return d % 7, pitch

        rd, rpc = move(root_letter, root_acc)
        if flip:
            rel_src = (LETTER_PC[root_letter] + {"#": 1, "b": -1}.get(root_acc, 0) - src_key.tonic) % 12
            deg = (LETTERS.index(root_letter) - LETTERS.index(src_key.letter)) % 7
            src_scale, src_triads = (MINOR_SCALE, MINOR_TRIADS) if src_key.minor else (MAJOR_SCALE, MAJOR_TRIADS)
            dst_scale, dst_triads, dst_sevenths = ((MINOR_SCALE, MINOR_TRIADS, MINOR_SEVENTHS) if flip == "minor"
                                                   else (MAJOR_SCALE, MAJOR_TRIADS, MAJOR_SEVENTHS))
            triad = _triad_class(suffix)
            diatonic = rel_src == src_scale[deg] and triad == src_triads[deg]
            if diatonic:
                rpc = (dst_key.tonic + dst_scale[deg]) % 12
                has7 = bool(re.search(r"7|9|11|13", suffix)) and "add9" not in suffix
                suffix = _chord_suffix(dst_triads[deg], has7, suffix, dst_sevenths[deg])
        out = self._spell(rd, rpc) + suffix
        if bass_letter:
            bd, bpc = move(bass_letter, bass_acc)
            if flip:
                rel = (bpc - dst_key.tonic) % 12
                if flip == "minor" and rel in (4, 9, 11):
                    bpc = (bpc - 1) % 12
                elif flip == "major" and rel in (3, 8, 10):
                    bpc = (bpc + 1) % 12
            out += "/" + self._spell(bd, bpc)
        return out + tail

    @staticmethod
    def _spell(letter_idx, pc):
        L = LETTERS[letter_idx]
        a = (pc - LETTER_PC[L] + 6) % 12 - 6
        if a > 2 or a < -2:
            return MAJOR_NAMES[pc]
        return L + {-2: "bb", -1: "b", 0: "", 1: "#", 2: "##"}[a]

    # ---- the pass over the score
    def run(self):
        lines = self.abc.split("\n")
        out = []
        head_done = False
        key_src = Key("C")
        key_dst = Key("C")
        self.steps = 0
        sec = -1
        self.sections = []
        self.sec_starts = []                # section start in quarters = the furthest voice, as the roll places it
        voices = {}
        cur = None
        src_bpm = None
        src_meter = None

        def voice(name):
            if name not in voices:
                voices[name] = {"name": name, "src_bar": {}, "dst_bar": {}, "tie": None, "key_src": key_src, "key_dst": key_dst,
                                "t": 0.0, "tup": None, "broken": 1.0, "last_d": None}
            return voices[name]

        def set_key(text):
            nonlocal key_src, key_dst
            key_src = Key(text)
            new_tonic = (key_src.tonic + self.semis) % 12
            key_dst = Key(_key_text(new_tonic, key_src) + key_src.rest) if self.semis else key_src
            self.steps = _diatonic_steps(key_src.letter, key_dst.letter, self.semis) if self.semis else 0
            return key_dst

        for line in lines:
            t = line.strip()
            f = FIELD.match(t)
            if not head_done:
                if f and f.group(1) == "K":
                    k = set_key(f.group(2))
                    out.append(("K:" + k.name + k.rest) if self.semis else line)
                    self.key_src, self.key_dst = key_src, key_dst
                    head_done = True
                    continue
                if f and f.group(1) == "M":
                    src_meter = f.group(2)
                    if self.meter_override:
                        m_txt = f"{self.meter_override[0]}/{self.meter_override[1]}"
                        line = f"M:{m_txt}"
                        self._timing("M", m_txt)
                    else:
                        self._timing("M", f.group(2))
                elif f and f.group(1) == "L":
                    self._timing("L", f.group(2))
                if f and f.group(1) == "Q":
                    src_bpm = f.group(2)
                    if self.bpm:
                        m = re.match(r"\s*(\d+/\d+\s*=\s*)?(\d+(?:\.\d+)?)", f.group(2))
                        line = "Q:" + ((m.group(1) or "1/4=") if m else "1/4=") + str(int(self.bpm))
                out.append(line)
                continue
            if not t:
                out.append(line)
                continue
            if t.startswith("%%"):
                out.append(line)
                continue
            if t.startswith("%"):
                name = t[1:].strip()
                if name:
                    sec += 1
                    self.sections.append(name)
                    self.sec_starts.append(max([x["t"] for x in voices.values()], default=0.0))
                out.append(line)
                continue
            if f:
                if f.group(1) == "V":
                    cur = voice(f.group(2).split()[0] if f.group(2).split() else "Vocal")
                    cur["src_bar"], cur["dst_bar"] = {}, {}
                    out.append(line)
                elif f.group(1) == "K":
                    k = set_key(f.group(2))
                    if cur:
                        cur["key_src"], cur["key_dst"] = key_src, key_dst
                    out.append(("K:" + k.name + k.rest) if self.semis else line)
                elif f.group(1) == "Q" and self.bpm:
                    out.append(re.sub(r"(\d+(?:\.\d+)?)\s*$", str(int(self.bpm)), line))
                else:
                    out.append(line)
                continue
            if cur is None:
                cur = voice("Vocal")
            out.append(self.music_line(line, cur, None))
        if src_meter is None and self.meter_override:
            for i, l in enumerate(out):
                if l.startswith("K:"):
                    out.insert(i, f"M:{self.meter_override[0]}/{self.meter_override[1]}")
                    self._timing("M", f"{self.meter_override[0]}/{self.meter_override[1]}")
                    break
        if src_bpm is None and self.bpm:  # no Q: in the header: add one before K:
            for i, l in enumerate(out):
                if l.startswith("K:"):
                    out.insert(i, f"Q:1/4={int(self.bpm)}")
                    break
        result = "\n".join(out)
        if self.meter_override or self.dur_offsets or self.gap_offsets:
            m_num, m_den = self.meter_override if self.meter_override else self.meter
            result = _rebar_abc(result, m_num, m_den, gap_offsets=self.gap_offsets, note_keys=self.seen)
        return result

    def flip_at(self, v):
        """minor/major switch of the section the voice's clock is in (by time, like the roll's section bands)."""
        k = -1
        for j, t0 in enumerate(self.sec_starts):
            if v["t"] >= t0 - 1e-6:
                k = j
        flip = self.section_modes.get(k)
        if (flip == "minor" and not v["key_src"].major) or (flip == "major" and not v["key_src"].minor):
            return None
        return flip

    def music_line(self, line, v, flip):
        parts = SPLIT.split(line)
        res = []
        for p in parts:
            if not p:
                continue
            if p.startswith('"'):
                name = p[1:-1]
                flip = self.flip_at(v)
                res.append('"' + (self.map_chord(name, v["key_src"], v["key_dst"], flip)
                                  if (self.semis or flip) and re.match(r"[A-G]", name) else name) + '"')
            elif p.startswith("[") and INLINE.fullmatch(p):
                m = INLINE.fullmatch(p)
                if m.group(1) == "K" and self.semis:
                    src = Key(m.group(2))
                    dst = Key(_key_text((src.tonic + self.semis) % 12, src) + src.rest)
                    v["key_src"], v["key_dst"] = src, dst
                    res.append("[K:" + dst.name + dst.rest + "]")
                else:
                    if m.group(1) == "K":
                        v["key_src"] = v["key_dst"] = Key(m.group(2))
                    res.append(p)
            elif p[0] in "!+%":
                res.append(p)
            else:
                res.append(self.music_run(p, v, flip))
        return "".join(res)

    def _timing(self, field, value):
        if field == "M":
            M = {"C": "4/4", "C|": "2/2"}.get(value.strip(), value.strip())
            m = re.match(r"(\d+)/(\d+)", M)
            if m:
                self.meter = (int(m.group(1)), int(m.group(2)))
                self.bar_q = self.meter[0] / self.meter[1] * 4
                if not getattr(self, "l_set", False):
                    self.unit_q = (1 / 16 if self.meter[0] / self.meter[1] < 0.75 else 1 / 8) * 4
        else:
            m = re.match(r"\s*(\d+)\s*/\s*(\d+)", value)
            if m:
                self.unit_q = int(m.group(1)) / int(m.group(2)) * 4
                self.l_set = True

    @staticmethod
    def _length(s, i):
        j = i
        while j < len(s) and s[j].isdigit():
            j += 1
        num = s[i:j]
        k = j
        while k < len(s) and s[k] == "/":
            k += 1
        sl = k - j
        e = k
        while sl and e < len(s) and s[e].isdigit():
            e += 1
        den = s[k:e] if sl else ""
        v = int(num) if num else 1
        if sl:
            v /= int(den) if den else 2 ** sl
        return v, (e if sl else j)

    def _advance(self, v, length):
        """Duration in quarters of a note/rest of `length` L units; moves the voice clock like the roll does."""
        d = length * self.unit_q
        if v["tup"]:
            d *= v["tup"][1]
            v["tup"][0] -= 1
            if v["tup"][0] <= 0:
                v["tup"] = None
        d *= v["broken"]
        v["broken"] = 1.0
        v["t"] += d
        return d

    def _note(self, m, v, flip, off, out):
        """One source note -> target text (accidental + letter). Returns (d, alt) of the source note."""
        acc, letter, marks = m.groups()
        up = letter.upper()
        octave = (1 if letter != up else 0) + marks.count("'") - marks.count(",")
        d = octave * 7 + LETTERS.index(up)
        lk = (up, octave)
        if acc:
            alt = _alt_of(acc)
            v["src_bar"][lk] = alt
        elif lk in v["src_bar"]:
            alt = v["src_bar"][lk]
        elif v["tie"] and v["tie"][0] == d:
            alt = v["tie"][1]
        else:
            alt = v["key_src"].acc.get(up, 0)
        d2, alt2 = self.map_note(d, alt, v["key_src"], v["key_dst"], self.flip_at(v), off)
        lk2 = (LETTERS[d2 % 7], d2 // 7)
        expect = v["dst_bar"][lk2] if lk2 in v["dst_bar"] else v["key_dst"].acc.get(lk2[0], 0)
        if alt2 != expect:
            out.append(_acc_text(alt2))
            v["dst_bar"][lk2] = alt2
        out.append(_note_text(d2))
        return d, alt

    def _offset_at(self, v, d=None):
        if d is not None and v["tie"] and v["tie"][0] == d and abs(v["tie"][3] - v["t"]) < 1e-6:
            return v["tie"][2]                       # tied continuation: moves with its first part
        key = f"{v['name']}@{v['t']:.3f}"
        self.seen.append(key)
        return self.note_offsets.get(key, 0)

    def music_run(self, s, v, flip):
        out = []
        i = 0
        while i < len(s):
            c = s[i]
            if c in "|:":
                v["src_bar"], v["dst_bar"] = {}, {}
                out.append(c)
                i += 1
                continue
            if c == "{":                                  # grace notes: transposed, no time
                e = s.find("}", i)
                e = len(s) if e < 0 else e
                inner = []
                tie = v["tie"]
                j = i + 1
                while j < e:
                    m = NOTE.match(s, j)
                    if m and m.end() <= e and (s[j] in "^_=" or s[j].isalpha()):
                        self._note(m, v, flip, 0, inner)
                        j = m.end()
                    else:
                        inner.append(s[j])
                        j += 1
                v["tie"] = tie
                out.append("{" + "".join(inner) + ("}" if e < len(s) else ""))
                i = e + 1
                continue
            if c == "[" and i + 1 < len(s) and not s[i + 1].isdigit():
                e = s.find("]", i)
                e = len(s) if e < 0 else e
                off = self._offset_at(v)
                inner = []
                first_len = None
                j = i + 1
                while j < e:
                    m = NOTE.match(s, j)
                    if m and m.end() <= e and (s[j] in "^_=" or s[j].isalpha()):
                        self._note(m, v, flip, off, inner)
                        ln, k = self._length(s, m.end())
                        inner.append(s[m.end():k])
                        if first_len is None:
                            first_len = ln
                        j = k
                    else:
                        inner.append(s[j])
                        j += 1
                out.append("[" + "".join(inner) + ("]" if e < len(s) else ""))
                chord_key = f"{v['name']}@{v['t']:.3f}"
                mul, k = self._length(s, e + 1)
                d_off = self.dur_offsets.get(chord_key, 0.0)
                if d_off and first_len is not None:
                    min_u = 1.0 if self.unit_q <= 0.25 else 0.25
                    new_total = max(min_u, first_len * mul + d_off)
                    new_mul = new_total / first_len
                    out.append(_format_abc_len(new_mul))
                    v["last_d"] = self._advance(v, new_total)
                else:
                    out.append(s[e + 1:k])
                    if first_len is not None:
                        v["last_d"] = self._advance(v, first_len * mul)
                v["tie"] = None
                i = k
                continue
            if c == "(":
                tm = re.match(r"\((\d)(?::(\d)?)?(?::(\d)?)?", s[i:])
                if tm:
                    p = int(tm.group(1))
                    q = int(tm.group(2)) if tm.group(2) else {2: 3, 3: 2, 4: 3, 6: 2, 8: 3}.get(p, 2)
                    v["tup"] = [int(tm.group(3)) if tm.group(3) else p, q / p]
                    out.append(tm.group(0))
                    i += len(tm.group(0))
                    continue
            if c in "<>":
                n = 1
                while i + n < len(s) and s[i + n] == c:
                    n += 1
                f = 1 - 0.5 ** n
                if v["last_d"] is not None:
                    dd = v["last_d"] * f * (1 if c == ">" else -1)
                    v["t"] += dd
                    v["broken"] = 1 - f if c == ">" else 1 + f
                out.append(s[i:i + n])
                i += n
                continue
            m = NOTE.match(s, i)
            if m and (c in "^_=" or c.isalpha()):
                d0 = m.groups()
                up = d0[1].upper()
                octave = (1 if d0[1] != up else 0) + d0[2].count("'") - d0[2].count(",")
                note_key = f"{v['name']}@{v['t']:.3f}"
                is_tie_cont = v["tie"] and v["tie"][0] == (octave * 7 + LETTERS.index(up)) and abs(v["tie"][3] - v["t"]) < 1e-6
                off = self._offset_at(v, octave * 7 + LETTERS.index(up))
                d, alt = self._note(m, v, flip, off, out)
                ln, j = self._length(s, m.end())
                d_off = 0.0 if is_tie_cont else self.dur_offsets.get(note_key, 0.0)
                if d_off:
                    min_u = 1.0 if self.unit_q <= 0.25 else 0.25
                    ln = max(min_u, ln + d_off)
                    out.append(_format_abc_len(ln))
                else:
                    out.append(s[m.end():j])
                v["last_d"] = self._advance(v, ln)
                i = j
                if j < len(s) and s[j] == "-":
                    v["tie"] = (d, alt, off, v["t"])
                else:
                    v["tie"] = None
                continue
            if c in "zx":
                ln, j = self._length(s, i + 1)
                out.append(s[i:j])
                self._advance(v, ln)
                v["tie"], v["last_d"] = None, None
                i = j
                continue
            if c in "ZX":
                j = i + 1
                while j < len(s) and s[j].isdigit():
                    j += 1
                v["t"] += (int(s[i + 1:j]) if j > i + 1 else 1) * self.bar_q
                v["tie"], v["last_d"] = None, None
                out.append(s[i:j])
                i = j
                continue
            out.append(c)
            i += 1
        return "".join(out)


# ------------------------------------------------------------------------------------------------ public helpers
def score_info(abc):
    """Key, tempo, sections and length in seconds of a score, for the node's display and outputs."""
    ed = Editor(abc, {})
    ed.run()
    m_num, m_den = getattr(ed, "meter", (4, 4))
    return {"key": ed.key_src.name if hasattr(ed, "key_src") else "C",
            "minor": bool(getattr(ed, "key_src", Key("C")).minor),
            "major": bool(getattr(ed, "key_src", Key("C")).major),
            "meter": f"{m_num}/{m_den}",
            "bpm": tempo_bpm(abc), "sections": ed.sections, "seconds": round(score_seconds(abc), 2)}


def apply_edits(abc, edits):
    """Edited score text and info about it. `edits` is a dict or a JSON string:
    {"semitones": -12..12, "bpm": number or null, "sections": {"0": "minor" | "major", ...}, "notes": {"Vocal@12.500": 2}}."""
    if isinstance(edits, str):
        edits = json.loads(edits) if edits.strip() else {}
    if not abc or not abc.strip():
        return abc, {"key": "", "bpm": None, "sections": [], "seconds": 0.0}
    if not edits or not (edits.get("semitones") or edits.get("bpm") or edits.get("sections") or edits.get("notes") or edits.get("meter") or edits.get("durations") or edits.get("gaps")):
        return abc, score_info(abc)
    ed = Editor(abc, edits)
    new = ed.run()
    return new, score_info(new)


def tempo_bpm(abc):
    m = re.search(r"(?m)^Q:\s*(?:\d+/\d+\s*=\s*)?(\d+(?:\.\d+)?)", abc)
    return float(m.group(1)) if m else 120.0


def score_seconds(abc):
    """Length of the longest voice, read like the roll reads it (L unit, Q beat, Z bars, tuplets, chords)."""
    lines = abc.replace("\r", "").split("\n")
    head = {"M": "4/4", "L": "", "Q": ""}
    body_start = len(lines)
    for i, line in enumerate(lines):
        f = FIELD.match(line.strip())
        if f and f.group(1) != "V":
            head[f.group(1)] = f.group(2).strip()
            if f.group(1) == "K":
                body_start = i + 1
                break
    M = {"C": "4/4", "C|": "2/2"}.get(head["M"], head["M"])
    mm = re.match(r"(\d+)/(\d+)", M) or re.match(r"(4)/(4)", "4/4")
    num, den = int(mm.group(1)), int(mm.group(2))
    bar_q = num / den * 4
    lm = re.match(r"\s*(\d+)\s*/\s*(\d+)", head["L"])
    unit_q = (int(lm.group(1)) / int(lm.group(2)) if lm else (1 / 16 if num / den < 0.75 else 1 / 8)) * 4
    qm = re.match(r"\s*(?:(\d+)/(\d+)\s*=\s*)?(\d+(?:\.\d+)?)", head["Q"] or "")
    bpm, beat_q = (float(qm.group(3)), (int(qm.group(1)) / int(qm.group(2)) * 4 if qm.group(1) else 1)) if qm else (120.0, 1)
    sec_per_q = 60 / bpm / beat_q
    t = {}
    cur = "Vocal"

    def length(s, i):
        j = i
        num_s = ""
        while j < len(s) and s[j].isdigit():
            num_s += s[j]
            j += 1
        sl = 0
        while j < len(s) and s[j] == "/":
            sl += 1
            j += 1
        den_s = ""
        while sl and j < len(s) and s[j].isdigit():
            den_s += s[j]
            j += 1
        v = int(num_s) if num_s else 1
        if sl:
            v /= int(den_s) if den_s else 2 ** sl
        return v, j

    for line in lines[body_start:]:
        s = line.strip()
        if not s or s.startswith("%"):
            continue
        f = FIELD.match(s)
        if f:
            if f.group(1) == "V":
                cur = f.group(2).split()[0] if f.group(2).split() else "Vocal"
            continue
        s = re.sub(r'"[^"]*"|![^!]*!|\+[^+]*\+|\{[^}]*\}|%.*$', "", s)
        i = 0
        tup = None
        while i < len(s):
            c = s[i]
            im = INLINE.match(s, i)
            if im:
                if im.group(1) == "V":
                    cur = im.group(2).split()[0]
                i = im.end()
                continue
            if c == "[":
                if i + 1 < len(s) and s[i + 1].isdigit():
                    i += 2
                    continue
                e = s.find("]", i)
                inner = s[i + 1:e if e >= 0 else len(s)]
                i = e + 1 if e >= 0 else len(s)
                mul, i = length(s, i)
                nm = re.search(r"[\^=_]*[A-Ga-g][',]*(\d*/*\d*)", inner)
                if nm:
                    d = length(nm.group(1), 0)[0] * mul * unit_q
                    if tup:
                        d *= tup[1]
                        tup[0] -= 1
                        tup = tup if tup[0] > 0 else None
                    t[cur] = t.get(cur, 0) + d
                continue
            if c == "(":
                tm = re.match(r"\((\d)(?::(\d)?)?(?::(\d)?)?", s[i:])
                if tm:
                    p = int(tm.group(1))
                    q = int(tm.group(2)) if tm.group(2) else {2: 3, 3: 2, 4: 3, 6: 2, 8: 3}.get(p, 2)
                    tup = [int(tm.group(3)) if tm.group(3) else p, q / p]
                    i += len(tm.group(0))
                    continue
                i += 1
                continue
            nm = NOTE.match(s, i)
            if nm and (c in "^_=" or c.isalpha()):
                d, i = length(s, nm.end())
                d *= unit_q
                if tup:
                    d *= tup[1]
                    tup[0] -= 1
                    tup = tup if tup[0] > 0 else None
                t[cur] = t.get(cur, 0) + d
                continue
            if c in "zx":
                d, i = length(s, i + 1)
                d *= unit_q
                if tup:
                    d *= tup[1]
                    tup[0] -= 1
                    tup = tup if tup[0] > 0 else None
                t[cur] = t.get(cur, 0) + d
                continue
            if c in "ZX":
                j = i + 1
                n = ""
                while j < len(s) and s[j].isdigit():
                    n += s[j]
                    j += 1
                t[cur] = t.get(cur, 0) + (int(n) if n else 1) * bar_q
                i = j
                continue
            i += 1
    return max(t.values(), default=0) * sec_per_q


def edit_plan(plan, before, after, edits, seconds):
    """Keep ACE's plan (bpm, keyscale, duration) in step with the edited score; Generate Music reads both.
    Measured 2026-12-14: score Q 76 -> 66 with the plan left at bpm 75 gave a song at about 72 BPM that did not line up
    with the score (17 of 65 windows); with the plan at 66 the song ran at 66 and lined up (65 of 65).
    The plan's bpm is scaled by the score's change, so a plan that counts in half time stays in half time."""
    if not plan or not edits or not (edits.get("semitones") or edits.get("bpm") or edits.get("sections") or edits.get("meter") or edits.get("durations") or edits.get("gaps")):
        return plan
    out = plan
    b0, b1 = before.get("bpm"), after.get("bpm")
    if b0 and b1 and abs(b1 - b0) > 1e-6:
        out = re.sub(r"(?mi)^(bpm:[ \t]*)(\d+(?:\.\d+)?)",
                     lambda m: m.group(1) + str(int(round(float(m.group(2)) * b1 / b0))), out, count=1)
    if edits.get("semitones") and after.get("key"):
        k = Key(after["key"])
        mode = " minor" if k.minor else " major" if k.major else " " + {"dor": "dorian", "phr": "phrygian", "lyd": "lydian",
                                                                         "mix": "mixolydian", "loc": "locrian"}.get(k.mode, "")
        name = k.letter + {"#": "♯", "b": "♭"}.get(k.alt_text, "") + mode.rstrip()
        out = re.sub(r"(?mi)^(keyscale:[ \t]*).*$", lambda m: m.group(1) + name, out, count=1)
    if edits.get("meter") and after.get("meter"):
        m_val = str(after["meter"])
        if re.search(r"(?mi)^timesignature:[ 	]*", out):
            out = re.sub(r"(?mi)^(timesignature:[ 	]*).*$", lambda m: m.group(1) + m_val, out, count=1)
        else:
            out = out.rstrip("\n") + f"\ntimesignature: {m_val}\n"
    if abs((after.get("seconds") or 0) - (before.get("seconds") or 0)) > 0.5:
        out = re.sub(r"(?mi)^(duration:[ \t]*)(\d+(?:\.\d+)?)", lambda m: m.group(1) + str(int(round(seconds))), out, count=1)
    return out
