from dataclasses import dataclass

import numpy as np

N = 4096  # FFT length (number of samples per capture)


@dataclass
class CaptureParams:
    bits: int = 14
    fs_mhz: float = 100.0
    fin_mhz: float = 10.3
    amp_dbfs: float = -1.0
    noise_lsb: float = 0.7
    hd2_dbc: float = -85.0
    hd3_dbc: float = -80.0
    seed: int = 1

    def __post_init__(self) -> None:
        if not 2 <= self.bits <= 32:
            raise ValueError("bits must be between 2 and 32")
        if self.fs_mhz <= 0:
            raise ValueError("fs_mhz must be positive")
        if not 0 < self.fin_mhz < self.fs_mhz / 2:
            raise ValueError("fin_mhz must be between 0 and fs_mhz / 2 (Nyquist)")
        if self.amp_dbfs > 0:
            raise ValueError("amp_dbfs must be <= 0 (input would clip)")
        if self.noise_lsb < 0:
            raise ValueError("noise_lsb must be >= 0")


def _db(x):
    return 10 * np.log10(np.maximum(x, 1e-30))


def coherent_bin(fin_mhz: float, fs_mhz: float) -> int:
    m = round(fin_mhz / fs_mhz * N)
    if m % 2 == 0:
        m += 1
    return min(max(m, 3), N // 2 - 1)


def actual_fin_mhz(m: int, fs_mhz: float) -> float:
    return m * fs_mhz / N


def simulate(p: CaptureParams) -> tuple[np.ndarray, int]:
    m = coherent_bin(p.fin_mhz, p.fs_mhz)

    full_scale = 2 ** (p.bits - 1)
    amp = 10 ** (p.amp_dbfs / 20) * full_scale
    rng = np.random.default_rng(p.seed)

    d2 = 10 ** (p.hd2_dbc / 20)
    d3 = 10 ** (p.hd3_dbc / 20)
    a3 = d3 / (0.25 - 0.75 * d3)
    fund = 1 + 0.75 * a3
    a2 = 2 * d2 * fund

    x = np.sin(2 * np.pi * m * np.arange(N) / N)
    y = (x + a2 * x**2 + a3 * x**3) / fund
    raw = amp * y + rng.normal(0, p.noise_lsb, N)
    codes = np.clip(np.round(raw), -full_scale, full_scale - 1)
    return codes, m


def _power_spectrum(codes) -> np.ndarray:
    codes = np.asarray(codes, dtype=float)
    if codes.shape != (N,):
        raise ValueError(f"capture must have exactly {N} samples, got {codes.shape}")
    return np.abs(np.fft.rfft(codes)[: N // 2]) ** 2


def analyze(codes, m: int, bits: int) -> dict[str, float]:
    full_scale = 2 ** (bits - 1)
    half = N // 2
    P = _power_spectrum(codes)
    P[0] = 0.0  # exclude DC

    signal = P[m]
    harmonics = set()
    for h in range(2, 7):
        f = (h * m) % N
        if f > half:
            f = N - f  # alias: mirrored frequency
        if 0 < f < half and f != m:
            harmonics.add(f)
    dist = sum(P[f] for f in harmonics)

    noise_mask = np.ones(half, dtype=bool)
    noise_mask[[0, m, *harmonics]] = False
    noise = max(P[noise_mask].sum(), 1e-30)

    spur_mask = np.ones(half, dtype=bool)
    spur_mask[[0, m]] = False
    spur = P[spur_mask].max()

    sinad = _db(signal / (noise + dist))
    amp_lsb = np.sqrt(signal) * 2 / N
    enob = (sinad - 1.76 + 20 * np.log10(full_scale / amp_lsb)) / 6.02

    return {
        "snr_db": float(_db(signal / noise)),
        "sinad_db": float(sinad),
        "sfdr_dbc": float(_db(signal / spur)),
        "thd_db": float(_db(dist / signal)),
        "enob": float(enob),
    }


def spectrum_dbfs(codes, bits: int) -> np.ndarray:
    P = _power_spectrum(codes)
    full = (2 ** (bits - 1) * N / 2) ** 2
    return _db(P / full)
