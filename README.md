# Offline Voice Commands TR — Çevrimdışı Türkçe Konuşmadan Yazıya ve Güvenli Komut Sistemi

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Contracts](https://img.shields.io/badge/Contracts-v1.1.0-5C6BC0)
![STT Engine](https://img.shields.io/badge/STT-Vosk%20Offline%20TR-009688)
![Security](https://img.shields.io/badge/Security-Allowlist%20%7C%20No--Shell-2E7D32)
![UI](https://img.shields.io/badge/UI-Tkinter%20%2F%20ttk-FF6F00)

Kullanıcının mikrofondan yaptığı konuşmayı **tamamen çevrimdışı (internetsiz)** olarak gerçek zamanlı Türkçe metne dönüştüren ve üretilen metin **yalnızca sabit izin listesindeki (Allowlist) dört komuttan biriyle** eşleştiğinde ilgili uygulama içi güvenli işlemi (kalıcı etki bırakan işlemlerde açık kullanıcı onayıyla) yürüten masaüstü uygulaması.

---

## 1. Mimari Yaklaşım ve Güvenlik İlkeleri (Security & Privacy by Design)

Sistem; sesli komut uygulamalarında karşılaşılan **yanlış pozitif komut tetiklenmesi (false-positive execution)**, **işletim sistemi komutu enjeksiyonu**, **arayüz donması** ve **ham ses gizliliği** risklerini mimari düzeyde ortadan kaldırmak üzere tasarlanmıştır:

- **Sıfır İşletim Sistemi / Kabuk Çağrısı (No-Shell Execution):** Kod tabanında `subprocess`, `os.system`, `os.popen`, `shell=True`, `eval` veya `exec` çağrıları kesinlikle yer almaz. Komut yürütücü (`SafeCommandExecutor`), yalnızca `CommandId` enum değerlerine kayıtlı uygulama içi Python fonksiyonlarını çalıştırır.
- **Ham Ses Gizliliği (Zero Raw-Audio Persistence):** Mikrofondan yakalanan 16 kHz mono PCM ses çerçeveleri (`AudioFrame`) yalnızca bellekteki sınırlı halka kuyrukta (ring buffer) işlenir; diske hiçbir `.wav` veya `.pcm` ses kaydı yazılmaz.
- **Tam Çevrimdışı İşleme (100% Offline STT):** Konuşma tanıma süreci yerel Vosk Türkçe dil modeli (`vosk-model-small-tr-0.3`) ile cihaz üzerinde yürütülür; harici ağlara veya bulut servislerine veri gönderilmez.
- **Arka Plan Akış Koordinasyonu (Non-Blocking UI):** Ses yakalama ve konuşma tanıma döngüsü arka plan iş parçacığında (`AppController`) çalışır; arayüz güncellemeleri iş parçacığı güvenli olay kuyruğu (`AppEvent`) üzerinden Tkinter ana döngüsüne aktarılır.
- **Çok Katmanlı Komut Güvenliği (Mod + Güven Eşiği + Allowlist + Onay):**
  1. **Dikte Modu (Varsayılan):** Konuşulan ifadeler yalnızca metin alanına yazılır; hiçbir komut tetiklenmez.
  2. **Komut Modu:** Yalnızca kullanıcı açıkça etkinleştirdiğinde devreye girer. Güven eşiğinin (`min_confidence`) altında kalan (`low_confidence`) veya izin listesindeki 4 ifade dışındaki tüm cümleler (`unknown_command`) reddedilir.

```mermaid
flowchart LR
    A["1. Mikrofon & DSP/VAD<br/>(audio/)"] -->|AudioFrame<br/>16 kHz Mono PCM| B["2. Çevrimdışı Vosk STT &<br/>TR Normalizasyon<br/>(recognition/)"]
    B -->|RecognitionResult &<br/>NormalizedText| C["3. Allowlist Eşleme<br/>(commands/matcher.py)"]
    C -->|CommandIntent| D{"4. Onay Gerekli mi?<br/>(ui/)"}
    D -->|Onaysız / Evet Onayı| E["5. Güvenli Yürütücü<br/>(commands/executor.py)"]
    D -->|İptal / Red / Düşük Güven| F["İşlem Engellendi<br/>(Oturum Güvenlik Günlüğü)"]
```

---

## 2. İzin Verilen Komut Kataloğu (Allowlist)

Komut modu açıkken yalnızca aşağıdaki **4 tanımlı Türkçe ifade** komuta dönüştürülebilir. Yakın varyasyonlar ve diğer tüm ifadeler (ör. `"bilgisayarı kapat"`, `"dosyayı sil"`, `"internete bağlan"`) kesin olarak reddedilir:

| Tanımlı Türkçe İfade | Komut Kimliği (`CommandId`) | Uygulama İçi Güvenli İşlev | Kullanıcı Onayı |
|---|---|---|---|
| **`"dinlemeyi durdur"`** | `STOP_LISTENING` | Aktif mikrofon akışını kapatır ve dinlemeyi sonlandırır | Onaysız |
| **`"son cümleyi sil"`** | `DELETE_LAST_SENTENCE` | Metin alanındaki son kesinleşmiş cümleyi kaldırır | Onaysız |
| **`"metni temizle"`** | `CLEAR_TEXT` | Metin alanının tamamını temizler | **Evet / Hayır Onayı İster** |
| **`"metni kaydet"`** | `SAVE_TEXT` | Metni kullanıcının seçtiği konuma `.txt` olarak kaydeder | **Evet / Hayır Onayı İster** |

---

## 3. Standart Hata ve Güvenlik Kodları (`ErrorCode`)

Modüller arası hata yönetimi ve kullanıcı geri bildirimleri `contracts/models.py` (`v1.1.0`) içindeki standart kodlar üzerinden yürütülür:

| Hata Kodu | Kaynak Katman | Açıklama ve Sistem Davranışı |
|---|---|---|
| `mic_permission_denied` | `audio/` | İşletim sistemi mikrofon erişim izni kapalı; uygulama çökmeden izin uyarısı gösterir |
| `device_not_found` | `audio/` | Seçili veya kullanılabilir giriş cihazı bulunamadı; dinleme güvenli biçimde engellenir |
| `device_lost` | `audio/` | Dinleme aktifken mikrofon bağlantısı koptu; sonsuz döngüye girmeden akış kapatılır |
| `model_missing` | `recognition/` | Vosk Türkçe model dizini bulunamadı veya bozuk; kurulum yönlendirmesi gösterilir |
| `low_confidence` | `recognition/` / `commands/` | Tanıma güven skoru eşik değerinin altında; yanlış komut tetiklenmemesi için işlem reddedilir |
| `unknown_command` | `commands/` | İfade 4 izinli komuttan biriyle birebir eşleşmedi; hiçbir eylem yürütülmez |

---

## 4. Modüler Proje Yapısı ve Sorumluluk Sınırları

Proje, modüllerin birbirini beklemeden paralel geliştirilebilmesi ve test edilebilmesi için **Ortak Veri Sözleşmeleri (`contracts/ v1.1.0`)** ve **Sahte Sağlayıcılar (Fake Providers)** üzerine inşa edilmiştir:

```text
.
├── app.py                      # Masaüstü giriş noktası (canlı akış, --fake ve --check modları)
├── config.example.json         # Taşınabilir yapılandırma şablonu (sabit bilgisayar yolu içermez)
├── requirements.txt            # Sabitlenmiş paket bağımlılıkları (vosk, sounddevice)
├── contracts/                  # Ortak veri yapıları (v1.1.0) ve protokol sözleşmeleri
│   ├── models.py               # AudioConfig, AudioFrame, AudioHealthMetrics, RecognitionResult,
│   │                           # RecognitionStats, CommandIntent, CommandResult, AppEvent
│   └── interfaces.py           # AudioSourceProtocol, SpeechRecognizerProtocol, Matcher/Executor protokolleri
├── core/                       # Yapılandırma yükleyici ve arka plan akış koordinatörü
│   ├── config.py               # Ortam değişkeni / JSON tabanlı taşınabilir ayar okuyucu
│   └── controller.py           # Ses -> STT -> Komut Eşleme -> UI olay kuyruğu bağlantısı
├── audio/                      # [K1] Gerçek mikrofon yakalama, sınırlı halka kuyruk, DSP/VAD ve telemetri
│   ├── capture.py              # MicrophoneAudioSource (16 kHz mono PCM, device_lost kurtarma)
│   └── fake_source.py          # Donanımsız testler için FakeAudioSource
├── recognition/                # [K2] Çevrimdışı Vosk Türkçe STT, TR normalizasyon ve güven/RTF analizi
│   ├── vosk_recognizer.py      # VoskSpeechRecognizer (canlı kısmi/nihai akış ve WAV çözümleme)
│   └── fake_recognizer.py      # FakeSpeechRecognizer ve normalize_turkish_text
├── commands/                   # [K3] Sabit izin listesi eşleyici ve güvenli uygulama içi yürütücü
│   ├── matcher.py              # AllowlistCommandMatcher (near-miss ipucu ve sıfır yanlış pozitif)
│   └── executor.py             # SafeCommandExecutor (onay kontrolü, cooldown ve dahili callback)
├── ui/                         # [K3] Tkinter/ttk masaüstü arayüzü, onay penceresi ve oturum günlüğü
│   └── main_window.py          # MainWindow (canlı kısmi/nihai metin, durum göstergeleri, güvenlik günlüğü)
├── assets/ui/                  # [K3] Arayüz yardımcı varlıkları
├── fixtures/                   # Standart 16 kHz mono Türkçe örnek WAV dosyaları ve test cümle paketleri
│   ├── audio/                  # cmd_dinlemeyi_durdur.wav, cmd_metni_kaydet.wav, unknown_bilgisayari_kapat.wav
│   └── text/                   # sample_phrases.json (izinli, reddedilen, near-miss ve TR normalizasyon seti)
├── docs/                       # Haftalık modül doğrulama kayıtları ve test kanıt tabloları
│   ├── audio/                  # week1.md, week2.md, ...
│   ├── recognition/            # week1.md, week2.md, ...
│   └── interaction/            # week1.md, week2.md, ...
└── tests/
    └── integration/            # Sözleşme uyumluluğu, 10 bilinmeyen cümle reddi ve AST güvenlik taraması
```

| Modül Alanı | Sorumlu | GitHub Kullanıcısı | Kapsam |
|---|---|---|---|
| `contracts/`, `core/`, `app.py`, `fixtures/`, `tests/` | Proje Lideri | `@frkn-mt-tpkr` | Veri sözleşmeleri (`v1.1.0`), canlı iş parçacığı koordinasyonu, entegrasyon ve güvenlik kapıları |
| `audio/`, `docs/audio/` | K1 — Ses ve Mikrofon | `@TheletterM16` | Cihaz yönetimi, 16 kHz mono PCM akış, sınırlı kuyruk, gürültü/VAD işleme ve cihaz hata kurtarma |
| `recognition/`, `docs/recognition/` | K2 — Konuşma Tanıma | `@omerkonacoglu` | Vosk Türkçe model yönetimi, canlı kısmi/nihai çözümleme, Türkçe normalizasyon (`İ/ı`) ve güven/gecikme metrikleri |
| `commands/`, `ui/`, `assets/ui/`, `docs/interaction/` | K3 — Komut ve Arayüz | `@iremsutavuz26` | Tkinter masaüstü ekranı, allowlist eşleme, onay/iptal diyaloğu, güvenli yürütme ve işlem günlüğü |

---

## 5. Kurulum ve Çalıştırma

### 5.1. Depoyu Klonlama ve Sanal Ortam Kurulumu

```bash
git clone https://github.com/frkn-mt-tpkr/offline-voice-commands-tr.git
cd offline-voice-commands-tr
```

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
> *Not:* PowerShell üzerinde betik çalıştırma kısıtlaması (`ExecutionPolicy`) uyarısı alırsanız `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser` komutunu çalıştırdıktan sonra sanal ortamı etkinleştirebilirsiniz.

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 5.2. Çevrimdışı Türkçe Dil Modelinin Kurulumu (Vosk)
Dil modeli dosyaları boyutu nedeniyle Git deposunda tutulmaz (`.gitignore` kapsamındadır).

1. [Vosk Models](https://alphacephei.com/vosk/models) sayfasından **[`vosk-model-small-tr-0.3.zip`](https://alphacephei.com/vosk/models/vosk-model-small-tr-0.3.zip)** (~35 MB, Apache 2.0) arşivini indirin.
2. Proje kök dizininde `models/` klasörü oluşturup arşivi iç içe çift klasör oluşmayacak şekilde çıkarın:
   ```text
   offline-voice-commands-tr/
   └── models/
       └── vosk-model-small-tr-0.3/
           ├── am/
           ├── conf/
           ├── graph/
           └── ivector/
   ```
3. Özel bir model konumu veya eşik değeri kullanmak isterseniz `config.example.json` dosyasını `config.local.json` olarak kopyalayıp `"model_path"` alanını düzenleyebilir veya `VOSK_MODEL_PATH` ortam değişkenini tanımlayabilirsiniz.

### 5.3. Uygulamayı ve Testleri Çalıştırma

```bash
# Gerçek mikrofon ve çevrimdışı Vosk modeliyle masaüstü arayüzünü başlatma:
python app.py

# Mikrofon veya model olmadan sahte sağlayıcılarla (Fake Providers) arayüzü başlatma:
python app.py --fake

# Arayüz açmadan sözleşme ve başlangıç doğrulamasını çalıştırma:
python app.py --check

# Entegrasyon, allowlist ve AST güvenlik taraması testlerini çalıştırma:
python -m unittest discover -s tests/integration -p "test_*.py" -v
```

---

## 6. Geliştirme ve Dal (Branch) İş Akışı

Projede `main` dalı yalnızca tüm testlerden ve manuel doğrulamadan geçmiş kararlı sürümleri barındırır. Haftalık geliştirmeler ilgili `week/X` entegrasyon dalında birleştirilir:

1. Yeni bir görev (Issue) için güncel `main` dalından kişisel görev dalı açılır:
   ```bash
   git switch main
   git pull origin main
   git switch -c e1/issue-N-gorev-adi
   ```
2. Yalnızca görev kapsamındaki izinli klasörlerde geliştirme yapılır; birim testleri ve gerçek manuel doğrulama tamamlanarak ilgili `docs/.../weekX.md` raporuna işlenir.
3. Değişiklikler ilgili haftanın entegrasyon dalına (`base: week/1`, `week/2`, `week/3` vb.) Pull Request olarak açılır.
4. Her Pull Request, GitHub Actions üzerindeki **PR Ownership & Security Guard** ([`.github/workflows/pr_guard.yml`](.github/workflows/pr_guard.yml)) tarafından klasör sahipliği, hedef dal, yasaklı sistem/ağ çağrıları ve ham ses gizliliği kuralları açısından otomatik olarak denetlenir.
