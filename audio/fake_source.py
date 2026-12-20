"""
K1 — Sahte Mikrofon Sağlayıcısı (`audio/fake_source.py`)
Gerçek mikrofon donanımı olmadan `AudioFrame` v1.1.0 akışını, sınırlı kuyruk
davranışını, telemetri metriklerini, DSP/Wiener/AGC istatistiklerini, canlı cihaz
değişimini ve cihaz hatalarını (`device_not_found`, `mic_permission_denied`,
`device_lost`) test etmek için kullanılan sahte sağlayıcı.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Deque, Dict, List, Optional

from audio.dsp import HealthMetricsTracker
from contracts.models import AudioConfig, AudioFrame, AudioHealthMetrics, ErrorCode


class FakeAudioSource:
    """AudioSourceProtocol ve Hafta 3-4 telemetri/DSP arayüzünü uygulayan sahte mikrofon kaynağı."""

    _EPS: float = 1e-6

    def __init__(
        self,
        config: Optional[AudioConfig] = None,
        simulated_error: Optional[ErrorCode] = None,
        simulate_error: Optional[ErrorCode] = None,
        enable_spectral_denoise: bool = True,
        enable_agc: bool = True,
    ) -> None:
        self._config = config or AudioConfig()
        self._simulated_error = simulated_error if simulated_error is not None else simulate_error
        self._enable_spectral_denoise: bool = bool(enable_spectral_denoise)
        self._enable_agc: bool = bool(enable_agc)
        self._last_error: Optional[ErrorCode] = None
        self._running = False
        self._sequence_id = 0
        self._queue: Deque[AudioFrame] = deque(maxlen=max(1, self._config.queue_max_frames))
        self._noise_floor_rms: float = max(1e-4, self._config.silence_threshold * 0.25)
        self._calibrated: bool = False
        self._health: HealthMetricsTracker = HealthMetricsTracker()

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def last_error(self) -> Optional[ErrorCode]:
        """Son oluşan standart hata kodunu döndürür (yoksa `None`)."""
        return self._last_error

    @property
    def queue_size(self) -> int:
        """Kuyrukta bekleyen çerçeve sayısını döndürür."""
        return len(self._queue)

    @property
    def spectral_denoise_enabled(self) -> bool:
        return self._enable_spectral_denoise

    @property
    def agc_enabled(self) -> bool:
        return self._enable_agc

    def set_simulated_error(self, error: Optional[ErrorCode]) -> None:
        """Çalışma zamanında hata simülasyonunu günceller veya temizler."""
        self._simulated_error = error

    def simulate_device_lost(self) -> None:
        """Aktif dinleme sırasında cihaz kopması (`device_lost`) simülasyonunu tetikler."""
        self._simulated_error = ErrorCode.DEVICE_LOST

    def list_devices(self) -> List[Dict[str, object]]:
        if self._simulated_error == ErrorCode.DEVICE_NOT_FOUND:
            return []
        return [
            {
                "id": 0,
                "name": "Sahte Mikrofon (16 kHz Mono Test Kaynağı)",
                "max_input_channels": 1,
                "default_samplerate": 16000,
            }
        ]

    def calibrate_noise_floor(self, duration_ms: int = 800) -> float:
        """Sahte ortam gürültüsü kalibrasyonu uygular ve `calibrated=True` işaretler."""
        del duration_ms
        if self._simulated_error == ErrorCode.DEVICE_NOT_FOUND:
            self._last_error = ErrorCode.DEVICE_NOT_FOUND
            raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value)
        if self._simulated_error == ErrorCode.MIC_PERMISSION_DENIED:
            self._last_error = ErrorCode.MIC_PERMISSION_DENIED
            raise PermissionError(ErrorCode.MIC_PERMISSION_DENIED.value)

        self._noise_floor_rms = round(max(1e-4, self._config.silence_threshold * 0.25), 6)
        self._calibrated = True
        self._health.last_noise_floor_rms = self._noise_floor_rms
        return self._noise_floor_rms

    def get_health_metrics(self) -> AudioHealthMetrics:
        """Sahte mikrofon kaynağının canlı akustik ve kuyruk sağlığı telemetrisini döndürür."""
        return self._health.snapshot(calibrated=self._calibrated)

    def get_dsp_stats(self) -> Dict[str, object]:
        """Sahte mikrofon kaynağının DSP/Wiener/AGC özet istatistiklerini döndürür."""
        return {
            "processed_frames": self._health.total_frames,
            "avg_frame_time_ms": 0.0,
            "max_frame_time_ms": 0.0,
            "avg_suppression_db": 0.0,
            "last_suppression_db": 0.0,
            "current_agc_gain": 1.0,
            "spectral_denoise_enabled": self._enable_spectral_denoise,
            "agc_enabled": self._enable_agc,
            "fft_size": 256,
            "hop_size": 128,
            "ola_latency_samples": 192 if self._enable_spectral_denoise else 0,
        }

    def switch_device(self, device_id: Optional[int | str]) -> None:
        """Sahte mikrofon kaynağında canlı cihaz değişimini doğrular ve uygular."""
        if self._simulated_error == ErrorCode.DEVICE_NOT_FOUND:
            self._last_error = ErrorCode.DEVICE_NOT_FOUND
            raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value)

        valid_values = (None, 0, "0", "Sahte Mikrofon (16 kHz Mono Test Kaynağı)")
        if device_id not in valid_values:
            self._last_error = ErrorCode.DEVICE_NOT_FOUND
            raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value)

        resolved_id = 0 if device_id in (0, "0", "Sahte Mikrofon (16 kHz Mono Test Kaynağı)") else None
        self._config = AudioConfig(
            sample_rate=self._config.sample_rate,
            channels=self._config.channels,
            frame_duration_ms=self._config.frame_duration_ms,
            queue_max_frames=self._config.queue_max_frames,
            device_id=resolved_id,
            silence_threshold=self._config.silence_threshold,
            vad_hangover_frames=self._config.vad_hangover_frames,
            clip_threshold=self._config.clip_threshold,
        )
        self._calibrated = False
        if self._running:
            self._queue.clear()
            self._sequence_id = 0
            self._health.reset(preserve_noise_floor=False)
            self._enqueue_sample_frame(is_silence=False, rms_level=0.25)

    def start(self, config: Optional[AudioConfig] = None) -> None:
        if config is not None:
            self._config = config
            self._queue = deque(maxlen=max(1, self._config.queue_max_frames))

        if self._simulated_error == ErrorCode.MIC_PERMISSION_DENIED:
            self._last_error = ErrorCode.MIC_PERMISSION_DENIED
            raise PermissionError(ErrorCode.MIC_PERMISSION_DENIED.value)
        if self._simulated_error == ErrorCode.DEVICE_NOT_FOUND or (
            self._config.device_id is not None
            and self._config.device_id
            not in (0, "0", "Sahte Mikrofon (16 kHz Mono Test Kaynağı)")
        ):
            self._last_error = ErrorCode.DEVICE_NOT_FOUND
            raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value)

        # İki kez start çağrıldığında ikinci akış açılmaz (idempotent)
        if self._running:
            return

        self._running = True
        self._last_error = None
        self._sequence_id = 0
        self._queue.clear()
        self._health.reset(preserve_noise_floor=self._calibrated)
        self._enqueue_sample_frame(is_silence=False, rms_level=0.25)

    def stop(self) -> None:
        self._running = False
        self._sequence_id = 0
        self._queue.clear()

    def push_fake_frame(
        self,
        pcm_bytes: Optional[bytes] = None,
        is_silence: bool = False,
        rms_level: Optional[float] = None,
        peak_level: Optional[float] = None,
    ) -> AudioFrame:
        """Test amacıyla kuyruğa tek bir sahte AudioFrame ekler."""
        eff_rms = (0.0 if is_silence else 0.3) if rms_level is None else float(rms_level)
        return self._enqueue_sample_frame(
            pcm_bytes=pcm_bytes,
            is_silence=is_silence,
            rms_level=eff_rms,
            peak_level=peak_level,
        )

    def read_frame(self, timeout_ms: int = 200) -> Optional[AudioFrame]:
        del timeout_ms
        if not self._running:
            return None
        if self._simulated_error == ErrorCode.DEVICE_LOST:
            self._last_error = ErrorCode.DEVICE_LOST
            # KURAL 3: Sonsuz döngüye girmeden akışı kapat; yeniden start() çağrıldığında temiz başlasın
            self._simulated_error = None
            self.stop()
            raise RuntimeError(ErrorCode.DEVICE_LOST.value)
        if not self._queue:
            return self._enqueue_sample_frame(is_silence=True, rms_level=0.005)
        return self._queue.popleft()

    def _enqueue_sample_frame(
        self,
        pcm_bytes: Optional[bytes] = None,
        is_silence: bool = False,
        rms_level: float = 0.0,
        peak_level: Optional[float] = None,
    ) -> AudioFrame:
        self._sequence_id += 1
        byte_count = self._config.frames_per_buffer * 2  # 16-bit mono = 2 byte/sample
        raw = pcm_bytes if pcm_bytes is not None else (b"\x00" * byte_count)
        eff_peak = (
            min(1.0, round(rms_level * 1.4142, 4))
            if peak_level is None
            else min(1.0, max(0.0, round(float(peak_level), 4)))
        )
        is_clipped = eff_peak >= self._config.clip_threshold
        snr_db = round(
            20.0
            * math.log10(
                max(rms_level, self._EPS) / max(self._noise_floor_rms, self._EPS)
            ),
            2,
        )
        voice_active = not is_silence

        frame = AudioFrame(
            pcm_bytes=raw,
            sample_rate=self._config.sample_rate,
            channels=self._config.channels,
            sequence_id=self._sequence_id,
            rms_level=round(rms_level, 6),
            is_silence=is_silence,
            peak_level=eff_peak,
            is_clipped=is_clipped,
            noise_floor_rms=round(self._noise_floor_rms, 6),
            snr_db=snr_db,
            voice_active=voice_active,
        )
        self._health.record_frame(
            rms_level=frame.rms_level,
            is_clipped=frame.is_clipped,
            is_silence=frame.is_silence,
            snr_db=frame.snr_db,
            noise_floor_rms=frame.noise_floor_rms,
        )
        # Sessizlikte kuyruk şişmesini önle (Hafta 2 K1 kuralı)
        if not (is_silence and len(self._queue) > 0 and self._queue[-1].is_silence):
            if self._queue.maxlen is not None and len(self._queue) >= self._queue.maxlen:
                self._health.record_drop(1)
            self._queue.append(frame)
        return frame
