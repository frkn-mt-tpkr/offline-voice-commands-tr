"""
K1 — Gerçek Zamanlı Sinyal İşleme (DSP), Adaptif VAD ve Sağlık Telemetrisi (`audio/dsp.py`)
İzinli Sahip: Katılımcı 1 (K1)

Özellikler (Harici pip paketi olmadan, saf Python standart kütüphanesi):
- Çerçeveler arası durum koruyucu 1. derece IIR DC-Blocker yüksek geçiren filtre (R = 0.995)
- Tek geçişli RMS, Peak, Clipping ve Zero-Crossing Rate (ZCR) hesabı (< 2.0 ms / 100 ms çerçeve)
- Medyan/üst-%25 kırpılmış gürültü tabanı kalibrasyonu + yalnızca SILENCE durumunda güncellenen EMA
- Çift özellikli (RMS Enerji + ZCR) histerezisli VAD + Hangover durum makinesi
- 200 ms geriye dönük Pre-Roll halka tamponu (SILENCE -> SPEECH geçişinde ilk hece koruması)
- AudioHealthMetrics canlı telemetri toplayıcısı

GİZLİLİK: Ham ses verisi hiçbir koşulda diske (.wav / .pcm) yazılmaz.
"""

from __future__ import annotations

import math
import statistics
import sys
from array import array
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Deque, List, Optional, Sequence

from contracts.models import AudioFrame, AudioHealthMetrics


class VadState(str, Enum):
    """Histerezisli Konuşma Etkinliği Algılama (VAD) durum makinesi durumları."""

    SILENCE = "silence"
    SPEECH = "speech"
    HANGOVER = "hangover"


@dataclass(frozen=True)
class FrameMetrics:
    """DC-Blocker filtreden geçmiş tek bir PCM çerçevesinin akustik ölçümleri."""

    filtered_pcm: bytes
    rms_level: float
    peak_level: float
    zcr: float
    is_clipped: bool


@dataclass(frozen=True)
class VadDecision:
    """Tek bir çerçeve için VAD durum geçişi ve akustik bağlam kararı."""

    state: VadState
    voice_active: bool
    is_silence: bool
    noise_floor_rms: float
    snr_db: Optional[float]
    zcr: float
    onset_triggered: bool = False
    offset_triggered: bool = False


class DCBlockerFilter:
    """
    1. dereceden durum koruyucu IIR DC-Blocker yüksek geçiren filtre:
        y[n] = x[n] - x[n-1] + R * y[n-1]

    R = 0.995 için 16 kHz örneklemede kesim frekansı f_c ≈ 12.73 Hz'dir.
    Ardışık çerçeveler arasında prev_x ve prev_y durumu korunarak blok
    sınırlarında çıtırtı (click) artefaktı önlenir.
    """

    def __init__(self, r: float = 0.995, clip_threshold: float = 0.98) -> None:
        self._r: float = float(r)
        self._clip_threshold: float = float(clip_threshold)
        self._prev_x: float = 0.0
        self._prev_y: float = 0.0

    @property
    def pole(self) -> float:
        return self._r

    def reset(self) -> None:
        """Filtre bellek durumunu sıfırlar (yeni akış veya cihaz değişiminde çağrılır)."""
        self._prev_x = 0.0
        self._prev_y = 0.0

    def process(
        self,
        pcm_bytes: bytes,
        clip_threshold: Optional[float] = None,
    ) -> FrameMetrics:
        """
        16-bit little-endian mono PCM tamponunu tek geçişte filtreler ve
        RMS, Peak, ZCR ile Clipping metriklerini hesaplar.
        """
        sample_count = len(pcm_bytes) // 2
        if sample_count <= 0:
            return FrameMetrics(
                filtered_pcm=b"",
                rms_level=0.0,
                peak_level=0.0,
                zcr=0.0,
                is_clipped=False,
            )

        raw_view = pcm_bytes[: sample_count * 2]
        samples = array("h")
        samples.frombytes(raw_view)
        if sys.byteorder != "little":
            samples.byteswap()

        out = array("h", samples)
        r = self._r
        prev_x = self._prev_x
        prev_y = self._prev_y

        sum_sq = 0
        max_abs = 0
        zcr_count = 0

        # İlk örneği döngü dışında işleyerek iç döngüdeki dallanmayı azalt
        x0 = samples[0]
        y0 = x0 - prev_x + r * prev_y
        prev_x = x0
        prev_y = y0
        y0_int = int(y0 + 0.5) if y0 >= 0.0 else int(y0 - 0.5)
        if y0_int > 32767:
            y0_int = 32767
        elif y0_int < -32768:
            y0_int = -32768
        out[0] = y0_int
        sum_sq = y0_int * y0_int
        max_abs = -y0_int if y0_int < 0 else y0_int
        prev_non_neg = y0_int >= 0

        for idx in range(1, sample_count):
            x = samples[idx]
            y = x - prev_x + r * prev_y
            prev_x = x
            prev_y = y

            y_int = int(y + 0.5) if y >= 0.0 else int(y - 0.5)
            if y_int > 32767:
                y_int = 32767
            elif y_int < -32768:
                y_int = -32768

            out[idx] = y_int
            sum_sq += y_int * y_int

            abs_y = -y_int if y_int < 0 else y_int
            if abs_y > max_abs:
                max_abs = abs_y

            non_neg = y_int >= 0
            if non_neg != prev_non_neg:
                zcr_count += 1
                prev_non_neg = non_neg

        self._prev_x = float(prev_x)
        self._prev_y = float(prev_y)

        if sys.byteorder != "little":
            out.byteswap()
        filtered_pcm = out.tobytes()

        rms = min(1.0, max(0.0, math.sqrt(sum_sq / sample_count) / 32768.0))
        peak = min(1.0, max(0.0, max_abs / 32768.0))
        zcr = (zcr_count / (sample_count - 1)) if sample_count > 1 else 0.0
        eff_clip_threshold = (
            self._clip_threshold if clip_threshold is None else float(clip_threshold)
        )
        is_clipped = peak >= eff_clip_threshold

        return FrameMetrics(
            filtered_pcm=filtered_pcm,
            rms_level=round(rms, 6),
            peak_level=round(peak, 4),
            zcr=round(zcr, 4),
            is_clipped=is_clipped,
        )


