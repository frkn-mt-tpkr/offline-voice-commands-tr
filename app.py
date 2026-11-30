"""
BİLKOD Proje 3 — Konuşmayı Yazıya ve Güvenli Komuta Dönüştürme
Uygulama Giriş Noktası (`app.py`)
Sahip: Proje Lideri

Kullanım:
  python app.py           # Gerçek mikrofon ve Vosk modeliyle masaüstü arayüzünü başlatır
  python app.py --fake    # Sahte sağlayıcılarla (mikrofon/model olmadan) başlatır
  python app.py --check   # Arayüz açmadan sözleşme ve iskelet doğrulaması yapar
"""

from __future__ import annotations

import argparse
import sys
import tkinter as tk

from contracts.models import ALLOWED_COMMANDS, ErrorCode, ListeningState
from core.config import load_settings
from core.controller import AppController
from ui.main_window import MainWindow


def run_self_check(controller: AppController) -> int:
    """İskeletin, sözleşmelerin ve 4 izinli komutun çalışırlığını doğrular."""
    print("=== BİLKOD Proje 3 | İskelet ve Sözleşme Doğrulaması ===")
    print(f"Model yolu ayarı : {controller.settings.model_path}")
    print(f"Ses örnekleme    : {controller.settings.sample_rate} Hz, {controller.settings.channels} kanal")
    print(f"İzinli komutlar  : {', '.join(ALLOWED_COMMANDS.keys())}")

    # 1. Sahte mikrofon başlat/durdur kontrolü
    controller.start_listening()
    frame = controller.audio_source.read_frame()
    assert frame is not None and frame.sample_rate == 16000, "AudioFrame üretilemedi!"
    controller.stop_listening()

    # 2. İzinli komut eşleme kontrolü
    intent_ok = controller.evaluate_text("Dinlemeyi durdur!", command_mode_enabled=True)
    assert intent_ok.matched is True, "İzinli komut eşleşmedi!"

    # 3. Bilinmeyen komut reddi kontrolü
    intent_bad = controller.evaluate_text("Bilgisayarı kapat", command_mode_enabled=True)
    assert intent_bad.matched is False, "Bilinmeyen komut yanlışlıkla eşleşti!"

    print("Durum: TÜM İSKELET VE SÖZLEŞME KONTROLLERİ BAŞARILI.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="BİLKOD Proje 3 — Konuşmayı Yazıya ve Güvenli Komuta Dönüştürme"
    )
    parser.add_argument(
        "--fake",
        action="store_true",
        help="Gerçek mikrofon/model olmadan sahte sağlayıcılarla çalıştır.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Arayüz açmadan sözleşme ve başlangıç doğrulamasını çalıştır.",
    )
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.check:
        check_controller = AppController(settings=settings, use_real_providers=False)
        return run_self_check(check_controller)

    controller = AppController(
        settings=settings,
        use_real_providers=not args.fake,
    )

    root = tk.Tk()
    window_ref: list[MainWindow] = []

    def handle_ui_start() -> None:
        if window_ref:
            selected = window_ref[0].device_combo.get()
            controller.select_device_by_name(selected)
        try:
            controller.start_listening(background_loop=True)
        except PermissionError:
            if window_ref and hasattr(window_ref[0], "show_error"):
                window_ref[0].show_error(ErrorCode.MIC_PERMISSION_DENIED)
            elif window_ref:
                window_ref[0].set_listening_state(
                    ListeningState.ERROR, "Mikrofon izni reddedildi."
                )
        except RuntimeError as exc:
            err = (
                ErrorCode.DEVICE_LOST
                if ErrorCode.DEVICE_LOST.value in str(exc)
                else ErrorCode.DEVICE_NOT_FOUND
            )
            if window_ref and hasattr(window_ref[0], "show_error"):
                window_ref[0].show_error(err)
            elif window_ref:
                window_ref[0].set_listening_state(
                    ListeningState.ERROR, f"Mikrofon hatası: {err.value}"
                )

    def handle_ui_stop() -> None:
        controller.stop_listening()

    window = MainWindow(
        root=root,
        devices=controller.list_device_names(),
        on_start_listening=handle_ui_start,
        on_stop_listening=handle_ui_stop,
        on_test_phrase=lambda text, cmd_mode: controller.evaluate_text(
            text, command_mode_enabled=cmd_mode
        ),
    )
    window_ref.append(window)

    def pump_events() -> None:
        for ev in controller.poll_ui_events():
            if ev.event_type == "audio_frame_telemetry" and isinstance(ev.payload, dict):
                if hasattr(window, "update_audio_level"):
                    window.update_audio_level(
                        rms_level=float(ev.payload.get("rms_level", 0.0)),
                        peak_level=float(ev.payload.get("peak_level", 0.0)),
                        is_clipped=bool(ev.payload.get("is_clipped", False)),
                    )
            elif ev.event_type == "recognition_partial" and ev.payload is not None:
                window.set_partial_text(ev.payload.text)
            elif ev.event_type == "recognition_final" and ev.payload is not None:
                res = ev.payload
                window.set_partial_text("")
                if hasattr(window, "handle_recognition_result"):
                    window.handle_recognition_result(res)
                else:
                    if res.text:
                        window.append_final_text(res.text)
                    if res.error_code == ErrorCode.LOW_CONFIDENCE:
                        if hasattr(window, "show_error"):
                            window.show_error(ErrorCode.LOW_CONFIDENCE)
                        else:
                            window.append_log(f"[DÜŞÜK GÜVEN] '{res.text}' komuta dönüştürülmedi.")
                    elif res.text and window._command_mode_var.get():
                        intent = controller.evaluate_text(
                            res.text,
                            command_mode_enabled=True,
                            confidence=res.confidence,
                        )
                        if hasattr(window, "_process_command_intent"):
                            window._process_command_intent(intent)
            elif ev.event_type in ("audio_error", "recognition_error") and ev.error_code is not None:
                if hasattr(window, "show_error"):
                    window.show_error(ev.error_code)
                else:
                    window.set_listening_state(
                        ListeningState.ERROR, f"Hata: {ev.error_code.value}"
                    )
        root.after(40, pump_events)

    def on_close() -> None:
        controller.stop_listening()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.after(40, pump_events)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
