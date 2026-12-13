# K1 — Hafta 4 Spektral Gürültü Bastırma, VAD-Kapılı AGC, Benchmark ve Kurulum/Gizlilik Rehberi (`docs/audio/week4.md`)

- **Modül Sorumlusu:** K1 (`e1`) — `@TheletterM16`
- **İlgili Görev / Dal:** Issue #22 / `e1/issue-22-spectral-denoiser-and-agc`
- **Hedef Dal:** `week/4`
- **Sözleşme Sürümü:** `contracts/models.py` v1.1.0
- **Doğrulama Ortamı:** `Windows 11 (10.0.26200), Python 3.14.7, sounddevice 0.5.1` *(Harici pip paketi eklenmedi)*

---

## 1. Uygulama Özeti (`audio/`)

- **Saf Python İteratif Radix-2 FFT/IFFT ve %50 Overlap-Add (`audio/spectral.py` -> `Radix2FFT`, `SpectralWienerDenoiser`):**
  - Önceden hesaplanmış bit-tersleme ve aşama bazlı twiddle tablolarıyla özyinelemesiz Radix-2 FFT/IFFT (`N = 256` örnek = 16 ms, `%50` örtüşme = `128` hop, `62.5 Hz/bin`).
  - Periyodik Kök-Hann (sinüs) analiz/sentez penceresi ($w_a[n] = w_s[n] = \sin(\pi n / N)$) ve kalıcı giriş/çıkış OLA tamponlarıyla ardışık 100 ms (`1600` örnek) çerçevelerde sabit `192` örnek (`12 ms`) gecikme ve `G[k] = 1.0` durumunda `0 LSB` Perfect Reconstruction sağlandı.
- **Koşullu Gürültü PSD + Decision-Directed Wiener Maskesi:**
  - `noise_psd[k]` yalnızca `SILENCE` / kalibrasyon durumunda EMA ($\beta = 0.92$) ile güncellenir; `SPEECH` ve `HANGOVER` sırasında dondurulur.
  - Decision-Directed a-priori SNR ($\alpha = 0.90$) ve $G_{\min} = 0.12$ taban kazançlı Wiener maskesi orijinal fazı koruyarak uygulanır; müzikal gürültü artefaktı engellenir.
- **VAD-Kapılı Soft-Knee AGC + `tanh` Peak Limiter (`VadGatedAGC`):**
  - Yalnızca `voice_active == True` iken RMS seviyesini `target_rms = 0.12` hedefine (`min_gain = 0.5`, `max_gain = 4.0`, attack/release + soft-knee) yaklaştırır.
  - `SILENCE` durumunda kazanç asla artırılmaz (Noise Pumping koruması).
  - Çıkışta `tanh` soft-knee tepe sınırlayıcı ($\tau = 0.85$, tavan `0.96 < clip_threshold = 0.98`) yeni kırpılma üretimini önler.
- **Tam Entegrasyon (`audio/capture.py`, `audio/fake_source.py`, `audio/__init__.py`):**
  - İşlem hattı: `Ham PCM -> DC-Blocker -> Spektral Wiener Bastırma -> VAD + Pre-Roll -> VAD-Kapılı AGC & Limiter -> AudioFrame v1.1.0`.
  - `enable_spectral_denoise: bool = True`, `enable_agc: bool = True` parametreleri ve `get_dsp_stats()` metodu eklendi.

---

## 2. Matematiksel Doğrulama, Sentetik SNR Kazancı ve Performans Profili

