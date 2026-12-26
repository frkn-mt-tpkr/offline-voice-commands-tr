"""
K2 — Sahte Konuşma Tanıyıcı (`recognition/fake_recognizer.py`)
Vosk model dosyası olmadan arayüz, sözleşme ve entegrasyon testlerini
çalıştırmak için kullanılan sahte sağlayıcı.
"""

from __future__ import annotations

import os
import time
import wave
from typing import Dict, Optional, Sequence, Tuple

from contracts.models import (
    AudioFrame,
    ErrorCode,
    NormalizedText,
    RecognitionResult,
    RecognitionStats,
)
from recognition.normalization import (
    PartialStabilityFilter,
    RecognitionMetricsTracker,
    compute_min_word_threshold,
    evaluate_confidence_guard,
    normalize_turkish_text,
)


class FakeSpeechRecognizer:
    """SpeechRecognizerProtocol sözleşmesini uygulayan sahte konuşma tanıyıcı."""

    DEFAULT_FIXTURE_MAP: Dict[str, str] = {
        "cmd_dinlemeyi_durdur.wav": "Dinlemeyi durdur.",
        "cmd_metni_kaydet.wav": "Metni kaydet",
        "unknown_bilgisayari_kapat.wav": "Bilgisayarı kapat",
    }

    def __init__(
        self,
        min_confidence: float = 0.65,
        simulate_missing_model: bool = False,
        min_word_threshold: Optional[float] = None,
        partial_stability_frames: int = 2,
        min_partial_length: int = 2,
    ) -> None:
        self._min_confidence = min_confidence
        self._min_word_threshold = compute_min_word_threshold(
            min_confidence=min_confidence,
            min_word_threshold=min_word_threshold,
        )
        self._simulate_missing_model = simulate_missing_model
        self._model_loaded = not simulate_missing_model
        self._next_simulated_text: str = "dinlemeyi durdur"
        self._next_confidence: float = 0.92
        self._next_is_final: bool = True
        self._next_word_confidences: Optional[Tuple[Tuple[str, float], ...]] = None
        self._pending_partial_text: str = ""
        self._partial_filter = PartialStabilityFilter(
            stability_frames=partial_stability_frames,
            min_partial_length=min_partial_length,
        )
        self._metrics = RecognitionMetricsTracker()

    @property
    def min_word_threshold(self) -> float:
        return self._min_word_threshold

    def load_model(self, model_path: str) -> bool:
        if self._simulate_missing_model or not model_path:
            self._model_loaded = False
            return False
        self._model_loaded = True
        self._pending_partial_text = ""
        self._partial_filter.reset()
        return True

    def set_next_simulated_phrase(
        self,
        phrase: str,
        confidence: float = 0.92,
        is_final: bool = True,
        word_confidences: Optional[Sequence[Tuple[str, float]]] = None,
    ) -> None:
        """Test veya sahte modda bir sonraki tanıma sonucunu belirler."""
        self._next_simulated_text = phrase
        self._next_confidence = confidence
        self._next_is_final = is_final
        if word_confidences is not None:
            self._next_word_confidences = tuple(
                (str(w), round(float(c), 4)) for w, c in word_confidences
            )
        else:
            self._next_word_confidences = None

    def normalize_turkish(self, text: str) -> NormalizedText:
        return normalize_turkish_text(text)

    @staticmethod
    def _default_word_confidences(
        text: str, confidence: float
    ) -> Tuple[Tuple[str, float], ...]:
        tokens = normalize_turkish_text(text).normalized_text.split()
        rounded = round(float(confidence), 4)
        return tuple((tok, rounded) for tok in tokens)

    def accept_frame(self, frame: AudioFrame) -> Optional[RecognitionResult]:
        t0 = time.perf_counter()
        audio_duration_s = (
            len(frame.pcm_bytes) / float(frame.sample_rate * frame.channels * 2)
            if frame.pcm_bytes and frame.sample_rate > 0 and frame.channels > 0
            else 0.0
        )

        if not self._model_loaded:
            elapsed_s = time.perf_counter() - t0
            latency_ms = round(elapsed_s * 1000.0, 3)
            rtf = round(elapsed_s / audio_duration_s, 4) if audio_duration_s > 0 else None
            return RecognitionResult(
                text="",
                is_final=True,
                error_code=ErrorCode.MODEL_MISSING,
                error_message="Vosk Türkçe dil modeli bulunamadı. Lütfen README adımlarını izleyin.",
                latency_ms=latency_ms,
                rtf=rtf,
            )

        if frame.is_silence or not frame.pcm_bytes:
            elapsed_s = time.perf_counter() - t0
            latency_ms = round(elapsed_s * 1000.0, 3)
            rtf = round(elapsed_s / audio_duration_s, 4) if audio_duration_s > 0 else None
            if frame.pcm_bytes:
                self._metrics.record_frame(latency_ms=latency_ms, rtf=rtf)
            return None

        cleaned_text = self._next_simulated_text.strip()
        norm = self.normalize_turkish(cleaned_text)
        if not cleaned_text or not norm.normalized_text:
            elapsed_s = time.perf_counter() - t0
            latency_ms = round(elapsed_s * 1000.0, 3)
            rtf = round(elapsed_s / audio_duration_s, 4) if audio_duration_s > 0 else None
            self._metrics.record_frame(latency_ms=latency_ms, rtf=rtf)
            return None

        if not self._next_is_final:
            self._pending_partial_text = cleaned_text
            emitted = self._partial_filter.filter(cleaned_text, norm.normalized_text)
            elapsed_s = time.perf_counter() - t0
            latency_ms = round(elapsed_s * 1000.0, 3)
            rtf = round(elapsed_s / audio_duration_s, 4) if audio_duration_s > 0 else None
            self._metrics.record_frame(latency_ms=latency_ms, rtf=rtf)
            if emitted is None:
                return None
            return RecognitionResult(
                text=emitted,
                is_final=False,
                confidence=None,
                normalized=norm,
                error_code=None,
                error_message=None,
                word_confidences=(),
                min_word_confidence=None,
                latency_ms=latency_ms,
                rtf=rtf,
            )

        self._pending_partial_text = ""
        self._partial_filter.reset()
        word_confs = (
            self._next_word_confidences
            if self._next_word_confidences is not None
            else self._default_word_confidences(cleaned_text, self._next_confidence)
        )
        avg_conf = (
            round(sum(c for _, c in word_confs) / len(word_confs), 4)
            if word_confs
            else round(float(self._next_confidence), 4)
        )
        min_word_conf, err, err_msg = evaluate_confidence_guard(
            word_confidences=word_confs,
            avg_confidence=avg_conf,
            min_confidence=self._min_confidence,
            min_word_threshold=self._min_word_threshold,
            is_final=True,
            cleaned_text=cleaned_text,
        )

        elapsed_s = time.perf_counter() - t0
        latency_ms = round(elapsed_s * 1000.0, 3)
        rtf = round(elapsed_s / audio_duration_s, 4) if audio_duration_s > 0 else None
        self._metrics.record_frame(latency_ms=latency_ms, rtf=rtf)
        self._metrics.record_utterance(
            is_low_confidence=(err == ErrorCode.LOW_CONFIDENCE),
            record_timing=False,
        )

        return RecognitionResult(
            text=cleaned_text,
            is_final=True,
            confidence=avg_conf,
            normalized=norm,
            error_code=err,
            error_message=err_msg,
            word_confidences=word_confs,
            min_word_confidence=min_word_conf,
            latency_ms=latency_ms,
            rtf=rtf,
        )

    def transcribe_wav_file(self, wav_path: str) -> RecognitionResult:
        t0 = time.perf_counter()
        if not self._model_loaded:
            return RecognitionResult(
                text="",
                is_final=True,
                error_code=ErrorCode.MODEL_MISSING,
                error_message="Vosk Türkçe dil modeli bulunamadı.",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )
        if not os.path.exists(wav_path):
            return RecognitionResult(
                text="",
                is_final=True,
                error_code=ErrorCode.MODEL_MISSING,
                error_message=f"Fixture WAV dosyası bulunamadı: {wav_path}",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )

        audio_duration_s = 0.0
        try:
            with wave.open(wav_path, "rb") as wf:
                fr = wf.getframerate()
                if fr > 0:
                    audio_duration_s = wf.getnframes() / float(fr)
        except Exception:
            audio_duration_s = 0.0

        basename = os.path.basename(wav_path)
        text = self.DEFAULT_FIXTURE_MAP.get(basename, self._next_simulated_text).strip()
        norm = self.normalize_turkish(text)
        conf = 0.95
        word_confs = self._default_word_confidences(text, conf)
        min_word_conf, err, err_msg = evaluate_confidence_guard(
            word_confidences=word_confs,
            avg_confidence=conf,
            min_confidence=self._min_confidence,
            min_word_threshold=self._min_word_threshold,
            is_final=True,
            cleaned_text=text,
        )

        elapsed_s = time.perf_counter() - t0
        latency_ms = round(elapsed_s * 1000.0, 3)
        rtf = round(elapsed_s / audio_duration_s, 4) if audio_duration_s > 0 else None
        self._metrics.record_utterance(
            is_low_confidence=(err == ErrorCode.LOW_CONFIDENCE),
            latency_ms=latency_ms,
            rtf=rtf,
            record_timing=True,
        )

        return RecognitionResult(
            text=text,
            is_final=True,
            confidence=conf,
            normalized=norm,
            error_code=err,
            error_message=err_msg,
            word_confidences=word_confs,
            min_word_confidence=min_word_conf,
            latency_ms=latency_ms,
            rtf=rtf,
        )

    def get_stats(self) -> RecognitionStats:
        """Sahte tanıyıcı oturum performans ve güven istatistiklerini döndürür."""
        return self._metrics.snapshot()

    def reset_stats(self) -> None:
        """Birikmiş performans istatistiklerini sıfırlar."""
        self._metrics.reset()

    def flush(self) -> Optional[RecognitionResult]:
        """
        Dinleme durdurulurken bekleyen kısmi metni nihai `RecognitionResult(is_final=True)`
        olarak döndürür; bekleyen konuşma yoksa `None` döner ve durumu temizler.
        """
        pending = self._pending_partial_text.strip()
        self._pending_partial_text = ""
        self._partial_filter.reset()

        if not self._model_loaded or not pending:
            return None

        t0 = time.perf_counter()
        norm = self.normalize_turkish(pending)
        if not norm.normalized_text:
            return None

        word_confs = (
            self._next_word_confidences
            if self._next_word_confidences is not None
            else self._default_word_confidences(pending, self._next_confidence)
        )
        avg_conf = (
            round(sum(c for _, c in word_confs) / len(word_confs), 4)
            if word_confs
            else round(float(self._next_confidence), 4)
        )
        min_word_conf, err, err_msg = evaluate_confidence_guard(
            word_confidences=word_confs,
            avg_confidence=avg_conf,
            min_confidence=self._min_confidence,
            min_word_threshold=self._min_word_threshold,
            is_final=True,
            cleaned_text=pending,
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        self._metrics.record_utterance(
            is_low_confidence=(err == ErrorCode.LOW_CONFIDENCE),
            latency_ms=latency_ms,
            rtf=None,
            record_timing=False,
        )
        return RecognitionResult(
            text=pending,
            is_final=True,
            confidence=avg_conf,
            normalized=norm,
            error_code=err,
            error_message=err_msg,
            word_confidences=word_confs,
            min_word_confidence=min_word_conf,
            latency_ms=latency_ms,
            rtf=None,
        )

    def reset(self) -> None:
        self._pending_partial_text = ""
        self._partial_filter.reset()
        self._next_is_final = True
        self._next_word_confidences = None
