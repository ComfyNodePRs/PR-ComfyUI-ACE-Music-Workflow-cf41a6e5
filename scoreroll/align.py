"""Line a finished ACE song up with its score, so the roll can play the real song in time.

Measured on 35 songs (2026-12-13): the song starts 2.4s early to 0.5s late and runs at 0.96-1.00 of the score's
speed; a straight line  song_time = start + speed * score_time  fits every song (median window 0.00-0.09s off).
So: chroma of the song vs chroma of the score's notes, a coarse search for start and speed, then the best lag of
8s windows every 2s near that line, and a robust line through them (Theil-Sen, twice, outliers dropped).
numpy only; the song is decoded with PyAV (a ComfyUI dependency)."""
import numpy as np

SR, HOP, NFFT = 22050, 1024, 4096
FPS = SR / HOP


def load_mono(path, sr=SR):
    import av
    out = []
    with av.open(path) as c:
        rs = av.AudioResampler(format="flt", layout="mono", rate=sr)
        for frame in c.decode(c.streams.audio[0]):
            for o in rs.resample(frame):
                out.append(o.to_ndarray().reshape(-1))
        for o in rs.resample(None):
            out.append(o.to_ndarray().reshape(-1))
    return np.concatenate(out).astype(np.float32) if out else np.zeros(0, np.float32)


def audio_chroma(y):
    if len(y) < NFFT:
        y = np.pad(y, (0, NFFT - len(y)))
    win = np.hanning(NFFT).astype(np.float32)
    n = 1 + (len(y) - NFFT) // HOP
    frames = np.lib.stride_tricks.as_strided(y, (n, NFFT), (y.strides[0] * HOP, y.strides[0]))
    f = np.fft.rfftfreq(NFFT, 1 / SR)
    ok = (f > 60) & (f < 2000)
    pc = (np.round(12 * np.log2(f[ok] / 440.0)) + 69).astype(int) % 12
    C = np.zeros((12, n), np.float32)
    for a in range(0, n, 512):                       # in blocks: a 3 min song stays small in memory
        M = np.abs(np.fft.rfft(frames[a:a + 512] * win, axis=1))[:, ok]
        L = np.log1p(100 * M).T
        for k in range(12):
            C[k, a:a + 512] = L[pc == k].sum(0)
    C /= C.sum(0, keepdims=True) + 1e-6
    return C


def score_chroma(notes, n, start=0.0, speed=1.0):
    """notes: [start_s, dur_s, midi, weight] in score seconds -> 12 x n chroma on the song's frame clock."""
    C = np.zeros((12, n), np.float32)
    for s, d, p, w in notes:
        a, b = int((start + speed * s) * FPS), int((start + speed * (s + d)) * FPS)
        a, b = max(a, 0), min(b, n)
        if b > a:
            C[int(p) % 12, a:b] += w
    return C


def _zc(X):
    X = X - X.mean(1, keepdims=True)
    return X / (np.linalg.norm(X) + 1e-9)


def _theil_sen(x, y):
    i, j = np.triu_indices(len(x), 1)
    dx = x[j] - x[i]
    ok = dx > 1e-6
    b = float(np.median((y[j] - y[i])[ok] / dx[ok])) if ok.any() else 0.0
    return float(np.median(y - b * x)), b


def align(y, notes):
    """y: mono float32 at SR. Returns {start, speed, inliers, windows, spread, ok}."""
    A = audio_chroma(y)
    n = A.shape[1]
    if n < 4 * FPS or not notes:
        return {"start": 0.0, "speed": 1.0, "inliers": 0, "windows": 0, "spread": None, "ok": False}
    # 1) coarse: whole song at ~5 frames/s, speed 0.94-1.06, start -6..+6 s
    k = 4
    Ad = _zc(A[:, : n // k * k].reshape(12, -1, k).mean(2))
    best = (-2.0, 0.0, 1.0)
    for speed in np.arange(0.94, 1.0601, 0.005):
        S = score_chroma(notes, n, 0.0, speed)
        Sd = S[:, : n // k * k].reshape(12, -1, k).mean(2)
        m = Sd.shape[1]
        for lag in range(-int(6 * FPS / k), int(6 * FPS / k) + 1):
            sh = np.zeros_like(Sd)
            if lag >= 0:
                sh[:, lag:] = Sd[:, : m - lag]
            else:
                sh[:, :lag] = Sd[:, -lag:]
            r = float((_zc(sh) * Ad).sum())
            if r > best[0]:
                best = (r, lag * k / FPS, float(speed))
    _, start0, speed0 = best
    # 2) fine: 8s windows every 2s (score time), lag searched +-1.5s around the coarse line
    S = score_chroma(notes, n + int(30 * FPS))
    W, H, L = int(8 * FPS), int(2 * FPS), int(1.5 * FPS)
    xs, lags, rs = [], [], []
    last = max(n, int(max(s + d for s, d, _, _ in notes) * FPS))
    for c in range(W // 2, last - W // 2, H):
        a, b = c - W // 2, c + W // 2
        s = S[:, a:b]
        if s.sum() < 1e-3:
            continue
        s = _zc(s)
        t = c / FPS
        guess = int(round((start0 + (speed0 - 1) * t) * FPS))
        r_best, l_best = -2.0, None
        for lag in range(guess - L, guess + L + 1):
            if a + lag < 0 or b + lag > n:
                continue
            r = float((s * _zc(A[:, a + lag:b + lag])).sum())
            if r > r_best:
                r_best, l_best = r, lag
        if l_best is not None:
            xs.append(t), lags.append(l_best / FPS), rs.append(r_best)
    xs, lags, rs = np.array(xs), np.array(lags), np.array(rs)
    if len(xs) < 3:
        return {"start": round(start0, 3), "speed": round(speed0, 4), "inliers": 0, "windows": int(len(xs)),
                "spread": None, "ok": False}
    keep = rs > 0.1
    if keep.sum() < 3:
        keep = np.ones_like(keep)
    a0, b0 = _theil_sen(xs[keep], lags[keep])
    inl = keep & (np.abs(lags - (a0 + b0 * xs)) < 0.5)
    if inl.sum() >= 3:
        a0, b0 = _theil_sen(xs[inl], lags[inl])
    res = np.abs(lags - (a0 + b0 * xs))[inl]
    spread = float(np.median(res)) if len(res) else None
    ok = bool(inl.sum() >= max(3, 0.5 * len(xs)) and spread is not None and spread < 0.25)
    return {"start": round(a0, 3), "speed": round(1 + b0, 5), "inliers": int(inl.sum()), "windows": int(len(xs)),
            "spread": None if spread is None else round(spread, 3), "ok": ok}