| Doğrulama Testi | Kabul Kriteri | Ölçülen Sonuç | Durum |
|---|---|---|---|
| **OLA Pass-Through (PR, `G[k]=1.0`, 10×100 ms)** | Maks örnek hatası `<= 2 LSB` | **`max_err = 0 LSB`**, `mean_err = 0.0000 LSB` (sabit gecikme `192` örnek = `12 ms`) | `GEÇTİ` |
| **Sentetik Wiener SNR Kazancı (440+880 Hz + Gürültü)** | SNR iyileşmesi `>= +6.0 dB` | `4.57 dB -> 14.90 dB` (**`+10.33 dB` kazanç**), ort. bastırma `16.24 dB` | `GEÇTİ` |
| **VAD-Kapılı Soft-Knee AGC & Limiter** | Kısık konuşma (`~0.03`) hedefe yaklaşmalı, sessizlikte pompalamamalı, limiter kırpmamalı | Sessizlik: `0.00430 -> 0.00430` (konuşma sonrası `0.00430`); Kısık konuşma: `0.0300 -> 0.1114` (`3.74x`); Yüksek darbe: `peak = 0.9600` (`is_clipped=False`) | `GEÇTİ` |
| **Tam Hat Performans Profili (100×100 ms = 10 sn)** | `< 100 ms / frame` (gerçek zamanlı) | **Ort: `6.359 ms / frame`**, Maks: `11.604 ms`, **`RTF = 0.0636`** (gerçek zamandan ~15.7× hızlı) | `GEÇTİ` |
| **Entegrasyon & AST Güvenlik Taraması** | 8/8 testin geçmesi, diskte `.wav`/`.pcm` olmaması | `Ran 8 tests in 0.071s — OK`, `app.py --check` başarılı | `GEÇTİ` |

### Sentetik Doğrulama Terminal Çıktısı

```text
[1] OLA Pass-Through PR (10x100ms, delay=192): max_err=0 LSB, mean_err=0.0000 LSB (target <= 2 LSB)
[2] Wiener Synthetic SNR: in_snr=4.57 dB -> out_snr=14.90 dB | GAIN=+10.33 dB (target >= +6.0 dB) | avg_supp=16.24 dB
[3] VAD-AGC: sil_in=0.00430 -> sil_out=0.00430, post_sil=0.00430 | quiet_sp=0.0300 -> agc_out=0.1114 (gain=3.74x) | loud_peak=0.9600 (clipped=False)
[4] Full Pipeline Benchmark (100x100ms frames): wall=637.66 ms | avg=6.359 ms/frame | max=11.604 ms | RTF=0.0636
    DSP stats: {'processed_frames': 100, 'avg_frame_time_ms': 6.3586, 'max_frame_time_ms': 11.6035, 'avg_suppression_db': 3.33, 'last_suppression_db': 3.46, 'current_agc_gain': 1.0, 'spectral_denoise_enabled': True, 'agc_enabled': True, 'fft_size': 256, 'hop_size': 128, 'ola_latency_samples': 192}
[5] FakeAudioSource get_dsp_stats ok: {'processed_frames': 1, 'avg_frame_time_ms': 0.0, 'max_frame_time_ms': 0.0, 'avg_suppression_db': 0.0, 'last_suppression_db': 0.0, 'current_agc_gain': 1.0, 'spectral_denoise_enabled': True, 'agc_enabled': True, 'fft_size': 256, 'hop_size': 128, 'ola_latency_samples': 192}
ALL WEEK 4 SYNTHETIC FFT/OLA/WIENER/AGC/BENCHMARK CHECKS PASSED!
```

---

## 3. Gerçek Mikrofon A/B Kıyaslama Tablosu

| Test Grubu / Mod | `noise_floor_rms` | `avg_rms` | `peak_rms` | `snr_db` | `clipping_ratio` | `avg_supp_db` | `agc_gain` | `avg_ms` | Gözlem / Durum |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **A1. Gürültülü Ortam (Denoise=OFF, AGC=OFF)** | `0.001299` | `0.028965` | `0.118461` | `39.20` | `0.0000` | `0.00` | `1.0000` | `0.9655` | Referans ham DC-Blocker ölçümü (`GEÇTİ`) |
| **A2. Gürültülü Ortam (Denoise=ON, AGC=OFF)** | `0.001421` | `0.064890` | `0.230779` | `44.21` | `0.0000` | `6.69` | `1.0000` | `11.4872` | Wiener bastırma (`6.69 dB`) ile SNR `+5.01 dB` yükseldi (`39.20 -> 44.21 dB`), kırpılma yok (`GEÇTİ`) |
| **B1. Kısık/Uzak Ses (Denoise=ON, AGC=OFF)** | `0.000106` | `0.130294` | `0.454558` | `72.62` | `0.3158` | `6.71` | `1.0000` | `11.1382` | AGC kapalı referans (`GEÇTİ`) |
| **B2. Kısık/Uzak Ses (Denoise=ON, AGC=ON)** | `0.001568` | `0.086115` | `0.468187` | `49.50` | `0.1842` | `7.33` | `2.5812` | `10.3797` | VAD-kapılı AGC aktif (`2.58x` kazanç) + `tanh` limiter ile kırpılma oranı düştü (`0.3158 -> 0.1842`), gerçek zamanlı `10.38 ms/frame` (`GEÇTİ`) |

