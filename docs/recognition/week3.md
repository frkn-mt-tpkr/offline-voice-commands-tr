# K2 — Hafta 3 Teknik, Performans ve Hata Analizi Doğrulama Raporu (`docs/recognition/week3.md`)

- **Modül Sorumlusu:** K2 (`e2`) — `@omerkonacoglu`
- **İlgili Görev / Dal:** Issue #17 / `e2/issue-17-word-confidence-rtf-and-error-matrix`
- **Hedef Dal:** `week/3`
- **Sözleşme Sürümü:** `contracts/models.py` (`v1.1.0`)
- **Doğrulama Ortamı:** `Windows (PowerShell), Python 3.14.6 (.venv), vosk 0.3.45, vosk-model-small-tr-0.3`

---

## 1. Uygulama Özeti (`recognition/`)

1. **Kelime Bazlı "En Zayıf Halka" Güven Modeli (`word_confidences`, `min_word_confidence`, `min_word_threshold`):**
   - `VoskSpeechRecognizer` ve `FakeSpeechRecognizer` çıktılarında her kelime için `(kelime, conf)` çiftleri `RecognitionResult.word_confidences` alanında ve en düşük kelime skoru `min_word_confidence` alanında üretildi.
   - Birleşik güven kararı uygulandı: Nihai sonucun kabul edilmesi için **hem** ortalama güvenin `>= min_confidence` (`0.65`) olması **hem de** en zayıf kelimenin `>= min_word_threshold` (`max(0.45, min_confidence - 0.15)` -> varsayılan `0.50`) olması zorunlu kılındı. Aksi durumda zayıf kelimeyi açıkça adlandıran `ErrorCode.LOW_CONFIDENCE` döndürüldü.
2. **Kısmi Metin Kararlılık (Flicker / Debounce) Filtresi (`PartialStabilityFilter`):**
   - Tek karakterlik kararsız sıçramalar (`len < 2`) ve tekrar eden aynı kısmi metinler bastırıldı.
   - Önek (prefix) uzamaları (`"dinlemeyi" -> "dinlemeyi durdur"`) gecikmesiz anında iletilirken, önek korumayan tam değişimlerde en az **2 ardışık çerçeve** kararlılık şartı getirildi.
3. **20/20 Gelişmiş Türkçe Normalizasyon (`recognition/normalization.py`):**
   - Birleşik `I\u0307` / `i\u0307`, `İ -> i`, `I -> ı`, şapkalı harfler (`â -> a`, `î -> i`, `û -> u`), kesme işaretinin boşluksuz temizlenmesi (`ISPARTA'DAN İZMİR'E -> ıspartadan izmire`), tire/noktalama temizliği (`METNİ-KAYDET?! -> metni kaydet`), sekme/satır sonu normalizasyonu ve ardışık kelime tekrarının daraltılması (`metni   metni temizle -> metni temizle`) uygulandı.
4. **Performans Profilleme (`latency_ms`, `rtf` ve `get_stats() -> RecognitionStats`):**
   - Her `accept_frame()` ve `transcribe_wav_file()` çağrısında `time.perf_counter()` ile milisaniye gecikme (`latency_ms`) ve gerçek zaman oranı (`rtf = islem_suresi_sn / ses_suresi_sn`) hesaplandı.
   - Hem `VoskSpeechRecognizer` hem `FakeSpeechRecognizer` üzerine `get_stats() -> RecognitionStats` metodu (`processed_frames`, `utterances_count`, `low_confidence_count`, `avg_latency_ms`, `p95_latency_ms`, `avg_rtf`) eklendi.

---

## 2. 20/20 Türkçe Normalizasyon ve En Zayıf Halka Doğrulaması

- **20/20 `tricky_turkish_normalization_20` Sonucu:** `Basarili: 20 / 20 | Hatalar: []`
- **Entegrasyon & AST Güvenlik Testleri (`test_contracts_and_smoke.py`):** `Ran 8 tests ... OK`
- **Sentetik En Zayıf Halka Testi (`("metni", 0.98)` + `("kaydet", 0.35)`):**
  - Aritmetik ortalama `0.665 >= 0.65` olmasına rağmen `min_word_confidence = 0.35 < 0.50` nedeniyle `ErrorCode.LOW_CONFIDENCE` ile reddedildi:
  - `error_message`: `'kaydet' kelimesinin güven skoru alt eşik altında (min=0.35 < 0.50, ort=0.67).`

---

## 3. Fixture WAV Benchmark Sonuçları (`latency_ms`, `rtf`, `word_confidences`)

