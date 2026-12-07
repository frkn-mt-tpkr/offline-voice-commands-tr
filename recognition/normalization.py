"""
K2 — Gelişmiş Türkçe Normalizasyon, Kelime Bazlı Güven Denetimi ve Performans İzleyici
(`recognition/normalization.py`)
İzinli Sahip: Katılımcı 2 (K2)
"""

from __future__ import annotations

import math
import re
from collections import deque
from typing import Deque, List, Optional, Sequence, Tuple

from contracts.models import ErrorCode, NormalizedText, RecognitionStats


_TURKISH_CHAR_MAP = str.maketrans(
    {
        "İ": "i",
        "I": "ı",
        "Ğ": "ğ",
        "Ü": "ü",
        "Ş": "ş",
        "Ö": "ö",
        "Ç": "ç",
        "Â": "a",
        "â": "a",
        "Î": "i",
        "î": "i",
        "Û": "u",
        "û": "u",
    }
)

_APOSTROPHE_PATTERN = re.compile(r"['’‘ʼ`]")
_NON_WORD_PATTERN = re.compile(r"[^\w\s]|_", flags=re.UNICODE)


def normalize_turkish_text(raw_text: str) -> NormalizedText:
    """
    Türkçe büyük/küçük harf, şapkalı harf, kesme/tire/noktalama ve ardışık
    kelime tekrarı (stutter) kurallarına göre metni normalize eder:
    - Birleşik `I\\u0307` / `i\\u0307` ve `İ -> i`, `I -> ı` dönüşümü
    - Şapkalı harf indirgemesi (`â -> a`, `î -> i`, `û -> u`)
    - Kesme işaretlerinin boşluksuz kaldırılması (`ISPARTA'DAN -> ıspartadan`)
    - Tire ve diğer tüm noktalama işaretlerinin boşluğa çevrilmesi (`METNİ-KAYDET -> metni kaydet`)
    - Sekme/satır sonu/fazla boşluk daraltma ve ardışık birebir aynı kelime tekrarını kaldırma
    """
    if not raw_text:
        return NormalizedText(raw_text="", normalized_text="", language="tr")

    # Ayrışmış büyük İ (I + combining dot above) karakterini önce korumalı dönüştür
    pre_composed = raw_text.replace("I\u0307", "i")
    translated = pre_composed.translate(_TURKISH_CHAR_MAP).replace("\u0307", "")
    lowered = translated.lower().replace("\u0307", "")

    # Kesme işaretlerini boşluk bırakmadan temizle (özel isim ekleri birleşik kalır)
    no_apostrophes = _APOSTROPHE_PATTERN.sub("", lowered)

    # Tire, alt çizgi ve diğer tüm noktalama işaretlerini boşluğa çevir
    cleaned = _NON_WORD_PATTERN.sub(" ", no_apostrophes)

    # Sekme/satır sonu dahil boşlukları ayır ve ardışık birebir aynı kelime tekrarlarını daralt
    tokens = cleaned.split()
    deduped_tokens: List[str] = []
    for token in tokens:
        if not deduped_tokens or token != deduped_tokens[-1]:
            deduped_tokens.append(token)

    collapsed = " ".join(deduped_tokens)
    return NormalizedText(raw_text=raw_text, normalized_text=collapsed, language="tr")


def compute_min_word_threshold(
    min_confidence: float,
    min_word_threshold: Optional[float] = None,
) -> float:
    """En zayıf kelime için sert alt güven eşiğini hesaplar."""
    if min_word_threshold is not None:
        return max(0.0, min(1.0, float(min_word_threshold)))
    return max(0.45, round(float(min_confidence) - 0.15, 4))


def evaluate_confidence_guard(
    word_confidences: Sequence[Tuple[str, float]],
    avg_confidence: Optional[float],
    min_confidence: float,
    min_word_threshold: float,
    is_final: bool,
    cleaned_text: str,
) -> Tuple[Optional[float], Optional[ErrorCode], Optional[str]]:
    """
    Aritmetik ortalama ve 'en zayıf halka' (min_word_confidence) eşiklerini birlikte denetler.

    Dönüş: (min_word_confidence, error_code, error_message)
    """
    min_word_conf: Optional[float] = None
    weakest_word: Optional[str] = None
    if word_confidences:
        weakest_word, raw_min = min(word_confidences, key=lambda pair: pair[1])
        min_word_conf = round(float(raw_min), 4)
    elif is_final and cleaned_text and avg_confidence is not None:
        min_word_conf = round(float(avg_confidence), 4)

    if not is_final or not cleaned_text:
        return min_word_conf, None, None

    avg_failed = avg_confidence is not None and avg_confidence < min_confidence
    weak_word_failed = (
        min_word_conf is not None and min_word_conf < min_word_threshold
    )

    if weak_word_failed and weakest_word is not None:
        avg_part = f", ort={avg_confidence:.2f}" if avg_confidence is not None else ""
        return (
            min_word_conf,
            ErrorCode.LOW_CONFIDENCE,
            (
                f"'{weakest_word}' kelimesinin güven skoru alt eşik altında "
                f"(min={min_word_conf:.2f} < {min_word_threshold:.2f}{avg_part})."
            ),
        )

    if avg_failed and avg_confidence is not None:
        return (
            min_word_conf,
            ErrorCode.LOW_CONFIDENCE,
            (
                f"Ses yeterince net anlaşılamadı "
                f"(güven={avg_confidence:.2f} < eşik={min_confidence:.2f})."
            ),
        )

    return min_word_conf, None, None


