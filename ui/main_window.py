"""
K3 — Tkinter Masaüstü Arayüz İskeleti (`ui/main_window.py`)
İzinli Sahip: Katılımcı 3 (K3)
"""

from __future__ import annotations

import math
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Dict, List, Optional, Tuple

from commands.executor import SafeCommandExecutor
from commands.matcher import AllowlistCommandMatcher
from contracts.models import (
    ALLOWED_COMMANDS,
    CommandId,
    CommandIntent,
    ErrorCode,
    ListeningState,
    NormalizedText,
    RecognitionResult,
)


_ERROR_MESSAGES: Dict[ErrorCode, str] = {
    ErrorCode.MIC_PERMISSION_DENIED: "Mikrofon izni verilmedi. Uygulama izinlerini kontrol edin.",
    ErrorCode.DEVICE_NOT_FOUND: "Mikrofon bulunamadı. Bağlı bir giriş cihazı seçin.",
    ErrorCode.DEVICE_LOST: "Mikrofon bağlantısı kesildi. Cihazı yeniden bağlayıp deneyin.",
    ErrorCode.MODEL_MISSING: "Türkçe konuşma modeli bulunamadı. Model kurulumunu kontrol edin.",
    ErrorCode.LOW_CONFIDENCE: "Söylenen ifade net anlaşılamadı; komut çalıştırılmadı.",
    ErrorCode.UNKNOWN_COMMAND: "Anlaşılamadı: Bu ifade izinli komutlardan biri değil.",
}


