"""
K3 — Güvenli Uygulama İçi Komut Yürütücü (`commands/executor.py`)
İzinli Sahip: Katılımcı 3 (K3)

GÜVENLİK KURALI:
Bu modül işletim sistemi komutu çalıştırmaz. Yalnızca uygulama içi
kayıtlı Python fonksiyonlarını (callback) çağırır.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Callable, Dict, Set

from contracts.models import (
    ALLOWED_COMMANDS,
    CommandId,
    CommandIntent,
    CommandResult,
    ErrorCode,
)


class SafeCommandExecutor:
    """Yalnızca `CommandId` enum değerlerine bağlı güvenli Python fonksiyonlarını çalıştırır."""

    def __init__(self, cooldown_seconds: float = 1.5) -> None:
        if (
            not isinstance(cooldown_seconds, (int, float))
            or not math.isfinite(cooldown_seconds)
            or cooldown_seconds < 0
        ):
            raise ValueError("Cooldown süresi sonlu ve negatif olmayan bir sayı olmalıdır.")
        self._cooldown_seconds = cooldown_seconds
        self._actions: Dict[CommandId, Callable[[], str]] = {}
        self._last_executed_at: Dict[CommandId, float] = {}
        self._in_progress: Set[CommandId] = set()
        self._lock = threading.Lock()

    def register_action(self, command_id: CommandId, callback: Callable[[], str]) -> None:
        if (
            not isinstance(command_id, CommandId)
            or command_id not in {spec.command_id for spec in ALLOWED_COMMANDS.values()}
            or not callable(callback)
        ):
            raise ValueError(
                "Yalnızca izinli CommandId değerlerine çağrılabilir eylem bağlanabilir."
            )
        self._actions[command_id] = callback

    def execute(self, intent: CommandIntent, confirmed: bool = False) -> CommandResult:
        command_id = intent.command_id
        if (
            not intent.matched
            or intent.error_code is not None
            or not isinstance(command_id, CommandId)
        ):
            return CommandResult(
                command_id=command_id if isinstance(command_id, CommandId) else None,
                executed=False,
                error_code=intent.error_code or ErrorCode.UNKNOWN_COMMAND,
                message=intent.reason or "Bilinmeyen veya eşleşmeyen komut çalıştırılamaz.",
            )

        spec = ALLOWED_COMMANDS.get(intent.normalized_text.strip())
        if spec is None or spec.command_id != command_id:
            return CommandResult(
                command_id=command_id,
                executed=False,
                error_code=ErrorCode.UNKNOWN_COMMAND,
                message="Komut izinli listede yok veya ifadesi komut kimliğiyle eşleşmiyor.",
            )

        if spec.requires_confirmation and not confirmed:
            return CommandResult(
                command_id=command_id,
                executed=False,
                cancelled=True,
                message=f"'{intent.normalized_text}' komutu onay verilmediği için çalıştırılmadı.",
            )

        callback = self._actions.get(command_id)
        if callback is None:
            return CommandResult(
                command_id=command_id,
                executed=False,
                message=f"'{command_id.value}' için tanımlı uygulama içi eylem bulunamadı.",
            )

        now = time.monotonic()
        with self._lock:
            last_executed_at = self._last_executed_at.get(command_id)
            if command_id in self._in_progress or (
                last_executed_at is not None
                and now - last_executed_at < self._cooldown_seconds
            ):
                return CommandResult(
                    command_id=command_id,
                    executed=False,
                    cooldown_blocked=True,
                    message=(
                        "Aynı komut çok kısa sürede tekrarlandığı için "
                        "güvenlik kilidi devreye girdi."
                    ),
                )
            self._in_progress.add(command_id)

        succeeded = False
        try:
            feedback = callback()
            succeeded = True
        finally:
            with self._lock:
                self._in_progress.discard(command_id)
                if succeeded:
                    self._last_executed_at[command_id] = time.monotonic()

        return CommandResult(
            command_id=command_id,
            executed=True,
            message=feedback,
            undo_available=command_id
            in {CommandId.DELETE_LAST_SENTENCE, CommandId.CLEAR_TEXT},
        )
