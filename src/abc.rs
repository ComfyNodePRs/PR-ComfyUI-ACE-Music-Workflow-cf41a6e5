/// ACE-Music-Flash / JanRT ScoreRoll compatible ABC generator & parser.
/// Uses L:1/32 (1 quarter note = 8 units) and outputs matching YAML plan (`bpm`, `keyscale`, `duration`).

use std::collections::HashMap;

use crate::types::{
    build_key_signature, parse_key_name, KeySignature, NoteEvent, ParsedScore, Phrase, ScoreNote,
};

const SHARP_SPELL: [(&str, i32); 12] = [
    ("C", 0), ("C", 1), ("D", 0), ("D", 1), ("E", 0), ("F", 0),
    ("F", 1), ("G", 0), ("G", 1), ("A", 0), ("A", 1), ("B", 0),
];
const FLAT_SPELL: [(&str, i32); 12] = [
    ("C", 0), ("D", -1), ("D", 0), ("E", -1), ("E", 0), ("F", 0),
    ("G", -1), ("G", 0), ("A", -1), ("A", 0), ("B", -1), ("B", 0),
];

pub(crate) fn key_signature_accidentals(key: &KeySignature) -> HashMap<char, i32> {
    let letter_fifths = |c: char| -> i32 {
        match c {
            'F' => -1, 'C' => 0, 'G' => 1, 'D' => 2, 'A' => 3, 'E' => 4, 'B' => 5, _ => 0,
        }
    };
    let mut chars = key.name.chars();
    let letter = chars.next().unwrap_or('C').to_ascii_uppercase();
    let alt = match chars.next() {
        Some('#') => 7,
        Some('b') => -7,
        _ => 0,
    };
    let shift = if key.is_minor { -3 } else { 0 };
    let fifths = (letter_fifths(letter) + alt + shift).clamp(-7, 7);
    let mut map = HashMap::new();
    if fifths > 0 {
        for c in "FCGDAEB".chars().take(fifths as usize) {
            map.insert(c, 1);
        }
    } else if fifths < 0 {
        for c in "BEADGCF".chars().take((-fifths) as usize) {
            map.insert(c, -1);
        }
    }
    map
}

pub(crate) fn abc_pitch_token(
    midi: u8,
    key: &KeySignature,
    key_acc: &HashMap<char, i32>,
    bar_acc: &mut HashMap<(char, i32), i32>,
) -> String {
    let pc = (midi % 12) as usize;
    let octave = (midi as i32 / 12) - 1; // MIDI 60 = C4
    let (letter_str, alt) = if key.use_flats {
        FLAT_SPELL[pc]
    } else {
        SHARP_SPELL[pc]
    };
    let letter = letter_str.chars().next().unwrap();
    let expected = *bar_acc
        .get(&(letter, octave))
        .unwrap_or_else(|| key_acc.get(&letter).unwrap_or(&0));
    let acc_prefix = if alt != expected {
        bar_acc.insert((letter, octave), alt);
        match alt {
            -1 => "_",
            0 => "=",
            1 => "^",
            _ => "",
        }
    } else {
        ""
    };
    let (body_letter, oct_marks) = if octave <= 4 {
        let commas = ",".repeat((4 - octave) as usize);
        (letter.to_ascii_uppercase().to_string(), commas)
    } else {
        let apos = "'".repeat((octave - 5) as usize);
        (letter.to_ascii_lowercase().to_string(), apos)
    };
    format!("{acc_prefix}{body_letter}{oct_marks}")
}

pub(crate) fn format_units(u: i64) -> String {
    if u <= 1 {
        String::new()
    } else {
        u.to_string()
    }
}

