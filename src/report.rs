/// Human-readable extraction & score diagnostics report builders + JSON note serializer.

use crate::abc::{extract_phrases, parse_abc};
use crate::types::{midi_to_note_name, AudioAnalysis, NoteEvent};

pub fn notes_to_json(notes: &[NoteEvent]) -> String {
    let mut s = String::from("[");
    for (i, n) in notes.iter().enumerate() {
        if i > 0 {
            s.push(',');
        }
        s.push_str(&format!(
            "{{\"start_s\":{:.3},\"dur_s\":{:.3},\"midi\":{},\"note\":\"{}\",\"confidence\":{:.3}}}",
            n.start_s,
            n.dur_s,
            n.midi,
            midi_to_note_name(n.midi),
            n.confidence
        ));
    }
    s.push(']');
    s
}

pub fn audio_extraction_report(
    analysis: &AudioAnalysis,
    quantize_denom: u32,
    seconds_out: f64,
) -> String {
    let pitch_range = if let (Some(lo), Some(hi)) = (
        analysis.notes.iter().map(|n| n.midi).min(),
        analysis.notes.iter().map(|n| n.midi).max(),
    ) {
        format!("{} ({lo}) – {} ({hi})", midi_to_note_name(lo), midi_to_note_name(hi))
    } else {
        "none detected".to_string()
    };

    format!(
        "Audio → ABC Extraction Report (Rust YIN F0)\n\
         - Method: linear resample (16 kHz) → YIN pitch tracking → median smoothing → note segmentation → Krumhansl-Schmuckler key\n\
         - Input: {:.2}s @ {} Hz (voiced frames: {:.1}%)\n\
         - Detected: {} notes | range: {}\n\
         - Tempo: {} BPM | Key: {} (corr {:.2}) | Quantize grid: 1/{}\n\
         - Mean pitch confidence: {:.1}%\n\
         - Score duration: {:.2}s",
        analysis.duration_s,
        analysis.sample_rate_in,
        analysis.voiced_ratio * 100.0,
        analysis.notes.len(),
        pitch_range,
        analysis.bpm.round() as i32,
        analysis.key.plan_name,
        analysis.key_correlation,
        quantize_denom,
        analysis.avg_confidence * 100.0,
        seconds_out,
    )
}

pub fn midi_extraction_report(
    path: &str,
    track_names: &[String],
    note_count: usize,
    bpm: f64,
    meter: (u32, u32),
    key_name: &str,
    quantize_denom: u32,
    seconds_out: f64,
) -> String {
    let tracks = if track_names.is_empty() {
        "(unnamed)".to_string()
    } else {
        track_names.join(", ")
    };
    format!(
        "MIDI → ABC Conversion Report (Rust SMF Parser)\n\
         - Source: {path}\n\
         - Tracks: {tracks}\n\
         - Notes imported: {note_count} | Meter: {}/{} | Tempo: {} BPM | Key: {key_name}\n\
         - Quantize grid: 1/{quantize_denom} | Score duration: {seconds_out:.2}s",
        meter.0,
        meter.1,
        bpm.round() as i32,
    )
}

pub fn score_structure_report(abc: &str, plan: &str) -> String {
    let score = parse_abc(abc);
    let phrases = extract_phrases(&score, 0.5);
    let range = if let (Some(lo), Some(hi)) = (
        score.vocal_notes.iter().map(|n| n.midi).min(),
        score.vocal_notes.iter().map(|n| n.midi).max(),
    ) {
        format!("{} – {}", midi_to_note_name(lo), midi_to_note_name(hi))
    } else {
        "none".to_string()
    };

    let mut out = vec![format!(
        "Score Structure Report\n\
         - Title: {}\n\
         - Key: {} | Tempo: {} BPM | Meter: {}/{}\n\
         - Voices: {}\n\
         - Vocal notes: {} | Phrases: {} | Range: {} | Est. length: {:.1}s",
        if score.title.is_empty() { "(untitled)" } else { &score.title },
        score.key.plan_name,
        score.bpm.round() as i32,
        score.meter_num,
        score.meter_den,
        if score.voices.is_empty() { "(implicit Vocal)".into() } else { score.voices.join(", ") },
        score.vocal_notes.len(),
        phrases.len(),
        range,
        score.total_seconds(),
    )];

    if !phrases.is_empty() {
        out.push("Phrases (target syllable counts):".to_string());
        for p in &phrases {
            let start_bar = p.notes.first().map(|n| n.bar).unwrap_or(1);
            out.push(format!(
                "  #{:02} [{}] bar {} — {} notes ({:.2}s)",
                p.index + 1,
                p.section_name,
                start_bar,
                p.notes.len(),
                (p.end_q - p.start_q) * score.sec_per_q()
            ));
        }
    }

    if !plan.trim().is_empty() {
        out.push(format!("YAML plan:\n{}", plan.trim()));
    }
    out.join("\n")
}
