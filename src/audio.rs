/// Pure-Rust monophonic vocal/melody analyzer:
/// linear resample -> YIN F0 pitch tracker -> median filter -> note segmentation -> BPM & Krumhansl-Schmuckler key.

use crate::types::{build_key_signature, AudioAnalysis, KeySignature, NoteEvent};

const INTERNAL_SR: u32 = 16_000;
const WIN_SIZE: usize = 1024; // 64 ms window at 16 kHz
const HOP_SIZE: usize = 160; // 10 ms hop
const MIN_F0_HZ: f32 = 65.0; // C2
const MAX_F0_HZ: f32 = 1_100.0; // ~C#6

// Krumhansl-Kessler major and minor key profiles (C tonic).
const KK_MAJOR: [f64; 12] = [
    6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88,
];
const KK_MINOR: [f64; 12] = [
    6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17,
];

#[derive(Debug, Clone)]
struct Frame {
    time_s: f64,
    midi: Option<f64>,
    confidence: f64,
}

pub fn resample_linear(samples: &[f32], src_sr: u32, dst_sr: u32) -> Vec<f32> {
    if samples.is_empty() || src_sr == 0 || dst_sr == 0 {
        return Vec::new();
    }
    if src_sr == dst_sr {
        return samples.to_vec();
    }
    let ratio = src_sr as f64 / dst_sr as f64;
    let out_len = ((samples.len() as f64) / ratio).round().max(1.0) as usize;
    let mut out = Vec::with_capacity(out_len);
    for i in 0..out_len {
        let pos = i as f64 * ratio;
        let idx = pos.floor() as usize;
        let frac = (pos - idx as f64) as f32;
        let a = samples[idx.min(samples.len() - 1)];
        let b = samples[(idx + 1).min(samples.len() - 1)];
        out.push(a + (b - a) * frac);
    }
    out
}

fn hz_to_midi(hz: f64) -> f64 {
    69.0 + 12.0 * (hz / 440.0).log2()
}

/// YIN fundamental frequency estimate for a single window.
/// Returns `Some((freq_hz, confidence))` where confidence is `1.0 - cmnd(tau)`.
fn yin_pitch(frame: &[f32], sr: f32, yin_threshold: f32) -> Option<(f64, f64)> {
    let max_tau = ((sr / MIN_F0_HZ).ceil() as usize).min(frame.len() / 2);
    let min_tau = ((sr / MAX_F0_HZ).floor() as usize).max(2);
    if max_tau <= min_tau + 2 {
        return None;
    }

    let n = frame.len() - max_tau;
    let mut diff = vec![0.0_f64; max_tau + 1];
    for tau in 1..=max_tau {
        let mut sum = 0.0_f64;
        for j in 0..n {
            let d = frame[j] as f64 - frame[j + tau] as f64;
            sum += d * d;
        }
        diff[tau] = sum;
    }

    let mut cmnd = vec![1.0_f64; max_tau + 1];
    let mut running = 0.0_f64;
    for tau in 1..=max_tau {
        running += diff[tau];
        cmnd[tau] = if running > 1e-12 {
            diff[tau] * (tau as f64) / running
        } else {
            1.0
        };
    }

    let thresh = yin_threshold as f64;
    let mut chosen: Option<usize> = None;
    let mut tau = min_tau;
    while tau < max_tau {
        if cmnd[tau] < thresh {
            while tau + 1 < max_tau && cmnd[tau + 1] < cmnd[tau] {
                tau += 1;
            }
            chosen = Some(tau);
            break;
        }
        tau += 1;
    }

    let tau = chosen?;
    // Parabolic interpolation around the chosen minimum for sub-sample precision.
    let better_tau = if tau > min_tau && tau + 1 < max_tau {
        let s0 = cmnd[tau - 1];
        let s1 = cmnd[tau];
        let s2 = cmnd[tau + 1];
        let denom = 2.0 * (2.0 * s1 - s2 - s0);
        if denom.abs() > 1e-12 {
            tau as f64 + (s2 - s0) / denom
        } else {
            tau as f64
        }
    } else {
        tau as f64
    };

    if better_tau <= 0.0 {
        return None;
    }
    let freq = sr as f64 / better_tau;
    if !(MIN_F0_HZ as f64..=MAX_F0_HZ as f64).contains(&freq) {
        return None;
    }
    let conf = (1.0 - cmnd[tau]).clamp(0.0, 1.0);
    Some((freq, conf))
}

