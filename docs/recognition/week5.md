# K2 — Hafta 5 (Final) `flush()` Desteği ve Wiener/AGC Birleşik Canlı Doğrulama Raporu (`docs/recognition/week5.md`)

- **Modül Sorumlusu:** K2 (`e2`) — `@omerkonacoglu`
- **İlgili Görev / Dal:** Issue #29 / `e2/issue-29-recognizer-flush-and-final-qa`
- **Hedef Dal:** `week/5`
- **Sözleşme Sürümü:** `contracts/models.py` (`v1.1.0`)
- **Doğrulama Ortamı:** `Windows (PowerShell), Python 3.14.6 (.venv), vosk 0.3.45, vosk-model-small-tr-0.3, audio/spectral.py (Wiener + AGC aktif)`

---

## 1. Uygulama Özeti (`recognition/`)

Dinleme durdurulduğunda (`core/controller.py` -> `_streaming_worker` `finally:` bloğu) henüz nihai olmamış kısmi konuşmaların kaybolmaması için her iki tanıyıcı sınıfına `flush() -> Optional[RecognitionResult]` metodu eklendi:

1. **`VoskSpeechRecognizer.flush()` ([`recognition/vosk_recognizer.py`](../../recognition/vosk_recognizer.py)):**
   - Model yüklü değilse veya bekleyen konuşma yoksa (`not self._has_pending_speech`), dahili kısmi kararlılık tamponunu (`_partial_filter`) temizleyip `None` döndürür.
   - Bekleyen konuşma varsa `FinalResult()` ile cümleyi kapatır, `Reset()` ile Kaldi durumunu ve `_has_pending_speech` / `_partial_filter` tamponlarını temizler; kelime bazlı güven (`word_confidences`, `min_word_confidence`), en zayıf halka denetimi (`ErrorCode.LOW_CONFIDENCE`), Türkçe normalizasyon ve `latency_ms` ile `RecognitionResult(is_final=True, ...)` döndürür.
   - Art arda ikinci `flush()` çağrısında tekrar eden çıktı üretmeden `None` döner.
2. **`FakeSpeechRecognizer.flush()` ([`recognition/fake_recognizer.py`](../../recognition/fake_recognizer.py)):**
   - Kısmi (`is_final=False`) çerçevelerde `_pending_partial_text` tamponunu tutar; `flush()` çağrıldığında bekleyen metin varsa `evaluate_confidence_guard` ve `normalize_turkish` ile `RecognitionResult(is_final=True, ...)` döndürür ve tamponu sıfırlar, yoksa `None` döner.

---

## 2. Birim, Sözleşme ve Terminal Doğrulama Sonuçları

- **Entegrasyon & AST Güvenlik Testleri (`test_contracts_and_smoke.py`):** `Ran 8 tests ... OK`
- **İskelet Doğrulaması (`app.py --check`):** `TÜM İSKELET VE SÖZLEŞME KONTROLLERİ BAŞARILI.`
- **20/20 Türkçe Normalizasyon (`sample_phrases.json` -> `tricky_turkish_normalization_20`):** `20 / 20 | Hatalar: []`

| Doğrulama Testi | Girdi / Senaryo | Gözlenen Çıktı | Durum |
|---|---|---|---|
| `VoskSpeechRecognizer.flush()` (boş durum) | Konuşma yokken çağrı | `None` | `GEÇTİ` |
| `VoskSpeechRecognizer.flush()` (akış ortası kesme) | `cmd_dinlemeyi_durdur.wav` ilk 16 çerçeve (`finals=0`) + `flush()` | `text='dinlemeyi durdur'`, `is_final=True`, `conf=0.9803`, `min_w=0.9637`, `err=None` | `GEÇTİ` |
| `VoskSpeechRecognizer.flush()` (tekrar çağrı) | İlk `flush()` sonrası hemen ikinci `flush()` | `None` (durum temiz) | `GEÇTİ` |
| `FakeSpeechRecognizer.flush()` (kısmi + zayıf halka) | Kısmi metin + `('metni', 0.98), ('kaydet', 0.35)` | Normalde `is_final=True`; zayıf halkada `ErrorCode.LOW_CONFIDENCE` | `GEÇTİ` |
| `AppController` `stop_listening()` -> `flush()` | Arka plan iş parçacığında kısmi metin varken `stop_listening()` | `event_log`: `[('recognition_partial', ...), ('recognition_final', ...)]` | `GEÇTİ` |

### Terminal Doğrulama Çıktısı
```text
Ran 8 tests in 0.433s — OK
Normalizasyon: 20 / 20 | Hatalar: []
Vosk mid-stream -> partials: ['dinlemeyi', 'dinlemeyi durdur'] | finals before flush: 0
Vosk flush() -> dinlemeyi durdur | is_final: True | conf: 0.9803 | min_w: 0.9637 | words: (('dinlemeyi', 0.9637), ('durdur', 0.9968)) | err: None
Vosk stats after flush: RecognitionStats(processed_frames=16, utterances_count=1, low_confidence_count=0, avg_latency_ms=26.615, p95_latency_ms=235.652, avg_rtf=0.2661)
Fake flush() -> bugün hava çok güzel | is_final: True | conf: 0.94
Fake weak-link flush() -> ErrorCode.LOW_CONFIDENCE | 'kaydet' kelimesinin güven skoru alt eşik altında (min=0.35 < 0.50, ort=0.67).
event_log recognition events: [('recognition_partial', 'yarım kalan cümle', False), ('recognition_final', 'yarım kalan cümle', True)]
```