/// Convert note events into an ACE-compatible ABC score (L:1/32) + matching YAML plan.
pub fn notes_to_abc_and_plan(
    notes: &[NoteEvent],
    bpm: f64,
    meter_num: u32,
    meter_den: u32,
    key: &KeySignature,
    quantize_denom: u32, // 8 (1/8 note = 4 units), 16 (1/16 = 2), 32 (1/32 = 1)
    title: &str,
    section_names_csv: &str,
) -> (String, String, f64) {
    let bpm_clean = bpm.clamp(40.0, 240.0).round() as u32;
    let m_num = meter_num.max(1);
    let m_den = meter_den.max(1);
    let unit_q = 4.0 / 32.0; // L:1/32 => 0.125 quarter note per unit
    let bar_units = ((m_num as f64 / m_den as f64 * 4.0) / unit_q).round().max(1.0) as i64;
    let grid_units: i64 = match quantize_denom {
        4 => 8,
        8 => 4,
        16 => 2,
        _ => 1,
    };
    let sec_per_unit = (60.0 / bpm_clean as f64) * unit_q;

    let clean_title = if title.trim().is_empty() {
        "Extracted Melody"
    } else {
        title.trim()
    };

    let section_labels: Vec<String> = if section_names_csv.trim().is_empty() {
        vec!["verse".to_string(), "chorus".to_string(), "verse".to_string(), "chorus".to_string()]
    } else {
        section_names_csv
            .split(',')
            .map(|s| s.trim().to_ascii_lowercase())
            .filter(|s| !s.is_empty())
            .collect()
    };

    let mut header = format!(
        "X:1\nT:{clean_title}\nM:{m_num}/{m_den}\nL:1/32\nQ:1/4={bpm_clean}\nK:{}\nV:Vocal\n",
        key.name
    );

    if notes.is_empty() {
        let plan = format!(
            "bpm: {bpm_clean}\nkeyscale: {}\nduration: 1\ntimesignature: {m_num}/{m_den}\n",
            key.plan_name
        );
        header.push_str("% verse\nz32 |\n");
        return (header, plan, 1.0);
    }

    // Shift notes so first note starts near bar 1 (keeping up to 1 bar pickup rest if start > 0.1s).
    let mut sorted = notes.to_vec();
    sorted.sort_by(|a, b| a.start_s.total_cmp(&b.start_s));

    struct QNote {
        start_u: i64,
        end_u: i64,
        midi: u8,
    }

    let quantize = |s: f64| -> i64 {
        let u = (s / sec_per_unit / grid_units as f64).round() as i64 * grid_units;
        u.max(0)
    };

    let mut qnotes: Vec<QNote> = Vec::with_capacity(sorted.len());
    for n in &sorted {
        let su = quantize(n.start_s);
        let mut eu = quantize(n.start_s + n.dur_s).max(su + grid_units);
        // Make vocal line monophonic: trim overlap with prior note if needed.
        if let Some(prev) = qnotes.last_mut() {
            if su < prev.end_u {
                prev.end_u = su;
            }
            if prev.end_u <= prev.start_u {
                qnotes.pop();
            }
        }
        if eu <= su {
            eu = su + grid_units;
        }
        qnotes.push(QNote {
            start_u: su,
            end_u: eu,
            midi: n.midi,
        });
    }

    let key_acc = key_signature_accidentals(key);
    let mut bar_acc: HashMap<(char, i32), i32> = HashMap::new();
    let mut body = String::new();
    let mut cur_u = 0i64;
    let mut bar_pos = 0i64;
    let mut bars_in_line = 0usize;
    let mut section_idx = 0usize;

    let first_label = section_labels.first().map(|s| s.as_str()).unwrap_or("verse");
    body.push_str(&format!("% {first_label}\n"));

    let emit_rest = |body: &mut String,
                         cur_u: &mut i64,
                         bar_pos: &mut i64,
                         bars_in_line: &mut usize,
                         bar_acc: &mut HashMap<(char, i32), i32>,
                         mut rem: i64| {
        while rem > 0 {
            let room = bar_units - *bar_pos;
            let chunk = rem.min(room);
            body.push_str(&format!("z{} ", format_units(chunk)));
            *cur_u += chunk;
            *bar_pos += chunk;
            rem -= chunk;
            if *bar_pos >= bar_units {
                body.push_str("| ");
                *bar_pos = 0;
                *bars_in_line += 1;
                bar_acc.clear();
                if *bars_in_line >= 4 {
                    body.push('\n');
                    *bars_in_line = 0;
                }
            }
        }
    };

    let section_gap_units = bar_units; // >= 1 bar rest starts a new section marker.
    for n in &qnotes {
        let gap = n.start_u - cur_u;
        if gap > 0 {
            emit_rest(&mut body, &mut cur_u, &mut bar_pos, &mut bars_in_line, &mut bar_acc, gap);
            if gap >= section_gap_units && cur_u > 0 && section_idx + 1 < section_labels.len() {
                if !body.ends_with('\n') {
                    body.push('\n');
                    bars_in_line = 0;
                }
                section_idx += 1;
                body.push_str(&format!("% {}\n", section_labels[section_idx]));
            }
        }
        let mut rem = n.end_u - n.start_u;
        while rem > 0 {
            let room = bar_units - bar_pos;
            let chunk = rem.min(room);
            let tok = abc_pitch_token(n.midi, key, &key_acc, &mut bar_acc);
            let tie = if rem > chunk { "-" } else { "" };
            body.push_str(&format!("{tok}{}{tie} ", format_units(chunk)));
            cur_u += chunk;
            bar_pos += chunk;
            rem -= chunk;
            if bar_pos >= bar_units {
                body.push_str("| ");
                bar_pos = 0;
                bars_in_line += 1;
                bar_acc.clear();
                if bars_in_line >= 4 {
                    body.push('\n');
                    bars_in_line = 0;
                }
            }
        }
    }

    if bar_pos > 0 {
        let pad = bar_units - bar_pos;
        emit_rest(&mut body, &mut cur_u, &mut bar_pos, &mut bars_in_line, &mut bar_acc, pad);
    }
    let abc = format!("{header}{}\n", body.trim_end());
    let seconds = ((cur_u as f64) * sec_per_unit).max(1.0);
    let plan_dur = (seconds + 1.0).round() as u32;
    let plan = format!(
        "bpm: {bpm_clean}\nkeyscale: {}\nduration: {plan_dur}\ntimesignature: {m_num}/{m_den}\n",
        key.plan_name
    );
    (abc, plan, (seconds * 100.0).round() / 100.0)
}

