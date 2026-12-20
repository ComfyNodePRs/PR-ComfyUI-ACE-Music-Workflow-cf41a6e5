//! Core Rust library for ComfyUI ACE Music Studio.
//! Exposes DSP audio-to-ABC, MIDI-to-ABC, score analysis, and lyric-to-melody matching via PyO3.

pub mod abc;
pub mod align;
pub mod audio;
pub mod compare;
pub mod lyrics;
pub mod midi;
pub mod report;
pub mod types;

#[cfg(feature = "python")]
mod py_bindings {
    use pyo3::exceptions::PyValueError;
    use pyo3::prelude::*;

    use crate::abc::notes_to_abc_and_plan;
    use crate::align::align_score_to_lyrics as align_score_core;
    use crate::audio::{analyze_audio, estimate_bpm, estimate_key};
    use crate::compare::compare_scores as compare_scores_core;
    use crate::lyrics::match_lyrics_to_score as match_lyrics_core;
    use crate::midi::parse_midi_file;
    use crate::report::{
        audio_extraction_report, midi_extraction_report, notes_to_json, score_structure_report,
    };
    use crate::types::parse_key_name;

    #[pyfunction]
    #[pyo3(signature = (samples, sample_rate, bpm_override=0.0, key_override="auto", quantize_denom=16, min_note_ms=80.0, voicing_threshold=0.15, midi_transpose=0, title="Extracted Melody", section_names="verse,chorus,verse,chorus"))]
    fn audio_to_score(
        samples: Vec<f32>,
        sample_rate: u32,
        bpm_override: f64,
        key_override: &str,
        quantize_denom: u32,
        min_note_ms: f64,
        voicing_threshold: f32,
        midi_transpose: i32,
        title: &str,
        section_names: &str,
    ) -> PyResult<(String, String, f64, String, String)> {
        let key_opt = parse_key_name(key_override);
        let analysis = analyze_audio(
            &samples,
            sample_rate,
            bpm_override,
            key_opt,
            min_note_ms,
            voicing_threshold,
            midi_transpose,
        )
        .map_err(PyValueError::new_err)?;
        let (abc, plan, secs) = notes_to_abc_and_plan(
            &analysis.notes,
            analysis.bpm,
            4,
            4,
            &analysis.key,
            quantize_denom,
            title,
            section_names,
        );
        let rep = audio_extraction_report(&analysis, quantize_denom, secs);
        let json = notes_to_json(&analysis.notes);
        Ok((abc, plan, secs, rep, json))
    }

    #[pyfunction]
    #[pyo3(signature = (path, quantize_denom=16, bpm_override=0.0, key_override="auto", midi_transpose=0, title="MIDI Melody", section_names="verse,chorus,verse,chorus"))]
    fn midi_file_to_score(
        path: &str,
        quantize_denom: u32,
        bpm_override: f64,
        key_override: &str,
        midi_transpose: i32,
        title: &str,
        section_names: &str,
    ) -> PyResult<(String, String, f64, String, String)> {
        let parsed = parse_midi_file(path, midi_transpose).map_err(PyValueError::new_err)?;
        let bpm = if bpm_override > 0.0 {
            bpm_override
        } else {
            parsed.bpm.unwrap_or_else(|| estimate_bpm(&parsed.notes))
        };
        let key = parse_key_name(key_override)
            .or(parsed.key)
            .unwrap_or_else(|| estimate_key(&parsed.notes).0);
        let meter = parsed.meter.unwrap_or((4, 4));
        let (abc, plan, secs) = notes_to_abc_and_plan(
            &parsed.notes,
            bpm,
            meter.0,
            meter.1,
            &key,
            quantize_denom,
            title,
            section_names,
        );
        let rep = midi_extraction_report(
            path,
            &parsed.track_names,
            parsed.notes.len(),
            bpm,
            meter,
            &key.plan_name,
            quantize_denom,
            secs,
        );
        let json = notes_to_json(&parsed.notes);
        Ok((abc, plan, secs, rep, json))
    }

    #[pyfunction]
    #[pyo3(signature = (abc, plan=""))]
    fn analyze_score(abc: &str, plan: &str) -> String {
        score_structure_report(abc, plan)
    }

    #[pyfunction]
    #[pyo3(signature = (abc, lyrics, max_syllable_diff=0, allow_melisma=true))]
    fn match_lyrics_to_score(
        abc: &str,
        lyrics: &str,
        max_syllable_diff: i32,
        allow_melisma: bool,
    ) -> (String, String, f64, bool, String) {
        let res = match_lyrics_core(abc, lyrics, max_syllable_diff, allow_melisma);
        (
            res.report,
            res.annotated_lyrics,
            res.fit_score,
            res.passed,
            res.llm_rewrite_prompt,
        )
    }

    #[pyfunction]
    #[pyo3(signature = (abc, lyrics, plan="", adjust_mode="split_and_merge", allow_melisma=true, max_melisma_per_phrase=1))]
    fn align_score_to_lyrics(
        abc: &str,
        lyrics: &str,
        plan: &str,
        adjust_mode: &str,
        allow_melisma: bool,
        max_melisma_per_phrase: i32,
    ) -> (String, String, String, f64, f64, String) {
        let res = align_score_core(abc, lyrics, plan, adjust_mode, allow_melisma, max_melisma_per_phrase);
        (
            res.aligned_abc,
            res.annotated_lyrics,
            res.report,
            res.fit_before,
            res.fit_after,
            res.updated_plan,
        )
    }

    #[pyfunction]
    fn compare_scores(sample_abc: &str, generated_abc: &str) -> (String, f64, bool, i32) {
        let res = compare_scores_core(sample_abc, generated_abc);
        (
            res.report,
            res.fidelity_score,
            res.passed,
            res.best_shift_semitones,
        )
    }

    #[pymodule]
    fn _ace_music_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_function(wrap_pyfunction!(audio_to_score, m)?)?;
        m.add_function(wrap_pyfunction!(midi_file_to_score, m)?)?;
        m.add_function(wrap_pyfunction!(analyze_score, m)?)?;
        m.add_function(wrap_pyfunction!(match_lyrics_to_score, m)?)?;
        m.add_function(wrap_pyfunction!(align_score_to_lyrics, m)?)?;
        m.add_function(wrap_pyfunction!(compare_scores, m)?)?;
        Ok(())
    }
}
