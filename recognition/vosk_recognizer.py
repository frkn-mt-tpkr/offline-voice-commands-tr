"""
K2 — Çevrimdışı Vosk Konuşma Tanıma Sağlayıcısı (`recognition/vosk_recognizer.py`)
İzinli Sahip: Katılımcı 2 (K2)

Hafta 1-3 Görev Özeti:
- Vosk Türkçe modelini yapılandırma üzerinden yüklemek (sabit model yolu kullanılmaz).
- Model klasörü yoksa çökmeden `ErrorCode.MODEL_MISSING` döndürmek.
- 3 fixture WAV dosyasını ve canlı `AudioFrame` akışını kısmi/nihai metne çevirmek.
- Kelime bazlı en zayıf halka güven denetimi (`word_confidences`, `min_word_confidence`).
- Kısmi metin titreme (flicker/stability) filtresi.
- Gelişmiş Türkçe normalizasyon (`İ->i`, `I->ı`, şapkalı harfler, kesme/tire, kelime tekrarı daraltma).
- Performans profilleme (`latency_ms`, `rtf` ve `get_stats() -> RecognitionStats`).
"""

from __future__ import annotations

import json
import os
import time
import wave
from typing import Any, Dict, List, Optional, Sequence, Tuple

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

try:
    from vosk import KaldiRecognizer, Model, SetLogLevel

    SetLogLevel(-1)
    _VOSK_AVAILABLE = True
except Exception:  # pragma: no cover
    KaldiRecognizer = None  # type: ignore[assignment]
    Model = None  # type: ignore[assignment]
    _VOSK_AVAILABLE = False

_DEFAULT_RELATIVE_MODEL_DIR = os.path.join("models", "vosk-model-small-tr-0.3")


