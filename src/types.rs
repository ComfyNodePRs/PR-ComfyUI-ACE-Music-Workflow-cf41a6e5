/// Core musical and lyric data structures shared across DSP, MIDI, ABC, and alignment modules.

#[derive(Debug, Clone)]
pub struct NoteEvent {
    pub start_s: f64,
    pub dur_s: f64,
    pub midi: u8,
    pub confidence: f64,
}

#[derive(Debug, Clone)]
pub struct KeySignature {
    pub tonic: u8, // 0 = C, 1 = C#/Db, ..., 11 = B
    pub is_minor: bool,
    pub name: String,     // ABC format: e.g. "C", "F#", "Am", "Bbm"
    pub plan_name: String, // YAML plan format: e.g. "C major", "A minor"
    pub use_flats: bool,
}

#[derive(Debug, Clone)]
pub struct ScoreNote {
    pub start_q: f64,
    pub dur_q: f64,
    pub midi: u8,
    pub bar: usize,
    pub beat_in_bar: f64,
    pub is_strong_beat: bool,
    pub section_idx: usize,
}

#[derive(Debug, Clone)]
pub struct Phrase {
    pub index: usize,
    pub section_idx: usize,
    pub section_name: String,
    pub start_q: f64,
    pub end_q: f64,
    pub notes: Vec<ScoreNote>,
}

#[derive(Debug, Clone)]
pub struct ParsedScore {
    pub title: String,
    pub meter_num: u32,
    pub meter_den: u32,
    pub unit_q: f64,
    pub bpm: f64,
    pub beat_q: f64,
    pub key: KeySignature,
    pub sections: Vec<(String, f64)>, // (name, start_q)
    pub voices: Vec<String>,
    pub vocal_notes: Vec<ScoreNote>,
    pub total_q: f64,
}

impl ParsedScore {
    pub fn sec_per_q(&self) -> f64 {
        60.0 / self.bpm.max(1.0) / self.beat_q.max(0.01)
    }

    pub fn bar_q(&self) -> f64 {
        (self.meter_num as f64) / (self.meter_den.max(1) as f64) * 4.0
    }

    pub fn total_seconds(&self) -> f64 {
        self.total_q * self.sec_per_q()
    }
}

#[derive(Debug, Clone)]
pub struct Syllable {
    pub text: String,
    pub stressed: bool,
    pub is_word_start: bool,
    pub weight: u8, // 1 = short, 2 = long/diphthong (ā, ī, ū, ē, ō, ai, au)
}

#[derive(Debug, Clone)]
pub struct LyricLine {
    pub text: String,
    pub syllables: Vec<Syllable>,
}

#[derive(Debug, Clone)]
pub struct LyricSection {
    pub name: String,
    pub lines: Vec<LyricLine>,
}

#[derive(Debug, Clone)]
pub struct AudioAnalysis {
    pub notes: Vec<NoteEvent>,
    pub bpm: f64,
    pub key: KeySignature,
    pub key_correlation: f64,
    pub duration_s: f64,
    pub voiced_ratio: f64,
    pub avg_confidence: f64,
    pub sample_rate_in: u32,
}

pub const MAJOR_SHARP_NAMES: [&str; 12] = [
    "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B",
];
pub const MAJOR_FLAT_NAMES: [&str; 12] = [
    "C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B",
];
// Preferred ABC key spellings minimizing accidentals (matching JanRT abc_tools conventions).
pub const ABC_MAJOR_KEYS: [&str; 12] = [
    "C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B",
];
pub const ABC_MINOR_KEYS: [&str; 12] = [
    "C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B",
];

pub fn build_key_signature(tonic: u8, is_minor: bool) -> KeySignature {
    let pc = (tonic % 12) as usize;
    let base = if is_minor {
        ABC_MINOR_KEYS[pc]
    } else {
        ABC_MAJOR_KEYS[pc]
    };
    let name = if is_minor {
        format!("{base}m")
    } else {
        base.to_string()
    };
    let mode_word = if is_minor { "minor" } else { "major" };
    let use_flats = matches!(
        (pc, is_minor),
        (1, false) | (3, false) | (5, false) | (8, false) | (10, false)
            | (0, true) | (2, true) | (3, true) | (5, true) | (7, true) | (10, true)
    );
    let plan_name = format!("{base} {mode_word}");
    KeySignature {
        tonic: pc as u8,
        is_minor,
        name,
        plan_name,
        use_flats,
    }
}

pub fn parse_key_name(text: &str) -> Option<KeySignature> {
    let trimmed = text.trim();
    if trimmed.is_empty() || trimmed.eq_ignore_ascii_case("auto") {
        return None;
    }
    let bytes = trimmed.as_bytes();
    let base_pc: i32 = match bytes[0].to_ascii_uppercase() {
        b'C' => 0,
        b'D' => 2,
        b'E' => 4,
        b'F' => 5,
        b'G' => 7,
        b'A' => 9,
        b'B' => 11,
        _ => return None,
    };
    let mut idx = 1;
    let mut shift = 0;
    if idx < bytes.len() {
        match bytes[idx] {
            b'#' => {
                shift = 1;
                idx += 1;
            }
            b'b' => {
                shift = -1;
                idx += 1;
            }
            _ => {}
        }
    }
    let rest = trimmed[idx..].trim().to_ascii_lowercase();
    let is_minor = rest.starts_with("min") || rest == "m" || rest.starts_with("aeo");
    let tonic = (base_pc + shift).rem_euclid(12) as u8;
    Some(build_key_signature(tonic, is_minor))
}

pub fn midi_to_note_name(midi: u8) -> String {
    let pc = (midi % 12) as usize;
    let oct = (midi as i32 / 12) - 1;
    format!("{}{}", MAJOR_SHARP_NAMES[pc], oct)
}
