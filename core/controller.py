"""
Lider — Uygulama Koordinatörü / Glue Code (`core/controller.py`)
Sahip: Proje Lideri

`audio/` (K1), `recognition/` (K2), `commands/` (K3) ve `ui/` (K3)
modüllerini ortak sözleşmeler (`contracts/`) üzerinden birbirine bağlar.
Arka plan ses/tanıma iş parçacığı ile UI donmadan canlı akış sağlar.
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Dict, List, Optional

from audio.capture import MicrophoneAudioSource
from audio.fake_source import FakeAudioSource
from commands.executor import SafeCommandExecutor
from commands.matcher import AllowlistCommandMatcher
from contracts.interfaces import (
    AudioSourceProtocol,
    CommandExecutorProtocol,
    CommandMatcherProtocol,
    SpeechRecognizerProtocol,
)
from contracts.models import (
    AppEvent,
    AudioConfig,
    CommandId,
    CommandIntent,
    CommandResult,
    ErrorCode,
    ListeningState,
)
from core.config import AppSettings
from recognition.fake_recognizer import FakeSpeechRecognizer
from recognition.vosk_recognizer import VoskSpeechRecognizer


class AppController:
    """Modüller arası canlı veri akışını ve güvenli komut yürütmesini koordine eder."""

    def __init__(
        self,
        settings: AppSettings,
        audio_source: Optional[AudioSourceProtocol] = None,
        recognizer: Optional[SpeechRecognizerProtocol] = None,
        matcher: Optional[CommandMatcherProtocol] = None,
        executor: Optional[CommandExecutorProtocol] = None,
        use_real_providers: bool = False,
    ) -> None:
        self.settings = settings
        if audio_source is not None:
            self.audio_source: AudioSourceProtocol = audio_source
        elif use_real_providers and not settings.use_fake_providers_by_default:
            self.audio_source = MicrophoneAudioSource(settings.to_audio_config())
        else:
            self.audio_source = FakeAudioSource(settings.to_audio_config())

        if recognizer is not None:
            self.recognizer: SpeechRecognizerProtocol = recognizer
        elif use_real_providers and not settings.use_fake_providers_by_default:
            self.recognizer = VoskSpeechRecognizer(
                model_path=settings.model_path,
                sample_rate=settings.sample_rate,
                min_confidence=settings.min_confidence,
            )
        else:
            self.recognizer = FakeSpeechRecognizer(
                min_confidence=settings.min_confidence
            )

        self.matcher: CommandMatcherProtocol = matcher or AllowlistCommandMatcher(
            min_confidence=settings.min_confidence
        )
        self.executor: CommandExecutorProtocol = executor or SafeCommandExecutor()

        self.state = ListeningState.IDLE
        self.event_log: List[AppEvent] = []
        self._ui_queue: "queue.Queue[AppEvent]" = queue.Queue(maxsize=200)
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._selected_device_id: Optional[int | str] = None
        self._device_map: Dict[str, int | str] = {}
        self._register_default_safe_actions()

    def _register_default_safe_actions(self) -> None:
        """4 izinli komut için varsayılan güvenli uygulama içi callback'leri bağlar."""
        self.executor.register_action(
            CommandId.STOP_LISTENING,
            lambda: self._action_stop_listening(),
        )
        self.executor.register_action(
            CommandId.DELETE_LAST_SENTENCE,
            lambda: "Son nihai cümle metin alanından kaldırıldı.",
        )
        self.executor.register_action(
            CommandId.CLEAR_TEXT,
            lambda: "Metin alanının tamamı güvenli biçimde temizlendi.",
        )
        self.executor.register_action(
            CommandId.SAVE_TEXT,
            lambda: "Metin kullanıcının seçtiği konuma .txt olarak kaydedildi.",
        )

    def _emit_ui_event(self, event: AppEvent) -> None:
        self.event_log.append(event)
        try:
            self._ui_queue.put_nowait(event)
        except queue.Full:
            try:
                self._ui_queue.get_nowait()
                self._ui_queue.put_nowait(event)
            except queue.Empty:
                pass

    def poll_ui_events(self, max_items: int = 25) -> List[AppEvent]:
        """UI ana iş parçacığının (Tkinter after) tüketmesi için bekleyen olayları döndürür."""
        items: List[AppEvent] = []
        for _ in range(max_items):
            try:
                items.append(self._ui_queue.get_nowait())
            except queue.Empty:
                break
        return items

    def _action_stop_listening(self) -> str:
        self.stop_listening()
        return "Dinleme durduruldu ve mikrofon kapatıldı."

    def list_device_names(self) -> List[str]:
        devices = self.audio_source.list_devices()
        self._device_map.clear()
        if not devices:
            return ["Mikrofon bulunamadı"]
        names: List[str] = []
        for d in devices:
            dev_id = d.get("id", 0)
            label = str(d.get("name", f"Cihaz #{dev_id}"))
            if label in self._device_map:
                label = f"{label} (#{dev_id})"
            self._device_map[label] = dev_id  # type: ignore[assignment]
            names.append(label)
        return names

    def select_device_by_name(self, device_label: str) -> None:
        if device_label in self._device_map:
            self._selected_device_id = self._device_map[device_label]

    def start_listening(self, background_loop: bool = False) -> None:
        cfg: AudioConfig = AudioConfig(
            sample_rate=self.settings.sample_rate,
            channels=self.settings.channels,
            frame_duration_ms=self.settings.frame_duration_ms,
            queue_max_frames=self.settings.queue_max_frames,
            device_id=self._selected_device_id,
        )
        try:
            self.audio_source.start(cfg)
        except PermissionError:
            self.state = ListeningState.ERROR
            self._emit_ui_event(
                AppEvent(
                    event_type="audio_error",
                    source="audio",
                    error_code=ErrorCode.MIC_PERMISSION_DENIED,
                )
            )
            raise
        except RuntimeError as exc:
            self.state = ListeningState.ERROR
            code_val = str(exc)
            err = (
                ErrorCode.DEVICE_LOST
                if ErrorCode.DEVICE_LOST.value in code_val
                else ErrorCode.DEVICE_NOT_FOUND
            )
            self._emit_ui_event(
                AppEvent(event_type="audio_error", source="audio", error_code=err)
            )
            raise

        self.state = ListeningState.LISTENING
        self._emit_ui_event(
            AppEvent(event_type="listening_started", source="controller")
        )

        if background_loop and (
            self._worker_thread is None or not self._worker_thread.is_alive()
        ):
            self._stop_event.clear()
            self._worker_thread = threading.Thread(
                target=self._streaming_worker,
                name="bilkod-audio-recognition-worker",
                daemon=True,
            )
            self._worker_thread.start()

    def _streaming_worker(self) -> None:
        """Arka planda ses çerçevelerini okuyup çevrimdışı tanıyıcıya iletir (UI donmaz)."""
        try:
            while not self._stop_event.is_set() and self.audio_source.is_running:
                try:
                    frame = self.audio_source.read_frame(timeout_ms=120)
                except RuntimeError as exc:
                    err = (
                        ErrorCode.DEVICE_LOST
                        if ErrorCode.DEVICE_LOST.value in str(exc)
                        else ErrorCode.DEVICE_NOT_FOUND
                    )
                    self.state = ListeningState.ERROR
                    self._emit_ui_event(
                        AppEvent(
                            event_type="audio_error",
                            source="audio",
                            error_code=err,
                        )
                    )
                    break

                if frame is None:
                    time.sleep(0.01)
                    continue

                self._emit_ui_event(
                    AppEvent(
                        event_type="audio_frame_telemetry",
                        source="audio",
                        payload={
                            "rms_level": frame.rms_level,
                            "peak_level": getattr(frame, "peak_level", 0.0),
                            "is_clipped": getattr(frame, "is_clipped", False),
                            "is_silence": frame.is_silence,
                            "snr_db": getattr(frame, "snr_db", None),
                        },
                    )
                )

                rec_result = self.recognizer.accept_frame(frame)
                if rec_result is None:
                    continue

                if rec_result.error_code == ErrorCode.MODEL_MISSING:
                    self.state = ListeningState.ERROR
                    self._emit_ui_event(
                        AppEvent(
                            event_type="recognition_error",
                            source="recognition",
                            payload=rec_result,
                            error_code=ErrorCode.MODEL_MISSING,
                        )
                    )
                    self.audio_source.stop()
                    break

                self._emit_ui_event(
                    AppEvent(
                        event_type=(
                            "recognition_final"
                            if rec_result.is_final
                            else "recognition_partial"
                        ),
                        source="recognition",
                        payload=rec_result,
                        error_code=rec_result.error_code,
                    )
                )
        finally:
            if hasattr(self.recognizer, "flush"):
                try:
                    flushed = self.recognizer.flush()
                    if flushed is not None and flushed.text:
                        self._emit_ui_event(
                            AppEvent(
                                event_type="recognition_final",
                                source="recognition",
                                payload=flushed,
                                error_code=flushed.error_code,
                            )
                        )
                except Exception:
                    pass
            self.recognizer.reset()
            self._emit_ui_event(
                AppEvent(
                    event_type="audio_frame_telemetry",
                    source="audio",
                    payload={
                        "rms_level": 0.0,
                        "peak_level": 0.0,
                        "is_clipped": False,
                        "is_silence": True,
                        "snr_db": None,
                    },
                )
            )

    def stop_listening(self) -> None:
        self._stop_event.set()
        self.audio_source.stop()
        if (
            self._worker_thread is not None
            and self._worker_thread.is_alive()
            and threading.current_thread() is not self._worker_thread
        ):
            self._worker_thread.join(timeout=1.0)
        self._worker_thread = None
        self.state = ListeningState.IDLE
        self._emit_ui_event(
            AppEvent(event_type="listening_stopped", source="controller")
        )

    def evaluate_text(
        self,
        raw_text: str,
        command_mode_enabled: bool = True,
        confidence: Optional[float] = 0.95,
    ) -> CommandIntent:
        """Gelen metni K2 normalizasyonundan geçirip K3 allowlist eşleyicisine iletir."""
        norm = self.recognizer.normalize_turkish(raw_text)
        intent = self.matcher.match(
            normalized=norm,
            command_mode_enabled=command_mode_enabled,
            confidence=confidence,
        )
        self._emit_ui_event(
            AppEvent(
                event_type="intent_evaluated", source="controller", payload=intent
            )
        )
        return intent

    def execute_intent(
        self, intent: CommandIntent, confirmed: bool = False
    ) -> CommandResult:
        """Eşleşmiş niyeti güvenli yürütücü üzerinden çalıştırır."""
        result = self.executor.execute(intent, confirmed=confirmed)
        self._emit_ui_event(
            AppEvent(
                event_type="command_executed", source="controller", payload=result
            )
        )
        return result