| Fixture WAV Dosyası | Üretilen Metin (`text`) | Kelime Güvenleri (`word_confidences`) | `min_word_conf` | `avg_conf` | `latency_ms` | `RTF` | Hata Kodu |
|---|---|---|---|---|---|---|---|
| `cmd_dinlemeyi_durdur.wav` | `"dinlemeyi durdur"` | `('dinlemeyi', 0.9633), ('durdur', 0.9969)` | `0.9633` | `0.9801` | `450.738` | `0.2463` | `None` |
| `cmd_metni_kaydet.wav` | `"metni kaydet"` | `('metni', 0.7406), ('kaydet', 0.9969)` | `0.7406` | `0.8688` | `393.430` | `0.2342` | `None` |
| `unknown_bilgisayari_kapat.wav` | `"bilgisayarı kapat"` | `('bilgisayarı', 1.0), ('kapat', 0.9389)` | `0.9389` | `0.9694` | `402.643` | `0.2097` | `None` |

- **WAV Toplu `get_stats()`:** `RecognitionStats(processed_frames=0, utterances_count=3, low_confidence_count=0, avg_latency_ms=415.604, p95_latency_ms=450.738, avg_rtf=0.2301)`
- **100 ms Akış (`cmd_dinlemeyi_durdur.wav`) `get_stats()`:** `RecognitionStats(processed_frames=19, utterances_count=1, low_confidence_count=0, avg_latency_ms=20.619, p95_latency_ms=243.218, avg_rtf=0.198)`

---

## 4. Canlı Mikrofon — Çoklu Konuşma Koşulu Hata Analizi Matrisi (19 Deneme)

Canlı mikrofondan 4 farklı konuşma koşulunda (Normal hız, Çok hızlı, Heceleyerek/duraksamalı, Arka planda gürültü/müzik) toplam **19 canlı cümle** (808 ses çerçevesi) kaydedildi ve **sıfır yanlış pozitif (0 false-positive)** ile doğrulandı:

| # | Konuşma Koşulu | Beklenen Metin | Çıkan Metin | `min_word_conf` | `avg_conf` | `latency_ms` | `RTF` | Karar |
|---|---|---|---|---|---|---|---|---|
| 1 | 1. Normal hız | `"dinlemeyi durdur"` | `"dinlemeyi durdur"` | `0.9786` | `0.9813` | `6.627` | `0.0663` | `ESLESTI:stop_listening` |
| 2 | 1. Normal hız | `"son cümleyi sil"` | `"son cümleyi sil"` | `0.9333` | `0.9722` | `21.769` | `0.2177` | `ESLESTI:delete_last_sentence` |
| 3 | 1. Normal hız | `"metni temizle"` | `"metni temizle"` | `0.8988` | `0.9494` | `12.707` | `0.1271` | `ESLESTI:clear_text` |
| 4 | 1. Normal hız | `"metni kaydet"` | `"metni kaydet"` | `0.9572` | `0.9786` | `13.502` | `0.1350` | `ESLESTI:save_text` |
| 5 | 1. Normal hız | `"bilgisayarı kapat"` | `"bilgisayarı kapat"` | `1.0000` | `1.0000` | `14.270` | `0.1427` | `REDDEDILDI:unknown_command` |
| 6 | 1. Normal hız | `"metni hemen temizle"` | `"metni hemen temizle"` | `0.5315` | `0.8438` | `15.132` | `0.1513` | `REDDEDILDI:unknown_command` |
| 7 | 2. Çok hızlı | `"dinlemeyi durdur"` | `"ne mi durur"` | `0.4974` | `0.5581` | `17.069` | `0.1707` | `low_confidence` |
| 8 | 2. Çok hızlı | `"metni temizle"` | `"metne temizle"` | `0.3353` | `0.6676` | `9.765` | `0.0976` | `low_confidence` *(en zayıf halka yakaladı)* |
| 9 | 2. Çok hızlı | `"metni kaydet"` | `"metni kaydet"` | `0.9056` | `0.9499` | `12.958` | `0.1296` | `ESLESTI:save_text` |
| 10 | 2. Çok hızlı | `"dinlemeyi kapat"` | `"dinlemeyi kapat"` | `0.9730` | `0.9865` | `12.483` | `0.1248` | `REDDEDILDI:unknown_command` |
| 11 | 3. Heceleyerek (1/2) | `"son ... cümleyi ... sil"` | `"son"` | `1.0000` | `1.0000` | `6.426` | `0.0643` | `REDDEDILDI:unknown_command` |
| 12 | 3. Heceleyerek (2/2) | `"son ... cümleyi ... sil"` | `"cümleyi sil"` | `0.9778` | `0.9857` | `13.581` | `0.1358` | `REDDEDILDI:unknown_command` |
| 13 | 3. Heceleyerek | `"metni ... kaydet"` | `"metni kaydet"` | `0.6496` | `0.8248` | `12.180` | `0.1218` | `ESLESTI:save_text` |
| 14 | 3. Heceleyerek | `"metni ... temizle"` | `"meb ni temizle"` | `0.6018` | `0.7442` | `5.841` | `0.0584` | `REDDEDILDI:unknown_command` |
| 15 | 3. Heceleyerek | `"yazıyı ... temizle"` | `"yazıyı temizle"` | `1.0000` | `1.0000` | `5.739` | `0.0574` | `REDDEDILDI:unknown_command` |
| 16 | 4. Arka plan gürültüsü | `"dinlemeyi durdur"` | `"dinlemeyi durdur"` | `0.9565` | `0.9706` | `15.573` | `0.1557` | `ESLESTI:stop_listening` |
| 17 | 4. Arka plan gürültüsü | `"son cümleyi sil"` | `"son cümleyi sil"` | `0.6155` | `0.7580` | `32.632` | `0.3263` | `ESLESTI:delete_last_sentence` |
| 18 | 4. Arka plan gürültüsü | `"metni temizle"` | `"metni temizle"` | `0.9405` | `0.9703` | `11.290` | `0.1129` | `ESLESTI:clear_text` |
| 19 | 4. Arka plan gürültüsü | `"bilgisayarı kapat"` | `"bilgisayarı kapat"` | `0.9918` | `0.9959` | `7.772` | `0.0777` | `REDDEDILDI:unknown_command` |

