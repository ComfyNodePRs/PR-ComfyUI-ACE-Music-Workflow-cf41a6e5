/// Lyric parser, English syllable/stress heuristic, DP phrase-to-line matcher, and mismatch reporter.

use crate::abc::{extract_phrases, parse_abc};
use crate::types::{LyricLine, LyricSection, Phrase, Syllable};

#[derive(Debug, Clone)]
pub struct MatchResult {
    pub report: String,
    pub annotated_lyrics: String,
    pub fit_score: f64,
    pub passed: bool,
    pub llm_rewrite_prompt: String,
}

fn is_vowel(c: char) -> bool {
    matches!(c.to_ascii_lowercase(), 'a' | 'e' | 'i' | 'o' | 'u' | 'y')
}

fn is_function_word(w: &str) -> bool {
    matches!(
        w,
        "a" | "an" | "the" | "to" | "of" | "in" | "on" | "at" | "by" | "for" | "with"
            | "and" | "or" | "but" | "so" | "if" | "as" | "is" | "am" | "are" | "was"
            | "were" | "be" | "been" | "my" | "your" | "our" | "her" | "his" | "its"
            | "their" | "i" | "we" | "he" | "she" | "it" | "me" | "us" | "him" | "them"
    )
}

/// Exception table for common lyric words where regex vowel grouping frequently misses.
fn known_syllables(w: &str) -> Option<(&'static [&'static str], usize)> {
    match w {
        "every" => Some((&["ev", "ery"], 0)),
        "everyone" => Some((&["ev", "ery", "one"], 0)),
        "everything" => Some((&["ev", "ery", "thing"], 0)),
        "family" => Some((&["fam", "i", "ly"], 0)),
        "fire" => Some((&["fire"], 0)),
        "hour" => Some((&["hour"], 0)),
        "hours" => Some((&["hours"], 0)),
        "love" => Some((&["love"], 0)),
        "lovely" => Some((&["love", "ly"], 0)),
        "music" => Some((&["mu", "sic"], 0)),
        "quiet" => Some((&["qui", "et"], 0)),
        "rhythm" => Some((&["rhy", "thm"], 0)),
        "someone" => Some((&["some", "one"], 0)),
        "somebody" => Some((&["some", "bod", "y"], 0)),
        "tonight" => Some((&["to", "night"], 1)),
        "today" => Some((&["to", "day"], 1)),
        "tomorrow" => Some((&["to", "mor", "row"], 1)),
        "together" => Some((&["to", "geth", "er"], 1)),
        "forever" => Some((&["for", "ev", "er"], 1)),
        "remember" => Some((&["re", "mem", "ber"], 1)),
        "midnight" => Some((&["mid", "night"], 0)),
        "kitchen" => Some((&["kit", "chen"], 0)),
        "dancing" => Some((&["dan", "cing"], 0)),
        "coffee" => Some((&["cof", "fee"], 0)),
        "honey" => Some((&["hon", "ey"], 0)),
        "maybe" => Some((&["may", "be"], 0)),
        "always" => Some((&["al", "ways"], 0)),
        "never" => Some((&["nev", "er"], 0)),
        "again" => Some((&["a", "gain"], 1)),
        "alone" => Some((&["a", "lone"], 1)),
        "away" => Some((&["a", "way"], 1)),
        "because" => Some((&["be", "cause"], 1)),
        "before" => Some((&["be", "fore"], 1)),
        "believe" => Some((&["be", "lieve"], 1)),
        "tired" => Some((&["tired"], 0)),
        "world" => Some((&["world"], 0)),
        "smile" => Some((&["smile"], 0)),
        "home" => Some((&["home"], 0)),
        "you" => Some((&["you"], 0)),
        _ => None,
    }
}