### Gerçek Mikrofon A/B Terminal Çıktısı

```text
SONUC | A1: Gurultulu ortam (Denoise=OFF, AGC=OFF) | nf=0.001299 | avg=0.028965 | peak=0.118461 | snr=39.2 | clip=0.0 | supp=0.0 | gain=1.0 | ms=0.9655
SONUC | A2: Gurultulu ortam (Denoise=ON,  AGC=OFF) | nf=0.001421 | avg=0.06489 | peak=0.230779 | snr=44.21 | clip=0.0 | supp=6.69 | gain=1.0 | ms=11.4872
SONUC | B1: Kisik/uzak ses  (Denoise=ON,  AGC=OFF) | nf=0.000106 | avg=0.130294 | peak=0.454558 | snr=72.62 | clip=0.3158 | supp=6.71 | gain=1.0 | ms=11.1382
SONUC | B2: Kisik/uzak ses  (Denoise=ON,  AGC=ON) | nf=0.001568 | avg=0.086115 | peak=0.468187 | snr=49.5 | clip=0.1842 | supp=7.33 | gain=2.5812 | ms=10.3797
```

---

## 4. Gizlilik Garantisi, Mikrofon Kurulumu ve Sorun Giderme Rehberi

### 4.1. Ham Ses Gizliliği (Zero Raw-Audio Persistence)
- Mikrofondan alınan 16 kHz mono PCM verileri yalnızca bellekteki sınırlı halka kuyruk (`deque`) ve OLA tamponları içinde işlenir; normal veya hatalı çalışma sırasında diske hiçbir `.wav`, `.pcm` veya `.raw` dosyası yazılmaz (`git status` ile doğrulanmıştır).
- Kod tabanında harici ağ çağrısı, `subprocess`, `os.system`, `eval` veya `exec` kullanılmaz (AST güvenlik taraması ile doğrulanmıştır).

### 4.2. Mikrofon Kurulumu ve Sorun Giderme
1. **`mic_permission_denied` Hatası:**
   - **Windows:** *Ayarlar -> Gizlilik ve Güvenlik -> Mikrofon* altından "Mikrofon erişimi" ve "Masaüstü uygulamalarının mikrofonunuza erişmesine izin ver" seçeneklerini etkinleştirin.
2. **`device_not_found` Hatası:**
   - Mikrofonun fiziksel bağlantısını kontrol edin; `MicrophoneAudioSource().list_devices()` çıktısındaki geçerli `id` veya cihaz adını seçin.
3. **`device_lost` (Dinleme Sırasında Kopma) Durumu:**
   - Kablo çekilmesi veya Bluetooth kulaklık bağlantısının kopması hâlinde akış sonsuz döngüye girmeden güvenli biçimde durur. Cihazı tekrar bağladıktan sonra arayüzden **Dinlemeyi Başlat** (`start()`) çağrısıyla temiz başlangıç yapılır.
4. **Yüksek Arka Plan Gürültüsü veya Kısık Ses:**
   - Dinlemeye başlamadan önce 0.8 sn sessiz kalarak `calibrate_noise_floor(800)` çalıştırılması hem VAD tabanını hem de Wiener `noise_psd` profilini ortama kilitler.
   - Kısık/uzak konuşmada `enable_agc=True` varsayılan olarak konuşmayı `target_rms=0.12` düzeyine taşırken sessizlikte gürültü pompalamasını engeller.