class PartialStabilityFilter:
    """
    Canlı kısmi (is_final=False) metin akışında titreme (flicker/jitter) filtresi.
    - Tek karakterlik kararsız sıçramaları ve tekrar eden aynı kısmi metinleri bastırır.
    - Önek (prefix) uzamalarını ('dinle' -> 'dinlemeyi') gecikmesiz anında iletir.
    - Önek korumayan tam değişimlerde en az `stability_frames` (varsayılan 2) ardışık
      çerçevede kararlılık arar.
    """

    def __init__(
        self,
        stability_frames: int = 2,
        min_partial_length: int = 2,
    ) -> None:
        self._stability_frames = max(1, int(stability_frames))
        self._min_partial_length = max(1, int(min_partial_length))
        self._last_emitted: str = ""
        self._candidate: str = ""
        self._candidate_count: int = 0

    def reset(self) -> None:
        self._last_emitted = ""
        self._candidate = ""
        self._candidate_count = 0

    def filter(self, raw_partial: str, normalized_partial: str) -> Optional[str]:
        cleaned = raw_partial.strip()
        if not cleaned or len(normalized_partial) < self._min_partial_length:
            return None

        if cleaned == self._last_emitted:
            self._candidate = ""
            self._candidate_count = 0
            return None

        # İlk geçerli kısmi sonuç veya mevcut kısmi metnin önek uzaması -> anında ilet
        if not self._last_emitted or cleaned.startswith(self._last_emitted):
            self._last_emitted = cleaned
            self._candidate = ""
            self._candidate_count = 0
            return cleaned

        # Önek korunmuyorsa (tamamen farklı metne sıçrama) ardışık kararlılık bekle
        if cleaned == self._candidate:
            self._candidate_count += 1
        else:
            self._candidate = cleaned
            self._candidate_count = 1

        if self._candidate_count >= self._stability_frames:
            self._last_emitted = cleaned
            self._candidate = ""
            self._candidate_count = 0
            return cleaned

        return None


class RecognitionMetricsTracker:
    """K2 konuşma tanıma modülü gecikme (latency_ms), RTF ve güven istatistiklerini izler."""

    def __init__(self, history_limit: int = 1000) -> None:
        self._history_limit = max(10, int(history_limit))
        self._processed_frames: int = 0
        self._utterances_count: int = 0
        self._low_confidence_count: int = 0
        self._latencies_ms: Deque[float] = deque(maxlen=self._history_limit)
        self._rtfs: Deque[float] = deque(maxlen=self._history_limit)

    def reset(self) -> None:
        self._processed_frames = 0
        self._utterances_count = 0
        self._low_confidence_count = 0
        self._latencies_ms.clear()
        self._rtfs.clear()

    def record_frame(
        self,
        latency_ms: float,
        rtf: Optional[float] = None,
    ) -> None:
        self._processed_frames += 1
        self._latencies_ms.append(float(latency_ms))
        if rtf is not None:
            self._rtfs.append(float(rtf))

    def record_utterance(
        self,
        is_low_confidence: bool,
        latency_ms: Optional[float] = None,
        rtf: Optional[float] = None,
        record_timing: bool = False,
    ) -> None:
        self._utterances_count += 1
        if is_low_confidence:
            self._low_confidence_count += 1
        if record_timing and latency_ms is not None:
            self._latencies_ms.append(float(latency_ms))
            if rtf is not None:
                self._rtfs.append(float(rtf))

    def snapshot(self) -> RecognitionStats:
        if self._latencies_ms:
            sorted_lat = sorted(self._latencies_ms)
            avg_lat = round(sum(sorted_lat) / len(sorted_lat), 3)
            p95_idx = max(0, min(len(sorted_lat) - 1, math.ceil(0.95 * len(sorted_lat)) - 1))
            p95_lat = round(sorted_lat[p95_idx], 3)
        else:
            avg_lat = 0.0
            p95_lat = 0.0

        avg_rtf = (
            round(sum(self._rtfs) / len(self._rtfs), 4)
            if self._rtfs
            else 0.0
        )

        return RecognitionStats(
            processed_frames=self._processed_frames,
            utterances_count=self._utterances_count,
            low_confidence_count=self._low_confidence_count,
            avg_latency_ms=avg_lat,
            p95_latency_ms=p95_lat,
            avg_rtf=avg_rtf,
        )