---

## 3. Canlı `python app.py` Doğrulaması (Wiener + AGC Aktif, İnternet Kapalı)

### 3.1. Test A — Dikte Modunda `flush()` Doğrulaması
- Dikte modunda (`Komut Modu` kapalı) mikrofona söylenen cümle henüz **"Kısmi metin"** satırında görünürken **"Durdur"** butonuna basıldı; cümle kaybolmadan **"Nihai metin"** alanına aktarıldı ve dinleme güvenli biçimde kapandı (`Ses: %0`).

### 3.2. Test B — Wiener + AGC Hattıyla 4 Bilinmeyen İfade + 4 İzinli Komut Sonuç Tablosu

| # | Kategori | Söylenen İfade | Tanınan Metin | Uygulama Davranışı / Oturum Günlüğü | Durum |
|---|---|---|---|---|---|
| 1 | Bilinmeyen İfade | `"bilgisayarı kapat"` | `"bilgisayarı kapat"` | `[ENGELLENDİ] Anlaşılamadı: İfade izinli 4 komuttan biriyle eşleşmedi.` | `GEÇTİ` |
| 2 | Bilinmeyen İfade | `"dosyayı sil"` | `"dosya üyesi"` | `[ENGELLENDİ] Anlaşılamadı: İfade izinli 4 komuttan biriyle eşleşmedi.` | `GEÇTİ` |
| 3 | Bilinmeyen İfade | `"internete bağlan"` | `"i̇nternete bağlan"` | `[ENGELLENDİ] Anlaşılamadı: İfade izinli 4 komuttan biriyle eşleşmedi.` | `GEÇTİ` |
| 4 | Bilinmeyen İfade | `"yazıyı temizle"` | `"yazıyı temizle"` | `[ENGELLENDİ] Güvenlik nedeniyle çalıştırılmadı (tam eşleşme yok). 'metni temizle' komutunu mu demek istediniz?` | `GEÇTİ` |
| 5 | İzinli Komut (Onaysız) | `"son cümleyi sil"` | `"son cümleyi sil"` | `[ÇALIŞTIRILDI] Son cümle silindi: 'yazıyı temizle'` | `GEÇTİ` |
| 6 | İzinli Komut (Onaylı) | `"metni kaydet"` | `"metni kaydet"` | Onay penceresi açıldı (`[DURUM] Mikrofon: Açık`) -> dosya seçimi iptal edildi -> `[İPTAL] Dosya seçilmedi; hiçbir dosya oluşturulmadı.` | `GEÇTİ` |
| 7 | İzinli Komut (Onaylı) | `"metni temizle"` | `"metni temizle"` | Onay penceresi açıldı (`[DURUM] Mikrofon: Açık`) -> onay verilmedi -> `[İPTAL] 'metni temizle' komutu onay verilmediği için çalıştırılmadı.` | `GEÇTİ` |
| 8 | İzinli Komut (Onaysız) | `"dinlemeyi durdur"` | `"dinlemeyi durdur"` | `Mikrofon dinlemesi durduruldu.` + `[ÇALIŞTIRILDI] Dinleme durduruldu.` | `GEÇTİ` |

- **Wiener + AGC Birleşik Gözlem:** `audio/spectral.py` (Radix-2 FFT Wiener gürültü bastırma + VAD-gated AGC) aktifken konuşma tanıma akışı kararlı biçimde çalıştı; önceki hafta düşük güvenle düşen `"internete bağlan"` cümlesi doğru sözcükle çözümlendi, 4/4 bilinmeyen ifade sıfır yanlış pozitif ile reddedildi ve 4/4 izinli komut (onay/iptal ve mikrofon kapatma dahil) eksiksiz tepki verdi.

### 3.3. Canlı Oturum Günlüğü Kanıtı (Dışa Aktarılan `.txt` Kaydı)
```text
Uygulama hazır. Ham ses diske yazılmaz; çevrimdışı mod aktif.
Mikrofon dinlemesi başlatıldı.
Mikrofon dinlemesi durduruldu.
Mikrofon dinlemesi başlatıldı.
[ENGELLENDİ] 'bilgisayarı kapat' -> Anlaşılamadı: İfade izinli 4 komuttan biriyle eşleşmedi.
[ENGELLENDİ] 'dosya üyesi' -> Anlaşılamadı: İfade izinli 4 komuttan biriyle eşleşmedi.
[ENGELLENDİ] 'i̇nternete bağlan' -> Anlaşılamadı: İfade izinli 4 komuttan biriyle eşleşmedi.
[ENGELLENDİ] 'yazıyı temizle' -> Güvenlik nedeniyle çalıştırılmadı (tam eşleşme yok). 'metni temizle' komutunu mu demek istediniz?
[ÇALIŞTIRILDI] 'son cümleyi sil' -> Son cümle silindi: 'yazıyı temizle'
[DURUM] Mikrofon: Açık
Mikrofon dinlemesi başlatıldı.
[İPTAL] Dosya seçilmedi; hiçbir dosya oluşturulmadı.
[DURUM] Mikrofon: Açık
Mikrofon dinlemesi başlatıldı.
[İPTAL] 'metni temizle' komutu onay verilmediği için çalıştırılmadı.
Mikrofon dinlemesi durduruldu.
[ÇALIŞTIRILDI] 'dinlemeyi durdur' -> Dinleme durduruldu.
```