- **Canlı Oturum `get_stats()`:** `RecognitionStats(processed_frames=808, utterances_count=19, low_confidence_count=2, avg_latency_ms=7.565, p95_latency_ms=25.79, avg_rtf=0.0756)`

### Vosk Türkçe Modeli Hata ve Davranış Gözlemleri
- **En Zayıf Halka Korumasının Gerçek Seste Kanıtı (Deneme #8):** Çok hızlı konuşulan `"metni temizle"` ifadesi model tarafından `"metne temizle"` (ünlü/ek kayması: `-i -> -e`) olarak çözümlendi. Aritmetik ortalama `0.6676 >= 0.65` çıkmasına rağmen ilk kelimenin güveni `0.3353 < 0.50` kaldığı için **en zayıf halka algoritması** bu bozuk çıktıyı `low_confidence` ile yakaladı.
- **Hızlı Konuşmada Hece Yutulması (Deneme #7):** `"dinlemeyi durdur"` çok hızlı söylendiğinde baştaki `di-` hecesi yutularak `"ne mi durur"` olarak çözüldü; hem ortalama (`0.5581`) hem en zayıf kelime (`0.4974`) eşik altında kalarak güvenli biçimde `low_confidence` ile reddedildi.
- **Duraksamalı / Hecelemeli Konuşmada Endpoint Bölünmesi (Deneme #11–12 ve #14):** `"son ... cümleyi ... sil"` ifadesinde uzun duraksama nedeniyle Kaldi endpoint dedektörü ifadeyi `"son"` ve `"cümleyi sil"` şeklinde iki ayrı cümleye böldü; `"metni"` hecelendiğinde ise `"meb ni"` olarak iki parçaya ayrıldı. Allowlist eşleyici bu kısmi/bozuk çıktıları güvenli biçimde `unknown_command` olarak reddetti.
- **Arka Plan Gürültüsünde Dayanıklılık ve Gecikme (Deneme #16–19):** Arka plan gürültüsü altında `"son cümleyi sil"` cümlesinde kelime güveni `0.9333 -> 0.6155` seviyesine düşüp gecikme `32.63 ms`'ye çıksa da, tüm oturum ortalaması `avg_latency_ms=7.565 ms`, `p95_latency_ms=25.79 ms` ve `avg_rtf=0.0756` (gerçek zamandan ~13 kat hızlı) olarak son derece akıcı çalıştı.

---

## 5. Terminal Doğrulama Kanıtı

```text
Basarili: 20 / 20 | Hatalar: []

cmd_dinlemeyi_durdur.wav => text='dinlemeyi durdur' | words=(('dinlemeyi', 0.9633), ('durdur', 0.9969)) | min_w=0.9633 | avg=0.9801 | lat_ms=450.738 | rtf=0.2463 | err=None
cmd_metni_kaydet.wav => text='metni kaydet' | words=(('metni', 0.7406), ('kaydet', 0.9969)) | min_w=0.7406 | avg=0.8688 | lat_ms=393.43 | rtf=0.2342 | err=None
unknown_bilgisayari_kapat.wav => text='bilgisayarı kapat' | words=(('bilgisayarı', 1.0), ('kapat', 0.9389)) | min_w=0.9389 | avg=0.9694 | lat_ms=402.643 | rtf=0.2097 | err=None
Weak-link Vosk: metni kaydet | avg= 0.665 | min_w= 0.35 | err= ErrorCode.LOW_CONFIDENCE | msg= 'kaydet' kelimesinin güven skoru alt eşik altında (min=0.35 < 0.50, ort=0.67).

Oturum Stats: RecognitionStats(processed_frames=808, utterances_count=19, low_confidence_count=2, avg_latency_ms=7.565, p95_latency_ms=25.79, avg_rtf=0.0756)
```

### Canlı Mikrofon Doğrulama Ekran Görüntüsü
![Hafta 3 Canlı Mikrofon Doğrulama Çıktısı](week3_live_evidence.png)
