"""
K1 — Gerçek Mikrofon Yakalama Modülü (`audio/capture.py`)
İzinli Sahip: Katılımcı 1 (K1)

Hafta 1-3 Görev Özeti:
- `sounddevice` ile 16 kHz mono PCM ses çerçeveleri (`AudioFrame`) üretmek.
- Çerçeveler arası durum koruyucu 1. derece IIR DC-Blocker yüksek geçiren filtre uygulamak.
- Medyan/kırpılmış `calibrate_noise_floor()` + yalnızca SILENCE durumunda güncellenen EMA takibi.
- Çift özellikli (RMS + ZCR) histerezisli VAD + Hangover durum makinesi ve 200 ms Pre-Roll tamponu.
- `AudioFrame` v1.1.0 telemetri alanları, `get_health_metrics()` ve canlı `switch_device()`.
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
)
from contracts.models import AudioConfig, AudioFrame, AudioHealthMetrics, ErrorCode

try:
    import sounddevice as sd
except Exception:  # pragma: no cover - PortAudio / sounddevice kurulu olmayan ortamlar için
    sd = None  # type: ignore[assignment]


class MicrophoneAudioSource:
    """Gerçek mikrofon yakalama, gerçek zamanlı DSP/VAD ve telemetri sınıfı (`AudioSourceProtocol` uyumlu)."""

    def __init__(
        self,
        config: Optional[AudioConfig] = None,
        silence_threshold: Optional[float] = None,
    ) -> None:
        self._config: AudioConfig = config or AudioConfig()
        eff_silence = (
            float(silence_threshold)
            if silence_threshold is not None
            else float(self._config.silence_threshold)
        )
        self._silence_threshold: float = eff_silence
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
        self._vad: AdaptiveVadProcessor = AdaptiveVadProcessor(
            silence_threshold=self._silence_threshold,
            hangover_frames=self._config.vad_hangover_frames,
            ema_alpha=0.95,
            pre_roll_frames=pre_roll_frames,
        )
        self._health: HealthMetricsTracker = HealthMetricsTracker()

        self._calibration_samples: Optional[List[float]] = None
        self._calibration_target: int = 0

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
                self._vad.configure(
                    silence_threshold=self._silence_threshold,
                    hangover_frames=self._config.vad_hangover_frames,
                    pre_roll_frames=pre_roll_frames,
                )
                self._vad.reset(preserve_calibration=same_device and self._vad.calibrated)
                self._health.reset(preserve_noise_floor=same_device and self._vad.calibrated)
                if self._vad.calibrated:
                    self._health.last_noise_floor_rms = self._vad.noise_floor_rms

            self._cleanup_stream()
            stream = self._open_input_stream(self._config)
            self._stream = stream
            self._running = True

    def stop(self) -> None:
        """Ses akışını güvenli biçimde durdurur, kaynakları serbest bırakır ve kuyruğu temizler."""
        with self._switch_lock:
            self._running = False
            self._cleanup_stream()
            with self._condition:
                self._queue.clear()
                self._vad.clear_pre_roll()
                self._calibration_samples = None
                self._calibration_target = 0
                self._condition.notify_all()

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
                    self._vad.reset(preserve_calibration=False)
                    self._health.reset(preserve_noise_floor=False)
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
                    self._vad.reset(preserve_calibration=False)
                    self._health.reset(preserve_noise_floor=False)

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
        medyan/üst-%25 kırpılmış başlangıç gürültü tabanını (`noise_floor_rms`) hesaplar.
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
                self.stop()

    def get_health_metrics(self) -> AudioHealthMetrics:
        """Canlı akustik ve kuyruk sağlığı telemetrisini (`AudioHealthMetrics`) döndürür."""
        with self._condition:
            return self._health.snapshot(calibrated=self._vad.calibrated)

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
        Ham 16-bit PCM baytlarını DC-Blocker + çift özellikli VAD + Pre-Roll hattından
        geçirerek `AudioFrame` v1.1.0 üretir ve yalnızca bellekteki kuyruğa yönlendirir.
        """
        metrics = self._dc_blocker.process(
            pcm_bytes,
            clip_threshold=self._config.clip_threshold,
        )

        with self._condition:
            if not self._running or self._last_error == ErrorCode.DEVICE_LOST:
                return

            if self._calibration_samples is not None:
                self._calibration_samples.append(metrics.rms_level)
                if len(self._calibration_samples) >= self._calibration_target:
                    self._condition.notify_all()

            decision = self._vad.step(metrics.rms_level, metrics.zcr)
            self._health.record_frame(
                rms_level=metrics.rms_level,
                is_clipped=metrics.is_clipped,
                is_silence=decision.is_silence,
                snr_db=decision.snr_db,
                noise_floor_rms=decision.noise_floor_rms,
                zcr=decision.zcr,
            )

            self._sequence_id += 1
            frame = AudioFrame(
                pcm_bytes=metrics.filtered_pcm,
                sample_rate=self._config.sample_rate,
                channels=self._config.channels,
                sequence_id=self._sequence_id,
                rms_level=metrics.rms_level,
                is_silence=decision.is_silence,
                peak_level=metrics.peak_level,
                is_clipped=metrics.is_clipped,
                noise_floor_rms=decision.noise_floor_rms,
                snr_db=decision.snr_db,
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
        """PortAudio arka plan iş parçacığından gelen ham PCM verisini DSP/VAD hattına iletir."""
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