fn median_filter(frames: &mut [Frame], radius: usize) {
    let orig: Vec<Option<f64>> = frames.iter().map(|f| f.midi).collect();
    let mut buf = Vec::with_capacity(radius * 2 + 1);
    for (i, frame) in frames.iter_mut().enumerate() {
        if orig[i].is_none() {
            continue;
        }
        buf.clear();
        let lo = i.saturating_sub(radius);
        let hi = (i + radius + 1).min(orig.len());
        for v in &orig[lo..hi] {
            if let Some(m) = v {
                buf.push(*m);
            }
        }
        if buf.len() >= 3 {
            buf.sort_by(|a, b| a.total_cmp(b));
            frame.midi = Some(buf[buf.len() / 2]);
        }
    }
}

fn segment_notes(
    frames: &[Frame],
    min_note_ms: f64,
    midi_transpose: i32,
) -> Vec<NoteEvent> {
    let hop_s = HOP_SIZE as f64 / INTERNAL_SR as f64;
    let min_dur_s = (min_note_ms.max(20.0)) / 1000.0;
    let mut raw: Vec<NoteEvent> = Vec::new();

    let mut cluster_start = 0.0_f64;
    let mut cluster_pitches: Vec<f64> = Vec::new();
    let mut cluster_confs: Vec<f64> = Vec::new();
    let mut last_time = 0.0_f64;

    let flush = |start: f64,
                 end: f64,
                 pitches: &mut Vec<f64>,
                 confs: &mut Vec<f64>,
                 out: &mut Vec<NoteEvent>| {
        if pitches.is_empty() {
            return;
        }
        let dur = (end - start).max(hop_s);
        if dur >= min_dur_s {
            pitches.sort_by(|a, b| a.total_cmp(b));
            let med = pitches[pitches.len() / 2];
            let midi_i = (med.round() as i32 + midi_transpose).clamp(24, 108);
            let avg_c = confs.iter().sum::<f64>() / confs.len() as f64;
            out.push(NoteEvent {
                start_s: start,
                dur_s: dur,
                midi: midi_i as u8,
                confidence: avg_c,
            });
        }
        pitches.clear();
        confs.clear();
    };

    for f in frames {
        match f.midi {
            None => {
                if !cluster_pitches.is_empty() && (f.time_s - last_time) > 0.03 {
                    flush(
                        cluster_start,
                        last_time + hop_s,
                        &mut cluster_pitches,
                        &mut cluster_confs,
                        &mut raw,
                    );
                }
            }
            Some(m) => {
                if cluster_pitches.is_empty() {
                    cluster_start = f.time_s;
                    cluster_pitches.push(m);
                    cluster_confs.push(f.confidence);
                } else {
                    let ref_pitch = cluster_pitches[cluster_pitches.len() / 2];
                    if (m - ref_pitch).abs() <= 0.6 && (f.time_s - last_time) <= 0.04 {
                        cluster_pitches.push(m);
                        cluster_confs.push(f.confidence);
                    } else {
                        flush(
                            cluster_start,
                            last_time + hop_s,
                            &mut cluster_pitches,
                            &mut cluster_confs,
                            &mut raw,
                        );
                        cluster_start = f.time_s;
                        cluster_pitches.push(m);
                        cluster_confs.push(f.confidence);
                    }
                }
                last_time = f.time_s;
            }
        }
    }
    flush(
        cluster_start,
        last_time + hop_s,
        &mut cluster_pitches,
        &mut cluster_confs,
        &mut raw,
    );

    // Merge consecutive identical-pitch notes separated by <= 35 ms.
    let mut merged: Vec<NoteEvent> = Vec::with_capacity(raw.len());
    for n in raw {
        if let Some(prev) = merged.last_mut() {
            let gap = n.start_s - (prev.start_s + prev.dur_s);
            if prev.midi == n.midi && gap <= 0.035 && gap >= -0.005 {
                let total_d = (n.start_s + n.dur_s) - prev.start_s;
                prev.confidence =
                    (prev.confidence * prev.dur_s + n.confidence * n.dur_s) / total_d.max(1e-6);
                prev.dur_s = total_d;
                continue;
            }
        }
        merged.push(n);
    }
    merged
}

