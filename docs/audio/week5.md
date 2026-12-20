# K1 — Hafta 5 (Final) Canlı Uygulama Entegrasyon, Oturum Sıfırlama ve 30 Sn Kararlılık Raporu (`docs/audio/week5.md`)

- **Modül Sorumlusu:** K1 (`e1`) — `@TheletterM16`
- **İlgili Görev / Dal:** Issue #28 / `e1/issue-28-live-audio-qa-and-stability`
- **Hedef Dal:** `week/5`
- **Doğrulama Ortamı:** `Windows 11 (10.0.26200), Python 3.14.7, sounddevice 0.5.1, vosk 0.3.45`

---

## 1. Oturumlar Arası Sıfır Artık (`stop()` / `start()`) Güçlendirmesi

- **`audio/capture.py` (`MicrophoneAudioSource`):**
  - `stop()` çağrısında yalnızca kuyruğu değil; `DCBlockerFilter` (`prev_x`, `prev_y`), `SpectralWienerDenoiser` (`_in_buf`, `_out_buf`, `_ola_tail`, `_prev_clean_psd`, `noise_psd`), `AdaptiveVadProcessor` (`_state`, `_hangover_count`, Pre-Roll tamponu), `VadGatedAGC` (`_current_gain`, `_last_applied_gain`) ve `_sequence_id` durumlarının tamamını anında sıfırlayan `_stop_internal(preserve_calibration=False)` akışı eklendi.
  - `calibrate_noise_floor()` akış kapalıyken geçici başlattığı oturumu kapatırken kalibre edilmiş gürültü tabanını ve PSD profilini korumak üzere `_stop_internal(preserve_calibration=True)` kullanacak şekilde ayrıldı.
  - Oturum sonrası telemetri (`get_health_metrics()`, `get_dsp_stats()`) okunabilir kalır ve yeni `start()` çağrısında temizlenir.
- **`audio/fake_source.py` (`FakeAudioSource`):**
  - `stop()` çağrısında `_sequence_id = 0` ve kuyruk temizliği garanti altına alındı.

---

## 2. 5 Ardışık Start/Stop Döngüsü ve 30 Saniyelik Kesintisiz Kararlılık Doğrulaması

| Test | Kriter | Ölçülen Sonuç | Durum |
|---|---|---|---|
| **5 Ardışık `start -> oku -> stop` Döngüsü** | `dropped_frames == 0`, her `stop()` sonrası sıfır artık (`prev_x/y=0`, OLA boş, `agc_gain=1.0`, `vad_state=SILENCE`, `queue_size=0`) | 5/5 döngüde `dropped=0`, `avg_ms = 6.59 – 11.96 ms/frame`, `post_stop_clean=OK` | `GEÇTİ` |
| **30 Saniyelik Kesintisiz Canlı Oturum** | `dropped_frames == 0`, sabit bellek kullanımı, kilitlenme/sızıntı olmaması | `30.00 sn`, `total_frames=308`, `dropped_frames=0`, `avg_supp=15.64 dB` | `GEÇTİ` |
| **Bellek Sabitliği (`tracemalloc`)** | 30 sn boyunca belleğin büyümemesi | `start=28.9 KB -> mid(15s)=29.8 KB -> end(30s)=30.9 KB` (`delta=+2.1 KB`) *(Not: `tracemalloc` aktifken izleme yükü nedeniyle `avg_ms=83.65 ms`, normal çalışmada `6.59–11.96 ms/frame`)* | `GEÇTİ` |
| **Entegrasyon, Sözleşme & AST Güvenlik** | 8/8 testin geçmesi, diskte `.wav`/`.pcm` olmaması | `Ran 8 tests in 0.107s — OK`, `app.py --check` başarılı | `GEÇTİ` |

### Kararlılık Testi Terminal Çıktısı