def measure_pcm_metrics(
    pcm_bytes: bytes,
    clip_threshold: float = 0.98,
) -> FrameMetrics:
    """
    Halihazırda filtrelenmiş 16-bit little-endian mono PCM tamponu üzerinde
    yeniden filtre uygulamadan RMS, Peak, ZCR ve Clipping metriklerini hesaplar.
    """
    sample_count = len(pcm_bytes) // 2
    if sample_count <= 0:
        return FrameMetrics(
            filtered_pcm=b"",
            rms_level=0.0,
            peak_level=0.0,
            zcr=0.0,
            is_clipped=False,
        )

    raw_view = pcm_bytes[: sample_count * 2]
    samples = array("h")
    samples.frombytes(raw_view)
    if sys.byteorder != "little":
        samples.byteswap()

    s0 = samples[0]
    sum_sq = s0 * s0
    max_abs = -s0 if s0 < 0 else s0
    prev_non_neg = s0 >= 0
    zcr_count = 0

    for idx in range(1, sample_count):
        val = samples[idx]
        sum_sq += val * val
        abs_v = -val if val < 0 else val
        if abs_v > max_abs:
            max_abs = abs_v
        non_neg = val >= 0
        if non_neg != prev_non_neg:
            zcr_count += 1
            prev_non_neg = non_neg

    rms = min(1.0, max(0.0, math.sqrt(sum_sq / sample_count) / 32768.0))
    peak = min(1.0, max(0.0, max_abs / 32768.0))
    zcr = (zcr_count / (sample_count - 1)) if sample_count > 1 else 0.0
    is_clipped = peak >= float(clip_threshold)

    return FrameMetrics(
        filtered_pcm=raw_view,
        rms_level=round(rms, 6),
        peak_level=round(peak, 4),
        zcr=round(zcr, 4),
        is_clipped=is_clipped,
    )


