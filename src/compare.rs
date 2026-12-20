/// Compare a sample/aligned ABC score against an output ABC score extracted from generated audio.
/// Uses key-transposition-invariant pitch-class cosine similarity, time-normalized contour
/// correlation, interval-direction sequence matching, and tempo ratio.

use crate::abc::parse_abc;
use crate::types::ScoreNote;

#[derive(Debug, Clone)]
pub struct CompareResult {
    pub report: String,
    pub fidelity_score: f64,
    pub passed: bool,
    pub best_shift_semitones: i32,
}

fn pitch_class_histogram(notes: &[ScoreNote]) -> [f64; 12] {
    let mut hist = [0.0_f64; 12];
    for n in notes {
        hist[(n.midi % 12) as usize] += n.dur_q.max(0.05);
    }
    hist
}

fn cosine_sim(a: &[f64; 12], b: &[f64; 12]) -> f64 {
    let dot: f64 = a.iter().zip(b.iter()).map(|(x, y)| x * y).sum();
    let na: f64 = a.iter().map(|x| x * x).sum::<f64>().sqrt();
    let nb: f64 = b.iter().map(|y| y * y).sum::<f64>().sqrt();
    if na <= 1e-9 || nb <= 1e-9 {
        0.0
    } else {
        (dot / (na * nb)).clamp(0.0, 1.0)
    }
}

fn best_key_shift(a: &[f64; 12], b: &[f64; 12]) -> (i32, f64, f64) {
    let raw = cosine_sim(a, b);
    let mut best_shift = 0i32;
    let mut best_sim = raw;
    for shift in -6i32..=6 {
        let mut rotated = [0.0_f64; 12];
        for i in 0..12 {
            let src = ((i as i32 - shift).rem_euclid(12)) as usize;
            rotated[i] = b[src];
        }
        let s = cosine_sim(a, &rotated);
        if s > best_sim + 1e-6 || ((s - best_sim).abs() <= 1e-6 && shift.abs() < best_shift.abs()) {
            best_sim = s;
            best_shift = shift;
        }
    }
    (best_shift, raw, best_sim)
}

fn sample_pitch_curve(notes: &[ScoreNote], total_q: f64, bins: usize) -> Vec<f64> {
    if notes.is_empty() || total_q <= 1e-6 || bins == 0 {
        return Vec::new();
    }
    let first_q = notes.first().map(|n| n.start_q).unwrap_or(0.0);
    let span = (total_q - first_q).max(0.25);
    let mut curve = vec![0.0_f64; bins];
    let mut filled = vec![false; bins];
    for n in notes {
        let b0 = (((n.start_q - first_q) / span) * bins as f64).floor() as isize;
        let b1 = (((n.start_q + n.dur_q - first_q) / span) * bins as f64).ceil() as isize;
        let lo = b0.clamp(0, bins as isize - 1) as usize;
        let hi = b1.clamp(lo as isize, bins as isize - 1) as usize;
        for idx in lo..=hi {
            curve[idx] = n.midi as f64;
            filled[idx] = true;
        }
    }
    // Forward/backward fill brief rests with nearest pitch for smooth contour correlation.
    let mut last = notes[0].midi as f64;
    for i in 0..bins {
        if filled[i] {
            last = curve[i];
        } else {
            curve[i] = last;
        }
    }
    curve
}

fn pearson_corr(a: &[f64], b: &[f64]) -> f64 {
    let n = a.len().min(b.len());
    if n < 2 {
        return 0.0;
    }
    let ma: f64 = a[..n].iter().sum::<f64>() / n as f64;
    let mb: f64 = b[..n].iter().sum::<f64>() / n as f64;
    let mut num = 0.0;
    let mut da = 0.0;
    let mut db = 0.0;
    for i in 0..n {
        let xa = a[i] - ma;
        let xb = b[i] - mb;
        num += xa * xb;
        da += xa * xa;
        db += xb * xb;
    }
    if da <= 1e-9 || db <= 1e-9 {
        return 0.0;
    }
    (num / (da.sqrt() * db.sqrt())).clamp(-1.0, 1.0)
}

fn contour_signs(notes: &[ScoreNote], max_steps: usize) -> Vec<i8> {
    if notes.len() < 2 {
        return Vec::new();
    }
    let raw: Vec<i8> = notes
        .windows(2)
        .map(|w| {
            let d = w[1].midi as i32 - w[0].midi as i32;
            if d > 0 { 1 } else if d < 0 { -1 } else { 0 }
        })
        .collect();
    if raw.len() <= max_steps {
        return raw;
    }
    (0..max_steps)
        .map(|i| raw[(i * raw.len()) / max_steps])
        .collect()
}

fn lcs_similarity(a: &[i8], b: &[i8]) -> f64 {
    let n = a.len();
    let m = b.len();
    if n == 0 || m == 0 {
        return 0.0;
    }
    let mut prev = vec![0usize; m + 1];
    let mut cur = vec![0usize; m + 1];
    for &x in a {
        for j in 0..m {
            cur[j + 1] = if x == b[j] {
                prev[j] + 1
            } else {
                prev[j + 1].max(cur[j])
            };
        }
        std::mem::swap(&mut prev, &mut cur);
        cur.fill(0);
    }
    prev[m] as f64 / n.max(m) as f64
}