fn read_abc_length(chars: &[char], mut i: usize) -> (f64, usize) {
    let mut num_s = String::new();
    while i < chars.len() && chars[i].is_ascii_digit() {
        num_s.push(chars[i]);
        i += 1;
    }
    let mut slashes = 0u32;
    while i < chars.len() && chars[i] == '/' {
        slashes += 1;
        i += 1;
    }
    let mut den_s = String::new();
    while slashes > 0 && i < chars.len() && chars[i].is_ascii_digit() {
        den_s.push(chars[i]);
        i += 1;
    }
    let mut val = if num_s.is_empty() {
        1.0
    } else {
        num_s.parse::<f64>().unwrap_or(1.0)
    };
    if slashes > 0 {
        let den = if den_s.is_empty() {
            (1u32 << slashes.min(10)) as f64
        } else {
            den_s.parse::<f64>().unwrap_or(2.0).max(1.0)
        };
        val /= den;
    }
    (val, i)
}

fn letter_pc(c: char) -> i32 {
    match c.to_ascii_uppercase() {
        'C' => 0, 'D' => 2, 'E' => 4, 'F' => 5, 'G' => 7, 'A' => 9, 'B' => 11, _ => 0,
    }
}

fn parse_frac(s: &str, default: f64) -> f64 {
    let mut parts = s.trim().split('/');
    if let (Some(a), Some(b)) = (parts.next(), parts.next()) {
        if let (Ok(n), Ok(d)) = (a.trim().parse::<f64>(), b.trim().parse::<f64>()) {
            if d > 0.0 {
                return n / d;
            }
        }
    }
    default
}