class AdaptiveVadProcessor:
    """
    Çift özellikli (RMS Enerji + ZCR) histerezisli VAD + Hangover durum makinesi,
    medyan/kırpılmış taban gürültüsü kalibrasyonu, koşullu EMA takibi ve
    200 ms Pre-Roll geriye dönük tampon yöneticisi.
    """

    _EPS: float = 1e-6
    _MIN_NOISE_FLOOR: float = 1e-4

    def __init__(
        self,
        silence_threshold: float = 0.02,
        hangover_frames: int = 3,
        ema_alpha: float = 0.95,
        pre_roll_frames: int = 2,
        zcr_low: float = 0.08,
        zcr_high: float = 0.45,
    ) -> None:
        self._silence_threshold: float = max(self._MIN_NOISE_FLOOR, float(silence_threshold))
        self._hangover_frames: int = max(0, int(hangover_frames))
        self._ema_alpha: float = min(0.999, max(0.0, float(ema_alpha)))
        self._pre_roll_maxlen: int = max(1, int(pre_roll_frames))
        self._zcr_low: float = float(zcr_low)
        self._zcr_high: float = float(zcr_high)

        self._state: VadState = VadState.SILENCE
        self._hangover_count: int = 0
        self._noise_floor_rms: float = max(
            self._MIN_NOISE_FLOOR, self._silence_threshold * 0.25
        )
        self._noise_floor_initialized: bool = False
        self._calibrated: bool = False
        self._pre_roll: Deque[AudioFrame] = deque(maxlen=self._pre_roll_maxlen)

    @property
    def state(self) -> VadState:
        return self._state

    @property
    def noise_floor_rms(self) -> float:
        return round(self._noise_floor_rms, 6)

    @property
    def calibrated(self) -> bool:
        return self._calibrated

    @property
    def pre_roll_size(self) -> int:
        return len(self._pre_roll)

    def configure(
        self,
        silence_threshold: Optional[float] = None,
        hangover_frames: Optional[int] = None,
        pre_roll_frames: Optional[int] = None,
    ) -> None:
        if silence_threshold is not None:
            self._silence_threshold = max(self._MIN_NOISE_FLOOR, float(silence_threshold))
        if hangover_frames is not None:
            self._hangover_frames = max(0, int(hangover_frames))
        if pre_roll_frames is not None:
            new_max = max(1, int(pre_roll_frames))
            if new_max != self._pre_roll_maxlen:
                self._pre_roll_maxlen = new_max
                self._pre_roll = deque(self._pre_roll, maxlen=new_max)

    def reset(self, preserve_calibration: bool = False) -> None:
        """VAD durum makinesini ve Pre-Roll tamponunu sıfırlar."""
        self._state = VadState.SILENCE
        self._hangover_count = 0
        self._pre_roll.clear()
        if not preserve_calibration:
            self._noise_floor_rms = max(
                self._MIN_NOISE_FLOOR, self._silence_threshold * 0.25
            )
            self._noise_floor_initialized = False
            self._calibrated = False

    def clear_pre_roll(self) -> None:
        """Pre-Roll tamponunu temizler."""
        self._pre_roll.clear()

    def push_pre_roll(self, frame: AudioFrame) -> None:
        """Sessiz çerçeveyi 200 ms geriye dönük Pre-Roll tamponuna ekler."""
        self._pre_roll.append(frame)

    def drain_pre_roll(self) -> List[AudioFrame]:
        """SILENCE -> SPEECH geçişinde Pre-Roll tamponundaki çerçeveleri sırayla boşaltır."""
        frames = list(self._pre_roll)
        self._pre_roll.clear()
        return frames

    def calibrate_from_rms(self, rms_samples: Sequence[float]) -> float:
        """
        Toplanan RMS örneklerinden aykırı darbe gürültülerine dayanıklı
        üst-%25 kırpılmış medyan ile başlangıç gürültü tabanını hesaplar.
        """
        cleaned = sorted(max(0.0, float(v)) for v in rms_samples)
        if not cleaned:
            est = self._noise_floor_rms
        elif len(cleaned) >= 4:
            keep_count = max(2, math.ceil(len(cleaned) * 0.75))
            est = float(statistics.median(cleaned[:keep_count]))
        else:
            est = float(statistics.median(cleaned))

        self._noise_floor_rms = max(self._MIN_NOISE_FLOOR, est)
        self._noise_floor_initialized = True
        self._calibrated = True
        return round(self._noise_floor_rms, 6)

    def step(self, rms_level: float, zcr: float) -> VadDecision:
        """
        Tek bir çerçevenin (RMS, ZCR) özelliklerine göre histerezisli VAD
        durum makinesini ilerletir ve koşullu EMA gürültü tabanını yönetir.
        """
        rms = max(0.0, float(rms_level))
        zcr_val = min(1.0, max(0.0, float(zcr)))

        if not self._noise_floor_initialized:
            self._noise_floor_rms = max(self._MIN_NOISE_FLOOR, min(rms, self._silence_threshold))
            self._noise_floor_initialized = True

        floor = self._noise_floor_rms
        high_onset_thresh = max(self._silence_threshold, floor * 2.5)
        mid_onset_thresh = max(self._silence_threshold * 0.65, floor * 1.5)
        sustain_thresh = max(self._silence_threshold * 0.60, floor * 1.5)

        in_fricative_zcr_band = self._zcr_low <= zcr_val <= self._zcr_high
        is_onset = (rms >= high_onset_thresh) or (
            rms >= mid_onset_thresh and in_fricative_zcr_band
        )
        is_sustain = (rms >= sustain_thresh) or (
            rms >= (mid_onset_thresh * 0.85) and in_fricative_zcr_band
        )

        prev_state = self._state
        onset_triggered = False
        offset_triggered = False

        if prev_state == VadState.SILENCE:
            if is_onset:
                self._state = VadState.SPEECH
                self._hangover_count = 0
                onset_triggered = True
            else:
                # Yalnızca SILENCE durumunda EMA gürültü tabanını yavaşça güncelle
                self._noise_floor_rms = max(
                    self._MIN_NOISE_FLOOR,
                    self._ema_alpha * floor + (1.0 - self._ema_alpha) * rms,
                )
        elif prev_state == VadState.SPEECH:
            if is_sustain:
                self._state = VadState.SPEECH
                self._hangover_count = 0
            elif self._hangover_frames > 0:
                self._state = VadState.HANGOVER
                self._hangover_count = 1
            else:
                self._state = VadState.SILENCE
                self._hangover_count = 0
                offset_triggered = True
        else:  # VadState.HANGOVER
            if is_onset or is_sustain:
                self._state = VadState.SPEECH
                self._hangover_count = 0
            elif self._hangover_count < self._hangover_frames:
                self._hangover_count += 1
            else:
                self._state = VadState.SILENCE
                self._hangover_count = 0
                offset_triggered = True

        voice_active = self._state in (VadState.SPEECH, VadState.HANGOVER)
        is_silence = not voice_active

        # Konuşma bittiği anda (offset) gürültü tabanına dokunmadan mevcut tabanla SNR hesapla
        current_floor = self._noise_floor_rms
        snr_db = round(
            20.0 * math.log10(max(rms, self._EPS) / max(current_floor, self._EPS)),
            2,
        )

        return VadDecision(
            state=self._state,
            voice_active=voice_active,
            is_silence=is_silence,
            noise_floor_rms=round(current_floor, 6),
            snr_db=snr_db,
            zcr=round(zcr_val, 4),
            onset_triggered=onset_triggered,
            offset_triggered=offset_triggered,
        )


