/// Zero-dependency Standard MIDI File (SMF format 0 / 1) parser with strict bounds checks.

use std::collections::HashMap;
use std::fs;
use std::path::Path;

use crate::types::{build_key_signature, KeySignature, NoteEvent};

const MAX_MIDI_FILE_BYTES: u64 = 16 * 1024 * 1024; // 16 MiB cap against malformed oversized inputs

#[derive(Debug, Clone)]
pub struct MidiParseResult {
    pub notes: Vec<NoteEvent>,
    pub bpm: Option<f64>,
    pub meter: Option<(u32, u32)>,
    pub key: Option<KeySignature>,
    pub track_names: Vec<String>,
    pub duration_s: f64,
}

#[derive(Debug, Clone)]
struct RawMidiNote {
    start_tick: u64,
    end_tick: u64,
    midi: u8,
}

#[derive(Debug, Clone)]
struct TempoChange {
    tick: u64,
    us_per_quarter: u32,
}

fn read_u16_be(data: &[u8], pos: usize) -> Result<u16, String> {
    let b = data.get(pos..pos + 2).ok_or("Unexpected EOF reading u16")?;
    Ok(u16::from_be_bytes([b[0], b[1]]))
}

fn read_u32_be(data: &[u8], pos: usize) -> Result<u32, String> {
    let b = data.get(pos..pos + 4).ok_or("Unexpected EOF reading u32")?;
    Ok(u32::from_be_bytes([b[0], b[1], b[2], b[3]]))
}

fn read_vlq(data: &[u8], pos: &mut usize) -> Result<u64, String> {
    let mut val = 0u64;
    for _ in 0..4 {
        let byte = *data.get(*pos).ok_or("Unexpected EOF reading VLQ")?;
        *pos += 1;
        val = (val << 7) | (byte & 0x7F) as u64;
        if byte & 0x80 == 0 {
            return Ok(val);
        }
    }
    Err("MIDI variable-length quantity exceeded 4 bytes".into())
}

fn tick_to_seconds(tick: u64, ppq: u64, tempo_map: &[TempoChange]) -> f64 {
    let mut sec = 0.0_f64;
    let mut cur_tick = 0u64;
    let mut cur_us = 500_000u32; // default 120 BPM
    for tc in tempo_map {
        if tc.tick >= tick {
            break;
        }
        sec += ((tc.tick - cur_tick) as f64) * (cur_us as f64) / 1_000_000.0 / (ppq as f64);
        cur_tick = tc.tick;
        cur_us = tc.us_per_quarter;
    }
    sec + ((tick - cur_tick) as f64) * (cur_us as f64) / 1_000_000.0 / (ppq as f64)
}

