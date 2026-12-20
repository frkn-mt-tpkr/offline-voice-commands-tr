"""
K1 — Gerçek Mikrofon Yakalama Modülü (`audio/capture.py`)
İzinli Sahip: Katılımcı 1 (K1)

Hafta 1-4 Görev Özeti:
- `sounddevice` ile 16 kHz mono PCM ses çerçeveleri (`AudioFrame`) üretmek.
- Çerçeveler arası durum koruyucu 1. derece IIR DC-Blocker yüksek geçiren filtre uygulamak.
- Saf Python Radix-2 FFT + %50 OLA + Decision-Directed Wiener spektral gürültü bastırma.
- Medyan/kırpılmış `calibrate_noise_floor()` + yalnızca SILENCE durumunda güncellenen EMA/PSD takibi.
- Çift özellikli (RMS + ZCR) histerezisli VAD + Hangover durum makinesi ve 200 ms Pre-Roll tamponu.
- VAD-kapılı Soft-Knee AGC ve `tanh` tepe sınırlayıcı (noise pumping korumalı).
- `AudioFrame` v1.1.0 telemetri alanları, `get_health_metrics()`, `get_dsp_stats()` ve canlı `switch_device()`.
- Cihaz yok, izin reddi ve cihaz kopması durumlarında standart `ErrorCode` üretmek (sonsuz döngüsüz).
- GİZLİLİK: Ham ses verisini asla diske (.wav / .pcm) yazmamak.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional

from audio.dsp import (
    AdaptiveVadProcessor,
    DCBlockerFilter,
    HealthMetricsTracker,
    VadState,
    measure_pcm_metrics,
)
from audio.spectral import SpectralWienerDenoiser, VadGatedAGC
from contracts.models import AudioConfig, AudioFrame, AudioHealthMetrics, ErrorCode

try:
    import sounddevice as sd
except Exception:  # pragma: no cover - PortAudio / sounddevice kurulu olmayan ortamlar için
    sd = None  # type: ignore[assignment]


class MicrophoneAudioSource:
    """Gerçek mikrofon yakalama, gerçek zamanlı DSP/Wiener/VAD/AGC ve telemetri sınıfı (`AudioSourceProtocol` uyumlu)."""

    _EPS: float = 1e-6

    def __init__(
        self,
        config: Optional[AudioConfig] = None,
        silence_threshold: Optional[float] = None,
        enable_spectral_denoise: bool = True,
        enable_agc: bool = True,
    ) -> None:
        self._config: AudioConfig = config or AudioConfig()
        eff_silence = (
            float(silence_threshold)
            if silence_threshold is not None
            else float(self._config.silence_threshold)
        )
        self._silence_threshold: float = eff_silence
        self._enable_spectral_denoise: bool = bool(enable_spectral_denoise)
        self._enable_agc: bool = bool(enable_agc)

        self._running: bool = False
        self._switching: bool = False
        self._sequence_id: int = 0
        self._queue: Deque[AudioFrame] = deque(maxlen=max(1, self._config.queue_max_frames))
        self._condition: threading.Condition = threading.Condition()
        self._switch_lock: threading.RLock = threading.RLock()
        self._stream: Optional[Any] = None
        self._last_error: Optional[ErrorCode] = None

        pre_roll_frames = max(1, round(200 / max(1, self._config.frame_duration_ms)))
        self._dc_blocker: DCBlockerFilter = DCBlockerFilter(
            r=0.995,
            clip_threshold=self._config.clip_threshold,
        )
        self._denoiser: SpectralWienerDenoiser = SpectralWienerDenoiser(
            fft_size=256,
            hop_size=128,
            frame_samples=self._config.frames_per_buffer,
        )
        self._vad: AdaptiveVadProcessor = AdaptiveVadProcessor(
            silence_threshold=self._silence_threshold,
            hangover_frames=self._config.vad_hangover_frames,
            ema_alpha=0.95,
            pre_roll_frames=pre_roll_frames,
        )
        self._agc: VadGatedAGC = VadGatedAGC(
            target_rms=0.12,
            min_gain=0.5,
            max_gain=4.0,
        )
        self._health: HealthMetricsTracker = HealthMetricsTracker()

        self._calibration_samples: Optional[List[float]] = None
        self._calibration_target: int = 0

        self._dsp_frame_count: int = 0
        self._dsp_total_time_ms: float = 0.0
        self._dsp_max_time_ms: float = 0.0

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def last_error(self) -> Optional[ErrorCode]:
        """Son oluşan standart mikrofon hata kodunu döndürür (yoksa `None`)."""
        return self._last_error

    @property
    def queue_size(self) -> int:
        """Bellekteki sınırlı halka kuyrukta bekleyen çerçeve sayısını döndürür."""
        with self._condition:
            return len(self._queue)

    @property
    def vad_state(self) -> VadState:
        """VAD durum makinesinin anlık durumunu döndürür."""
        with self._condition:
            return self._vad.state

    @property
    def last_zcr(self) -> float:
        """Son işlenen çerçevenin Zero-Crossing Rate (ZCR) değerini döndürür."""
        with self._condition:
            return self._health.last_zcr

    @property
    def noise_floor_rms(self) -> float:
        """Adaptif gürültü tabanı RMS kestirimini döndürür."""
        with self._condition:
            return self._vad.noise_floor_rms

    @property
    def spectral_denoise_enabled(self) -> bool:
        return self._enable_spectral_denoise

    @property
    def agc_enabled(self) -> bool:
        return self._enable_agc

    def list_devices(self) -> List[Dict[str, object]]:
        """Kullanılabilir ses giriş (mikrofon) cihazlarını listeler."""
        if sd is None:
            return []

        try:
            raw_devices = sd.query_devices()
        except Exception:
            return []

        if isinstance(raw_devices, dict):
            device_entries = [raw_devices]
        else:
            device_entries = list(raw_devices)

        input_devices: List[Dict[str, object]] = []
        for idx, dev in enumerate(device_entries):
            max_in = int(dev.get("max_input_channels", 0))
            if max_in > 0:
                device_index = int(dev.get("index", idx))
                input_devices.append(
                    {
                        "id": device_index,
                        "name": str(dev.get("name", f"Cihaz #{device_index}")),
                        "max_input_channels": max_in,
                        "default_samplerate": int(round(float(dev.get("default_samplerate", 16000)))),
                    }
                )
        return input_devices

    def _reset_dsp_stats_locked(self) -> None:
        self._dsp_frame_count = 0
        self._dsp_total_time_ms = 0.0
        self._dsp_max_time_ms = 0.0

    def start(self, config: Optional[AudioConfig] = None) -> None:
        """16 kHz mono PCM RawInputStream başlatır (idempotent ve kopma sonrası temiz başlangıç)."""
        with self._switch_lock:
            if self._running:
                return

            prev_device = self._config.device_id
            if config is not None:
                self._config = config
                self._silence_threshold = float(self._config.silence_threshold)

            same_device = self._config.device_id == prev_device
            pre_roll_frames = max(1, round(200 / max(1, self._config.frame_duration_ms)))

            with self._condition:
                self._queue = deque(maxlen=max(1, self._config.queue_max_frames))
                self._queue.clear()
                self._last_error = None
                self._sequence_id = 0
                self._dc_blocker = DCBlockerFilter(
                    r=0.995,
                    clip_threshold=self._config.clip_threshold,
                )
                if self._denoiser.fft_size != 256 or (
                    self._config.frames_per_buffer != self._denoiser._frame_samples
                ):
                    self._denoiser = SpectralWienerDenoiser(
                        fft_size=256,
                        hop_size=128,
                        frame_samples=self._config.frames_per_buffer,
                    )
                else:
                    self._denoiser.reset(
                        preserve_noise_psd=same_device and self._vad.calibrated
                    )
                self._agc.reset()
                self._vad.configure(
                    silence_threshold=self._silence_threshold,
                    hangover_frames=self._config.vad_hangover_frames,
                    pre_roll_frames=pre_roll_frames,
                )
                self._vad.reset(preserve_calibration=same_device and self._vad.calibrated)
                self._health.reset(preserve_noise_floor=same_device and self._vad.calibrated)
                self._reset_dsp_stats_locked()
                if self._vad.calibrated:
                    self._health.last_noise_floor_rms = self._vad.noise_floor_rms

            self._cleanup_stream()
            stream = self._open_input_stream(self._config)
            self._stream = stream
            self._running = True

    def _stop_internal(self, preserve_calibration: bool = False) -> None:
        """Akışı kapatır ve tüm DSP/OLA/Wiener/VAD/Pre-Roll/AGC tamponlarını sıfır artıkla temizler."""
        with self._switch_lock:
            self._running = False
            self._cleanup_stream()
            with self._condition:
                self._queue.clear()
                self._sequence_id = 0
                self._dc_blocker.reset()
                self._denoiser.reset(preserve_noise_psd=preserve_calibration)
                self._vad.reset(preserve_calibration=preserve_calibration)
                self._agc.reset()
                self._calibration_samples = None
                self._calibration_target = 0
                self._condition.notify_all()

    def stop(self) -> None:
        """Ses akışını güvenli biçimde durdurur, kaynakları serbest bırakır ve tüm tamponları sıfırlar."""
        self._stop_internal(preserve_calibration=False)

    def switch_device(self, device_id: Optional[int | str]) -> None:
        """
        Akış aktifken sızıntısız ve kilitlenmesiz biçimde canlı mikrofon değiştirir.
        Akış kapalıysa yalnızca yapılandırmadaki `device_id` değerini günceller.
        """
        with self._switch_lock:
            if sd is None:
                self._last_error = ErrorCode.DEVICE_NOT_FOUND
                raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value)

            devices = self.list_devices()
            if not devices:
                self._last_error = ErrorCode.DEVICE_NOT_FOUND
                raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value)

            # Yeni cihazı mevcut akışı kapatmadan önce doğrula
            try:
                resolved_id = self._resolve_device_id(device_id, devices)
            except RuntimeError:
                self._last_error = ErrorCode.DEVICE_NOT_FOUND
                raise

            new_config = AudioConfig(
                sample_rate=self._config.sample_rate,
                channels=self._config.channels,
                frame_duration_ms=self._config.frame_duration_ms,
                queue_max_frames=self._config.queue_max_frames,
                device_id=resolved_id,
                silence_threshold=self._config.silence_threshold,
                vad_hangover_frames=self._config.vad_hangover_frames,
                clip_threshold=self._config.clip_threshold,
            )

            was_running = self._running
            if not was_running:
                self._config = new_config
                with self._condition:
                    self._dc_blocker.reset()
                    self._denoiser.reset(preserve_noise_psd=False)
                    self._agc.reset()
                    self._vad.reset(preserve_calibration=False)
                    self._health.reset(preserve_noise_floor=False)
                    self._reset_dsp_stats_locked()
                return

            with self._condition:
                self._switching = True
                self._running = False
                self._queue.clear()
                self._vad.clear_pre_roll()
                self._condition.notify_all()

            try:
                self._cleanup_stream()
                with self._condition:
                    self._config = new_config
                    self._sequence_id = 0
                    self._last_error = None
                    self._dc_blocker = DCBlockerFilter(
                        r=0.995,
                        clip_threshold=new_config.clip_threshold,
                    )
                    self._denoiser.reset(preserve_noise_psd=False)
                    self._agc.reset()
                    self._vad.reset(preserve_calibration=False)
                    self._health.reset(preserve_noise_floor=False)
                    self._reset_dsp_stats_locked()

                new_stream = self._open_input_stream(new_config)
                self._stream = new_stream
                with self._condition:
                    self._running = True
                    self._switching = False
                    self._condition.notify_all()
            except Exception:
                with self._condition:
                    self._running = False
                    self._switching = False
                    self._condition.notify_all()
                self._cleanup_stream()
                raise

    def calibrate_noise_floor(self, duration_ms: int = 800) -> float:
        """
        Belirtilen süre boyunca (varsayılan 800 ms) ortam sesini örnekleyerek
        medyan/üst-%25 kırpılmış başlangıç gürültü tabanını (`noise_floor_rms`) ve
        frekans alanı gürültü PSD profilini kalibre eder.
        """
        target_frames = max(
            3, math.ceil(max(100, int(duration_ms)) / max(1, self._config.frame_duration_ms))
        )
        started_temporarily = False
        if not self._running:
            self.start()
            started_temporarily = True

        samples: List[float] = []
        try:
            with self._condition:
                self._calibration_samples = []
                self._calibration_target = target_frames

            deadline = time.monotonic() + max(0.5, (duration_ms / 1000.0) + 1.5)
            with self._condition:
                while (
                    self._calibration_samples is not None
                    and len(self._calibration_samples) < target_frames
                    and self._running
                    and self._last_error is None
                ):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self._condition.wait(timeout=remaining)

                if self._calibration_samples is not None:
                    samples = list(self._calibration_samples)
                self._calibration_samples = None
                self._calibration_target = 0
                lost = self._last_error == ErrorCode.DEVICE_LOST

            if lost:
                self.stop()
                raise RuntimeError(ErrorCode.DEVICE_LOST.value)

            with self._condition:
                noise_floor = self._vad.calibrate_from_rms(samples)
                self._health.last_noise_floor_rms = noise_floor
            return noise_floor
        finally:
            with self._condition:
                self._calibration_samples = None
                self._calibration_target = 0
            if started_temporarily:
                self._stop_internal(preserve_calibration=True)

    def get_health_metrics(self) -> AudioHealthMetrics:
        """Canlı akustik ve kuyruk sağlığı telemetrisini (`AudioHealthMetrics`) döndürür."""
        with self._condition:
            return self._health.snapshot(calibrated=self._vad.calibrated)

    def get_dsp_stats(self) -> Dict[str, object]:
        """Ortalama çerçeve işleme süresi (ms), spektral bastırma (dB) ve aktif AGC kazancını döndürür."""
        with self._condition:
            avg_ms = (
                round(self._dsp_total_time_ms / self._dsp_frame_count, 4)
                if self._dsp_frame_count > 0
                else 0.0
            )
            return {
                "processed_frames": self._dsp_frame_count,
                "avg_frame_time_ms": avg_ms,
                "max_frame_time_ms": round(self._dsp_max_time_ms, 4),
                "avg_suppression_db": (
                    self._denoiser.avg_suppression_db if self._enable_spectral_denoise else 0.0
                ),
                "last_suppression_db": (
                    self._denoiser.last_suppression_db if self._enable_spectral_denoise else 0.0
                ),
                "current_agc_gain": (
                    self._agc.current_gain if self._enable_agc else 1.0
                ),
                "spectral_denoise_enabled": self._enable_spectral_denoise,
                "agc_enabled": self._enable_agc,
                "fft_size": self._denoiser.fft_size,
                "hop_size": self._denoiser.hop_size,
                "ola_latency_samples": (
                    self._denoiser.latency_samples if self._enable_spectral_denoise else 0
                ),
            }

    def simulate_device_lost(self) -> None:
        """Dinleme sırasında mikrofon kopması (`device_lost`) durumunu kontrollü test etmek için tetikler."""
        with self._condition:
            if not self._running:
                return
            self._last_error = ErrorCode.DEVICE_LOST
            self._condition.notify_all()

    def read_frame(self, timeout_ms: int = 200) -> Optional[AudioFrame]:
        """Kuyruktan sıradaki `AudioFrame` nesnesini döndürür (yoksa `None`)."""
        if not self._running and not self._switching and self._last_error != ErrorCode.DEVICE_LOST:
            return None

        frame_duration_ms = max(1, int(self._config.frame_duration_ms))
        allow_blocking_wait = timeout_ms >= frame_duration_ms
        deadline = time.monotonic() + (
            max(0.0, timeout_ms / 1000.0) if allow_blocking_wait else 0.0
        )
        lost_detected = False

        with self._condition:
            while (
                allow_blocking_wait
                and not self._queue
                and (self._running or self._switching)
                and self._last_error is None
                and (
                    self._switching
                    or self._stream is None
                    or getattr(self._stream, "active", True)
                )
            ):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._condition.wait(timeout=remaining)

            if not self._switching and (
                self._last_error == ErrorCode.DEVICE_LOST
                or (
                    self._running
                    and self._stream is not None
                    and not getattr(self._stream, "active", True)
                )
            ):
                self._last_error = ErrorCode.DEVICE_LOST
                self._running = False
                self._queue.clear()
                self._vad.clear_pre_roll()
                lost_detected = True

        if lost_detected:
            self._cleanup_stream()
            raise RuntimeError(ErrorCode.DEVICE_LOST.value)

        with self._condition:
            if not self._running:
                return None

            if self._queue:
                return self._queue.popleft()

        return None

    def _open_input_stream(self, cfg: AudioConfig) -> Any:
        """Verilen `AudioConfig` ile yeni bir `sounddevice.RawInputStream` açar ve başlatır."""
        if sd is None:
            self._last_error = ErrorCode.DEVICE_NOT_FOUND
            raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value)

        devices = self.list_devices()
        if not devices:
            self._last_error = ErrorCode.DEVICE_NOT_FOUND
            raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value)

        try:
            target_device = self._resolve_device_id(cfg.device_id, devices)
        except RuntimeError:
            self._last_error = ErrorCode.DEVICE_NOT_FOUND
            raise

        try:
            stream = sd.RawInputStream(
                samplerate=cfg.sample_rate,
                blocksize=cfg.frames_per_buffer,
                device=target_device,
                channels=cfg.channels,
                dtype="int16",
                callback=self._audio_callback,
                finished_callback=self._on_stream_finished,
            )
            stream.start()
            return stream
        except PermissionError as exc:
            self._cleanup_stream()
            self._last_error = ErrorCode.MIC_PERMISSION_DENIED
            raise PermissionError(ErrorCode.MIC_PERMISSION_DENIED.value) from exc
        except Exception as exc:
            self._cleanup_stream()
            msg = str(exc).lower()
            if any(
                token in msg
                for token in ("permission", "access denied", "denied", "unauthorized")
            ):
                self._last_error = ErrorCode.MIC_PERMISSION_DENIED
                raise PermissionError(ErrorCode.MIC_PERMISSION_DENIED.value) from exc
            self._last_error = ErrorCode.DEVICE_NOT_FOUND
            raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value) from exc

    def _resolve_device_id(
        self,
        requested_device: Optional[int | str],
        devices: List[Dict[str, object]],
    ) -> Optional[int | str]:
        """İstenen cihaz kimliğini veya adını doğrular; geçersizse `device_not_found` üretir."""
        if requested_device is None:
            return None

        if isinstance(requested_device, int):
            if any(d.get("id") == requested_device for d in devices):
                return requested_device
            raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value)

        if isinstance(requested_device, str):
            normalized_req = requested_device.strip().lower()
            if not normalized_req:
                return None
            for d in devices:
                dev_name = str(d.get("name", "")).lower()
                if normalized_req == dev_name or normalized_req in dev_name:
                    return int(d["id"])  # type: ignore[arg-type]
            raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value)

        raise RuntimeError(ErrorCode.DEVICE_NOT_FOUND.value)

    def _enqueue_frame_locked(self, frame: AudioFrame) -> None:
        """Kilit altındayken çerçeveyi sınırlı kuyruğa ekler ve taşma varsa `dropped_frames` artırır."""
        if self._queue.maxlen is not None and len(self._queue) >= self._queue.maxlen:
            self._health.record_drop(1)
        self._queue.append(frame)

    def _process_pcm_bytes(self, pcm_bytes: bytes) -> None:
        """
        İşlem hattı:
        Ham PCM -> DC-Blocker -> Spektral Wiener Bastırma -> VAD + Pre-Roll
                -> VAD-Kapılı AGC & Limiter -> AudioFrame v1.1.0
        """
        t_start = time.perf_counter()

        # 1) DC-Blocker IIR yüksek geçiren filtre
        dc_metrics = self._dc_blocker.process(
            pcm_bytes,
            clip_threshold=self._config.clip_threshold,
        )
        stage_pcm = dc_metrics.filtered_pcm
        stage_metrics = dc_metrics

        with self._condition:
            if not self._running or self._last_error == ErrorCode.DEVICE_LOST:
                return

            is_calibrating = self._calibration_samples is not None
            prev_speech_active = self._vad.state != VadState.SILENCE

            # 2) Frekans alanında Wiener spektral gürültü bastırma (OLA)
            if self._enable_spectral_denoise:
                stage_pcm = self._denoiser.process(
                    stage_pcm,
                    is_speech=prev_speech_active,
                    force_noise_update=is_calibrating,
                )
                stage_metrics = measure_pcm_metrics(
                    stage_pcm,
                    clip_threshold=self._config.clip_threshold,
                )

            if self._calibration_samples is not None:
                self._calibration_samples.append(stage_metrics.rms_level)
                if len(self._calibration_samples) >= self._calibration_target:
                    self._condition.notify_all()

            # 3) Çift özellikli (RMS + ZCR) histerezisli VAD + Hangover
            decision = self._vad.step(stage_metrics.rms_level, stage_metrics.zcr)

            # 4) VAD-Kapılı Soft-Knee AGC + tanh Peak Limiter
            if self._enable_agc:
                final_pcm = self._agc.process(
                    stage_pcm,
                    rms_level=stage_metrics.rms_level,
                    voice_active=decision.voice_active,
                )
                final_metrics = measure_pcm_metrics(
                    final_pcm,
                    clip_threshold=self._config.clip_threshold,
                )
                eff_clipped = dc_metrics.is_clipped or final_metrics.is_clipped
                eff_snr_db = round(
                    20.0
                    * math.log10(
                        max(final_metrics.rms_level, self._EPS)
                        / max(decision.noise_floor_rms, self._EPS)
                    ),
                    2,
                )
            else:
                final_pcm = stage_pcm
                final_metrics = stage_metrics
                eff_clipped = dc_metrics.is_clipped or final_metrics.is_clipped
                eff_snr_db = decision.snr_db

            elapsed_ms = (time.perf_counter() - t_start) * 1000.0
            self._dsp_frame_count += 1
            self._dsp_total_time_ms += elapsed_ms
            if elapsed_ms > self._dsp_max_time_ms:
                self._dsp_max_time_ms = elapsed_ms

            self._health.record_frame(
                rms_level=final_metrics.rms_level,
                is_clipped=eff_clipped,
                is_silence=decision.is_silence,
                snr_db=eff_snr_db,
                noise_floor_rms=decision.noise_floor_rms,
                zcr=decision.zcr,
            )

            self._sequence_id += 1
            frame = AudioFrame(
                pcm_bytes=final_pcm,
                sample_rate=self._config.sample_rate,
                channels=self._config.channels,
                sequence_id=self._sequence_id,
                rms_level=final_metrics.rms_level,
                is_silence=decision.is_silence,
                peak_level=final_metrics.peak_level,
                is_clipped=eff_clipped,
                noise_floor_rms=decision.noise_floor_rms,
                snr_db=eff_snr_db,
                voice_active=decision.voice_active,
            )

            if decision.onset_triggered:
                # SILENCE -> SPEECH: 200 ms Pre-Roll tamponunu artan sequence_id sırasıyla aktar
                for pre_frame in self._vad.drain_pre_roll():
                    self._enqueue_frame_locked(pre_frame)
                self._enqueue_frame_locked(frame)
                self._condition.notify_all()
            elif decision.voice_active:
                self._enqueue_frame_locked(frame)
                self._condition.notify_all()
            elif decision.offset_triggered:
                # Konuşma bitiş sınır çerçevesi (HANGOVER -> SILENCE) ana kuyruğa 1 kez iletilir
                self._enqueue_frame_locked(frame)
                self._condition.notify_all()
            else:
                # Süregelen sessizlikte ana kuyruğu şişirme; son 200 ms'yi Pre-Roll'da tut
                self._vad.push_pre_roll(frame)

    def _audio_callback(
        self,
        indata: Any,
        frames: int,
        time_info: Any,
        status: Any,
    ) -> None:
        """PortAudio arka plan iş parçacığından gelen ham PCM verisini DSP/Wiener/VAD/AGC hattına iletir."""
        del frames, time_info
        if not self._running or self._switching:
            return

        if status:
            status_text = str(status).lower()
            if any(
                err_word in status_text
                for err_word in ("underflow", "aborted", "device", "disconnected", "lost", "closed")
            ):
                with self._condition:
                    self._last_error = ErrorCode.DEVICE_LOST
                    self._condition.notify_all()
                return

        try:
            pcm_bytes = bytes(indata)
        except Exception:
            with self._condition:
                self._last_error = ErrorCode.DEVICE_LOST
                self._condition.notify_all()
            return

        if not pcm_bytes:
            with self._condition:
                self._last_error = ErrorCode.DEVICE_LOST
                self._condition.notify_all()
            return

        self._process_pcm_bytes(pcm_bytes)

    def _on_stream_finished(self) -> None:
        """Akış beklenmedik şekilde sonlandığında (örn. mikrofon çıkarıldığında) tetiklenir."""
        with self._condition:
            if self._running and not self._switching:
                self._last_error = ErrorCode.DEVICE_LOST
            self._condition.notify_all()

    def _cleanup_stream(self) -> None:
        """PortAudio akış nesnesini güvenli biçimde kapatır ve serbest bırakır."""
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

    @staticmethod
    def _calculate_rms_int16(pcm_bytes: bytes) -> float:
        """Geriye dönük uyumluluk için 16-bit mono PCM'den normalize [0.0, 1.0] RMS hesaplar."""
        sample_count = len(pcm_bytes) // 2
        if sample_count <= 0:
            return 0.0
        temp_filter = DCBlockerFilter(r=0.995)
        return round(temp_filter.process(pcm_bytes).rms_level, 4)
