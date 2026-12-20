/// Align and adapt an ABC vocal score (L:1/32) so phrase note counts fit user lyrics cleanly
/// while preserving melody contour, bar boundaries, and exact rhythmic duration.

use std::collections::HashMap;

use crate::abc::{abc_pitch_token, extract_phrases, format_units, key_signature_accidentals, parse_abc};
use crate::lyrics::{dp_align_lines_to_phrases, match_lyrics_to_score, parse_lyric_sections};
use crate::types::{Phrase, Syllable};

#[derive(Debug, Clone)]
pub struct AlignResult {
    pub aligned_abc: String,
    pub annotated_lyrics: String,
    pub report: String,
    pub fit_before: f64,
    pub fit_after: f64,
    pub updated_plan: String,
}

#[derive(Debug, Clone)]
struct UNote {
    start_u: i64,
    dur_u: i64,
    midi: u8,
    section_idx: usize,
    lyric: Option<String>, // Syllable token to place in `w:` line
}

fn split_notes_to_fit(notes: &mut Vec<UNote>, target: usize) -> usize {
    let mut splits = 0usize;
    while notes.len() < target {
        // Prefer splitting longest note with duration >= 2 units (`1/16` note minimum after split).
        let Some((idx, _)) = notes
            .iter()
            .enumerate()
            .filter(|(_, n)| n.dur_u >= 2)
            .max_by_key(|(i, n)| (n.dur_u, -(*i as isize)))
        else {
            // All notes are already at 1/32 unit: expand the phrase slightly to keep every syllable
            // on its own note (stretching note start/dur proportionally on the L:1/32 grid).
            if notes.is_empty() {
                break;
            }
            let base_start = notes[0].start_u;
            let mut cursor = base_start;
            for n in notes.iter_mut() {
                n.start_u = cursor;
                n.dur_u = (n.dur_u * 2).max(2);
                cursor += n.dur_u;
            }
            continue;
        };
        let half = notes[idx].dur_u / 2;
        let rem = notes[idx].dur_u - half;
        let second = UNote {
            start_u: notes[idx].start_u + half,
            dur_u: rem,
            midi: notes[idx].midi,
            section_idx: notes[idx].section_idx,
            lyric: None,
        };
        notes[idx].dur_u = half;
        notes.insert(idx + 1, second);
        splits += 1;
    }
    splits
}

fn merge_notes_to_fit(notes: &mut Vec<UNote>, target: usize) -> usize {
    let mut merges = 0usize;
    let target = target.max(1);
    while notes.len() > target {
        // First merge adjacent same-pitch notes (kills pitch-tracker stutter cleanly without losing melody).
        let same_pitch_idx = (0..notes.len() - 1)
            .filter(|&i| notes[i].midi == notes[i + 1].midi)
            .min_by_key(|&i| notes[i].dur_u + notes[i + 1].dur_u);
        let idx = if let Some(i) = same_pitch_idx {
            i
        } else {
            // Otherwise merge the shortest pair, keeping the longer note's pitch to preserve contour.
            (0..notes.len() - 1)
                .min_by_key(|&i| notes[i].dur_u.min(notes[i + 1].dur_u))
                .unwrap_or(0)
        };
        let keep_midi = if notes[idx].midi == notes[idx + 1].midi || notes[idx].dur_u >= notes[idx + 1].dur_u {
            notes[idx].midi
        } else {
            notes[idx + 1].midi
        };
        let end = notes[idx + 1].start_u + notes[idx + 1].dur_u;
        notes[idx].dur_u = (end - notes[idx].start_u).max(1);
        notes[idx].midi = keep_midi;
        notes.remove(idx + 1);
        merges += 1;
    }
    merges
}