pub fn estimate_bpm(notes: &[NoteEvent]) -> f64 {
    if notes.len() < 4 {
        return 120.0;
    }
    let mut iois = Vec::with_capacity(notes.len());
    for w in notes.windows(2) {
        let d = w[1].start_s - w[0].start_s;
        if (0.12..=2.5).contains(&d) {
            iois.push(d);
        }
    }
    if iois.len() < 3 {
        return 120.0;
    }

    let mut best_bpm = 120.0_f64;
    let mut best_score = -1.0_f64;
    for bpm_i in 65..=175 {
        let bpm = bpm_i as f64;
        let beat_s = 60.0 / bpm;
        let mut score = 0.0_f64;
        for &d in &iois {
            // Check proximity to common note subdivisions: 1/4, 1/2, 1, 1.5, 2, 3, 4 beats.
            let ratio = d / beat_s;
            let targets = [0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0];
            let mut best_err = f64::INFINITY;
            for &t in &targets {
                let err = ((ratio - t) / t).abs();
                if err < best_err {
                    best_err = err;
                }
            }
            if best_err < 0.12 {
                score += 1.0 - (best_err / 0.12);
            }
        }
        // Gentle prior toward 90..135 BPM to reduce octave-tempo ambiguity.
        let prior = 1.0 - ((bpm - 112.0).abs() / 180.0).min(0.25);
        let weighted = score * prior;
        if weighted > best_score {
            best_score = weighted;
            best_bpm = bpm;
        }
    }
    best_bpm
}

fn pearson_corr(x: &[f64; 12], y: &[f64; 12]) -> f64 {
    let mx = x.iter().sum::<f64>() / 12.0;
    let my = y.iter().sum::<f64>() / 12.0;
    let mut num = 0.0;
    let mut dx2 = 0.0;
    let mut dy2 = 0.0;
    for i in 0..12 {
        let dx = x[i] - mx;
        let dy = y[i] - my;
        num += dx * dy;
        dx2 += dx * dx;
        dy2 += dy * dy;
    }
    let den = (dx2 * dy2).sqrt();
    if den > 1e-12 { num / den } else { 0.0 }
}

pub fn estimate_key(notes: &[NoteEvent]) -> (KeySignature, f64) {
    if notes.is_empty() {
        return (build_key_signature(0, false), 0.0);
    }
    let mut hist = [0.0_f64; 12];
    for n in notes {
        hist[(n.midi % 12) as usize] += n.dur_s.max(0.01);
    }
    let mut best = (0u8, false, -2.0_f64);
    for tonic in 0..12usize {
        let mut rotated = [0.0_f64; 12];
        for i in 0..12 {
            rotated[i] = hist[(tonic + i) % 12];
        }
        let r_maj = pearson_corr(&rotated, &KK_MAJOR);
        if r_maj > best.2 {
            best = (tonic as u8, false, r_maj);
        }
        let r_min = pearson_corr(&rotated, &KK_MINOR);
        if r_min > best.2 {
            best = (tonic as u8, true, r_min);
        }
    }
    (build_key_signature(best.0, best.1), best.2)
}