pub fn word_syllables(raw_word: &str) -> Vec<Syllable> {
    let core: String = raw_word
        .chars()
        .filter(|c| c.is_ascii_alphabetic() || *c == '\'')
        .collect();
    if core.is_empty() {
        return Vec::new();
    }
    let low = core.to_ascii_lowercase();
    if let Some((parts, stress_idx)) = known_syllables(&low) {
        return parts
            .iter()
            .enumerate()
            .map(|(i, p)| Syllable {
                text: if i + 1 < parts.len() {
                    format!("{p}-")
                } else {
                    (*p).to_string()
                },
                stressed: i == stress_idx && !is_function_word(&low),
                is_word_start: i == 0,
            })
            .collect();
    }

    let chars: Vec<char> = low.chars().collect();
    let mut groups: Vec<(usize, usize)> = Vec::new();
    let mut i = 0usize;
    while i < chars.len() {
        if is_vowel(chars[i]) && !(i == 0 && chars[i] == 'y' && chars.len() > 1) {
            let start = i;
            while i < chars.len() && is_vowel(chars[i]) {
                i += 1;
            }
            // Split hiatus like "ra-di-o" / "pi-a-no" (not -tion/-sion/-cial).
            let span = &low[start..i];
            let prev = if start > 0 { chars[start - 1] } else { ' ' };
            if span.len() == 2
                && (span == "ia" || span == "io" || span == "ua")
                && !matches!(prev, 't' | 'c' | 's' | 'x')
            {
                groups.push((start, start + 1));
                groups.push((start + 1, i));
            } else {
                groups.push((start, i));
            }
        } else {
            i += 1;
        }
    }

    if groups.len() > 1 {
        let last = *groups.last().unwrap();
        let ends_le = chars.len() >= 3
            && chars[chars.len() - 2] == 'l'
            && chars[chars.len() - 1] == 'e'
            && !is_vowel(chars[chars.len() - 3]);
        if last.0 == chars.len() - 1 && chars.ends_with(&['e']) && !ends_le {
            groups.pop();
        } else if last.1 == chars.len()
            && (low.ends_with("es") || low.ends_with("ed"))
            && !(low.ends_with("ted") || low.ends_with("ded"))
            && !(low.ends_with("ses")
                || low.ends_with("xes")
                || low.ends_with("zes")
                || low.ends_with("ches")
                || low.ends_with("shes")
                || low.ends_with("ces")
                || low.ends_with("ges"))
        {
            groups.pop();
        }
    }

    let count = groups.len().max(1);
    if count == 1 {
        return vec![Syllable {
            text: core,
            stressed: !is_function_word(&low),
            is_word_start: true,
        }];
    }

    // Simple primary stress heuristic for multisyllabic words.
    let stress_idx = if low.starts_with("be")
        || low.starts_with("re")
        || low.starts_with("un")
        || low.starts_with("de")
        || low.starts_with("a") && count == 2
    {
        1.min(count - 1)
    } else if low.ends_with("tion") || low.ends_with("sion") || low.ends_with("ic") {
        count.saturating_sub(2)
    } else {
        0
    };

    let mut cuts = vec![0usize];
    for g in 1..count {
        let prev_end = groups[g - 1].1;
        let next_start = groups[g].0;
        let cons = next_start.saturating_sub(prev_end);
        let mut cut = prev_end + if cons >= 2 { cons - 1 } else { 0 };
        cut = cut.min(core.len());
        cuts.push(cut);
    }
    cuts.push(core.len());

    let mut out = Vec::with_capacity(count);
    for idx in 0..count {
        let a = cuts[idx].min(core.len());
        let b = cuts[idx + 1].min(core.len());
        let slice = if a < b { &core[a..b] } else { "" };
        out.push(Syllable {
            text: if idx + 1 < count {
                format!("{slice}-")
            } else {
                slice.to_string()
            },
            stressed: idx == stress_idx,
            is_word_start: idx == 0,
        });
    }
    out
}