/// Assign lyric syllables to notes in a segment, placing melisma continuations (`_`) on long vowels.
fn assign_syllables_to_notes(notes: &mut [UNote], syls: &[&Syllable]) {
    let n = notes.len();
    let s = syls.len();
    if n == 0 || s == 0 {
        return;
    }
    if n <= s {
        for (i, note) in notes.iter_mut().enumerate() {
            note.lyric = syls.get(i).map(|sy| sy.text.clone());
        }
        return;
    }
    // Distribute `extra = n - s` melisma slots onto highest-weight / stressed syllables (last syllable fallback).
    let extra = n - s;
    let mut spans = vec![1usize; s];
    let mut order: Vec<usize> = (0..s).collect();
    order.sort_by_key(|&i| {
        let is_last = usize::from(i + 1 == s);
        (
            std::cmp::Reverse(syls[i].weight),
            std::cmp::Reverse(usize::from(syls[i].stressed)),
            std::cmp::Reverse(is_last),
            i,
        )
    });
    for k in 0..extra {
        let slot = order[k % s];
        spans[slot] += 1;
    }
    let mut cursor = 0usize;
    for (i, sy) in syls.iter().enumerate() {
        if cursor >= n {
            break;
        }
        notes[cursor].lyric = Some(sy.text.clone());
        for off in 1..spans[i] {
            if cursor + off < n {
                notes[cursor + off].lyric = Some("_".to_string());
            }
        }
        cursor += spans[i];
    }
}

fn update_plan_duration(plan: &str, bpm: u32, key_plan_name: &str, meter_num: u32, meter_den: u32, secs: f64) -> String {
    let dur_line = format!("duration: {}", secs.ceil().max(1.0) as u64);
    if plan.trim().is_empty() {
        return format!(
            "bpm: {bpm}\nkeyscale: {key_plan_name}\n{dur_line}\ntimesignature: {meter_num}/{meter_den}\n"
        );
    }
    let mut found = false;
    let mut lines: Vec<String> = plan
        .lines()
        .map(|l| {
            if l.trim_start().starts_with("duration:") {
                found = true;
                dur_line.clone()
            } else {
                l.to_string()
            }
        })
        .collect();
    if !found {
        lines.push(dur_line);
    }
    let mut out = lines.join("\n");
    out.push('\n');
    out
}

