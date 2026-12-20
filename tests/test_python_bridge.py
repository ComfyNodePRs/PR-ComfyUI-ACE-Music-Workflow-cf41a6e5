"""End-to-end tests for the compiled Rust/PyO3 backend and Python ComfyUI node wrappers."""

import math
import os
import struct
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

import _ace_music_core as core  # noqa: E402
from nodes import (  # noqa: E402
    AceStudioAlignScoreToLyrics,
    AceStudioAudioToScore,
    AceStudioCompareScores,
    AceStudioLyricMatcher,
    AceStudioMidiToScore,
    AceStudioSaveAudio,
    AceStudioScoreReport,
)


def make_sine_melody(seq, sr=44100):
    samples = []
    for midi, dur_s in seq:
        hz = 440.0 * (2.0 ** ((midi - 69) / 12.0))
        n = int(dur_s * sr)
        for i in range(n):
            env = min(1.0, i / 120.0, (n - i) / 120.0)
            samples.append(0.5 * env * math.sin(2.0 * math.pi * hz * i / sr))
        samples.extend([0.0] * int(0.06 * sr))
    return samples


def make_test_midi(path):
    track = bytearray()
    track += bytes([0x00, 0xFF, 0x51, 0x03, 0x07, 0xA1, 0x20])  # 120 BPM
    for midi in (60, 64, 67, 72):
        track += bytes([0x00, 0x90, midi, 100])
        track += bytes([0x83, 0x60, 0x80, midi, 0])  # quarter note @ 480 ppq
    track += bytes([0x00, 0xFF, 0x2F, 0x00])
    data = (
        b"MThd"
        + struct.pack(">IHhh", 6, 0, 1, 480)
        + b"MTrk"
        + struct.pack(">I", len(track))
        + bytes(track)
    )
    with open(path, "wb") as f:
        f.write(data)


def main():
    sr = 44100
    seq = [(60, 0.45), (62, 0.45), (64, 0.45), (65, 0.45), (67, 0.45), (69, 0.45), (71, 0.45), (72, 0.65)]
    samples = make_sine_melody(seq, sr)

    a2s = AceStudioAudioToScore()
    abc, plan, secs, report, notes_json = a2s.extract(
        audio={"waveform": samples, "sample_rate": sr},
        bpm_override=120.0,
        key_override="auto",
        quantize_grid="1/16",
        min_note_ms=80.0,
        voicing_threshold=0.15,
        midi_transpose=0,
        title="Scale Check",
        section_names="verse",
    )
    assert "L:1/32" in abc, abc
    assert "keyscale: C major" in plan, plan
    assert "bpm: 120" in plan, plan
    assert "Detected: 8 notes" in report, report
    assert secs > 3.0, secs
    assert '"midi":60' in notes_json and '"midi":72' in notes_json, notes_json

    rep_node = AceStudioScoreReport()
    (struct_rep,) = rep_node.inspect(abc, plan)
    assert "Vocal notes: 8" in struct_rep, struct_rep

    matcher = AceStudioLyricMatcher()
    bad_rep, _, bad_score, bad_ok, rewrite_prompt = matcher.check(
        abc, "[Verse]\nWe are walking down the quiet street tonight forever\n", 0, True
    )
    assert not bad_ok and "TOO_MANY_SYLLABLES" in bad_rep and bad_score < 100.0
    assert "EXACTLY 8 syllables" in rewrite_prompt, rewrite_prompt

    good_rep, _, good_score, good_ok, _ = matcher.check(
        abc, "[Verse]\nWalk right down the bright street home now\n", 0, True
    )
    assert good_ok and good_score >= 95.0, (good_rep, good_score)

    aligner = AceStudioAlignScoreToLyrics()
    aligned_abc, _, align_rep, fit_before, fit_after, updated_plan = aligner.align(
        abc, "[Verse]\nBaṇṭu sēva nāku nīyavayya\n", "split_and_merge", False, 0, plan
    )
    assert "w: " in aligned_abc and "Baṇ-" in aligned_abc, aligned_abc
    assert fit_after >= fit_before and fit_after >= 90.0, (fit_before, fit_after, align_rep)
    assert "bpm: 120" in updated_plan

    comparator = AceStudioCompareScores()
    cmp_rep, out_abc, fidelity, cmp_ok = comparator.compare(
        abc, {"waveform": samples, "sample_rate": sr}, 0.15, 120.0, "auto"
    )
    assert cmp_ok and fidelity >= 85.0, (cmp_rep, fidelity, out_abc)

    with tempfile.NamedTemporaryFile(suffix=".mid", delete=False) as tf:
        mid_path = tf.name
    try:
        make_test_midi(mid_path)
        m2s = AceStudioMidiToScore()
        m_abc, m_plan, _, m_rep, _ = m2s.convert(mid_path, "1/16", 0.0, "auto", 0, "MIDI Test", "verse")
        assert "L:1/32" in m_abc and "bpm: 120" in m_plan and "Notes imported: 4" in m_rep, m_rep
    finally:
        os.unlink(mid_path)

    import nodes as nodes_mod
    orig_load = nodes_mod._load_allowed_output_dirs
    with tempfile.TemporaryDirectory() as tmp_out:
        nodes_mod._load_allowed_output_dirs = lambda: [os.path.realpath(tmp_out)]
        try:
            saver = AceStudioSaveAudio()
            # Use a short 0.25s stereo buffer at 48 kHz
            n_samples = 12000
            mono = [0.2 * math.sin(2.0 * math.pi * 440.0 * i / 48000.0) for i in range(n_samples)]
            audio_in = {"waveform": [mono, mono], "sample_rate": 48000}
            paths = []
            for fmt in ("mp3", "wav", "flac"):
                res = saver.save(audio_in, output_folder=tmp_out, filename_prefix="unit_test", format=fmt, mp3_bitrate_kbps=320)
                saved = res["result"][0]
                assert os.path.isfile(saved) and os.path.getsize(saved) > 1000, saved
                assert saved.endswith("." + fmt), saved
                paths.append(saved)
            # Auto-increment check (must not overwrite existing file)
            res2 = saver.save(audio_in, output_folder=tmp_out, filename_prefix="unit_test", format="mp3", mp3_bitrate_kbps=320)
            assert res2["result"][0] != paths[0] and os.path.isfile(res2["result"][0])
        finally:
            nodes_mod._load_allowed_output_dirs = orig_load

    print("ALL PYTHON BRIDGE TESTS PASSED")


if __name__ == "__main__":
    main()
