"""
K3 — Sabit İzin Listesi (Allowlist) Komut Eşleyici (`commands/matcher.py`)
İzinli Sahip: Katılımcı 3 (K3)
"""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Optional

from contracts.models import (
    ALLOWED_COMMANDS,
    CommandIntent,
    ErrorCode,
    NormalizedText,
)

_NEAR_MISS_ALIASES = {
    "kapat": "durdur",
    "kaldır": "sil",
    "yazıyı": "metni",
}
_OPTIONAL_NEAR_MISS_WORDS = {"dosyaya", "hemen", "şimdi"}


class AllowlistCommandMatcher:
    """
    Normalize edilmiş Türkçe metni yalnızca 4 izinli komutla (Allowlist) eşleştirir.
    Bilinmeyen veya düşük güvenli cümleler ASLA komuta dönüştürülmez.
    """

    def __init__(self, min_confidence: float = 0.65) -> None:
        self._min_confidence = min_confidence

    def match(
        self,
        normalized: NormalizedText,
        command_mode_enabled: bool = True,
        confidence: Optional[float] = None,
    ) -> CommandIntent:
        if not command_mode_enabled:
            return CommandIntent(
                matched=False,
                raw_text=normalized.raw_text,
                normalized_text=normalized.normalized_text,
                confidence=confidence,
                reason="Komut modu kapalı (yalnızca dikte modu aktif).",
            )

        candidate = normalized.normalized_text.strip()
        spec = ALLOWED_COMMANDS.get(candidate)
        confidence_is_low = confidence is not None and (
            not 0.0 <= confidence <= 1.0 or confidence < self._min_confidence
        )
        if spec is not None and confidence_is_low:
            return CommandIntent(
                matched=False,
                raw_text=normalized.raw_text,
                normalized_text=normalized.normalized_text,
                confidence=confidence,
                error_code=ErrorCode.LOW_CONFIDENCE,
                reason="Güven skoru eşik değerinin altında; komut çalıştırılmadı.",
            )

        if spec is None:
            near_miss_hint, similarity_score = self._find_near_miss(candidate)
            reason = (
                "Güvenlik nedeniyle çalıştırılmadı (tam eşleşme yok). "
                f"'{near_miss_hint}' komutunu mu demek istediniz?"
                if near_miss_hint is not None
                else "Anlaşılamadı: İfade izinli 4 komuttan biriyle eşleşmedi."
            )
            unmatched_intent = CommandIntent(
                matched=False,
                raw_text=normalized.raw_text,
                normalized_text=candidate,
                confidence=confidence,
                error_code=ErrorCode.UNKNOWN_COMMAND,
                reason=reason,
                near_miss_hint=near_miss_hint,
                similarity_score=similarity_score,
            )
            if near_miss_hint is not None or not confidence_is_low:
                return unmatched_intent
            return CommandIntent(
                matched=False,
                raw_text=normalized.raw_text,
                normalized_text=candidate,
                confidence=confidence,
                error_code=ErrorCode.LOW_CONFIDENCE,
                reason="Güven skoru eşik değerinin altında; komut çalıştırılmadı.",
            )

        return CommandIntent(
            matched=True,
            raw_text=normalized.raw_text,
            normalized_text=candidate,
            command_id=spec.command_id,
            requires_confirmation=spec.requires_confirmation,
            confidence=confidence,
            reason=f"İzinli komut eşleşti: {spec.phrase}",
            similarity_score=1.0,
        )

    @staticmethod
    def _find_near_miss(candidate: str) -> tuple[Optional[str], Optional[float]]:
        """Return a suggestion only when every command word has a close counterpart."""
        words = candidate.split()
        if not words:
            return None, None

        mapped_words = [_NEAR_MISS_ALIASES.get(word, word) for word in words]
        mapped_words = [
            word for word in mapped_words if word not in _OPTIONAL_NEAR_MISS_WORDS
        ]
        if not mapped_words:
            return None, None

        best_phrase: Optional[str] = None
        best_score = 0.0
        for phrase in ALLOWED_COMMANDS:
            allowed_words = phrase.split()
            if len(mapped_words) != len(allowed_words):
                continue

            word_scores = [
                SequenceMatcher(None, input_word, allowed_word).ratio()
                for input_word, allowed_word in zip(mapped_words, allowed_words)
            ]
            if any(score < 0.72 for score in word_scores):
                continue

            char_score = SequenceMatcher(None, candidate, phrase).ratio()
            score = 0.55 * char_score + 0.45 * (sum(word_scores) / len(word_scores))
            if score > best_score:
                best_phrase = phrase
                best_score = score

        if best_phrase is None or best_score < 0.55:
            return None, None
        return best_phrase, round(best_score, 3)
