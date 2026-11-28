"""
K3 — Tkinter Masaüstü Arayüz İskeleti (`ui/main_window.py`)
İzinli Sahip: Katılımcı 3 (K3)
"""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Dict, List, Optional

from commands.executor import SafeCommandExecutor
from contracts.models import (
    ALLOWED_COMMANDS,
    CommandId,
    CommandIntent,
    ErrorCode,
    ListeningState,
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
        self.root.geometry("760x560")
        self.root.minsize(680, 480)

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

        self._executor = SafeCommandExecutor()
        self._executor.register_action(CommandId.STOP_LISTENING, self._execute_stop_listening)
        self._executor.register_action(
            CommandId.DELETE_LAST_SENTENCE, self.delete_last_sentence
        )
        self._executor.register_action(CommandId.CLEAR_TEXT, self.clear_all_text)
        self._executor.register_action(CommandId.SAVE_TEXT, self._save_text)

        self._build_layout()
        if not self._microphone_available:
            self.append_log(f"[UYARI] {initial_status}")

    def _build_layout(self) -> None:
        container = ttk.Frame(self.root, padding=14)
        container.pack(fill=tk.BOTH, expand=True)

        header_frame = ttk.LabelFrame(container, text="Mikrofon ve Çalışma Modu", padding=10)
        header_frame.pack(fill=tk.X, pady=(0, 10))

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
        self.device_combo.grid(row=0, column=1, sticky=tk.W, padx=(0, 12))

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
        self.status_label.grid(row=1, column=2, columnspan=2, sticky=tk.E, pady=(8, 0))
        self.mode_status_label = ttk.Label(
            header_frame,
            textvariable=self._mode_status_var,
            font=("Segoe UI", 9, "bold"),
            foreground="#315b76",
        )
        self.mode_status_label.grid(
            row=2, column=0, columnspan=4, sticky=tk.W, pady=(4, 0)
        )
        self.notice_label = ttk.Label(
            header_frame,
            textvariable=self._notice_var,
            font=("Segoe UI", 9, "bold"),
        )
        self.notice_label.grid(
            row=3, column=0, columnspan=4, sticky=tk.W, pady=(4, 0)
        )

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
        ).pack(anchor=tk.W, pady=(0, 4))
        self.transcript_text = tk.Text(
            text_frame, height=8, wrap=tk.WORD, font=("Segoe UI", 10)
        )
        self.transcript_text.pack(fill=tk.BOTH, expand=True)

        sim_frame = ttk.LabelFrame(
            container,
            text="Yazılı / Sahte Metin ile Güvenli Komut Doğrulaması",
            padding=10,
        )
        sim_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(sim_frame, text="Test Cümlesi:").pack(side=tk.LEFT, padx=(0, 6))
        sim_entry = ttk.Entry(sim_frame, textvariable=self._test_input_var, width=36)
        sim_entry.pack(side=tk.LEFT, padx=(0, 8))

        ttk.Button(
            sim_frame,
            text="Komutu Dene",
            command=self._handle_test_phrase,
        ).pack(side=tk.LEFT)

        allowed_str = " | ".join(f'"{key}"' for key in ALLOWED_COMMANDS)
        ttk.Label(
            sim_frame,
            text=f"İzinli 4 Komut: {allowed_str}",
            foreground="#444444",
        ).pack(side=tk.RIGHT)

        log_frame = ttk.LabelFrame(container, text="Oturum İçi İşlem ve Güvenlik Günlüğü", padding=10)
        log_frame.pack(fill=tk.BOTH, expand=False)

        self.log_list = tk.Listbox(log_frame, height=6, font=("Consolas", 9))
        self.log_list.pack(fill=tk.BOTH, expand=True)
        self.append_log("Uygulama hazır. Ham ses diske yazılmaz; çevrimdışı mod aktif.")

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
            return

        if not intent.matched:
            message = intent.reason or "Anlaşılamadı; komut çalıştırılmadı."
            self._show_notice(message)
            self.append_log(f"[REDDEDİLDİ] '{phrase}' -> {message}")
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

        if result.cancelled:
            self._show_notice("Onay verilmedi; işlem iptal edildi.")
            self.append_log(f"[İPTAL] {result.message}")
        elif result.executed and result.message.startswith("Dosya seçimi iptal edildi"):
            self._show_notice("Kaydetme iptal edildi; dosya oluşturulmadı.")
            self.append_log("[İPTAL] Dosya seçilmedi; hiçbir dosya oluşturulmadı.")
        elif result.executed:
            self._show_notice(result.message, color="#276749")
            self.append_log(f"[ÇALIŞTIRILDI] '{phrase}' -> {result.message}")
        else:
            self._show_notice(result.message or "Komut çalıştırılamadı.")
            self.append_log(f"[ÇALIŞTIRILAMADI] '{phrase}' -> {result.message}")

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
            self.append_log("Mikrofon dinlemesi durduruldu.")
        elif state == ListeningState.ERROR:
            self.append_log(f"[HATA] {status_text}")
        else:
            self.append_log(f"[DURUM] {status_text}")

    def set_error(self, error_code: ErrorCode, message: Optional[str] = None) -> None:
        """Bilinen mikrofon, model ve tanıma hatalarını Türkçe durum etiketiyle gösterir."""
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

    def delete_last_sentence(self) -> str:
        content = self.transcript_text.get("1.0", "end-1c")
        lines = content.splitlines()
        if not lines:
            return "Metin alanı zaten boş."
        removed = lines.pop()
        self.transcript_text.delete("1.0", tk.END)
        if lines:
            self.transcript_text.insert(tk.END, "\n".join(lines) + "\n")
        return f"Son cümle silindi: '{removed}'"

    def clear_all_text(self) -> str:
        self.transcript_text.delete("1.0", tk.END)
        return "Metin alanının tamamı temizlendi."

    def ask_confirmation(self, prompt_message: str) -> bool:
        return bool(messagebox.askyesno("Güvenli Komut Onayı", prompt_message, parent=self.root))

    def append_log(self, entry: str) -> None:
        self.log_list.insert(tk.END, entry)
        self.log_list.see(tk.END)
