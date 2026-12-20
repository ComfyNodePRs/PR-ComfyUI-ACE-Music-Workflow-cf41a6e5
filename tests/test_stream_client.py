"""Mock-server end-to-end tests for the localhost ACE Music.app streaming client & ComfyUI node."""

import http.server
import json
import math
import os
import sys
import threading
import urllib.parse

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

import stream_client  # noqa: E402
from nodes import AceStudioStreamGenerate  # noqa: E402


class MockAceHandler(http.server.BaseHTTPRequestHandler):
    session_id = "0123456789abcdef0123456789abcdef"
    sr = 48000
    chunk_frames = 24000  # 0.5 s per chunk, 2 chunks = 1.0 s total
    polls = 0
    stopped = False
    last_payload = None

    def log_message(self, format, *args):  # noqa: A002
        return

    def _json(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        if self.path == "/api/sessions":
            MockAceHandler.last_payload = body
            MockAceHandler.polls = 0
            MockAceHandler.stopped = False
            self._json(200, {"id": self.session_id, "status": "running", "options": body})
            return
        if self.path == f"/api/sessions/{self.session_id}/stop":
            MockAceHandler.stopped = True
            self._json(200, {"status": "stopped"})
            return
        self._json(404, {"error": "not found"})

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path == f"/api/sessions/{self.session_id}/events":
            MockAceHandler.polls += 1
            if MockAceHandler.polls == 1:
                events = [{"seq": 1, "event": "audio", "start": 0, "end": self.chunk_frames, "sample_rate": self.sr}]
                status = "running"
            else:
                events = [{"seq": 2, "event": "audio", "start": self.chunk_frames, "end": self.chunk_frames * 2, "sample_rate": self.sr}]
                status = "complete"
            self._json(200, {"status": status, "events": events})
            return
        if parsed.path == f"/api/sessions/{self.session_id}/pcm":
            start = int(qs["start"][0])
            end = int(qs["end"][0])
            n = end - start
            t = (np.arange(n, dtype=np.float32) + start) / float(self.sr)
            tone = 0.25 * np.sin(2.0 * math.pi * 440.0 * t)
            stereo = np.stack([tone, tone], axis=1).reshape(-1).astype("<f4")
            raw = stereo.tobytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("X-Sample-Rate", str(self.sr))
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self._json(404, {"error": "not found"})


def main():
    # Validation checks
    for bad in ("", "../etc/passwd", "not-hex!", "abc"):
        try:
            stream_client.validate_session_id(bad)
            raise AssertionError(f"Expected rejection for {bad!r}")
        except ValueError:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockAceHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        node = AceStudioStreamGenerate()
        audio, sid, report = node.generate(
            caption="Warm acoustic pop",
            lyrics="[Verse]\nTesting streaming now",
            duration=10.0,
            seed=7,
            streaming=True,
            live_listen=True,
            port=port,
            abc="X:1\nT:T\nM:4/4\nL:1/32\nQ:1/4=120\nK:C\nV:Vocal\nC8 D8 E8 F8 |\n",
        )
        assert sid == MockAceHandler.session_id
        assert MockAceHandler.last_payload["streaming"] is True
        assert MockAceHandler.last_payload["abc"] is False
        assert "score" in MockAceHandler.last_payload
        assert audio["sample_rate"] == 48000
        assert tuple(audio["waveform"].shape) == (1, 2, 48000), audio["waveform"].shape
        assert "1.00s @ 48000 Hz stereo" in report, report
        print("ALL STREAMING MOCK TESTS PASSED")
    finally:
        srv.shutdown()
        srv.server_close()


if __name__ == "__main__":
    main()