pub fn compare_scores(sample_abc: &str, generated_abc: &str) -> CompareResult {
    let sample = parse_abc(sample_abc);
    let gen = parse_abc(generated_abc);

    if sample.vocal_notes.is_empty() || gen.vocal_notes.is_empty() {
        return CompareResult {
            report: format!(
                "Cannot compare scores: sample has {} note(s), generated output has {} note(s).",
                sample.vocal_notes.len(),
                gen.vocal_notes.len()
            ),
            fidelity_score: 0.0,
            passed: false,
            best_shift_semitones: 0,
        };
    }

    let h_s = pitch_class_histogram(&sample.vocal_notes);
    let h_g = pitch_class_histogram(&gen.vocal_notes);
    let (best_shift, raw_pc_sim, best_pc_sim) = best_key_shift(&h_s, &h_g);

    let bins = 128usize;
    let c_s = sample_pitch_curve(&sample.vocal_notes, sample.total_q, bins);
    let c_g = sample_pitch_curve(&gen.vocal_notes, gen.total_q, bins);
    let corr = pearson_corr(&c_s, &c_g);
    let contour_score = ((corr + 1.0) * 0.5).clamp(0.0, 1.0) * 100.0;

    let seq_s = contour_signs(&sample.vocal_notes, 200);
    let seq_g = contour_signs(&gen.vocal_notes, 200);
    let interval_match = lcs_similarity(&seq_s, &seq_g) * 100.0;

    // Tempo match allowing half-time / double-time detection.
    let s_bpm = sample.bpm.max(1.0);
    let g_bpm = gen.bpm.max(1.0);
    let ratios = [g_bpm / s_bpm, (g_bpm * 2.0) / s_bpm, g_bpm / (s_bpm * 2.0)];
    let best_ratio = ratios
        .into_iter()
        .min_by(|x, y| (x - 1.0).abs().total_cmp(&(y - 1.0).abs()))
        .unwrap_or(1.0);
    let tempo_score = (100.0 - (best_ratio - 1.0).abs() * 150.0).clamp(0.0, 100.0);

    let s_dur = sample.total_seconds().max(0.1);
    let g_dur = gen.total_seconds().max(0.1);
    let s_nps = sample.vocal_notes.len() as f64 / s_dur;
    let g_nps = gen.vocal_notes.len() as f64 / g_dur;

    let fidelity = (0.30 * (best_pc_sim * 100.0)
        + 0.30 * contour_score
        + 0.25 * interval_match
        + 0.15 * tempo_score)
        .clamp(0.0, 100.0);
    let fidelity = (fidelity * 10.0).round() / 10.0;
    let passed = fidelity >= 65.0;
    let verdict = if fidelity >= 75.0 {
        "STRONG MATCH"
    } else if fidelity >= 50.0 {
        "PARTIAL MATCH"
    } else {
        "OFF-TUNE / DIVERGED"
    };

    let shift_note = if best_shift == 0 {
        "aligned in same key".to_string()
    } else {
        format!("model shifted melody by {best_shift:+} semitone(s)")
    };

    let report = format!(
        "Tune Match Report — {verdict} ({fidelity:.1}/100)\n\
         - Key: sample {} vs output {} ({shift_note})\n\
         - Pitch-class similarity: {:.1}% raw | {:.1}% best-transposed\n\
         - Melodic contour correlation: {:.2} ({contour_score:.1}/100)\n\
         - Interval direction match (LCS): {interval_match:.1}%\n\
         - Tempo: sample {:.0} BPM vs output {:.0} BPM ({tempo_score:.1}/100)\n\
         - Duration: {:.1}s vs {:.1}s | density: {:.2} vs {:.2} notes/s\n\
         - Note count: {} sample vs {} output\n\
         Note: Monophonic YIN tracking on a full mix (vocals + instruments) can reduce raw pitch accuracy.",
        sample.key.name,
        gen.key.name,
        raw_pc_sim * 100.0,
        best_pc_sim * 100.0,
        corr,
        s_bpm,
        g_bpm,
        s_dur,
        g_dur,
        s_nps,
        g_nps,
        sample.vocal_notes.len(),
        gen.vocal_notes.len(),
    );

    CompareResult {
        report,
        fidelity_score: fidelity,
        passed,
        best_shift_semitones: best_shift,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn identical_and_transposed_scores_score_high() {
        let a = "X:1\nT:A\nM:4/4\nL:1/32\nQ:1/4=120\nK:C\nV:Vocal\nC8 D8 E8 F8 | G8 A8 G8 E8 |\n";
        let same = compare_scores(a, a);
        assert!(same.fidelity_score >= 95.0, "{}", same.report);
        assert!(same.passed);

        let up2 = "X:1\nT:B\nM:4/4\nL:1/32\nQ:1/4=120\nK:D\nV:Vocal\nD8 E8 ^F8 G8 | A8 B8 A8 ^F8 |\n";
        let trans = compare_scores(a, up2);
        assert!(trans.fidelity_score >= 90.0, "{}", trans.report);
        assert_eq!(trans.best_shift_semitones, -2);
    }

    #[test]
    fn divergent_melody_scores_lower() {
        let a = "X:1\nT:A\nM:4/4\nL:1/32\nQ:1/4=120\nK:C\nV:Vocal\nC8 D8 E8 F8 | G8 A8 G8 E8 |\n";
        let b = "X:1\nT:B\nM:4/4\nL:1/32\nQ:1/4=72\nK:F#\nV:Vocal\nc8 ^A8 =F8 _D8 | ^C8 _B,8 =C8 _E8 |\n";
        let diff = compare_scores(a, b);
        assert!(diff.fidelity_score < 65.0, "{}", diff.report);
        assert!(!diff.passed);
    }
}