/// Parse an ABC score (compatible with ACE Music Flash & JanRT ScoreRoll conventions).
pub fn parse_abc(abc: &str) -> ParsedScore {
    let normalized = abc.replace('\r', "");
    let lines: Vec<&str> = normalized.lines().collect();

    let mut title = String::new();
    let mut meter_num = 4u32;
    let mut meter_den = 4u32;
    let mut l_str = String::new();
    let mut q_str = String::new();
    let mut key = build_key_signature(0, false);
    let mut body_idx = 0usize;

    for (idx, line) in lines.iter().enumerate() {
        let t = line.trim();
        if t.len() >= 2 && t.as_bytes()[1] == b':' {
            let field = t.as_bytes()[0].to_ascii_uppercase() as char;
            let val = t[2..].trim();
            match field {
                'T' => title = val.to_string(),
                'M' => {
                    let m = match val {
                        "C" => "4/4",
                        "C|" => "2/2",
                        other => other,
                    };
                    let mut sp = m.split('/');
                    if let (Some(a), Some(b)) = (sp.next(), sp.next()) {
                        if let (Ok(n), Ok(d)) = (a.trim().parse::<u32>(), b.trim().parse::<u32>()) {
                            if n > 0 && d > 0 {
                                meter_num = n;
                                meter_den = d;
                            }
                        }
                    }
                }
                'L' => l_str = val.to_string(),
                'Q' => q_str = val.to_string(),
                'K' => {
                    if let Some(k) = parse_key_name(val) {
                        key = k;
                    }
                    body_idx = idx + 1;
                    break;
                }
                _ => {}
            }
        }
    }

    let bar_q = (meter_num as f64 / meter_den.max(1) as f64) * 4.0;
    let default_l = if (meter_num as f64 / meter_den.max(1) as f64) < 0.75 {
        1.0 / 16.0
    } else {
        1.0 / 8.0
    };
    let unit_q = parse_frac(&l_str, default_l) * 4.0;

    let mut bpm = 120.0_f64;
    let mut beat_q = 1.0_f64;
    if !q_str.is_empty() {
        if let Some((left, right)) = q_str.split_once('=') {
            beat_q = parse_frac(left, 0.25) * 4.0;
            bpm = right
                .split_whitespace()
                .next()
                .and_then(|s| s.parse::<f64>().ok())
                .unwrap_or(120.0);
        } else if let Ok(v) = q_str.split_whitespace().next().unwrap_or("120").parse::<f64>() {
            bpm = v;
        }
    }

    struct VState {
        t: f64,
        bar_acc: HashMap<(char, i32), i32>,
        key_acc: HashMap<char, i32>,
        tie_pitch: Option<(u8, f64)>, // (midi, last_note_idx_end_q)
        last_idx: Option<usize>,
        notes: Vec<ScoreNote>,
    }

    let mut voices: HashMap<String, VState> = HashMap::new();
    let mut voice_order: Vec<String> = Vec::new();
    let mut sections: Vec<(String, f64)> = Vec::new();
    let mut cur_voice = String::new();
    let base_key_acc = key_signature_accidentals(&key);

    let ensure_voice = |name: &str,
                        voices: &mut HashMap<String, VState>,
                        order: &mut Vec<String>,
                        kacc: &HashMap<char, i32>| {
        if !voices.contains_key(name) {
            order.push(name.to_string());
            voices.insert(
                name.to_string(),
                VState {
                    t: 0.0,
                    bar_acc: HashMap::new(),
                    key_acc: kacc.clone(),
                    tie_pitch: None,
                    last_idx: None,
                    notes: Vec::new(),
                },
            );
        }
    };

    let max_t = |voices: &HashMap<String, VState>| -> f64 {
        voices.values().map(|v| v.t).fold(0.0_f64, f64::max)
    };

    let is_strong = |beat_in_bar: f64, m_num: u32, m_den: u32| -> bool {
        let eps = 0.06;
        if beat_in_bar.abs() < eps {
            return true;
        }
        if m_num == 4 && m_den == 4 && (beat_in_bar - 2.0).abs() < eps {
            return true;
        }
        if m_num == 6 && m_den == 8 && (beat_in_bar - 3.0).abs() < eps {
            return true;
        }
        false
    };

    for line in &lines[body_idx..] {
        let t = line.trim();
        if t.is_empty() || t.starts_with("%%") {
            continue;
        }
        if let Some(rest) = t.strip_prefix('%') {
            let sname = rest.trim();
            if !sname.is_empty() {
                sections.push((sname.to_string(), max_t(&voices)));
            }
            continue;
        }
        if t.len() >= 2 && t.as_bytes()[1] == b':' {
            let field = t.as_bytes()[0].to_ascii_uppercase() as char;
            let val = t[2..].trim();
            if field == 'V' {
                let vn = val.split_whitespace().next().unwrap_or("Vocal");
                cur_voice = vn.to_string();
                ensure_voice(&cur_voice, &mut voices, &mut voice_order, &base_key_acc);
            } else if field == 'K' {
                if let Some(k) = parse_key_name(val) {
                    let kacc = key_signature_accidentals(&k);
                    if let Some(v) = voices.get_mut(&cur_voice) {
                        v.key_acc = kacc;
                    }
                }
            }
            continue;
        }

        if cur_voice.is_empty() {
            cur_voice = "Vocal".to_string();
            ensure_voice(&cur_voice, &mut voices, &mut voice_order, &base_key_acc);
        }
        let sec_idx = sections.len().saturating_sub(1);
        let chars: Vec<char> = t.chars().collect();
        let mut i = 0usize;
        let mut tuplet: Option<(u32, f64)> = None;
        let mut broken = 1.0_f64;

        let v = voices.get_mut(&cur_voice).unwrap();
        while i < chars.len() {
            let c = chars[i];
            if c == '"' || c == '!' || c == '+' {
                i += 1;
                while i < chars.len() && chars[i] != c {
                    i += 1;
                }
                i += 1;
                continue;
            }
            if c == '{' {
                while i < chars.len() && chars[i] != '}' {
                    i += 1;
                }
                i += 1;
                continue;
            }
            if c == '%' {
                break;
            }
            if c == '|' || c == ':' {
                v.bar_acc.clear();
                i += 1;
                continue;
            }
            if c == '[' {
                // Skip inline fields like [K:G] or chord brackets [...] taking top note.
                if i + 2 < chars.len() && chars[i + 2] == ':' {
                    let field = chars[i + 1].to_ascii_uppercase();
                    let mut j = i + 3;
                    let mut val = String::new();
                    while j < chars.len() && chars[j] != ']' {
                        val.push(chars[j]);
                        j += 1;
                    }
                    if field == 'K' {
                        if let Some(k) = parse_key_name(&val) {
                            v.key_acc = key_signature_accidentals(&k);
                        }
                    }
                    i = j + 1;
                    continue;
                }
                if i + 1 < chars.len() && chars[i + 1].is_ascii_digit() {
                    i += 2;
                    continue;
                }
                let mut j = i + 1;
                let mut best_midi: Option<u8> = None;
                let mut first_len: Option<f64> = None;
                while j < chars.len() && chars[j] != ']' {
                    if matches!(chars[j], '^' | '_' | '=' | 'A'..='G' | 'a'..='g') {
                        let mut acc: Option<i32> = None;
                        while j < chars.len() && matches!(chars[j], '^' | '_' | '=') {
                            acc = Some(match chars[j] {
                                '^' => acc.unwrap_or(0) + 1,
                                '_' => acc.unwrap_or(0) - 1,
                                _ => 0,
                            });
                            j += 1;
                        }
                        if j < chars.len() && chars[j].is_ascii_alphabetic() {
                            let lc = chars[j];
                            j += 1;
                            let mut oct = if lc.is_ascii_lowercase() { 5i32 } else { 4i32 };
                            while j < chars.len() && (chars[j] == '\'' || chars[j] == ',') {
                                oct += if chars[j] == '\'' { 1 } else { -1 };
                                j += 1;
                            }
                            let up = lc.to_ascii_uppercase();
                            let a = acc.unwrap_or_else(|| {
                                *v.bar_acc.get(&(up, oct)).unwrap_or_else(|| v.key_acc.get(&up).unwrap_or(&0))
                            });
                            if acc.is_some() {
                                v.bar_acc.insert((up, oct), a);
                            }
                            let m = ((oct + 1) * 12 + letter_pc(up) + a).clamp(0, 127) as u8;
                            best_midi = Some(best_midi.map_or(m, |p| p.max(m)));
                            let (ln, k2) = read_abc_length(&chars, j);
                            if first_len.is_none() {
                                first_len = Some(ln);
                            }
                            j = k2;
                            continue;
                        }
                    }
                    j += 1;
                }
                i = (j + 1).min(chars.len());
                let (mul, k2) = read_abc_length(&chars, i);
                i = k2;
                if let (Some(midi), Some(ln)) = (best_midi, first_len) {
                    let mut d = ln * mul * unit_q;
                    if let Some((rem_n, ratio)) = tuplet {
                        d *= ratio;
                        tuplet = if rem_n > 1 { Some((rem_n - 1, ratio)) } else { None };
                    }
                    d *= broken;
                    broken = 1.0;
                    let bar = (v.t / bar_q).floor() as usize + 1;
                    let beat_in_bar = (v.t % bar_q) * (meter_den as f64 / 4.0);
                    v.notes.push(ScoreNote {
                        start_q: v.t,
                        dur_q: d,
                        midi,
                        bar,
                        beat_in_bar,
                        is_strong_beat: is_strong(beat_in_bar, meter_num, meter_den),
                        section_idx: sec_idx,
                    });
                    v.last_idx = Some(v.notes.len() - 1);
                    v.tie_pitch = None;
                    v.t += d;
                }
                continue;
            }
            if c == '(' && i + 1 < chars.len() && chars[i + 1].is_ascii_digit() {
                let p = chars[i + 1].to_digit(10).unwrap_or(3).max(1);
                let q = match p {
                    2 => 3, 3 => 2, 4 => 3, 6 => 2, 8 => 3, _ => 2,
                };
                tuplet = Some((p, q as f64 / p as f64));
                i += 2;
                continue;
            }
            if c == '-' {
                if let Some(idx) = v.last_idx {
                    v.tie_pitch = Some((v.notes[idx].midi, v.notes[idx].start_q + v.notes[idx].dur_q));
                }
                i += 1;
                continue;
            }
            if c == '>' || c == '<' {
                let mut n = 0usize;
                while i + n < chars.len() && chars[i + n] == c {
                    n += 1;
                }
                let f = 1.0 - 0.5_f64.powi(n as i32);
                if let Some(idx) = v.last_idx {
                    let dd = v.notes[idx].dur_q * f * if c == '>' { 1.0 } else { -1.0 };
                    v.notes[idx].dur_q = (v.notes[idx].dur_q + dd).max(0.01);
                    v.t += dd;
                    broken = if c == '>' { 1.0 - f } else { 1.0 + f };
                }
                i += n;
                continue;
            }
            if matches!(c, '^' | '_' | '=' | 'A'..='G' | 'a'..='g') {
                let mut acc: Option<i32> = None;
                let mut j = i;
                while j < chars.len() && matches!(chars[j], '^' | '_' | '=') {
                    acc = Some(match chars[j] {
                        '^' => acc.unwrap_or(0) + 1,
                        '_' => acc.unwrap_or(0) - 1,
                        _ => 0,
                    });
                    j += 1;
                }
                if j < chars.len() && matches!(chars[j], 'A'..='G' | 'a'..='g') {
                    let lc = chars[j];
                    j += 1;
                    let mut oct = if lc.is_ascii_lowercase() { 5i32 } else { 4i32 };
                    while j < chars.len() && (chars[j] == '\'' || chars[j] == ',') {
                        oct += if chars[j] == '\'' { 1 } else { -1 };
                        j += 1;
                    }
                    let up = lc.to_ascii_uppercase();
                    let a = if let Some(explicit) = acc {
                        v.bar_acc.insert((up, oct), explicit);
                        explicit
                    } else if let Some(&bar_a) = v.bar_acc.get(&(up, oct)) {
                        bar_a
                    } else {
                        *v.key_acc.get(&up).unwrap_or(&0)
                    };
                    let midi = ((oct + 1) * 12 + letter_pc(up) + a).clamp(0, 127) as u8;
                    let (ln, k2) = read_abc_length(&chars, j);
                    i = k2;
                    let mut d = ln * unit_q;
                    if let Some((rem_n, ratio)) = tuplet {
                        d *= ratio;
                        tuplet = if rem_n > 1 { Some((rem_n - 1, ratio)) } else { None };
                    }
                    d *= broken;
                    broken = 1.0;

                    if let Some((tm, tend)) = v.tie_pitch {
                        if tm == midi && (tend - v.t).abs() < 1e-4 {
                            if let Some(idx) = v.last_idx {
                                v.notes[idx].dur_q += d;
                                v.tie_pitch = None;
                                v.t += d;
                                continue;
                            }
                        }
                    }
                    let bar = (v.t / bar_q).floor() as usize + 1;
                    let beat_in_bar = (v.t % bar_q) * (meter_den as f64 / 4.0);
                    v.notes.push(ScoreNote {
                        start_q: v.t,
                        dur_q: d,
                        midi,
                        bar,
                        beat_in_bar,
                        is_strong_beat: is_strong(beat_in_bar, meter_num, meter_den),
                        section_idx: sec_idx,
                    });
                    v.last_idx = Some(v.notes.len() - 1);
                    v.tie_pitch = None;
                    v.t += d;
                    continue;
                }
            }
            if c == 'z' || c == 'x' {
                let (ln, k2) = read_abc_length(&chars, i + 1);
                let mut d = ln * unit_q;
                if let Some((rem_n, ratio)) = tuplet {
                    d *= ratio;
                    tuplet = if rem_n > 1 { Some((rem_n - 1, ratio)) } else { None };
                }
                d *= broken;
                broken = 1.0;
                v.t += d;
                v.tie_pitch = None;
                v.last_idx = None;
                i = k2;
                continue;
            }
            if c == 'Z' || c == 'X' {
                let mut j = i + 1;
                let mut num = String::new();
                while j < chars.len() && chars[j].is_ascii_digit() {
                    num.push(chars[j]);
                    j += 1;
                }
                let bars = num.parse::<f64>().unwrap_or(1.0);
                v.t += bars * bar_q;
                v.tie_pitch = None;
                v.last_idx = None;
                i = j;
                continue;
            }
            i += 1;
        }
    }

    let total_q = max_t(&voices);
    let vocal_name = voice_order
        .iter()
        .find(|n| n.to_ascii_lowercase().contains("voc"))
        .or_else(|| voice_order.first())
        .cloned();
    let vocal_notes = vocal_name
        .and_then(|vn| voices.remove(&vn))
        .map(|v| v.notes)
        .unwrap_or_default();

    ParsedScore {
        title,
        meter_num,
        meter_den,
        unit_q,
        bpm,
        beat_q,
        key,
        sections,
        voices: voice_order,
        vocal_notes,
        total_q,
    }
}

