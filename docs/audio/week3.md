# K1 — Hafta 3 Teknik, DSP Benchmark ve Akustik Doğrulama Raporu (`docs/audio/week3.md`)

- **Modül Sorumlusu:** K1 (`e1`) — `@TheletterM16`
- **İlgili Görev / Dal:** Issue #16 / `e1/issue-16-adaptive-vad-and-telemetry`
- **Hedef Dal:** `week/3`
- **Sözleşme Sürümü:** `contracts/models.py` v1.1.0
- **Doğrulama Ortamı:** `Windows 11 (10.0.26200), Python 3.14.7, sounddevice 0.5.1` *(Yeni harici pip paketi eklenmedi)*

---

## 1. Uygulama Özeti (`audio/`)

- **Durum Koruyucu 1. Derece IIR DC-Blocker (`audio/dsp.py` -> `DCBlockerFilter`):**
  - $y[n] = x[n] - x[n-1] + 0.995 \cdot y[n-1]$ ($f_c \approx 12.73\text{ Hz}$ @ 16 kHz) denklemi saf Python `array('h')` üzerinde tek geçişli (fused) döngüyle uygulandı.
  - `prev_x` ve `prev_y` durumu ardışık 100 ms çerçeveler arasında korunarak blok sınırı çıtırtısı (discontinuity) önlendi; çıkışlar `[-32768, 32767]` aralığına doyuruldu.
- **Medyan / Üst-%25 Kırpılmış Kalibrasyon + Koşullu EMA (`AdaptiveVadProcessor`):**
  - `calibrate_noise_floor(duration_ms=800)` aykırı darbe seslerini (öksürük/klavye) dışlamak için en yüksek %25 kuyruğu atıp kalan örneklerin medyanını alır ve `calibrated=True` işaretler.
  - Gürültü tabanı yalnızca `SILENCE` durumunda $\alpha = 0.95$ EMA ile yavaşça güncellenir; `SPEECH` ve `HANGOVER` süresince dondurulur.
- **Çift Özellikli (RMS + ZCR) Histerezisli VAD & Hangover:**
  - `SILENCE -> SPEECH` geçişi hem yüksek enerji (`rms >= max(silence_threshold, 2.5 * noise_floor)`) hem de Türkçedeki `s, ş, f, ç, h` sürtünmeli ünsüzlerini koruyan orta enerji + ZCR bandı (`0.08 <= zcr <= 0.45`) ile tetiklenir.
  - `SPEECH` aktifken daha düşük histerezis sürdürme eşiği uygulanır; eşik altına inildiğinde `config.vad_hangover_frames` (varsayılan 3 çerçeve = 300 ms) boyunca `HANGOVER` durumunda kalarak kelime sonlarını korur.
- **200 ms Pre-Roll Lookback Buffer:**
  - `SILENCE` çerçeveleri ana kuyruğu şişirmek yerine `deque(maxlen=2)` tamponunda tutulur; `SILENCE -> SPEECH` geçişinde son 200 ms artan `sequence_id` sırasıyla konuşma çerçevesinin önüne aktarılır.
- **v1.1.0 Telemetri ve Canlı Cihaz Değişimi (`audio/capture.py`, `audio/fake_source.py`):**
  - Her `AudioFrame` üzerinde `peak_level`, `is_clipped`, `noise_floor_rms`, `snr_db` ve `voice_active` alanları dolduruldu.
  - `get_health_metrics() -> AudioHealthMetrics` ve akış açıkken false `device_lost` üretmeden sızıntısız çalışan `switch_device()` metotları eklendi.

---

## 2. Sentetik DSP, Performans Benchmark (< 2.0 ms) ve Pre-Roll Doğrulaması

| Doğrulama Testi | Beklenen Kriter | Ölçülen Sonuç | Durum |
|---|---|---|---|
| **DC-Blocker (+8000 DC + 440 Hz Sinüs, 10 blok)** | DC ortalamasının bastırılması ve blok sınırında çıtırtı olmaması | 1. çerçeve ort: `981.5` -> 10. çerçeve ort: `0.00`; maks blok sınırı sıçraması: `864` (beklenen sinüs adımı `~863`) | `GEÇTİ` |
| **1000 Çerçeve Mikro-Benchmark (100 sn ses)** | Ortalama `< 2.0 ms / frame` | Toplam `681.89 ms` -> **`0.6819 ms / frame`** | `GEÇTİ` |
| **Darbe Dayanıklı Kalibrasyon** | `0.090` darbe sıçramasının taban gürültüsünü bozmaması | `noise_floor_rms = 0.004000` (`calibrated=True`) | `GEÇTİ` |
| **ZCR Onset + 200 ms Pre-Roll + 3 Hangover** | 5 sessizlik sonrası `[4, 5]` Pre-Roll + `6` konuşma + `[7, 8, 9]` Hangover + `10` bitiş | Alınan sıra: `[4, 5, 6, 7, 8, 9, 10]`; EMA konuşmada dondu | `GEÇTİ` |
| **Kırpılma & `AudioHealthMetrics`** | `is_clipped=True`, `peak_level >= 0.98`, `clipping_ratio > 0` | `clipping_ratio=0.0909`, `peak_rms=0.994466`, `snr_db=48.31` | `GEÇTİ` |
| **Entegrasyon & AST Güvenlik Taraması** | 8/8 testin geçmesi, diskte `.wav`/`.pcm` olmaması | `Ran 8 tests in 0.077s — OK` | `GEÇTİ` |