class MainWindow:
    """
    Konuşmayı Yazıya ve Güvenli Komuta Dönüştürme masaüstü arayüzü.
    Doğrudan mikrofon veya model kütüphanesi çağırmaz; olayları controller'a iletir.
    """

    def __init__(
        self,
        root: tk.Tk,
        devices: Optional[List[str]] = None,
        on_start_listening: Optional[Callable[[], None]] = None,
        on_stop_listening: Optional[Callable[[], None]] = None,
        on_test_phrase: Optional[Callable[[str, bool], CommandIntent]] = None,
    ) -> None:
        self.root = root
        self.root.title("BİLKOD Proje 3 — Konuşmayı Yazıya ve Güvenli Komuta Dönüştürme")
        self.root.geometry("960x660")
        self.root.minsize(860, 560)

        self._devices = list(devices) if devices is not None else [
            "Varsayılan Mikrofon (16 kHz Mono)"
        ]
        self._microphone_available = bool(self._devices) and (
            "Mikrofon bulunamadı" not in self._devices
        )
        self._on_start_listening = on_start_listening
        self._on_stop_listening = on_stop_listening
        self._on_test_phrase = on_test_phrase

        self._state = ListeningState.IDLE
        self._command_mode_var = tk.BooleanVar(value=False)
        initial_status = (
            "Mikrofon: Hazır (kapalı)"
            if self._microphone_available
            else _ERROR_MESSAGES[ErrorCode.DEVICE_NOT_FOUND]
        )
        self._status_var = tk.StringVar(value=initial_status)
        self._mode_status_var = tk.StringVar(value="Çalışma modu: Dikte (komutlar kapalı)")
        self._notice_var = tk.StringVar(value="")
        self._partial_var = tk.StringVar(value="Kısmi metin: —")
        self._test_input_var = tk.StringVar(value="dinlemeyi durdur")
        self._confidence_var = tk.IntVar(value=95)
        self._confidence_label_var = tk.StringVar(value="")
        self._audio_level_var = tk.DoubleVar(value=0.0)
        self._audio_level_label_var = tk.StringVar(value="Ses: %0")
        self._audio_notice_var = tk.StringVar(value="")
        self._log_filter_var = tk.StringVar(value="Tümü")
        self._sentence_count_var = tk.StringVar(value="Cümle: 0")
        self._word_count_var = tk.StringVar(value="Kelime: 0")
        self._executed_count_var = tk.StringVar(value="Çalışan komut: 0")
        self._blocked_count_var = tk.StringVar(value="Engellenen ifade: 0")
        self._log_entries: List[Tuple[str, str]] = []
        self._undo_stack: List[str] = []
        self._transcript_font_size = 10
        self._executed_count = 0
        self._blocked_count = 0

        self._executor = SafeCommandExecutor()
        self._simulation_matcher = AllowlistCommandMatcher(min_confidence=0.65)
        self._executor.register_action(CommandId.STOP_LISTENING, self._execute_stop_listening)
        self._executor.register_action(
            CommandId.DELETE_LAST_SENTENCE, self.delete_last_sentence
        )
        self._executor.register_action(CommandId.CLEAR_TEXT, self.clear_all_text)
        self._executor.register_action(CommandId.SAVE_TEXT, self._save_text)

        self._build_layout()
        self._update_confidence_label()
        self._update_statistics()
        if not self._microphone_available:
            self.append_log(f"[UYARI] {initial_status}")

    def _build_layout(self) -> None:
        container = ttk.Frame(self.root, padding=14)
        container.pack(fill=tk.BOTH, expand=True)

        header_frame = ttk.LabelFrame(container, text="Mikrofon ve Çalışma Modu", padding=10)
        header_frame.pack(fill=tk.X, pady=(0, 10))
        header_frame.columnconfigure(1, weight=1)

        ttk.Label(header_frame, text="Mikrofon:").grid(
            row=0, column=0, sticky=tk.W, padx=(0, 6)
        )
        device_values = self._devices or ["Mikrofon bulunamadı"]
        self.device_combo = ttk.Combobox(
            header_frame,
            values=device_values,
            state="readonly",
            width=42,
        )
        self.device_combo.current(0)
        self.device_combo.grid(row=0, column=1, sticky=tk.EW, padx=(0, 12))

        self.start_btn = ttk.Button(
            header_frame,
            text="Dinlemeyi Başlat",
            command=self._handle_start,
            state=tk.NORMAL if self._microphone_available else tk.DISABLED,
        )
        self.start_btn.grid(row=0, column=2, padx=4)

        self.stop_btn = ttk.Button(
            header_frame,
            text="Durdur",
            command=self._handle_stop,
            state=tk.DISABLED,
        )
        self.stop_btn.grid(row=0, column=3, padx=4)

        ttk.Button(
            header_frame,
            text="Yardım / Gizlilik",
            command=self._show_help_privacy,
        ).grid(row=0, column=4, padx=(8, 0))

        self.mode_check = ttk.Checkbutton(
            header_frame,
            text="Komut Modu",
            variable=self._command_mode_var,
            command=self._update_mode_status,
        )
        self.mode_check.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(8, 0))

        self.status_label = ttk.Label(
            header_frame,
            textvariable=self._status_var,
            font=("Segoe UI", 10, "bold"),
            foreground="#9b2c2c" if not self._microphone_available else "#315b76",
        )
        self.status_label.grid(row=1, column=2, columnspan=3, sticky=tk.E, pady=(8, 0))
        self.mode_status_label = ttk.Label(
            header_frame,
            textvariable=self._mode_status_var,
            font=("Segoe UI", 9, "bold"),
            foreground="#315b76",
        )
        self.mode_status_label.grid(
            row=2, column=0, columnspan=5, sticky=tk.W, pady=(4, 0)
        )
        self.notice_label = ttk.Label(
            header_frame,
            textvariable=self._notice_var,
            font=("Segoe UI", 9, "bold"),
        )
        self.notice_label.grid(
            row=3, column=0, columnspan=5, sticky=tk.W, pady=(4, 0)
        )

        audio_frame = ttk.Frame(header_frame)
        audio_frame.grid(row=4, column=0, columnspan=5, sticky=tk.EW, pady=(8, 0))
        ttk.Label(audio_frame, textvariable=self._audio_level_label_var).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        self.audio_level_bar = ttk.Progressbar(
            audio_frame,
            variable=self._audio_level_var,
            maximum=100,
            mode="determinate",
            length=260,
        )
        self.audio_level_bar.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.audio_notice_label = ttk.Label(
            audio_frame,
            textvariable=self._audio_notice_var,
            foreground="#9b2c2c",
            font=("Segoe UI", 9, "bold"),
        )
        self.audio_notice_label.pack(side=tk.LEFT, padx=(10, 0))

        text_frame = ttk.LabelFrame(container, text="Çevrimdışı Türkçe Metin Ekranı", padding=10)
        text_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        partial_lbl = ttk.Label(
            text_frame,
            textvariable=self._partial_var,
            foreground="#555555",
            font=("Segoe UI", 9, "italic"),
        )
        partial_lbl.pack(anchor=tk.W, pady=(0, 8))

        ttk.Label(
            text_frame,
            text="Nihai metin (kesinleşen sonuçlar):",
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT, anchor=tk.W, pady=(0, 4))
        self.confidence_badge = ttk.Label(
            text_frame,
            text="Güven: —",
            font=("Segoe UI", 9, "bold"),
            foreground="#315b76",
        )
        self.confidence_badge.pack(side=tk.RIGHT, anchor=tk.E, pady=(0, 4))
        transcript_toolbar = ttk.Frame(text_frame)
        transcript_toolbar.pack(fill=tk.X, pady=(0, 4))
        ttk.Button(
            transcript_toolbar, text="A+", width=4, command=lambda: self._change_text_size(1)
        ).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(
            transcript_toolbar, text="A-", width=4, command=lambda: self._change_text_size(-1)
        ).pack(side=tk.RIGHT, padx=(4, 0))
        self.undo_btn = ttk.Button(
            transcript_toolbar,
            text="↩ Geri Al (Undo)",
            command=self.undo_last_text_change,
            state=tk.DISABLED,
        )
        self.undo_btn.pack(side=tk.RIGHT, padx=(4, 0))
        self.transcript_text = tk.Text(
            text_frame, height=8, wrap=tk.WORD, font=("Segoe UI", self._transcript_font_size)
        )
        self.transcript_text.pack(fill=tk.BOTH, expand=True)

        stats_frame = ttk.LabelFrame(container, text="Canlı Oturum Özeti", padding=8)
        stats_frame.pack(fill=tk.X, pady=(0, 10))
        for column in range(4):
            stats_frame.columnconfigure(column, weight=1)
        ttk.Label(stats_frame, textvariable=self._sentence_count_var).grid(
            row=0, column=0, sticky=tk.W, padx=4
        )
        ttk.Label(stats_frame, textvariable=self._word_count_var).grid(
            row=0, column=1, sticky=tk.W, padx=4
        )
        ttk.Label(stats_frame, textvariable=self._executed_count_var).grid(
            row=0, column=2, sticky=tk.W, padx=4
        )
        ttk.Label(stats_frame, textvariable=self._blocked_count_var).grid(
            row=0, column=3, sticky=tk.W, padx=4
        )

        sim_frame = ttk.LabelFrame(
            container,
            text="Yazılı / Sahte Metin ile Güvenli Komut Doğrulaması",
            padding=10,
        )
        sim_frame.pack(fill=tk.X, pady=(0, 10))

        sim_entry_row = ttk.Frame(sim_frame)
        sim_entry_row.pack(fill=tk.X)
        ttk.Label(sim_entry_row, text="Test Cümlesi:").pack(side=tk.LEFT, padx=(0, 6))
        self.sim_entry = ttk.Entry(
            sim_entry_row, textvariable=self._test_input_var, width=36
        )
        self.sim_entry.pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(
            sim_entry_row, text="Komutu Dene", command=self._handle_test_phrase
        ).pack(side=tk.LEFT)
        self.sim_entry.bind("<Return>", self._handle_test_phrase_event)

        confidence_row = ttk.Frame(sim_frame)
        confidence_row.pack(fill=tk.X, pady=(8, 0))
        ttk.Label(confidence_row, text="Simülasyon güven skoru:").pack(
            side=tk.LEFT, padx=(0, 8)
        )
        confidence_scale = ttk.Scale(
            confidence_row,
            from_=0,
            to=100,
            variable=self._confidence_var,
            command=self._on_confidence_changed,
        )
        confidence_scale.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))
        self.confidence_value_label = ttk.Label(
            confidence_row, textvariable=self._confidence_label_var, width=23
        )
        self.confidence_value_label.pack(side=tk.LEFT)

        allowed_str = " | ".join(f'"{key}"' for key in ALLOWED_COMMANDS)
        ttk.Label(
            sim_frame,
            text=f"İzinli 4 Komut: {allowed_str}",
            foreground="#444444",
        ).pack(anchor=tk.W, pady=(6, 0))

        log_frame = ttk.LabelFrame(container, text="Oturum İçi İşlem ve Güvenlik Günlüğü", padding=10)
        log_frame.pack(fill=tk.BOTH, expand=False)

        log_toolbar = ttk.Frame(log_frame)
        log_toolbar.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(log_toolbar, text="Filtre:").pack(side=tk.LEFT, padx=(0, 4))
        log_filter = ttk.Combobox(
            log_toolbar,
            textvariable=self._log_filter_var,
            values=("Tümü", "Çalışanlar", "Engellenenler"),
            state="readonly",
            width=18,
        )
        log_filter.pack(side=tk.LEFT)
        log_filter.bind("<<ComboboxSelected>>", self._refresh_log)
        ttk.Button(
            log_toolbar,
            text="Günlüğü .txt Dışa Aktar",
            command=self._export_log,
        ).pack(side=tk.RIGHT)

        self.log_list = tk.Listbox(log_frame, height=6, font=("Consolas", 9))
        self.log_list.pack(fill=tk.BOTH, expand=True)
        self.append_log("Uygulama hazır. Ham ses diske yazılmaz; çevrimdışı mod aktif.")
        self.root.bind_all("<Escape>", self._handle_escape)

    def _show_help_privacy(self) -> None:
        window = tk.Toplevel(self.root)
        window.title("Yardım / Gizlilik")
        window.transient(self.root)
        window.resizable(False, False)

        content = ttk.Frame(window, padding=16)
        content.pack(fill=tk.BOTH, expand=True)
        ttk.Label(
            content,
            text="İzinli sesli komutlar",
            font=("Segoe UI", 10, "bold"),
        ).grid(row=0, column=0, sticky=tk.W, pady=(0, 6))

        for row, spec in enumerate(ALLOWED_COMMANDS.values(), start=1):
            confirmation = " (onay gerekir)" if spec.requires_confirmation else ""
            ttk.Label(
                content,
                text=f"{spec.phrase}{confirmation} — {spec.description}",
                wraplength=560,
                justify=tk.LEFT,
            ).grid(row=row, column=0, sticky=tk.W, pady=2)

        shortcuts_row = len(ALLOWED_COMMANDS) + 1
        ttk.Label(
            content,
            text="Kısayollar",
            font=("Segoe UI", 10, "bold"),
        ).grid(row=shortcuts_row, column=0, sticky=tk.W, pady=(12, 4))
        ttk.Label(
            content,
            text=(
                "Enter: Test ifadesini dener.  Esc: Dinlemeyi durdurur.  "
                "A+ / A-: Metin yazı boyutunu büyütür veya küçültür."
            ),
            wraplength=560,
            justify=tk.LEFT,
        ).grid(row=shortcuts_row + 1, column=0, sticky=tk.W)

        privacy_row = shortcuts_row + 2
        ttk.Label(
            content,
            text="Gizlilik",
            font=("Segoe UI", 10, "bold"),
        ).grid(row=privacy_row, column=0, sticky=tk.W, pady=(12, 4))
        ttk.Label(
            content,
            text=(
                "Uygulama tamamen çevrimdışı çalışır. Mikrofondan alınan ham ses "
                "diske kaydedilmez ve işletim sistemine komut gönderilmez. "
                "Metin yalnızca siz kaydetme veya günlük dışa aktarma işlemini "
                "seçerseniz dosyaya yazılır."
            ),
            wraplength=560,
            justify=tk.LEFT,
        ).grid(row=privacy_row + 1, column=0, sticky=tk.W)

        ttk.Button(
            content, text="Kapat", command=window.destroy
        ).grid(row=privacy_row + 2, column=0, sticky=tk.E, pady=(14, 0))

    def _handle_start(self) -> None:
        if not self._microphone_available:
            self.set_error(ErrorCode.DEVICE_NOT_FOUND)
            return
        try:
            if self._on_start_listening is not None:
                self._on_start_listening()
        except PermissionError:
            self.set_error(ErrorCode.MIC_PERMISSION_DENIED)
            return
        except (OSError, RuntimeError) as error:
            error_text = str(error).lower()
            error_code = (
                ErrorCode.DEVICE_NOT_FOUND
                if "device_not_found" in error_text
                else ErrorCode.DEVICE_LOST
            )
            self.set_error(error_code)
            self.append_log(f"[AYRINTI] {error}")
            return
        self.set_listening_state(ListeningState.LISTENING)

    def _handle_stop(self) -> None:
        try:
            self._stop_listening()
        except (OSError, RuntimeError) as error:
            self.set_error(ErrorCode.DEVICE_LOST)
            self.append_log(f"[AYRINTI] {error}")

    def _handle_test_phrase(self) -> None:
        phrase = self._test_input_var.get().strip()
        if not phrase:
            self.append_log("[BİLGİ] Eşleşmeyi denetlemek için bir test ifadesi yazın.")
            return

        command_mode_enabled = self._command_mode_var.get()
        if not command_mode_enabled:
            self.append_final_text(phrase)

        if self._on_test_phrase is None:
            self.append_log(
                "[TEST YAPILAMADI] Eşleşme sağlayıcısı bağlı değil; komut çalıştırılmadı."
            )
            return

        intent = self._on_test_phrase(phrase, command_mode_enabled)
        if not command_mode_enabled:
            self.append_log(
                "[ENGELLENDİ] Komut modu kapalı; test ifadesi yalnızca dikte metni olarak işlendi."
            )
            self._record_blocked()
            return

        if intent.matched:
            intent = self._simulation_matcher.match(
                normalized=NormalizedText(
                    raw_text=phrase,
                    normalized_text=intent.normalized_text,
                ),
                command_mode_enabled=True,
                confidence=self._confidence_var.get() / 100.0,
            )
        self._set_confidence_badge(
            intent.confidence,
            blocked=intent.error_code == ErrorCode.LOW_CONFIDENCE,
        )
        self._process_command_intent(intent, phrase)

    def _handle_test_phrase_event(self, _event: tk.Event) -> str:
        self._handle_test_phrase()
        return "break"

    def _handle_escape(self, _event: tk.Event) -> str:
        if self._state in {ListeningState.LISTENING, ListeningState.PROCESSING}:
            self._handle_stop()
        return "break"

    def _process_command_intent(self, intent: CommandIntent, phrase: str) -> None:
        if not intent.matched:
            message = intent.reason or "Anlaşılamadı; komut çalıştırılmadı."
            self._show_notice(message)
            self.append_log(f"[ENGELLENDİ] '{phrase}' -> {message}")
            self._record_blocked()
            return

        spec = ALLOWED_COMMANDS.get(intent.normalized_text.strip())
        confirmed = False
        if (
            spec is not None
            and spec.command_id == intent.command_id
            and spec.requires_confirmation
        ):
            previous_state = self._state
            previous_status = self._status_var.get()
            self.set_listening_state(ListeningState.AWAITING_CONFIRMATION)
            try:
                confirmed = self.ask_confirmation(
                    f"'{spec.phrase}' komutu {spec.description.lower()} Devam etmek istiyor musunuz?"
                )
            finally:
                self.set_listening_state(previous_state, previous_status)

        previous_text = self.transcript_text.get("1.0", "end-1c")
        try:
            result = self._executor.execute(intent, confirmed=confirmed)
        except (OSError, RuntimeError) as error:
            if intent.command_id == CommandId.SAVE_TEXT:
                self._show_notice(
                    "Metin dosyaya kaydedilemedi. Kayıt konumunu ve izinleri kontrol edin.",
                    color="#9b2c2c",
                )
                self.append_log(f"[HATA] Dosya yazılamadı: {error}")
                messagebox.showerror(
                    "Kaydetme hatası",
                    "Metin dosyaya kaydedilemedi. Kayıt konumunu ve izinleri kontrol edin.",
                    parent=self.root,
                )
            else:
                self.set_error(ErrorCode.DEVICE_LOST)
                self.append_log(f"[AYRINTI] {error}")
            return

        current_text = self.transcript_text.get("1.0", "end-1c")
        if result.executed and result.undo_available and current_text != previous_text:
            self._undo_stack.append(previous_text)
            self._update_undo_button()
        if result.cancelled:
            self._show_notice("Onay verilmedi; işlem iptal edildi.")
            self.append_log(f"[İPTAL] {result.message}")
        elif result.cooldown_blocked:
            self._show_notice(result.message, color="#9b2c2c")
            self.append_log(f"[ENGELLENDİ] '{phrase}' -> {result.message}")
            self._record_blocked()
        elif result.executed and result.message.startswith("Dosya seçimi iptal edildi"):
            self._show_notice("Kaydetme iptal edildi; dosya oluşturulmadı.")
            self.append_log("[İPTAL] Dosya seçilmedi; hiçbir dosya oluşturulmadı.")
        elif result.executed:
            self._show_notice(result.message, color="#276749")
            self.append_log(f"[ÇALIŞTIRILDI] '{phrase}' -> {result.message}")
            self._record_executed()
        else:
            self._show_notice(result.message or "Komut çalıştırılamadı.")
            self.append_log(f"[ÇALIŞTIRILAMADI] '{phrase}' -> {result.message}")
            self._record_blocked()

    def _update_confidence_label(self) -> None:
        score = self._confidence_var.get() / 100.0
        label, _color = self._format_confidence(score)
        self._confidence_label_var.set(label)

    def _on_confidence_changed(self, _value: str) -> None:
        self._update_confidence_label()

    def _set_confidence_badge(
        self,
        confidence: Optional[float],
        blocked: bool = False,
        command_mode: bool = True,
    ) -> None:
        label, color = self._format_confidence(
            confidence, blocked=blocked, command_mode=command_mode
        )
        self.confidence_badge.configure(text=label, foreground=color)

    @staticmethod
    def _format_confidence(
        confidence: Optional[float],
        blocked: bool = False,
        command_mode: bool = True,
    ) -> Tuple[str, str]:
        if confidence is None:
            return "Güven: —", "#315b76"

        if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
            return "Güven skoru geçersiz — İşlem Engellendi", "#9b2c2c"

        percent = max(0, min(100, round(confidence * 100)))
        if blocked or (command_mode and confidence < 0.65):
            label, color = "Düşük Güven — İşlem Engellendi", "#9b2c2c"
        elif confidence < 0.65:
            label, color = "Düşük Güven", "#9b2c2c"
        elif confidence >= 0.85:
            label, color = "Yüksek Güven", "#276749"
        else:
            label, color = "Orta Güven", "#975a16"
        return f"%{percent} {label}", color

    def update_audio_level(
        self, rms_level: float, peak_level: float, is_clipped: bool
    ) -> None:
        if not math.isfinite(rms_level) or not math.isfinite(peak_level):
            self._audio_level_var.set(0)
            self._audio_level_label_var.set("Ses: —")
            self._audio_notice_var.set("Ses seviyesi ölçümü geçersiz.")
            return
        level = max(0.0, min(1.0, max(rms_level, peak_level)))
        percent = round(level * 100)
        self._audio_level_var.set(percent)
        self._audio_level_label_var.set(f"Ses: %{percent}")
        if is_clipped:
            self._audio_notice_var.set(
                "Ses çok yüksek algılandı, mikrofondan biraz uzaklaşın."
            )
        else:
            self._audio_notice_var.set("")

    def handle_recognition_result(self, result: RecognitionResult) -> None:
        if not result.is_final:
            return

        confidence = result.confidence
        command_mode_enabled = self._command_mode_var.get()
        is_low_confidence = result.error_code == ErrorCode.LOW_CONFIDENCE or (
            confidence is not None
            and math.isfinite(confidence)
            and 0.0 <= confidence < 0.65
        )
        badge_confidence = confidence
        if (
            command_mode_enabled
            and is_low_confidence
            and confidence is not None
            and result.min_word_confidence is not None
            and result.min_word_confidence < confidence
        ):
            badge_confidence = result.min_word_confidence
        self._set_confidence_badge(
            badge_confidence,
            blocked=(
                command_mode_enabled
                and result.error_code == ErrorCode.LOW_CONFIDENCE
            ),
            command_mode=command_mode_enabled,
        )
        if (
            not command_mode_enabled
            and result.error_code == ErrorCode.LOW_CONFIDENCE
        ):
            if result.text:
                self.append_final_text(result.text)
            return

        if result.error_code is not None:
            if result.text:
                self.append_final_text(result.text)
            self.show_error(result.error_code)
            if result.error_code in {
                ErrorCode.LOW_CONFIDENCE,
                ErrorCode.UNKNOWN_COMMAND,
            }:
                self._record_blocked()
                self.append_log(
                    f"[ENGELLENDİ] '{result.text}' -> {_ERROR_MESSAGES[result.error_code]}"
                )
            return

        if confidence is not None and (
            not 0.0 <= confidence <= 1.0 or confidence < 0.65
        ):
            if result.text:
                self.append_final_text(result.text)
            if (
                not command_mode_enabled
                and math.isfinite(confidence)
                and 0.0 <= confidence < 0.65
            ):
                return
            self.show_error(ErrorCode.LOW_CONFIDENCE)
            self._set_confidence_badge(
                badge_confidence,
                blocked=command_mode_enabled,
                command_mode=command_mode_enabled,
            )
            self._record_blocked()
            self.append_log(
                f"[ENGELLENDİ] '{result.text}' -> Güven skoru düşük; komut çalıştırılmadı."
            )
            return

        if not result.text:
            return
        if not command_mode_enabled:
            self.append_final_text(result.text)
            return
        if self._on_test_phrase is None:
            self.append_final_text(result.text)
            self.append_log(
                "[TEST YAPILAMADI] Eşleşme sağlayıcısı bağlı değil; komut çalıştırılmadı."
            )
            return
        intent = self._on_test_phrase(result.text, True)
        if not intent.matched:
            self.append_final_text(result.text)
        self._process_command_intent(intent, result.text)

    def show_error(self, error_code: ErrorCode) -> None:
        if error_code in {ErrorCode.LOW_CONFIDENCE, ErrorCode.UNKNOWN_COMMAND}:
            self._show_notice(_ERROR_MESSAGES[error_code])
            return
        self.set_error(error_code)

    def _execute_stop_listening(self) -> str:
        self._stop_listening()
        return "Dinleme durduruldu."

    def _stop_listening(self) -> None:
        if self._on_stop_listening is not None:
            self._on_stop_listening()
        self.set_listening_state(ListeningState.IDLE)

    def _save_text(self) -> str:
        destination = filedialog.asksaveasfilename(
            parent=self.root,
            title="Metni .txt dosyası olarak kaydet",
            defaultextension=".txt",
            filetypes=(("Metin dosyaları", "*.txt"),),
        )
        if not destination:
            return "Dosya seçimi iptal edildi; dosya oluşturulmadı."
        if not destination.lower().endswith(".txt"):
            destination += ".txt"
        content = self.transcript_text.get("1.0", "end-1c")
        with open(destination, "w", encoding="utf-8") as text_file:
            text_file.write(content)
        return f"Metin .txt dosyasına kaydedildi: {destination}"

    def _update_mode_status(self) -> None:
        if self._command_mode_var.get():
            self._mode_status_var.set(
                "Çalışma modu: KOMUT (yalnızca izinli ifadeler çalışabilir)"
            )
            self.mode_status_label.configure(foreground="#276749")
        else:
            self._mode_status_var.set("Çalışma modu: DİKTE (komutlar kapalı)")
            self.mode_status_label.configure(foreground="#315b76")

    def set_listening_state(self, state: ListeningState, message: Optional[str] = None) -> None:
        previous_state = self._state
        self._state = state
        status_messages = {
            ListeningState.IDLE: "Mikrofon: Hazır (kapalı)",
            ListeningState.LISTENING: "Mikrofon: Açık — dinleniyor",
            ListeningState.PROCESSING: "Mikrofon: Açık — metin işleniyor",
            ListeningState.AWAITING_CONFIRMATION: "Mikrofon: Kapalı",
            ListeningState.ERROR: "Uyarı: Bir hata oluştu.",
        }
        active_states = {
            ListeningState.LISTENING,
            ListeningState.PROCESSING,
            ListeningState.AWAITING_CONFIRMATION,
        }
        mic_may_still_be_active = state == ListeningState.ERROR and previous_state in {
            ListeningState.LISTENING,
            ListeningState.PROCESSING,
        }
        self.start_btn.configure(
            state=(
                tk.DISABLED
                if state in active_states
                or mic_may_still_be_active
                or not self._microphone_available
                else tk.NORMAL
            )
        )
        self.stop_btn.configure(
            state=(
                tk.NORMAL
                if state in active_states or mic_may_still_be_active
                else tk.DISABLED
            )
        )
        if state == ListeningState.AWAITING_CONFIRMATION:
            mic_was_active = previous_state in {
                ListeningState.LISTENING,
                ListeningState.PROCESSING,
            }
            status_text = "Mikrofon: Açık" if mic_was_active else "Mikrofon: Hazır (kapalı)"
            self._notice_var.set("Komut onayı bekleniyor.")
        else:
            status_text = message or status_messages[state]
            self._notice_var.set("")
        self._status_var.set(status_text)
        mic_active = state == ListeningState.LISTENING or (
            state == ListeningState.AWAITING_CONFIRMATION
            and previous_state in {ListeningState.LISTENING, ListeningState.PROCESSING}
        )
        status_color = (
            "#9b2c2c"
            if state == ListeningState.ERROR
            else "#276749"
            if mic_active
            else "#315b76"
        )
        self.status_label.configure(foreground=status_color)
        self.notice_label.configure(
            foreground="#9b2c2c"
            if state == ListeningState.ERROR
            else "#975a16"
        )

        if state == ListeningState.LISTENING:
            self.append_log("Mikrofon dinlemesi başlatıldı.")
        elif state == ListeningState.IDLE:
            self.update_audio_level(0.0, 0.0, False)
            self.set_partial_text("")
            self.append_log("Mikrofon dinlemesi durduruldu.")
        elif state == ListeningState.ERROR:
            self.append_log(f"[HATA] {status_text}")
        else:
            self.append_log(f"[DURUM] {status_text}")

    def set_error(self, error_code: ErrorCode, message: Optional[str] = None) -> None:
        """Donanım ve model hatalarını Türkçe hata durumuyla gösterir."""
        self.set_listening_state(
            ListeningState.ERROR,
            message or _ERROR_MESSAGES.get(error_code, "Uyarı: Bir hata oluştu."),
        )

    def _show_notice(self, message: str, color: str = "#975a16") -> None:
        self._notice_var.set(message)
        self.notice_label.configure(foreground=color)

    def set_partial_text(self, text: str) -> None:
        self._partial_var.set(f"Kısmi metin: {text or '—'}")

    def append_final_text(self, text: str) -> None:
        if not text:
            return
        self.transcript_text.insert(tk.END, text + "\n")
        self.transcript_text.see(tk.END)
        self._update_statistics()

    def delete_last_sentence(self) -> str:
        content = self.transcript_text.get("1.0", "end-1c")
        lines = content.splitlines()
        if not lines:
            return "Metin alanı zaten boş."
        removed = lines.pop()
        self.transcript_text.delete("1.0", tk.END)
        if lines:
            self.transcript_text.insert(tk.END, "\n".join(lines) + "\n")
        self._update_statistics()
        return f"Son cümle silindi: '{removed}'"

    def clear_all_text(self) -> str:
        self.transcript_text.delete("1.0", tk.END)
        self._update_statistics()
        return "Metin alanının tamamı temizlendi."

    def ask_confirmation(self, prompt_message: str) -> bool:
        return bool(messagebox.askyesno("Güvenli Komut Onayı", prompt_message, parent=self.root))

    def undo_last_text_change(self) -> None:
        if not self._undo_stack:
            return
        previous_text = self._undo_stack.pop()
        self.transcript_text.delete("1.0", tk.END)
        if previous_text:
            self.transcript_text.insert("1.0", previous_text)
        self.transcript_text.see(tk.END)
        self._update_statistics()
        self._update_undo_button()
        self._show_notice("Son metin silme işlemi geri alındı.", color="#276749")
        self.append_log("[BİLGİ] Son metin değişikliği geri alındı.")

    def _update_undo_button(self) -> None:
        self.undo_btn.configure(
            state=tk.NORMAL if self._undo_stack else tk.DISABLED
        )

    def _update_statistics(self) -> None:
        content = self.transcript_text.get("1.0", "end-1c")
        sentences = [
            item.strip()
            for item in re.split(r"[\r\n.!?]+", content)
            if item.strip()
        ]
        words = re.findall(r"\b\w+\b", content, flags=re.UNICODE)
        self._sentence_count_var.set(f"Cümle: {len(sentences)}")
        self._word_count_var.set(f"Kelime: {len(words)}")
        self._executed_count_var.set(f"Çalışan komut: {self._executed_count}")
        self._blocked_count_var.set(f"Engellenen ifade: {self._blocked_count}")

    def _record_executed(self) -> None:
        self._executed_count += 1
        self._update_statistics()

    def _record_blocked(self) -> None:
        self._blocked_count += 1
        self._update_statistics()

    def _change_text_size(self, delta: int) -> None:
        self._transcript_font_size = max(
            8, min(24, self._transcript_font_size + delta)
        )
        self.transcript_text.configure(
            font=("Segoe UI", self._transcript_font_size)
        )

    def _refresh_log(self, _event: Optional[tk.Event] = None) -> None:
        selected_filter = self._log_filter_var.get()
        category_for_filter = {
            "Çalışanlar": "executed",
            "Engellenenler": "blocked",
        }.get(selected_filter)
        self.log_list.delete(0, tk.END)
        for entry, category in self._log_entries:
            if category_for_filter is None or category == category_for_filter:
                self.log_list.insert(tk.END, entry)
        if self.log_list.size():
            self.log_list.see(tk.END)

    def _export_log(self) -> None:
        destination = filedialog.asksaveasfilename(
            parent=self.root,
            title="İşlem günlüğünü .txt olarak dışa aktar",
            defaultextension=".txt",
            filetypes=(("Metin dosyaları", "*.txt"),),
        )
        if not destination:
            return
        if not destination.lower().endswith(".txt"):
            destination += ".txt"
        try:
            with open(destination, "w", encoding="utf-8") as text_file:
                text_file.write(
                    "\n".join(entry for entry, _category in self._log_entries)
                )
        except OSError as error:
            message = "İşlem günlüğü dosyaya aktarılamadı. Kayıt konumunu ve izinleri kontrol edin."
            self._show_notice(message, color="#9b2c2c")
            self.append_log(f"[HATA] Günlük dışa aktarılamadı: {error}")
            messagebox.showerror("Dışa aktarma hatası", message, parent=self.root)
            return
        self.append_log(f"[BİLGİ] İşlem günlüğü dışa aktarıldı: {destination}")

    def append_log(self, entry: str) -> None:
        if entry.startswith("[ÇALIŞTIRILDI]"):
            category = "executed"
        elif any(
            marker in entry
            for marker in (
                "[ENGELLENDİ]",
                "[REDDEDİLDİ]",
                "[ÇALIŞTIRILAMADI]",
                "[İPTAL]",
                "[HATA]",
            )
        ):
            category = "blocked"
        else:
            category = "other"
        self._log_entries.append((entry, category))
        self._refresh_log()
