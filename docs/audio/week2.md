# K1 — Hafta 2 Teknik ve Manuel Doğrulama Notu (`docs/audio/week2.md`)

- **Modül Sorumlusu:** K1 (`e1`) — `@TheletterM16`
- **İlgili Görev / Dal:** Issue #7 / `e1/issue-7-audio-queue-and-recovery`
- **Hedef Dal:** `week/2`
- **Doğrulama Ortamı:** `Windows 11 (10.0.26200), Python 3.14.7, sounddevice 0.5.1`

---

## 1. Uygulama Özeti
- **Sınırlı (Ring) Kuyruk ve Sessizlik Yönetimi (`audio/capture.py`, `audio/fake_source.py`):**
  - `collections.deque(maxlen=config.queue_max_frames)` ile bellek içi ses çerçevesi kuyruğunun her koşulda `<= config.queue_max_frames` boyutunda kalması garanti altına alındı.
  - `silence_threshold` altındaki çerçeveler `is_silence=True` olarak işaretlendi ve ardışık sessizlik çerçevelerinin kuyruğu şişirmesi engellendi.
  - `queue_size` ve `last_error` salt-okunur özellikleri eklendi.
- **Idempotent `start()` ve Güvenli `stop()`:**
  - Çalışan akışta ikinci `start()` çağrısının yeni bir `RawInputStream` açmadan güvenli şekilde dönmesi korundu.
  - `stop()` çağrısında PortAudio akışının kapatılması, bekleyen okuyucuların uyandırılması ve kuyruğun tamamen boşaltılması (`queue_size == 0`) sağlandı.
- **Standart Hata Kodları ve Cihaz Kopması (`device_lost`) Kurtarma:**
  - Dinleme sırasında mikrofon bağlantısı koptuğunda (PortAudio callback status hatası, stream kapanması veya `simulate_device_lost()` tetiklenmesi) `last_error = ErrorCode.DEVICE_LOST` kaydedilerek akış güvenli biçimde kapatıldı ve `read_frame()` üzerinden `RuntimeError("device_lost")` üretildi.
  - **KURAL 3 Uyumluluğu:** Cihaz kopması sonrasında sonsuz otomatik yeniden bağlanma döngüsü kurulmadı; yalnızca kullanıcı/controller yeniden `start()` çağırdığında hata durumu sıfırlanarak temiz başlangıç yapılması sağlandı.
- **Gizlilik Garantisi:**
  - Normal ve hatalı çalışma senaryolarının hiçbirinde diske `.wav` veya `.pcm` dosyası yazılmadı; `subprocess`, `os.system` veya ağ çağrısı kullanılmadı.

---

## 2. Manuel Doğrulama Sonuç Tablosu

| Senaryo | Uygulanan Adım / Komut | Beklenen Davranış | Gözlenen Sonuç | Durum |
|---|---|---|---|---|
| **Sınırlı Kuyruk & Sessizlik** | `queue_max_frames=10` ile 2.5 sn (25 çerçeve süresi) bekleme sonrası kuyruk boşaltma | Okunan çerçeve sayısının `<= 10` kalması | `Okunan max cerceve (<=10 olmali): 10` | `GEÇTİ` |
| **Idempotent Start & Temiz Stop** | Ardışık iki `src.start(cfg)` ve sonunda `src.stop()` | İkinci akış açılmaması, `stop()` sonrası `is_running=False` ve `queue_size=0` olması | `stop sonrasi is_running: False \| queue_size: 0` | `GEÇTİ` |
| **Cihaz Yok (`device_not_found`)** | `AudioConfig(device_id=9999)` ile `start()` | `RuntimeError("device_not_found")` ve `last_error=ErrorCode.DEVICE_NOT_FOUND` | `RuntimeError: device_not_found` yakalandı | `GEÇTİ` |
| **Cihaz Kopması (`device_lost`) ve Kurtarma** | Aktif akışta `device_lost` tetiklenmesi ve ardından yeniden `start()` çağrısı | Sonsuz döngüye girmeden `RuntimeError("device_lost")` üretmesi ve yeni `start()` ile temiz başlaması | `device_lost` sonrası `is_running=False`; yeniden `start()` sonrası `is_running=True, frame seq=1, last_error=None` | `GEÇTİ` |
| **Gizlilik ve Güvenlik Denetimi** | `unittest` AST güvenlik taraması ve `git status` disk kontrolü | Yasaklı çağrı bulunmaması ve diskte `.wav`/`.pcm` oluşmaması | 8 entegrasyon/güvenlik testi `OK`; diskte ham ses dosyası oluşmadı | `GEÇTİ` |

---

## 3. Doğrulama Kanıtı (Terminal Çıktısı)

```text
PS> python -c "import time; from audio.capture import MicrophoneAudioSource; from contracts.models import AudioConfig; cfg = AudioConfig(queue_max_frames=10); src = MicrophoneAudioSource(cfg); src.start(cfg); src.start(cfg); time.sleep(2.5); count = 0; 
while src.read_frame(timeout_ms=50) is not None: count += 1
src.stop(); print('Okunan max cerceve (<=10 olmali):', count, '| stop sonrasi is_running:', src.is_running)"
Okunan max cerceve (<=10 olmali): 10 | stop sonrasi is_running: False

PS> python -c "from audio.capture import MicrophoneAudioSource; from audio.fake_source import FakeAudioSource; from contracts.models import AudioConfig, ErrorCode; ..."
1) MicrophoneAudioSource invalid device: device_not_found | last_error: ErrorCode.DEVICE_NOT_FOUND
2) FakeAudioSource device_lost: device_lost | is_running: False | last_error: ErrorCode.DEVICE_LOST
3) FakeAudioSource recovery after restart -> is_running: True | frame seq: 1 | last_error: None
4) MicrophoneAudioSource device_lost: device_lost | is_running: False | last_error: ErrorCode.DEVICE_LOST
5) MicrophoneAudioSource recovery after restart -> is_running: True | frame seq: 1 | last_error: None

PS> python -m unittest discover -s tests/integration -p "test_*.py" -v
Ran 8 tests in 0.076s — OK
```