pub fn analyze_audio(
    mono_samples: &[f32],
    sample_rate: u32,
    bpm_override: f64,
    key_override: Option<KeySignature>,
    min_note_ms: f64,
    voicing_threshold: f32,
    midi_transpose: i32,
) -> Result<AudioAnalysis, String> {
    if mono_samples.is_empty() {
        return Err("Input audio is empty.".into());
    }
    if sample_rate == 0 {
        return Err("Sample rate must be greater than zero.".into());
    }

    let duration_s = mono_samples.len() as f64 / sample_rate as f64;
    let y = resample_linear(mono_samples, sample_rate, INTERNAL_SR);
    if y.len() < WIN_SIZE {
        return Err("Input audio is too short to analyze (need at least ~64 ms).".into());
    }

    let mut max_rms = 0.0_f32;
    let mut pos = 0;
    while pos + WIN_SIZE <= y.len() {
        let slice = &y[pos..pos + WIN_SIZE];
        let rms = (slice.iter().map(|s| s * s).sum::<f32>() / WIN_SIZE as f32).sqrt();
        if rms > max_rms {
            max_rms = rms;
        }
        pos += HOP_SIZE;
    }
    let rms_gate = (max_rms * 0.08).max(1e-4);
    let yin_thresh = voicing_threshold.clamp(0.05, 0.5);

    let mut frames = Vec::new();
    let mut voiced_count = 0usize;
    pos = 0;
    while pos + WIN_SIZE <= y.len() {
        let slice = &y[pos..pos + WIN_SIZE];
        let rms = (slice.iter().map(|s| s * s).sum::<f32>() / WIN_SIZE as f32).sqrt();
        let time_s = pos as f64 / INTERNAL_SR as f64;
        if rms < rms_gate {
            frames.push(Frame {
                time_s,
                midi: None,
                confidence: 0.0,
            });
        } else if let Some((hz, conf)) = yin_pitch(slice, INTERNAL_SR as f32, yin_thresh) {
            voiced_count += 1;
            frames.push(Frame {
                time_s,
                midi: Some(hz_to_midi(hz)),
                confidence: conf,
            });
        } else {
            frames.push(Frame {
                time_s,
                midi: None,
                confidence: 0.0,
            });
        }
        pos += HOP_SIZE;
    }

    median_filter(&mut frames, 2);
    let notes = segment_notes(&frames, min_note_ms, midi_transpose);
    let bpm = if bpm_override > 0.0 {
        bpm_override.clamp(40.0, 240.0)
    } else {
        estimate_bpm(&notes)
    };
    let (detected_key, key_corr) = estimate_key(&notes);
    let key = key_override.unwrap_or(detected_key);
    let voiced_ratio = if frames.is_empty() {
        0.0
    } else {
        voiced_count as f64 / frames.len() as f64
    };
    let avg_confidence = if notes.is_empty() {
        0.0
    } else {
        notes.iter().map(|n| n.confidence).sum::<f64>() / notes.len() as f64
    };

    Ok(AudioAnalysis {
        notes,
        bpm,
        key,
        key_correlation: key_corr,
        duration_s,
        voiced_ratio,
        avg_confidence,
        sample_rate_in: sample_rate,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f32::consts::TAU;

    fn sine_melody(notes: &[(u8, f32)], sr: u32) -> Vec<f32> {
        let mut out = Vec::new();
        for &(midi, dur_s) in notes {
            let hz = 440.0_f32 * 2.0_f32.powf((midi as f32 - 69.0) / 12.0);
            let n = (dur_s * sr as f32) as usize;
            for i in 0..n {
                let t = i as f32 / sr as f32;
                let env = (i as f32 / 120.0).min(1.0).min(((n - i) as f32 / 120.0).min(1.0));
                out.push(0.5 * env * (TAU * hz * t).sin());
            }
            // brief gap
            out.extend(std::iter::repeat(0.0).take((0.06 * sr as f32) as usize));
        }
        out
    }

    #[test]
    fn detects_c_major_scale_pitches_and_key() {
        let seq = [
            (60, 0.45), (62, 0.45), (64, 0.45), (65, 0.45),
            (67, 0.45), (69, 0.45), (71, 0.45), (72, 0.65),
        ];
        let audio = sine_melody(&seq, 44_100);
        let res = analyze_audio(&audio, 44_100, 0.0, None, 80.0, 0.15, 0).unwrap();
        let pitches: Vec<u8> = res.notes.iter().map(|n| n.midi).collect();
        assert_eq!(pitches, vec![60, 62, 64, 65, 67, 69, 71, 72]);
        assert_eq!(res.key.name, "C");
        assert!(res.avg_confidence > 0.9);
    }
}