class HealthMetricsTracker:
    """Ses yakalama hattının canlı akustik ve kuyruk sağlığı sayaçlarını tutar."""

    def __init__(self) -> None:
        self.reset()

    def reset(self, preserve_noise_floor: bool = False) -> None:
        prev_floor = getattr(self, "last_noise_floor_rms", 0.0) if preserve_noise_floor else 0.0
        self.total_frames: int = 0
        self.silence_frames: int = 0
        self.clipped_frames: int = 0
        self.dropped_frames: int = 0
        self.sum_rms: float = 0.0
        self.peak_rms: float = 0.0
        self.last_snr_db: Optional[float] = None
        self.last_noise_floor_rms: float = prev_floor
        self.last_zcr: float = 0.0

    def record_frame(
        self,
        rms_level: float,
        is_clipped: bool,
        is_silence: bool,
        snr_db: Optional[float],
        noise_floor_rms: float,
        zcr: float = 0.0,
    ) -> None:
        self.total_frames += 1
        if is_silence:
            self.silence_frames += 1
        if is_clipped:
            self.clipped_frames += 1
        self.sum_rms += rms_level
        if rms_level > self.peak_rms:
            self.peak_rms = rms_level
        self.last_snr_db = snr_db
        self.last_noise_floor_rms = noise_floor_rms
        self.last_zcr = zcr

    def record_drop(self, count: int = 1) -> None:
        if count > 0:
            self.dropped_frames += count

    def snapshot(self, calibrated: bool) -> AudioHealthMetrics:
        if self.total_frames > 0:
            avg_rms = round(self.sum_rms / self.total_frames, 6)
            clipping_ratio = round(self.clipped_frames / self.total_frames, 4)
            silence_ratio = round(self.silence_frames / self.total_frames, 4)
        else:
            avg_rms = 0.0
            clipping_ratio = 0.0
            silence_ratio = 0.0

        return AudioHealthMetrics(
            noise_floor_rms=round(self.last_noise_floor_rms, 6),
            avg_rms=avg_rms,
            peak_rms=round(self.peak_rms, 6),
            snr_db=self.last_snr_db,
            clipping_ratio=clipping_ratio,
            dropped_frames=self.dropped_frames,
            silence_ratio=silence_ratio,
            total_frames=self.total_frames,
            calibrated=calibrated,
        )