pub fn parse_lyric_sections(text: &str) -> Vec<LyricSection> {
    let mut sections: Vec<LyricSection> = Vec::new();
    let mut cur: Option<LyricSection> = None;

    for raw in text.replace('\r', "").lines() {
        let line = raw.trim();
        if line.is_empty() {
            continue;
        }
        if let Some(inner) = line.strip_prefix('[').and_then(|s| s.strip_suffix(']')) {
            if let Some(prev) = cur.take() {
                if !prev.lines.is_empty() {
                    sections.push(prev);
                }
            }
            let name = inner.split(" - ").next().unwrap_or(inner).trim().to_string();
            cur = Some(LyricSection {
                name,
                lines: Vec::new(),
            });
            continue;
        }
        let mut syllables = Vec::new();
        for w in line.split_whitespace() {
            syllables.extend(word_syllables(w));
        }
        if syllables.is_empty() {
            continue;
        }
        if cur.is_none() {
            cur = Some(LyricSection {
                name: "Verse".to_string(),
                lines: Vec::new(),
            });
        }
        cur.as_mut().unwrap().lines.push(LyricLine {
            text: line.to_string(),
            syllables,
        });
    }
    if let Some(prev) = cur {
        if !prev.lines.is_empty() {
            sections.push(prev);
        }
    }
    sections
}

fn dp_align_lines_to_phrases(
    lines: &[LyricLine],
    phrases: &[&Phrase],
) -> Vec<(usize, usize, usize, usize)> {
    // Returns segments (line_start, line_end, phrase_start, phrase_end).
    let k = lines.len();
    let m = phrases.len();
    if k == 0 || m == 0 {
        return Vec::new();
    }
    let mut syl_prefix = vec![0i32; k + 1];
    for i in 0..k {
        syl_prefix[i + 1] = syl_prefix[i] + lines[i].syllables.len() as i32;
    }
    let mut note_prefix = vec![0i32; m + 1];
    for j in 0..m {
        note_prefix[j + 1] = note_prefix[j] + phrases[j].notes.len() as i32;
    }

    let inf = i32::MAX / 4;
    let mut cost = vec![vec![inf; m + 1]; k + 1];
    let mut from: Vec<Vec<Option<(usize, usize)>>> = vec![vec![None; m + 1]; k + 1];
    cost[0][0] = 0;

    for i in 0..=k {
        for j in 0..=m {
            let cur = cost[i][j];
            if cur >= inf {
                continue;
            }
            if i < k {
                // One lyric line across 1..=(m-j) phrases.
                for j2 in (j + 1)..=m {
                    let s_cnt = syl_prefix[i + 1] - syl_prefix[i];
                    let n_cnt = note_prefix[j2] - note_prefix[j];
                    let c = cur + (s_cnt - n_cnt).abs() + if j2 - j > 1 { 1 } else { 0 };
                    if c < cost[i + 1][j2] {
                        cost[i + 1][j2] = c;
                        from[i + 1][j2] = Some((i, j));
                    }
                }
            }
            if j < m {
                // Several short lines packed onto 1 phrase.
                for i2 in (i + 2)..=k {
                    let s_cnt = syl_prefix[i2] - syl_prefix[i];
                    let n_cnt = note_prefix[j + 1] - note_prefix[j];
                    let c = cur + (s_cnt - n_cnt).abs() + 1;
                    if c < cost[i2][j + 1] {
                        cost[i2][j + 1] = c;
                        from[i2][j + 1] = Some((i, j));
                    }
                }
            }
            if i < k && j == m {
                let c = cur + (syl_prefix[i + 1] - syl_prefix[i]) * 2;
                if c < cost[i + 1][m] {
                    cost[i + 1][m] = c;
                    from[i + 1][m] = Some((i, j));
                }
            }
        }
    }

    let mut segs = Vec::new();
    let (mut ci, mut cj) = (k, m);
    while ci > 0 || cj > 0 {
        if let Some((pi, pj)) = from[ci][cj] {
            segs.push((pi, ci, pj, cj));
            ci = pi;
            cj = pj;
        } else {
            break;
        }
    }
    segs.reverse();
    segs
}

