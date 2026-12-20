"""Localhost-only HTTP client for standalone ACE Music V1 Flash (`acemusic`, default 127.0.0.1:23765).

Security invariants:
- Hardcoded loopback host (`127.0.0.1`) only — workflows can never send audio or prompts off-machine.
- `session_id` is strictly validated as lowercase/uppercase hex (`16..64` chars) before building URLs.
- PCM frame windows are capped at `1,536,000` frames (32 s @ 48 kHz), matching the acemusic API spec.
"""

import json
import re
import urllib.error
import urllib.request

DEFAULT_PORT = 23765
MAX_PCM_FRAMES = 1_536_000  # 32 s @ 48 kHz
SAMPLE_RATE = 48_000
_SESSION_RE = re.compile(r"^[0-9a-fA-F]{8,64}$")

# Bypass HTTP proxies for loopback traffic.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def validate_session_id(session_id):
    sid = str(session_id or "").strip()
    if not _SESSION_RE.match(sid):
        raise ValueError(f"Invalid acemusic session_id: {sid!r}")
    return sid


def _base_url(port=DEFAULT_PORT):
    p = int(port)
    if p < 1024 or p > 65535:
        raise ValueError(f"Port out of range (1024..65535): {p}")
    return f"http://127.0.0.1:{p}"


def request_json(method, path, payload=None, port=DEFAULT_PORT, timeout=30):
    url = _base_url(port) + path
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read()
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        body = exc.read()[:400].decode("utf-8", "replace")
        raise RuntimeError(f"acemusic returned HTTP {exc.code} for {path}: {body}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(
            f"Cannot reach ACE Music.app service at {_base_url(port)}. "
            "Open ACE Music.app (or run `acemusic serve`) first, then click Run again."
        ) from exc


def start_session(caption, lyrics="", score="", duration=0.0, seed=-1, steps=None, cfg_scale=None,
                  streaming=True, port=DEFAULT_PORT):
    body = {
        "caption": str(caption or "").strip(),
        "lyrics": str(lyrics or ""),
        "streaming": bool(streaming),
    }
    if not body["caption"]:
        raise ValueError("Caption is required to start ACE Music generation.")
    if score and str(score).strip():
        body["score"] = str(score)
        body["abc"] = False
    else:
        body["abc"] = True
    if duration and float(duration) >= 0.1:
        body["duration"] = min(600.0, float(duration))
    if seed is not None and int(seed) >= 0:
        body["seed"] = int(seed)
    if steps is not None and int(steps) > 0:
        body["steps"] = int(steps)
    if cfg_scale is not None and float(cfg_scale) > 0:
        body["cfg_scale"] = float(cfg_scale)
    res = request_json("POST", "/api/sessions", body, port=port, timeout=30)
    sid = validate_session_id(res.get("id"))
    return sid, res


def poll_events(session_id, since_seq=0, port=DEFAULT_PORT, timeout=15):
    sid = validate_session_id(session_id)
    return request_json("GET", f"/api/sessions/{sid}/events?since={int(since_seq)}", port=port, timeout=timeout)


def fetch_pcm_bytes(session_id, start, end, port=DEFAULT_PORT, timeout=30):
    """Fetch raw 32-bit float LE stereo interleaved PCM bytes from acemusic."""
    sid = validate_session_id(session_id)
    s = int(start)
    e = int(end)
    if s < 0 or e <= s or (e - s) > MAX_PCM_FRAMES:
        raise ValueError(f"Invalid PCM frame range: {s}..{e} (max {MAX_PCM_FRAMES} frames)")
    url = _base_url(port) + f"/api/sessions/{sid}/pcm?start={s}&end={e}"
    req = urllib.request.Request(url, method="GET")
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.read(), int(resp.headers.get("X-Sample-Rate", SAMPLE_RATE))
    except urllib.error.HTTPError as exc:
        body = exc.read()[:300].decode("utf-8", "replace")
        raise RuntimeError(f"acemusic PCM fetch failed (HTTP {exc.code}): {body}") from exc


def stop_session(session_id, port=DEFAULT_PORT):
    sid = validate_session_id(session_id)
    return request_json("POST", f"/api/sessions/{sid}/stop", {}, port=port, timeout=15)