```text
=== 1) 5 ARDISIK START/STOP DONGUSU & SIFIR ARTIK TESTI ===
  Dongu #1: frames=8, dropped=0, avg_ms=9.270, post_stop_clean=OK
  Dongu #2: frames=8, dropped=0, avg_ms=8.586, post_stop_clean=OK
  Dongu #3: frames=8, dropped=0, avg_ms=11.959, post_stop_clean=OK
  Dongu #4: frames=8, dropped=0, avg_ms=11.007, post_stop_clean=OK
  Dongu #5: frames=8, dropped=0, avg_ms=6.585, post_stop_clean=OK

=== 2) 30 SANIYELIK KESINTISIZ OTURUM & BELLEK SABITLIGI TESTI ===
  Sure: 30.00 sn | total_frames=308 | read_frames=0 | dropped_frames=0
  DSP: avg_ms=83.652 ms/frame | max_ms=142.147 ms | RTF=0.8365 | avg_supp=15.64 dB
  Bellek (tracemalloc): start=28.9 KB -> mid(15s)=29.8 KB -> end(30s)=30.9 KB (delta=+2.1 KB, peak=195.9 KB)
  Health: AudioHealthMetrics(noise_floor_rms=0.000492, avg_rms=0.00045, peak_rms=0.00361, snr_db=-14.66, clipping_ratio=0.0, dropped_frames=0, silence_ratio=1.0, total_frames=308, calibrated=True)
ALL WEEK 5 STABILITY & ZERO-RESIDUAL RESET CHECKS PASSED!
```

---

## 3. Canlı `python app.py` Entegrasyon Testi ve Gözlem Raporu

| Senaryo | Ne Yaptım | Ne Bekledim | Gerçekte Ne Oldu | Durum |
|---|---|---|---|---|
| **Dikte Modu** | `python app.py` ile gerçek mikrofon + Vosk modelini başlatıp Dikte modunda Türkçe cümleler söyledim | Konuşulan cümlelerin donmadan metin alanına aktarılması, komut tetiklenmemesi | Genel olarak sorunsuz çalıştı ve komut tetiklenmedi; ancak bazen söylenen kelimeyi tam olarak anlamayıp yakın sesli başka kelimeler yazdı (`vosk-model-small-tr-0.3` küçük çevrimdışı dil modeli kaynaklı) | `GEÇTİ (Notlu)` |
| **4 İzinli Komut** | Komut modunu açarak `"dinlemeyi durdur"`, `"son cümleyi sil"`, `"metni temizle"`, `"metni kaydet"` ifadelerini denedim | İzinli komutların eşleşmesi ve riskli komutlarda onay istenmesi | Genel akış ve izinli komut eşleme/onay mekanizması çalıştı | `GEÇTİ` |
| **Bilinmeyen İfadeler** | Komut modu açıkken izin listesi dışındaki ifadeler söyledim | Allowlist dışı ifadelerin reddedilmesi ve sistem işlemi çalışmaması | Bilinmeyen ifadeler güvenli biçimde reddedildi | `GEÇTİ` |
| **Arka Plan Gürültüsü** | Arka plan gürültüsü altında Wiener + VAD + AGC aktifken dinleme yaptım | Gürültünün yanlış komut tetiklememesi ve akışın kararlı kalması | Akış kararlı kaldı, gürültü nedeniyle yanlış komut tetiklenmedi | `GEÇTİ` |
| **30 Sn Kesintisiz Dinleme & Gizlilik** | 30 sn kesintisiz dinleme ve ardışık başlat/durdur sonrası `git status` kontrolü yaptım | Arayüz donmadan, ses kopmadan çalışması ve diskte `.wav`/`.pcm` oluşmaması | Donma/kopma yaşanmadı (`dropped_frames=0`); diskte hiçbir ham ses dosyası oluşmadı | `GEÇTİ` |

### Gözlemlenen Pürüz / Sınırlama Özeti
- **Ne yaptım:** `python app.py` üzerinde gerçek mikrofonla canlı Türkçe konuşma testi yaptım.
- **Ne bekledim:** Söylenen tüm Türkçe kelimelerin birebir doğru metne dönüşmesini.
- **Gerçekte ne oldu:** Uygulama ve ses hattı (`audio/` — 0 düşürülen çerçeve, kesintisiz akış) genel olarak sorunsuz çalışıyor; ancak zaman zaman söylenen bir kelime tam anlaşılamayıp fonetik olarak yakın başka bir kelime olarak yazılabiliyor. Bu durum ses yakalama kopmasından değil, hafif çevrimdışı `vosk-model-small-tr-0.3` (~35 MB) akustik/dil modelinin kelime dağarcığı ve telaffuz hassasiyetinden kaynaklanan beklenen bir sınırlamadır.