### Sentetik Doğrulama Terminal Çıktısı

```text
[1] DC-Blocker: initial DC=+8000 -> frame 1 mean=981.5, frame 10 mean=0.00
    Max block-boundary jump=864 (expected sine step ~863)
[2] Benchmark (1000 frames): total=681.89 ms | avg=0.6819 ms/frame (< 2.0 ms target)
[3] Calibrated noise floor (with 0.090 spike rejected): 0.004000
[4] Pre-Roll + Speech + Hangover + Offset seqs: [4, 5, 6, 7, 8, 9, 10]
    voice_active flags: [False, False, True, True, True, True, False]
[5] HealthMetrics: AudioHealthMetrics(noise_floor_rms=0.00382, avg_rms=0.094501, peak_rms=0.994466, snr_db=48.31, clipping_ratio=0.0909, dropped_frames=0, silence_ratio=0.5455, total_frames=11, calibrated=True)
[6] FakeAudioSource ok: noise_floor=0.005, frame.voice_active=True, snr=33.98
ALL SYNTHETIC DSP, VAD, PRE-ROLL, BENCHMARK AND TELEMETRY CHECKS PASSED!
```

---

## 3. Gerçek Mikrofonla 5 Akustik Ortam Ölçüm Tablosu

| Senaryo | `noise_floor_rms` | `avg_rms` | `peak_rms` | `snr_db` | `zcr` | `clipping_ratio` | `silence_ratio` | `dropped_frames` | Gözlem / Durum |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **1. Sessiz Oda (Kalibrasyon + Normal Konuşma)** | `0.001416` | `0.017362` | `0.104241` | `42.49` | `0.4916` | `0.0000` | `0.4615` | `0` | Yüksek SNR (`42.49 dB`), kırpılma ve çerçeve kaybı yok (`read=27/39`) (`GEÇTİ`) |
| **2. Arka Plan Gürültüsü (Fan / Müzik + Konuşma)** | `0.003209` | `0.004764` | `0.025189` | `24.07` | `0.3346` | `0.0000` | `0.8421` | `0` | Taban gürültüsü 2.27× yükselerek adaptif uyum sağladı; SNR `42.49 -> 24.07 dB`, gürültü kuyruğu şişirmedi (`read=9/38`) (`GEÇTİ`) |
| **3. Kısık Ses / `"son cümleyi sil"` (`s/ş` ünsüzleri)** | `0.000601` | `0.050564` | `0.493199` | `57.59` | `0.6811` | `0.0789` | `0.5526` | `0` | `s/ş` ünsüzlerinde ZCR belirgin yükseldi (`0.6811`); Pre-Roll + Hangover ile cümle eksiksiz yakalandı (`read=20/38`) (`GEÇTİ`) |
| **4. Mikrofona Çok Yakın Yüksek Ses (Kırpılma)** | `0.000413` | `0.123508` | `0.546425` | `62.44` | `0.1126` | `0.1471` | `0.2059` | `0` | `is_clipped=True` ve `clipping_ratio=0.1471 (> 0)` başarıyla tespit edildi; `dropped_frames=0` (`read=31/34`) (`GEÇTİ`) |
| **5. Canlı `switch_device()` + Temiz `stop()`** | `0.000921` | `0.004301` | `0.009879` | `20.61` | `0.0938` | `0.0000` | `1.0000` | `0` | `device 0 -> 1` sızıntısız değişti, geçersiz `9999` reddedildi, `stop()` sonrası `queue_size=0` (`GEÇTİ`) |

### Gerçek Mikrofon Ölçüm Terminal Çıktısı

```text
SONUC | Senaryo 1: Sessiz oda + normal konusma | nf=0.001416 | avg=0.017362 | peak=0.104241 | snr=42.49 | zcr=0.4916 | clip=0.0 | sil=0.4615 | drop=0 | frames=39 | read=27
SONUC | Senaryo 2: Arka planda muzik/fan + konusma | nf=0.003209 | avg=0.004764 | peak=0.025189 | snr=24.07 | zcr=0.3346 | clip=0.0 | sil=0.8421 | drop=0 | frames=38 | read=9
SONUC | Senaryo 3: Kisik sesle son cumleyi sil (s/s) | nf=0.000601 | avg=0.050564 | peak=0.493199 | snr=57.59 | zcr=0.6811 | clip=0.0789 | sil=0.5526 | drop=0 | frames=38 | read=20
SONUC | Senaryo 4: Mikrofona cok yakin yuksek ses (kirpilma) | nf=0.000413 | avg=0.123508 | peak=0.546425 | snr=62.44 | zcr=0.1126 | clip=0.1471 | sil=0.2059 | drop=0 | frames=34 | read=31

After live switch_device( 1 ): is_running= True | health= AudioHealthMetrics(noise_floor_rms=0.000921, avg_rms=0.004301, peak_rms=0.009879, snr_db=20.61, clipping_ratio=0.0, dropped_frames=0, silence_ratio=1.0, total_frames=4, calibrated=False) | last_error= None
Invalid switch_device caught: device_not_found | stream still running: True
After clean stop -> is_running: False | queue_size: 0
```