class VoskSpeechRecognizer:
    """SpeechRecognizerProtocol sözleşmesini uygulayan gerçek Vosk çevrimdışı konuşma tanıyıcı."""

    def __init__(
        self,
        model_path: Optional[str] = None,
        sample_rate: int = 16000,
        min_confidence: float = 0.65,
        min_word_threshold: Optional[float] = None,
        partial_stability_frames: int = 2,
        min_partial_length: int = 2,
    ) -> None:
        self._model_path: str = (
            model_path
            if model_path is not None
            else os.environ.get("VOSK_MODEL_PATH", _DEFAULT_RELATIVE_MODEL_DIR)
        )
        self._sample_rate: int = sample_rate
        self._min_confidence: float = min_confidence
        self._min_word_threshold: float = compute_min_word_threshold(
            min_confidence=min_confidence,
            min_word_threshold=min_word_threshold,
        )
        self._model: Any = None
        self._recognizer: Any = None
        self._loaded: bool = False
        self._partial_filter = PartialStabilityFilter(
            stability_frames=partial_stability_frames,
            min_partial_length=min_partial_length,
        )
        self._metrics = RecognitionMetricsTracker()

    @property
    def is_loaded(self) -> bool:
        """Modelin başarıyla yüklenip yüklenmediğini döndürür."""
        return self._loaded

    @property
    def min_word_threshold(self) -> float:
        """En zayıf kelime için aktif alt güven eşiğini döndürür."""
        return self._min_word_threshold

    def load_model(self, model_path: Optional[str] = None) -> bool:
        """Vosk Türkçe modelini verilen veya yapılandırılan yoldan yükler ve doğrular."""
        if model_path is not None:
            self._model_path = model_path

        target_path = (self._model_path or "").strip()
        if not target_path or not _VOSK_AVAILABLE:
            self._loaded = False
            self._model = None
            self._recognizer = None
            self._partial_filter.reset()
            return False

        if not os.path.isdir(target_path):
            self._loaded = False
            self._model = None
            self._recognizer = None
            self._partial_filter.reset()
            return False

        try:
            self._model = Model(target_path)
            self._recognizer = KaldiRecognizer(
                self._model, float(self._sample_rate)
            )
            if hasattr(self._recognizer, "SetWords"):
                self._recognizer.SetWords(True)
            self._loaded = True
            self._partial_filter.reset()
            return True
        except Exception:
            self._loaded = False
            self._model = None
            self._recognizer = None
            self._partial_filter.reset()
            return False

    def _ensure_model_loaded(self) -> bool:
        """Model yüklü değilse mevcut model yolu ile yüklemeyi dener."""
        if self._loaded and self._model is not None and self._recognizer is not None:
            return True
        if self._model_path:
            return self.load_model(self._model_path)
        return False

    def _missing_model_result(
        self,
        detail: Optional[str] = None,
        latency_ms: Optional[float] = None,
        rtf: Optional[float] = None,
    ) -> RecognitionResult:
        msg = (
            detail
            or "Vosk Türkçe dil modeli bulunamadı. Lütfen README adımlarını izleyin."
        )
        return RecognitionResult(
            text="",
            is_final=True,
            confidence=None,
            normalized=None,
            error_code=ErrorCode.MODEL_MISSING,
            error_message=msg,
            word_confidences=(),
            min_word_confidence=None,
            latency_ms=latency_ms,
            rtf=rtf,
        )

    @staticmethod
    def _extract_word_confidences(
        payload: Dict[str, Any],
    ) -> List[Tuple[str, float]]:
        words = payload.get("result")
        if not isinstance(words, list):
            return []
        pairs: List[Tuple[str, float]] = []
        for item in words:
            if not isinstance(item, dict):
                continue
            word = str(item.get("word", "")).strip()
            if not word or "conf" not in item:
                continue
            try:
                conf = round(float(item["conf"]), 4)
            except (TypeError, ValueError):
                continue
            pairs.append((word, conf))
        return pairs

    def _build_recognition_result(
        self,
        raw_text: str,
        is_final: bool,
        word_confidences: Optional[Sequence[Tuple[str, float]]] = None,
        latency_ms: Optional[float] = None,
        rtf: Optional[float] = None,
    ) -> RecognitionResult:
        cleaned_raw = raw_text.strip()
        norm = self.normalize_turkish(cleaned_raw)

        word_conf_tuple: Tuple[Tuple[str, float], ...] = tuple(
            (str(w).strip(), round(float(c), 4))
            for w, c in (word_confidences or ())
            if str(w).strip()
        )

        avg_conf: Optional[float] = None
        if word_conf_tuple:
            avg_conf = round(
                sum(c for _, c in word_conf_tuple) / len(word_conf_tuple), 4
            )
        elif is_final and cleaned_raw:
            avg_conf = 1.0

        min_word_conf, err_code, err_msg = evaluate_confidence_guard(
            word_confidences=word_conf_tuple,
            avg_confidence=avg_conf,
            min_confidence=self._min_confidence,
            min_word_threshold=self._min_word_threshold,
            is_final=is_final,
            cleaned_text=cleaned_raw,
        )

        return RecognitionResult(
            text=cleaned_raw,
            is_final=is_final,
            confidence=avg_conf,
            normalized=norm,
            error_code=err_code,
            error_message=err_msg,
            word_confidences=word_conf_tuple,
            min_word_confidence=min_word_conf,
            latency_ms=latency_ms,
            rtf=rtf,
        )

    def evaluate_word_confidences(
        self,
        word_confidences: Sequence[Tuple[str, float]],
        raw_text: Optional[str] = None,
        is_final: bool = True,
        latency_ms: Optional[float] = None,
        rtf: Optional[float] = None,
    ) -> RecognitionResult:
        """
        Verilen `(kelime, conf)` çiftleri üzerinde ortalama ve en zayıf halka
        güven denetimini çalıştırarak `RecognitionResult` üretir.
        """
        text = (
            raw_text
            if raw_text is not None
            else " ".join(str(w).strip() for w, _ in word_confidences if str(w).strip())
        )
        return self._build_recognition_result(
            raw_text=text,
            is_final=is_final,
            word_confidences=word_confidences,
            latency_ms=latency_ms,
            rtf=rtf,
        )

    def accept_frame(self, frame: AudioFrame) -> Optional[RecognitionResult]:
        """Canlı ses çerçevesini işler; kararlı kısmi veya nihai RecognitionResult döndürür."""
        t0 = time.perf_counter()
        audio_duration_s = (
            len(frame.pcm_bytes) / float(frame.sample_rate * frame.channels * 2)
            if frame.pcm_bytes and frame.sample_rate > 0 and frame.channels > 0
            else 0.0
        )

        if not self._ensure_model_loaded():
            elapsed_s = time.perf_counter() - t0
            return self._missing_model_result(
                latency_ms=round(elapsed_s * 1000.0, 3),
                rtf=(
                    round(elapsed_s / audio_duration_s, 4)
                    if audio_duration_s > 0
                    else None
                ),
            )

        if not frame.pcm_bytes:
            return None

        try:
            is_endpoint = bool(self._recognizer.AcceptWaveform(frame.pcm_bytes))
            if not is_endpoint and len(frame.pcm_bytes) < (self._sample_rate // 10) * 2:
                # Kısa son çerçeve (ör. WAV akışı sonu) sonrasında Kaldi endpoint algılaması için
                # sessizlik tamponu besle
                silence_pad = b"\x00" * 16000
                if frame.sample_rate > 0 and frame.channels > 0:
                    audio_duration_s += len(silence_pad) / float(
                        frame.sample_rate * frame.channels * 2
                    )
                if self._recognizer.AcceptWaveform(silence_pad):
                    is_endpoint = True

            if is_endpoint:
                self._partial_filter.reset()
                payload = json.loads(self._recognizer.Result() or "{}")
                text = str(payload.get("text", "")).strip()
                elapsed_s = time.perf_counter() - t0
                latency_ms = round(elapsed_s * 1000.0, 3)
                rtf = (
                    round(elapsed_s / audio_duration_s, 4)
                    if audio_duration_s > 0
                    else None
                )
                self._metrics.record_frame(latency_ms=latency_ms, rtf=rtf)

                if not text:
                    return None
                norm_check = self.normalize_turkish(text)
                if not norm_check.normalized_text:
                    return None

                word_confs = self._extract_word_confidences(payload)
                result = self._build_recognition_result(
                    raw_text=text,
                    is_final=True,
                    word_confidences=word_confs,
                    latency_ms=latency_ms,
                    rtf=rtf,
                )
                self._metrics.record_utterance(
                    is_low_confidence=(result.error_code == ErrorCode.LOW_CONFIDENCE),
                    record_timing=False,
                )
                return result

            if frame.is_silence:
                elapsed_s = time.perf_counter() - t0
                latency_ms = round(elapsed_s * 1000.0, 3)
                rtf = (
                    round(elapsed_s / audio_duration_s, 4)
                    if audio_duration_s > 0
                    else None
                )
                self._metrics.record_frame(latency_ms=latency_ms, rtf=rtf)
                return None

            partial_payload = json.loads(self._recognizer.PartialResult() or "{}")
            partial_text = str(partial_payload.get("partial", "")).strip()
            norm_partial = self.normalize_turkish(partial_text)
            emitted_partial = self._partial_filter.filter(
                partial_text, norm_partial.normalized_text
            )

            elapsed_s = time.perf_counter() - t0
            latency_ms = round(elapsed_s * 1000.0, 3)
            rtf = (
                round(elapsed_s / audio_duration_s, 4)
                if audio_duration_s > 0
                else None
            )
            self._metrics.record_frame(latency_ms=latency_ms, rtf=rtf)

            if emitted_partial is None:
                return None

            return self._build_recognition_result(
                raw_text=emitted_partial,
                is_final=False,
                word_confidences=None,
                latency_ms=latency_ms,
                rtf=rtf,
            )
        except Exception as exc:
            self._partial_filter.reset()
            elapsed_s = time.perf_counter() - t0
            latency_ms = round(elapsed_s * 1000.0, 3)
            rtf = (
                round(elapsed_s / audio_duration_s, 4)
                if audio_duration_s > 0
                else None
            )
            self._metrics.record_frame(latency_ms=latency_ms, rtf=rtf)
            return RecognitionResult(
                text="",
                is_final=True,
                error_code=ErrorCode.LOW_CONFIDENCE,
                error_message=f"Ses çerçevesi işlenemedi: {exc}",
                latency_ms=latency_ms,
                rtf=rtf,
            )

    def transcribe_wav_file(self, wav_path: str) -> RecognitionResult:
        """Fixture WAV dosyasını çevrimdışı olarak metne çevirir ve gecikme/RTF ölçer."""
        t0 = time.perf_counter()
        if not self._ensure_model_loaded():
            return self._missing_model_result(
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )

        if not wav_path or not os.path.isfile(wav_path):
            return self._missing_model_result(
                f"Fixture WAV dosyası bulunamadı: {wav_path}",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )

        try:
            with wave.open(wav_path, "rb") as wf:
                channels = wf.getnchannels()
                sample_width = wf.getsampwidth()
                frame_rate = wf.getframerate()
                total_frames = wf.getnframes()
                audio_duration_s = (
                    total_frames / float(frame_rate) if frame_rate > 0 else 0.0
                )

                if channels != 1 or sample_width != 2:
                    elapsed_s = time.perf_counter() - t0
                    return RecognitionResult(
                        text="",
                        is_final=True,
                        error_code=ErrorCode.LOW_CONFIDENCE,
                        error_message=(
                            f"Desteklenmeyen WAV formatı (kanal={channels}, "
                            f"örnek genişliği={sample_width} bayt). 16-bit mono PCM bekleniyor."
                        ),
                        latency_ms=round(elapsed_s * 1000.0, 3),
                        rtf=(
                            round(elapsed_s / audio_duration_s, 4)
                            if audio_duration_s > 0
                            else None
                        ),
                    )

                file_recognizer = KaldiRecognizer(self._model, float(frame_rate))
                if hasattr(file_recognizer, "SetWords"):
                    file_recognizer.SetWords(True)

                text_segments: List[str] = []
                all_word_confs: List[Tuple[str, float]] = []

                while True:
                    pcm_chunk = wf.readframes(4000)
                    if not pcm_chunk:
                        break
                    if file_recognizer.AcceptWaveform(pcm_chunk):
                        part_payload = json.loads(file_recognizer.Result() or "{}")
                        part_text = str(part_payload.get("text", "")).strip()
                        if part_text:
                            text_segments.append(part_text)
                        all_word_confs.extend(
                            self._extract_word_confidences(part_payload)
                        )

                final_payload = json.loads(file_recognizer.FinalResult() or "{}")
                final_text = str(final_payload.get("text", "")).strip()
                if final_text:
                    text_segments.append(final_text)
                all_word_confs.extend(self._extract_word_confidences(final_payload))

                full_text = " ".join(text_segments).strip()
                elapsed_s = time.perf_counter() - t0
                latency_ms = round(elapsed_s * 1000.0, 3)
                rtf = (
                    round(elapsed_s / audio_duration_s, 4)
                    if audio_duration_s > 0
                    else None
                )

                result = self._build_recognition_result(
                    raw_text=full_text,
                    is_final=True,
                    word_confidences=all_word_confs,
                    latency_ms=latency_ms,
                    rtf=rtf,
                )
                if full_text:
                    self._metrics.record_utterance(
                        is_low_confidence=(result.error_code == ErrorCode.LOW_CONFIDENCE),
                        latency_ms=latency_ms,
                        rtf=rtf,
                        record_timing=True,
                    )
                return result
        except Exception as exc:
            return self._missing_model_result(
                f"WAV dosyası çözümlenirken hata oluştu: {exc}",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )

    def normalize_turkish(self, text: str) -> NormalizedText:
        """Türkçe İ/ı dönüşümü, şapkalı harf, noktalama ve tekrar temizliği yapar."""
        return normalize_turkish_text(text)

    def get_stats(self) -> RecognitionStats:
        """Oturum boyunca toplanan performans ve güven istatistiklerini döndürür."""
        return self._metrics.snapshot()

    def reset_stats(self) -> None:
        """Birikmiş performans ve güven istatistiklerini sıfırlar."""
        self._metrics.reset()

    def reset(self) -> None:
        """Tanıyıcı durumunu ve kısmi metin kararlılık tamponunu sıfırlar."""
        self._partial_filter.reset()
        if self._loaded and self._recognizer is not None:
            if hasattr(self._recognizer, "Reset"):
                self._recognizer.Reset()
            elif self._model is not None:
                self._recognizer = KaldiRecognizer(
                    self._model, float(self._sample_rate)
                )
                if hasattr(self._recognizer, "SetWords"):
                    self._recognizer.SetWords(True)