pub fn parse_midi_bytes(data: &[u8], midi_transpose: i32) -> Result<MidiParseResult, String> {
    if data.len() < 14 || &data[0..4] != b"MThd" {
        return Err("Not a valid Standard MIDI File (missing MThd header).".into());
    }
    let header_len = read_u32_be(data, 4)? as usize;
    if header_len < 6 || 8 + header_len > data.len() {
        return Err("Malformed MIDI header length.".into());
    }
    let format = read_u16_be(data, 8)?;
    if format > 1 {
        return Err(format!("Unsupported MIDI format {format} (only SMF 0 and 1 supported)."));
    }
    let n_tracks = read_u16_be(data, 10)? as usize;
    let division = read_u16_be(data, 12)?;
    if division & 0x8000 != 0 {
        return Err("SMPTE timecode MIDI files are not supported.".into());
    }
    let ppq = (division as u64).max(1);

    let mut pos = 8 + header_len;
    let mut raw_notes: Vec<RawMidiNote> = Vec::new();
    let mut tempo_map: Vec<TempoChange> = Vec::new();
    let mut meter: Option<(u32, u32)> = None;
    let mut key: Option<KeySignature> = None;
    let mut track_names: Vec<String> = Vec::new();

    for _ in 0..n_tracks {
        if pos + 8 > data.len() {
            break;
        }
        if &data[pos..pos + 4] != b"MTrk" {
            return Err("Malformed MIDI track chunk (expected MTrk).".into());
        }
        let chunk_len = read_u32_be(data, pos + 4)? as usize;
        let track_start = pos + 8;
        let track_end = track_start
            .checked_add(chunk_len)
            .ok_or("MIDI track length overflow")?;
        if track_end > data.len() {
            return Err("MIDI track extends past end of file.".into());
        }
        let mut p = track_start;
        let mut tick = 0u64;
        let mut running_status = 0u8;
        let mut active: HashMap<(u8, u8), Vec<u64>> = HashMap::new();

        while p < track_end {
            let delta = read_vlq(data, &mut p)?;
            tick = tick.saturating_add(delta);
            let mut status = *data.get(p).ok_or("Unexpected EOF in MIDI track")?;
            if status & 0x80 != 0 {
                p += 1;
                if status < 0xF0 {
                    running_status = status;
                }
            } else {
                status = running_status;
                if status == 0 {
                    return Err("MIDI running status used before any status byte.".into());
                }
            }

            if status == 0xFF {
                let meta_type = *data.get(p).ok_or("EOF reading meta event type")?;
                p += 1;
                let len = read_vlq(data, &mut p)? as usize;
                let end = p.checked_add(len).ok_or("Meta event length overflow")?;
                if end > track_end {
                    return Err("Meta event extends past track end.".into());
                }
                let payload = &data[p..end];
                match meta_type {
                    0x03 => {
                        let name = String::from_utf8_lossy(payload).trim().to_string();
                        if !name.is_empty() {
                            track_names.push(name);
                        }
                    }
                    0x51 if payload.len() == 3 => {
                        let us = ((payload[0] as u32) << 16)
                            | ((payload[1] as u32) << 8)
                            | (payload[2] as u32);
                        if us > 0 {
                            tempo_map.push(TempoChange {
                                tick,
                                us_per_quarter: us,
                            });
                        }
                    }
                    0x58 if payload.len() >= 2 => {
                        if meter.is_none() && payload[0] > 0 && payload[1] < 6 {
                            meter = Some((payload[0] as u32, 1u32 << payload[1]));
                        }
                    }
                    0x59 if payload.len() == 2 && key.is_none() => {
                        let fifths = payload[0] as i8;
                        let is_minor = payload[1] == 1;
                        let tonic_major = (fifths as i32 * 7).rem_euclid(12);
                        let tonic = if is_minor {
                            (tonic_major - 3).rem_euclid(12) as u8
                        } else {
                            tonic_major as u8
                        };
                        key = Some(build_key_signature(tonic, is_minor));
                    }
                    0x2F => {
                        break;
                    }
                    _ => {}
                }
                p = end;
            } else if status == 0xF0 || status == 0xF7 {
                let len = read_vlq(data, &mut p)? as usize;
                p = p.checked_add(len).ok_or("SysEx length overflow")?;
                if p > track_end {
                    return Err("SysEx extends past track end.".into());
                }
            } else {
                let msg = status & 0xF0;
                let ch = status & 0x0F;
                let data_len = match msg {
                    0xC0 | 0xD0 => 1,
                    _ => 2,
                };
                if p + data_len > track_end {
                    return Err("MIDI channel message extends past track end.".into());
                }
                let d1 = data[p];
                let d2 = if data_len == 2 { data[p + 1] } else { 0 };
                p += data_len;
                if msg == 0x90 && d2 > 0 {
                    active.entry((ch, d1)).or_default().push(tick);
                } else if msg == 0x80 || (msg == 0x90 && d2 == 0) {
                    if let Some(stack) = active.get_mut(&(ch, d1)) {
                        if let Some(start_tick) = stack.pop() {
                            if tick > start_tick {
                                raw_notes.push(RawMidiNote {
                                    start_tick,
                                    end_tick: tick,
                                    midi: d1,
                                });
                            }
                        }
                    }
                }
            }
        }
        pos = track_end;
    }

    tempo_map.sort_by_key(|t| t.tick);
    raw_notes.sort_by_key(|n| (n.start_tick, std::cmp::Reverse(n.midi)));

    let notes: Vec<NoteEvent> = raw_notes
        .into_iter()
        .map(|rn| {
            let start_s = tick_to_seconds(rn.start_tick, ppq, &tempo_map);
            let end_s = tick_to_seconds(rn.end_tick, ppq, &tempo_map);
            let midi_i = (rn.midi as i32 + midi_transpose).clamp(24, 108);
            NoteEvent {
                start_s,
                dur_s: (end_s - start_s).max(0.01),
                midi: midi_i as u8,
                confidence: 1.0,
            }
        })
        .collect();

    let bpm = tempo_map
        .first()
        .map(|tc| 60_000_000.0 / tc.us_per_quarter as f64);
    let duration_s = notes
        .iter()
        .map(|n| n.start_s + n.dur_s)
        .fold(0.0_f64, f64::max);

    Ok(MidiParseResult {
        notes,
        bpm,
        meter,
        key,
        track_names,
        duration_s,
    })
}

pub fn parse_midi_file(path: &str, midi_transpose: i32) -> Result<MidiParseResult, String> {
    let p = Path::new(path);
    let meta = fs::metadata(p).map_err(|e| format!("Cannot read MIDI file '{path}': {e}"))?;
    if !meta.is_file() {
        return Err(format!("Path '{path}' is not a regular file."));
    }
    if meta.len() > MAX_MIDI_FILE_BYTES {
        return Err(format!("MIDI file exceeds {MAX_MIDI_FILE_BYTES} byte limit."));
    }
    let bytes = fs::read(p).map_err(|e| format!("Failed reading MIDI file '{path}': {e}"))?;
    parse_midi_bytes(&bytes, midi_transpose)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_minimal_smf0_note() {
        let mut bytes = Vec::new();
        bytes.extend_from_slice(b"MThd");
        bytes.extend_from_slice(&6u32.to_be_bytes());
        bytes.extend_from_slice(&0u16.to_be_bytes()); // format 0
        bytes.extend_from_slice(&1u16.to_be_bytes()); // 1 track
        bytes.extend_from_slice(&480u16.to_be_bytes()); // 480 ppq

        let track: Vec<u8> = vec![
            0x00, 0xFF, 0x51, 0x03, 0x07, 0xA1, 0x20, // 120 BPM (500000 us/q)
            0x00, 0x90, 60, 100, // Note on C4
            0x83, 0x60, 0x80, 60, 0, // delta 480 -> Note off C4
            0x00, 0xFF, 0x2F, 0x00, // EOT
        ];
        bytes.extend_from_slice(b"MTrk");
        bytes.extend_from_slice(&(track.len() as u32).to_be_bytes());
        bytes.extend_from_slice(&track);

        let res = parse_midi_bytes(&bytes, 0).unwrap();
        assert_eq!(res.notes.len(), 1);
        assert_eq!(res.notes[0].midi, 60);
        assert!((res.notes[0].dur_s - 0.5).abs() < 1e-4);
        assert!((res.bpm.unwrap() - 120.0).abs() < 0.01);
    }
}