/// Align and rewrite an ABC score to fit `lyrics` phrase-by-phrase while preserving melody contour.
pub fn align_score_to_lyrics(
    abc: &str,
    lyrics: &str,
    plan: &str,
    adjust_mode: &str,
    allow_melisma: bool,
    max_melisma_per_phrase: i32,
) -> AlignResult {
    let before = match_lyrics_to_score(abc, lyrics, 0, allow_melisma);
    let score = parse_abc(abc);
    let phrases = extract_phrases(&score, 0.5);
    let lyric_secs = parse_lyric_sections(lyrics);
    let mode = adjust_mode.trim().to_ascii_lowercase();

    if score.vocal_notes.is_empty() || lyric_secs.is_empty() || mode == "report_only" {
        let secs = score.total_seconds().max(1.0);
        return AlignResult {
            aligned_abc: abc.to_string(),
            annotated_lyrics: before.annotated_lyrics,
            report: before.report,
            fit_before: before.fit_score,
            fit_after: before.fit_score,
            updated_plan: update_plan_duration(
                plan,
                score.bpm.round().clamp(40.0, 240.0) as u32,
                &score.key.plan_name,
                score.meter_num,
                score.meter_den,
                secs,
            ),
        };
    }

    let can_split = matches!(mode.as_str(), "split_and_merge" | "split_only" | "");
    let can_merge = matches!(mode.as_str(), "split_and_merge" | "merge_only" | "");
    let melisma_cap = if allow_melisma { max_melisma_per_phrase.max(0) as usize } else { 0 };

    // Group phrases by section_idx.
    let mut sec_groups: Vec<(String, Vec<&Phrase>)> = Vec::new();
    for p in &phrases {
        if sec_groups
            .last()
            .and_then(|(_, v)| v.first())
            .map(|fp| fp.section_idx == p.section_idx)
            .unwrap_or(false)
        {
            sec_groups.last_mut().unwrap().1.push(p);
        } else {
            sec_groups.push((p.section_name.clone(), vec![p]));
        }
    }

    let unit_q = 4.0 / 32.0; // L:1/32 output grid
    let bar_units = (score.bar_q() / unit_q).round().max(1.0) as i64;
    let bpm_clean = score.bpm.round().clamp(40.0, 240.0) as u32;
    let title = if score.title.trim().is_empty() {
        "Aligned Melody"
    } else {
        score.title.trim()
    };

    let mut adjusted_notes: Vec<UNote> = Vec::new();
    let mut total_splits = 0usize;
    let mut total_merges = 0usize;
    let mut shift_u = 0i64;
    let mut sec_labels: Vec<(usize, String)> = Vec::new();
    let mut change_lines: Vec<String> = Vec::new();

    for (s_idx, (sname, sphrases)) in sec_groups.iter().enumerate() {
        let out_sec_name = lyric_secs
            .get(s_idx)
            .map(|ls| ls.name.clone())
            .unwrap_or_else(|| sname.clone());
        sec_labels.push((s_idx, out_sec_name.clone()));

        if let Some(lsec) = lyric_secs.get(s_idx) {
            let segs = dp_align_lines_to_phrases(&lsec.lines, sphrases);
            let mut matched_phrase_end = 0usize;
            for (li0, li1, pj0, pj1) in segs {
                matched_phrase_end = matched_phrase_end.max(pj1);
                let syls: Vec<&Syllable> = lsec.lines[li0..li1]
                    .iter()
                    .flat_map(|l| l.syllables.iter())
                    .collect();
                let mut seg_notes: Vec<UNote> = Vec::new();
                for ph in &sphrases[pj0..pj1] {
                    for sn in &ph.notes {
                        let su = (sn.start_q / unit_q).round().max(0.0) as i64 + shift_u;
                        let du = (sn.dur_q / unit_q).round().max(1.0) as i64;
                        seg_notes.push(UNote {
                            start_u: su,
                            dur_u: du,
                            midi: sn.midi,
                            section_idx: s_idx,
                            lyric: None,
                        });
                    }
                }
                // Make segment monophonic and strictly non-overlapping on integer L:1/32 grid.
                seg_notes.sort_by_key(|n| n.start_u);
                for k in 0..seg_notes.len().saturating_sub(1) {
                    let next_s = seg_notes[k + 1].start_u;
                    if seg_notes[k].start_u + seg_notes[k].dur_u > next_s {
                        let new_d = next_s - seg_notes[k].start_u;
                        seg_notes[k].dur_u = new_d.max(1);
                        if seg_notes[k].start_u + seg_notes[k].dur_u > next_s {
                            seg_notes[k + 1].start_u = seg_notes[k].start_u + seg_notes[k].dur_u;
                        }
                    }
                }
                let orig_end_u = seg_notes
                    .iter()
                    .map(|n| n.start_u + n.dur_u)
                    .max()
                    .unwrap_or(0);
                let before_n = seg_notes.len();
                let s_cnt = syls.len();
                let mut sp = 0usize;
                let mut mg = 0usize;
                if s_cnt > seg_notes.len() && can_split {
                    sp = split_notes_to_fit(&mut seg_notes, s_cnt);
                    total_splits += sp;
                } else if seg_notes.len() > s_cnt + melisma_cap && can_merge {
                    mg = merge_notes_to_fit(&mut seg_notes, s_cnt + melisma_cap);
                    total_merges += mg;
                }
                let new_end_u = seg_notes
                    .iter()
                    .map(|n| n.start_u + n.dur_u)
                    .max()
                    .unwrap_or(orig_end_u);
                if new_end_u > orig_end_u {
                    shift_u += new_end_u - orig_end_u;
                }
                assign_syllables_to_notes(&mut seg_notes, &syls);
                if sp > 0 || mg > 0 {
                    let line_preview = lsec.lines[li0..li1]
                        .iter()
                        .map(|l| l.text.as_str())
                        .collect::<Vec<_>>()
                        .join(" / ");
                    change_lines.push(format!(
                        "  [{out_sec_name}] {before_n}n → {}n ({s_cnt} syl, +{sp} split / -{mg} merge) — \"{line_preview}\"",
                        seg_notes.len()
                    ));
                }
                adjusted_notes.extend(seg_notes);
            }
            // Keep any trailing unmatched musical phrases intact as instrumental tail.
            for ph in &sphrases[matched_phrase_end..] {
                for sn in &ph.notes {
                    adjusted_notes.push(UNote {
                        start_u: (sn.start_q / unit_q).round().max(0.0) as i64 + shift_u,
                        dur_u: (sn.dur_q / unit_q).round().max(1.0) as i64,
                        midi: sn.midi,
                        section_idx: s_idx,
                        lyric: None,
                    });
                }
            }
        } else {
            for ph in sphrases {
                for sn in &ph.notes {
                    adjusted_notes.push(UNote {
                        start_u: (sn.start_q / unit_q).round().max(0.0) as i64 + shift_u,
                        dur_u: (sn.dur_q / unit_q).round().max(1.0) as i64,
                        midi: sn.midi,
                        section_idx: s_idx,
                        lyric: None,
                    });
                }
            }
        }
    }

    adjusted_notes.sort_by_key(|n| n.start_u);
    let key_acc = key_signature_accidentals(&score.key);
    let mut bar_acc: HashMap<(char, i32), i32> = HashMap::new();

    let mut out = format!(
        "X:1\nT:{title}\nM:{}/{}\nL:1/32\nQ:1/4={bpm_clean}\nK:{}\nV:Vocal\n",
        score.meter_num, score.meter_den, score.key.name
    );

    let mut cur_u = 0i64;
    let mut bar_pos = 0i64;
    let mut bars_in_line = 0usize;
    let mut cur_sec: Option<usize> = None;
    let mut line_words: Vec<String> = Vec::new();

    let flush_line = |out: &mut String, bars_in_line: &mut usize, line_words: &mut Vec<String>| {
        if !out.ends_with('\n') {
            out.push('\n');
        }
        if !line_words.is_empty() {
            out.push_str("w: ");
            out.push_str(&line_words.join(" "));
            out.push('\n');
            line_words.clear();
        }
        *bars_in_line = 0;
    };

    let emit_rest = |out: &mut String,
                         cur_u: &mut i64,
                         bar_pos: &mut i64,
                         bars_in_line: &mut usize,
                         bar_acc: &mut HashMap<(char, i32), i32>,
                         line_words: &mut Vec<String>,
                         mut rem: i64| {
        while rem > 0 {
            let room = bar_units - *bar_pos;
            let chunk = rem.min(room);
            out.push_str(&format!("z{} ", format_units(chunk)));
            *cur_u += chunk;
            *bar_pos += chunk;
            rem -= chunk;
            if *bar_pos >= bar_units {
                out.push_str("| ");
                *bar_pos = 0;
                *bars_in_line += 1;
                bar_acc.clear();
                if *bars_in_line >= 4 {
                    flush_line(out, bars_in_line, line_words);
                }
            }
        }
    };

    for n in &adjusted_notes {
        if cur_sec != Some(n.section_idx) {
            if cur_sec.is_some() {
                flush_line(&mut out, &mut bars_in_line, &mut line_words);
            }
            let sname = sec_labels
                .iter()
                .find(|(idx, _)| *idx == n.section_idx)
                .map(|(_, s)| s.as_str())
                .unwrap_or("section");
            out.push_str(&format!("% {sname}\n"));
            cur_sec = Some(n.section_idx);
        }
        if n.start_u > cur_u {
            let gap = n.start_u - cur_u;
            emit_rest(
                &mut out,
                &mut cur_u,
                &mut bar_pos,
                &mut bars_in_line,
                &mut bar_acc,
                &mut line_words,
                gap,
            );
        }
        let mut rem = n.dur_u.max(1);
        let mut emitted_word = false;
        while rem > 0 {
            let room = bar_units - bar_pos;
            let chunk = rem.min(room);
            let tok = abc_pitch_token(n.midi, &score.key, &key_acc, &mut bar_acc);
            let tie = if rem > chunk { "-" } else { "" };
            out.push_str(&format!("{tok}{}{tie} ", format_units(chunk)));
            if !emitted_word {
                if let Some(w) = &n.lyric {
                    line_words.push(w.clone());
                }
                emitted_word = true;
            }
            cur_u += chunk;
            bar_pos += chunk;
            rem -= chunk;
            if bar_pos >= bar_units {
                out.push_str("| ");
                bar_pos = 0;
                bars_in_line += 1;
                bar_acc.clear();
                if bars_in_line >= 4 {
                    flush_line(&mut out, &mut bars_in_line, &mut line_words);
                }
            }
        }
    }

    if bar_pos > 0 {
        let pad = bar_units - bar_pos;
        out.push_str(&format!("z{} |\n", format_units(pad)));
        cur_u += pad;
    } else if !out.ends_with('\n') {
        out.push('\n');
    }
    if !line_words.is_empty() {
        out.push_str("w: ");
        out.push_str(&line_words.join(" "));
        out.push('\n');
    }

    let total_secs = cur_u as f64 * unit_q * (60.0 / bpm_clean as f64);
    let after = match_lyrics_to_score(&out, lyrics, 0, allow_melisma);
    let updated_plan = update_plan_duration(
        plan,
        bpm_clean,
        &score.key.plan_name,
        score.meter_num,
        score.meter_den,
        total_secs,
    );

    let mut report = Vec::new();
    report.push(format!(
        "Score Alignment Complete (mode={mode}, melisma_cap={melisma_cap})"
    ));
    report.push(format!(
        "- Fit score: {:.1}/100 → {:.1}/100 | passed={}",
        before.fit_score, after.fit_score, after.passed
    ));
    report.push(format!(
        "- Adjustments: {total_splits} note split(s), {total_merges} note merge(s) | notes: {} → {}",
        score.vocal_notes.len(),
        adjusted_notes.len()
    ));
    if !change_lines.is_empty() {
        report.push("\nAdjusted phrases:".to_string());
        report.extend(change_lines);
    }
    report.push("\nPost-alignment check:\n".to_string() + &after.report);

    AlignResult {
        aligned_abc: out,
        annotated_lyrics: after.annotated_lyrics,
        report: report.join("\n"),
        fit_before: before.fit_score,
        fit_after: after.fit_score,
        updated_plan,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splits_long_notes_for_longer_lyrics_and_preserves_bars() {
        let abc = "X:1\nT:T\nM:4/4\nL:1/32\nQ:1/4=120\nK:C\nV:Vocal\n% verse\nC8 D8 E8 F8 |\n";
        let lyrics = "[Verse]\nWe are dancing in the kitchen now\n"; // 9 syllables vs 4 notes
        let res = align_score_to_lyrics(abc, lyrics, "", "split_and_merge", false, 0);
        assert!(res.fit_after >= res.fit_before);
        assert!(res.fit_after >= 90.0, "report:\n{}", res.report);
        assert!(res.aligned_abc.contains("w: "));
        let parsed = parse_abc(&res.aligned_abc);
        assert_eq!(parsed.vocal_notes.len(), 9);
    }

    #[test]
    fn expands_minimum_unit_notes_when_lyrics_exceed_capacity() {
        let abc = "X:1\nT:T\nM:4/4\nL:1/32\nQ:1/4=120\nK:C\nV:Vocal\n% verse\nC1 D1 E1 F1 z28 |\n";
        let lyrics = "[Verse]\nBaṇṭu sēva nāku nīyavayya\n"; // 10 syllables vs 4 1/32 notes
        let res = align_score_to_lyrics(abc, lyrics, "", "split_and_merge", false, 0);
        let parsed = parse_abc(&res.aligned_abc);
        assert_eq!(parsed.vocal_notes.len(), 10);
        assert!(res.fit_after >= 90.0, "report:\n{}", res.report);
    }

    #[test]
    fn merges_short_notes_for_shorter_lyrics() {
        let abc = "X:1\nT:T\nM:4/4\nL:1/32\nQ:1/4=120\nK:C\nV:Vocal\n% verse\nC4 C4 D4 D4 E4 F4 G4 A4 |\n";
        let lyrics = "[Verse]\nBaṇṭu sēva\n"; // 4 syllables vs 8 notes
        let res = align_score_to_lyrics(abc, lyrics, "", "split_and_merge", false, 0);
        let parsed = parse_abc(&res.aligned_abc);
        assert_eq!(parsed.vocal_notes.len(), 4);
        assert!(res.aligned_abc.contains("Baṇ-"));
        assert!(res.fit_after >= 90.0, "report:\n{}", res.report);
    }
}
