# K2 — Hafta 4 Model Kurulum Rehberi, Bütünlük Doğrulaması ve Canlı MVP Raporu (`docs/recognition/week4.md`)

- **Modül Sorumlusu:** K2 (`e2`) — `@omerkonacoglu`
- **İlgili Görev / Dal:** Issue #23 / `e2/issue-23-model-validation-and-mvp-docs`
- **Hedef Dal:** `week/4`
- **Sözleşme Sürümü:** `contracts/models.py` (`v1.1.0`)
- **Doğrulama Ortamı:** `Windows (PowerShell), Python 3.14.6 (.venv), vosk 0.3.45, vosk-model-small-tr-0.3`

---

## 1. Vosk Türkçe Model Kurulum ve Bütünlük Doğrulama Rehberi

Konuşma tanıma modülü **%100 çevrimdışı** çalışır; model dosyaları boyutu (~35 MB) nedeniyle Git deposunda tutulmaz (`.gitignore` içinde `models/` izleme dışıdır).

### 1.1. Sıfırdan Model İndirme ve Çıkarma Adımları
1. [Vosk Models](https://alphacephei.com/vosk/models) sayfasından **`vosk-model-small-tr-0.3.zip`** (~35 MB, Apache 2.0) arşivini indirin.
2. Proje kök dizininde `models/` klasörü oluşturup arşivi çıkarın:
   ```powershell
   New-Item -ItemType Directory -Force -Path models | Out-Null
   Expand-Archive -Path "$HOME\Downloads\vosk-model-small-tr-0.3.zip" -DestinationPath "models" -Force
   ```
3. Beklenen klasör yapısı:
   - **`vosk-model-small-tr-0.3` (kompakt Kaldi 0.3 yerleşimi):** `models/vosk-model-small-tr-0.3/` altında doğrudan `final.mdl`, `mfcc.conf`, `HCLr.fst`, `Gr.fst`, `ivector/` dosyaları yer alır.
   - **Standart/yeni Vosk modelleri:** Model dizini altında `am/`, `conf/`, `graph/` alt klasörleri yer alır.
   - **Sık Yapılan Hata (İç İçe Çift Klasör):** Arşiv `models/vosk-model-small-tr-0.3/vosk-model-small-tr-0.3/` şeklinde iç içe çıkarılırsa model yüklenemez.
4. **Farklı Model Konumu (Taşınabilir Yapılandırma):** Kod içine sabit dosya yolu yazılmaz. Farklı bir konum için `config.example.json` dosyasını `config.local.json` olarak kopyalayıp `"model_path"` alanını güncelleyebilir veya `VOSK_MODEL_PATH` ortam değişkenini tanımlayabilirsiniz.

### 1.2. `validate_model_dir(model_path)` Bütünlük Kontrolü
`recognition/vosk_recognizer.py` içine eklenen ve `recognition/__init__.py` üzerinden dışa aktarılan `validate_model_dir(model_path)` fonksiyonu:
- Standart Vosk model dizinini (`am/`, `conf/`, `graph/`) ve kompakt `vosk-model-small-tr-0.3` dizinini (`final.mdl`, `mfcc.conf`, `HCLr.fst`/`HCLG.fst`) doğrular.
- İç içe çift klasör çıkarımını otomatik tespit ederek kullanıcıyı doğru klasör yapısına yönlendirir.
- Boş, eksik veya bozuk klasörde (ör. eksik `am/`, `conf/`, `graph/`) uygulama çökmeden hangi alt klasörlerin eksik olduğunu listeleyen Türkçe hata mesajı üretir ve `VoskSpeechRecognizer` çağrılarında `ErrorCode.MODEL_MISSING` döndürür.

#### Model Bütünlük Testi Sonuçları
| Test Senaryosu | `validate_model_dir` / `load_model` | Hata Kodu (`error_code`) | Gözlenen Mesaj Özeti | Durum |
|---|---|---|---|---|
| Boş geçici klasör | `False` | `ErrorCode.MODEL_MISSING` | `gerekli alt klasörler eksik (am/, conf/, graph/)` | `GEÇTİ` |
| Kısmi eksik klasör (yalnızca `am/` var) | `False` | `ErrorCode.MODEL_MISSING` | `gerekli alt klasörler eksik (conf/, graph/)` | `GEÇTİ` |
| İç içe çift klasör (`outer/vosk-model-small-tr-0.3/`) | `False` | `ErrorCode.MODEL_MISSING` | `iç içe çift klasör ('vosk-model-small-tr-0.3/') tespit edildi` | `GEÇTİ` |
| Standart `am/`, `conf/`, `graph/` yerleşimi | `True` | `None` | Geçerli model dizini | `GEÇTİ` |
| Gerçek `models/vosk-model-small-tr-0.3` | `True` | `None` | Geçerli model dizini ve başarıyla yüklendi | `GEÇTİ` |

---

## 2. İlk Açılış Süresi ve Bellek (RAM) Kullanım Notu

Windows üzerinde `.venv` (Python 3.14.6, `vosk 0.3.45`) ve `vosk-model-small-tr-0.3` ile yapılan gerçek ölçümler:

| Metrik | Ölçülen Değer | Not |
|---|---|---|
| **İlk Model Yükleme Süresi (`load_model()`)** | **`684.1 ms – 1155.6 ms`** (~0.7 – 1.2 sn) | İlk soğuk başlatmada ~1.1 sn, disk önbelleği sıcakken ~0.7 sn |
| **Model Öncesi İşlem Belleği (Working Set)** | `45.3 MB` | Python + standart modüller |
| **Model Sonrası İşlem Belleği (Working Set)** | `139.0 MB` (Tepe: `139.0 MB`) | Model bellek artışı **`+93.7 MB`** |
| **Ortalama Çözümleme Hızı (RTF)** | `0.15 – 0.37` (`< 1.0`) | GPU gerektirmeden CPU üzerinde gerçek zamandan 3–6 kat hızlı |

---

## 3. 3 Fixture WAV Dosyası Beklenen ve Gözlenen Sonuç Tablosu

- **Entegrasyon ve AST Güvenlik Testleri (`test_contracts_and_smoke.py`):** `Ran 8 tests ... OK`
- **İskelet Doğrulaması (`app.py --check`):** `TÜM İSKELET VE SÖZLEŞME KONTROLLERİ BAŞARILI.`
- **20/20 Türkçe Normalizasyon (`sample_phrases.json` -> `tricky_turkish_normalization_20`):** `20 / 20 | Hatalar: []`

| Fixture WAV Dosyası | Beklenen Normalize İfade | Üretilen Metin (`text`) | Normalize Metin (`normalized_text`) | `min_word_conf` | `avg_conf` | `latency_ms` | `RTF` | Hata Kodu | Durum |
|---|---|---|---|---|---|---|---|---|---|
| `cmd_dinlemeyi_durdur.wav` | `"dinlemeyi durdur"` | `"dinlemeyi durdur"` | `"dinlemeyi durdur"` | `0.9633` | `0.9801` | `612.730` | `0.3348` | `None` | `GEÇTİ` |
| `cmd_metni_kaydet.wav` | `"metni kaydet"` | `"metni kaydet"` | `"metni kaydet"` | `0.7406` | `0.8688` | `727.247` | `0.4329` | `None` | `GEÇTİ` |
| `unknown_bilgisayari_kapat.wav` | `"bilgisayarı kapat"` | `"bilgisayarı kapat"` | `"bilgisayarı kapat"` | `0.9389` | `0.9694` | `645.036` | `0.3360` | `None` | `GEÇTİ` |

- **WAV Toplu `get_stats()`:** `RecognitionStats(processed_frames=0, utterances_count=3, low_confidence_count=0, avg_latency_ms=661.671, p95_latency_ms=727.247, avg_rtf=0.3679)`

---

## 4. Gerçek Sesle Uçtan Uca Canlı MVP Doğrulaması (`python app.py` — İnternet Kapalıyken)

### 4.1. Canlı MVP Testinde Yakalanan ve Çözülen K1-VAD / K2-Vosk Entegrasyon Bulgusu
- **Gözlenen Sorun:** İlk canlı `python app.py` denemesinde, K1 (`audio/capture.py`) konuşma bitişinde (`offset_triggered`) kuyruğa yalnızca **1 adet 100 ms `is_silence=True` sınır çerçevesi** gönderip devamındaki sessizliği kuyruğa eklemediği için Vosk Kaldi endpoint dedektörü cümleyi kapatamıyor ve ardışık komutlar `Kısmi metin` satırında birikerek birbirine yapışıyordu.
- **Uygulanan Çözüm (`recognition/vosk_recognizer.py`):** `VoskSpeechRecognizer` içine `_has_pending_speech` durumu eklendi. Konuşma sonrası ilk `frame.is_silence=True` sınır çerçevesi geldiğinde Kaldi'ye sessizlik tamponu / `FinalResult()` + `Reset()` uygulanarak cümlenin anında nihai sonuca (`is_final=True`) dönmesi sağlandı. K1/K3/core dosyalarına dokunulmadan uçtan uca akış %100 çözüldü.

### 4.2. İnternet Kapalıyken Canlı MVP Sonuç Tablosu (4 Bilinmeyen + 4 İzinli Komut)

| # | Kategori | Söylenen İfade | Tanınan Metin | Uygulama Davranışı / Oturum Günlüğü | Durum |
|---|---|---|---|---|---|
| 1 | Bilinmeyen İfade | `"bilgisayarı kapat"` | `"bilgisayarı kapat"` | `[ENGELLENDİ] Anlaşılamadı: İfade izinli 4 komuttan biriyle eşleşmedi.` | `GEÇTİ` |
| 2 | Bilinmeyen İfade | `"dosyayı sil"` | `"dosya sil"` | `[HATA] + [ENGELLENDİ] Söylenen ifade net anlaşılamadı; komut çalıştırılmadı.` (`low_confidence`) | `GEÇTİ` |
| 3 | Bilinmeyen İfade | `"internete bağlan"` | `"i̇nterneti bağlan"` | `[HATA] + [ENGELLENDİ] Söylenen ifade net anlaşılamadı; komut çalıştırılmadı.` (`low_confidence`) | `GEÇTİ` |
| 4 | Bilinmeyen İfade | `"yazıyı temizle"` | `"yazıyı temizle"` | `[ENGELLENDİ] Güvenlik nedeniyle çalıştırılmadı (tam eşleşme yok). 'metni temizle' komutunu mu demek istediniz?` | `GEÇTİ` |
| 5 | İzinli Komut (Onaysız) | `"son cümleyi sil"` | `"son cümleyi sil"` | `[ÇALIŞTIRILDI] Son cümle silindi: 'yazıyı temizle'` | `GEÇTİ` |
| 6 | İzinli Komut (Onaylı) | `"metni kaydet"` | `"metni kaydet"` | Onay penceresi açıldı -> onaylandı -> `[ÇALIŞTIRILDI] Metin .txt dosyasına kaydedildi` | `GEÇTİ` |
| 7 | İzinli Komut (Onaylı) | `"metni temizle"` | `"metni temizle"` | Onay penceresi açıldı -> onaylandı -> `[ÇALIŞTIRILDI] Metin alanının tamamı temizlendi.` | `GEÇTİ` |
| 8 | İzinli Komut (Onaysız) | `"dinlemeyi durdur"` | `"dinlemeyi durdur"` | `[ÇALIŞTIRILDI] Dinleme durduruldu.` (Mikrofon otomatik kapatıldı, `%99 Yüksek Güven`) | `GEÇTİ` |

- **Özet:** **Çalışan komut: `4 / 4`**, **Engellenen ifade: `4 / 4`**, **Yanlış pozitif: `0`**. İnternet kapalı ve tekrar açıldıktan sonra uygulama davranışı tamamen tutarlı (çevrimdışı) kaldı.

### 4.3. Canlı Oturum Günlüğü Kaydı (Kişisel Yollar Temizlenmiştir)
```text
Uygulama hazır. Ham ses diske yazılmaz; çevrimdışı mod aktif.
Mikrofon dinlemesi başlatıldı.
[ENGELLENDİ] 'bilgisayarı kapat' -> Anlaşılamadı: İfade izinli 4 komuttan biriyle eşleşmedi.
[HATA] Söylenen ifade net anlaşılamadı; komut çalıştırılmadı.
[ENGELLENDİ] 'dosya sil' -> Söylenen ifade net anlaşılamadı; komut çalıştırılmadı.
[HATA] Söylenen ifade net anlaşılamadı; komut çalıştırılmadı.
[ENGELLENDİ] 'i̇nterneti bağlan' -> Söylenen ifade net anlaşılamadı; komut çalıştırılmadı.
[ENGELLENDİ] 'yazıyı temizle' -> Güvenlik nedeniyle çalıştırılmadı (tam eşleşme yok). 'metni temizle' komutunu mu demek istediniz?
[ÇALIŞTIRILDI] 'son cümleyi sil' -> Son cümle silindi: 'yazıyı temizle'
[ÇALIŞTIRILDI] 'metni kaydet' -> Metin .txt dosyasına kaydedildi: <proje-dizini>/proje.txt
[ÇALIŞTIRILDI] 'metni temizle' -> Metin alanının tamamı temizlendi.
Mikrofon dinlemesi durduruldu.
[ÇALIŞTIRILDI] 'dinlemeyi durdur' -> Dinleme durduruldu.
```

### 4.4. Canlı MVP Arayüz Doğrulama Ekran Görüntüsü
![Hafta 4 Canlı MVP Doğrulama Çıktısı](week4_mvp_evidence.jpg)

---

## 5. Bilinen Sınırlamalar (Model & Çevrimdışı Çalışma)

1. **Küçük Dil Modeli (~35 MB) Ek/Ünlü Kaymaları:** `vosk-model-small-tr-0.3` modeli hafif ve hızlı olduğu için çok hızlı veya gürültülü konuşmalarda ek/ünlü kaymaları (`"dosyayı sil" -> "dosya sil"`, `"internete bağlan" -> "i̇nterneti bağlan"`) üretebilir. Bu durum kelime bazlı en zayıf halka güven koruması (`min_word_threshold`) ve sıkı 4 komutlu allowlist sayesinde yanlış komut tetiklemesine yol açmadan güvenli biçimde engellenir.
2. **Ardışık Komutlar Arası Kısa Duraksama:** Canlı kullanımda iki ayrı sesli komut arasında en az ~0.5–1 saniyelik kısa bir duraksama bırakılması, VAD'ın cümle sınırını temiz biçimde ayırmasını sağlar.
3. **Ses Formatı ve Yerel Model Gereksinimi:** Motor yalnızca 16 kHz 16-bit mono PCM girişini işler; dil modeli Git deposuna dahil olmadığından her yeni kurulumda bir kez yerel `models/` klasörüne indirilmelidir.