/// Group vocal notes into melodic phrases, splitting on rest gaps >= `phrase_gap_q` or section changes.
pub fn extract_phrases(score: &ParsedScore, phrase_gap_q: f64) -> Vec<Phrase> {
    let mut phrases: Vec<Phrase> = Vec::new();
    for note in &score.vocal_notes {
        let sec_name = score
            .sections
            .get(note.section_idx)
            .map(|(s, _)| s.clone())
            .unwrap_or_else(|| "section".to_string());
        let start_new = match phrases.last() {
            None => true,
            Some(prev) => {
                note.section_idx != prev.section_idx || (note.start_q - prev.end_q) >= phrase_gap_q
            }
        };
        if start_new {
            let index = phrases.len();
            phrases.push(Phrase {
                index,
                section_idx: note.section_idx,
                section_name: sec_name,
                start_q: note.start_q,
                end_q: note.start_q + note.dur_q,
                notes: vec![note.clone()],
            });
        } else if let Some(prev) = phrases.last_mut() {
            prev.end_q = prev.end_q.max(note.start_q + note.dur_q);
            prev.notes.push(note.clone());
        }
    }
    phrases
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::types::NoteEvent;

    #[test]
    fn abc_roundtrips_pitches_and_key() {
        let notes = vec![
            NoteEvent { start_s: 0.0, dur_s: 0.5, midi: 60, confidence: 1.0 },
            NoteEvent { start_s: 0.5, dur_s: 0.5, midi: 64, confidence: 1.0 },
            NoteEvent { start_s: 1.0, dur_s: 0.5, midi: 67, confidence: 1.0 },
            NoteEvent { start_s: 1.5, dur_s: 0.5, midi: 72, confidence: 1.0 },
        ];
        let key = build_key_signature(0, false);
        let (abc, plan, secs) = notes_to_abc_and_plan(&notes, 120.0, 4, 4, &key, 16, "Test", "verse");
        assert!(abc.contains("L:1/32"));
        assert!(plan.contains("bpm: 120"));
        assert!(plan.contains("keyscale: C major"));
        assert!(secs >= 2.0);
        let parsed = parse_abc(&abc);
        let pitches: Vec<u8> = parsed.vocal_notes.iter().map(|n| n.midi).collect();
        assert_eq!(pitches, vec![60, 64, 67, 72]);
    }
}