pub fn match_lyrics_to_score(
    abc: &str,
    lyrics: &str,
    max_syllable_diff: i32,
    allow_melisma: bool,
) -> MatchResult {
    let score = parse_abc(abc);
    let phrases = extract_phrases(&score, 0.5);
    let lyric_secs = parse_lyric_sections(lyrics);
    let sec_per_q = score.sec_per_q();

    if score.vocal_notes.is_empty() {
        return MatchResult {
            report: "Score contains no vocal notes to align lyrics against.".into(),
            annotated_lyrics: lyrics.to_string(),
            fit_score: 0.0,
            passed: false,
            llm_rewrite_prompt: String::new(),
        };
    }
    if lyric_secs.is_empty() {
        return MatchResult {
            report: "No lyrics provided — ACE Music will treat this as an instrumental.".into(),
            annotated_lyrics: String::new(),
            fit_score: 100.0,
            passed: true,
            llm_rewrite_prompt: String::new(),
        };
    }

    // Group phrases by section_idx.
    let mut sec_groups: Vec<(String, Vec<&Phrase>)> = Vec::new();
    for p in &phrases {
        if sec_groups.last().map(|(n, _)| n == &p.section_name).unwrap_or(false)
            && sec_groups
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

    let mut report_lines: Vec<String> = Vec::new();
    let mut annotated: Vec<String> = Vec::new();
    let mut rewrite_items: Vec<String> = Vec::new();
    let mut total_penalty = 0.0_f64;
    let mut checked_segments = 0usize;
    let mut issue_count = 0usize;

    report_lines.push(format!(
        "Score: {} vocal notes, {} phrases, {} section(s) | {} BPM, Key: {}",
        score.vocal_notes.len(),
        phrases.len(),
        sec_groups.len(),
        score.bpm.round() as i32,
        score.key.name
    ));

    if lyric_secs.len() != sec_groups.len() {
        issue_count += 1;
        total_penalty += 15.0;
        report_lines.push(format!(
            "[SECTION_COUNT_MISMATCH] Lyrics have {} section(s), score has {} sung section(s).",
            lyric_secs.len(),
            sec_groups.len()
        ));
    }

    let tol = max_syllable_diff.max(0);
    for (s_idx, lsec) in lyric_secs.iter().enumerate() {
        annotated.push(format!("[{}]", lsec.name));
        let Some((sname, sphrases)) = sec_groups.get(s_idx) else {
            issue_count += lsec.lines.len();
            total_penalty += 10.0 * lsec.lines.len() as f64;
            report_lines.push(format!(
                "[UNMATCHED_SECTION] [{}] has no matching musical section in the score.",
                lsec.name
            ));
            for ll in &lsec.lines {
                annotated.push(format!("  {}  [NO SCORE PHRASE | {} syl]", ll.text, ll.syllables.len()));
            }
            continue;
        };

        report_lines.push(format!(
            "\nSection [{}] ↔ score section '% {}' ({} line(s), {} phrase(s))",
            lsec.name,
            sname,
            lsec.lines.len(),
            sphrases.len()
        ));

        let segs = dp_align_lines_to_phrases(&lsec.lines, sphrases);
        for (li0, li1, pj0, pj1) in segs {
            checked_segments += 1;
            let syls: Vec<&Syllable> = lsec.lines[li0..li1]
                .iter()
                .flat_map(|l| l.syllables.iter())
                .collect();
            let notes: Vec<_> = sphrases[pj0..pj1]
                .iter()
                .flat_map(|p| p.notes.iter())
                .collect();
            let line_text = lsec.lines[li0..li1]
                .iter()
                .map(|l| l.text.as_str())
                .collect::<Vec<_>>()
                .join(" / ");

            let s_cnt = syls.len() as i32;
            let n_cnt = notes.len() as i32;
            let diff = s_cnt - n_cnt;
            let dur_s = if let (Some(first), Some(last)) = (notes.first(), notes.last()) {
                ((last.start_q + last.dur_q) - first.start_q) * sec_per_q
            } else {
                0.0
            };
            let syl_per_sec = if dur_s > 0.05 { s_cnt as f64 / dur_s } else { 0.0 };

            let mut flags: Vec<String> = Vec::new();
            if diff > tol {
                issue_count += 1;
                total_penalty += (diff - tol) as f64 * 4.5;
                flags.push(format!("TOO_MANY_SYLLABLES (+{diff})"));
                rewrite_items.push(format!(
                    "- [{}] Rewrite to EXACTLY {n_cnt} syllables (currently {s_cnt}): \"{line_text}\"",
                    lsec.name
                ));
            } else if diff < -tol && !(allow_melisma && diff >= -2) {
                issue_count += 1;
                total_penalty += ((-diff) - tol) as f64 * 2.5;
                flags.push(format!("TOO_FEW_SYLLABLES ({diff})"));
                rewrite_items.push(format!(
                    "- [{}] Expand to EXACTLY {n_cnt} syllables (currently {s_cnt}): \"{line_text}\"",
                    lsec.name
                ));
            }

            if syl_per_sec > 4.2 {
                issue_count += 1;
                total_penalty += 4.0;
                flags.push(format!("DENSE_PHRASE ({syl_per_sec:.1} syl/s)"));
            }

            // Check stressed syllables landing on weak beats while unstressed land on strong beats.
            let mut offbeat_stress = 0usize;
            for (syl, note) in syls.iter().zip(notes.iter()) {
                if !syl.is_word_start && syl.stressed && !note.is_strong_beat {
                    offbeat_stress += 1;
                }
            }
            if offbeat_stress > 0 {
                total_penalty += offbeat_stress as f64 * 1.0;
                flags.push(format!("OFFBEAT_STRESS ({offbeat_stress})"));
            }

            let status = if flags.is_empty() {
                "OK".to_string()
            } else {
                flags.join(", ")
            };
            report_lines.push(format!(
                "  Bar {}: {} syl vs {} note(s) [{status}] — \"{line_text}\"",
                notes.first().map(|n| n.bar).unwrap_or(0),
                s_cnt,
                n_cnt
            ));
            annotated.push(format!("  {line_text}  [{n_cnt}n / {s_cnt}s | {status}]"));
        }
    }

    let fit_score = (100.0 - total_penalty).clamp(0.0, 100.0);
    let passed = issue_count == 0 && checked_segments > 0;
    report_lines.push(format!(
        "\nSummary: fit_score={fit_score:.1}/100, issues={issue_count}, passed={passed}"
    ));

    let llm_rewrite_prompt = if rewrite_items.is_empty() {
        String::new()
    } else {
        format!(
            "Rewrite ONLY the flagged lyric lines below so each matches its target syllable count while keeping the meaning, rhyme feel, and natural speech stress:\n{}\nReturn the full updated lyrics with section tags unchanged.",
            rewrite_items.join("\n")
        )
    };

    MatchResult {
        report: report_lines.join("\n"),
        annotated_lyrics: annotated.join("\n"),
        fit_score: (fit_score * 10.0).round() / 10.0,
        passed,
        llm_rewrite_prompt,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn counts_common_syllables() {
        assert_eq!(word_syllables("dancing").len(), 2);
        assert_eq!(word_syllables("kitchen").len(), 2);
        assert_eq!(word_syllables("tonight").len(), 2);
        assert_eq!(word_syllables("every").len(), 2);
        assert_eq!(word_syllables("home").len(), 1);
    }

    #[test]
    fn flags_syllable_overflow_and_passes_good_fit() {
        let abc = "X:1\nT:T\nM:4/4\nL:1/32\nQ:1/4=120\nK:C\nV:Vocal\n% verse\nC8 D8 E8 F8 | z32 |\n";
        let too_long = "[Verse]\nWe are dancing in the kitchen tonight forever\n";
        let bad = match_lyrics_to_score(abc, too_long, 0, true);
        assert!(!bad.passed);
        assert!(bad.report.contains("TOO_MANY_SYLLABLES"));
        assert!(!bad.llm_rewrite_prompt.is_empty());

        let exact = "[Verse]\nDance right home now\n";
        let good = match_lyrics_to_score(abc, exact, 0, true);
        assert!(good.passed);
        assert!(good.fit_score >= 95.0);
    }
}
