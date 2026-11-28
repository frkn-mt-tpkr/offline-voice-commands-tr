# K3 — Hafta 2 Teknik ve Manuel Doğrulama Notu (`docs/interaction/week2.md`)

- **Modül Sorumlusu:** K3 (`e3`) — `@iremsutavuz26`
- **Görev:** Hafta 2 — güvenli komut yürütme ve arayüz durumları
- **Örnek belge:** [week1.md](./week1.md)

---

## 1. Uygulama Özeti

- **Metin ayrımı:** Kısmi konuşma italik ve geçici bir etikette; nihai metin ayrı bir kalıcı metin alanında gösterilir.
- **Durum bilgisi:** Dikte/Komut modu ile mikrofon durumu belirgin etiketlerdir. Mikrofon bulunamaması, izin hatası, cihaz bağlantısının kesilmesi, model eksikliği, düşük güven ve anlaşılamayan komut için Türkçe mesajlar desteklenir.
- **Komut modu güvenliği:** Komut modu kapalıyken test ifadesi yalnızca nihai metne eklenir; komut yürütülmez.
- **Yürütme güvenliği:** Eşleşen komutlar yalnızca izinli Python eylemlerine gider. `low_confidence`, `unknown_command`, hatalı komut kimliği ve izinli ifadeyle eşleşmeyen niyetler yürütülmez.
- **Kritik işlemler:** `metni temizle` ve `metni kaydet` için önce onay istenir. Onay verilmezse executor sonucu `cancelled=True` olur. Kaydetme onayından sonra dosya seçici açılır; dosya seçimi iptal edilirse dosya oluşturulmaz.
- **Kaydetme:** Kullanıcının seçtiği konuma UTF-8 kodlamalı `.txt` dosyası yazılır.

---

## 2. Güvenli Komut Doğrulama Tablosu

| Test | Beklenen sonuç | Gözlenen sonuç | Durum |
|---|---|---|---|
| Komut modu kapalıyken `"dinlemeyi durdur"` | Metin dikte alanına eklenir; mikrofon durdurma eylemi çağrılmaz | İfade metne eklendi, dinleme durmadı | `[GEÇTİ]` |
| Komut modu açıkken `"dinlemeyi durdur"` | Yalnızca mikrofon durdurma eylemi çalışır | Dinleme durduruldu | `[GEÇTİ]` |
| Komut modu açıkken `"son cümleyi sil"` | Nihai metindeki son satır silinir | Son satır silindi | `[GEÇTİ]` |
| `"metni temizle"` ve onayda **Evet** | Nihai metin temizlenir | Onaydan sonra metin temizlendi | `[GEÇTİ]` |
| `"metni temizle"` ve onayda **Hayır** | Metin değişmez; sonuç `cancelled=True` olur | İşlem iptal edildi; metin korundu | `[GEÇTİ]` |
| `"metni kaydet"` ve onayda **Evet** | Dosya seçici açılır ve seçilen konuma `.txt` kaydedilir | Dosya seçiciyle `.txt` dosyası kaydedildi | `[GEÇTİ]` |
| `"metni kaydet"` ve onayda **Hayır** | Dosya seçici açılmaz; dosya oluşmaz; sonuç `cancelled=True` olur | İşlem iptal edildi; dosya seçici açılmadı ve dosya oluşmadı | `[GEÇTİ]` |
| Kaydetme penceresinde **İptal** | Dosya oluşmaz | Kaydetme iptal edildi; dosya oluşmadı | `[GEÇTİ]` |
| Düşük güven veya izinli olmayan ifade | Komut yürütülmez; anlaşılır uyarı gösterilir | Komut çalıştırılmadı; uyarı gösterildi | `[GEÇTİ]` |

Tüm senaryolar kullanıcı tarafından **28.11.2026** tarihinde bilgisayarında manuel olarak doğrulandı.

---

## 3. Arayüz Hata ve Durum Mesajları

| Durum | Kullanıcıya gösterilen mesaj |
|---|---|
| Mikrofon bulunamadı | Mikrofon bulunamadı. Bağlı bir giriş cihazı seçin. |
| Mikrofon izni verilmedi | Mikrofon izni verilmedi. Uygulama izinlerini kontrol edin. |
| Mikrofon bağlantısı kesildi | Mikrofon bağlantısı kesildi. Cihazı yeniden bağlayıp deneyin. |
| Model eksik | Türkçe konuşma modeli bulunamadı. Model kurulumunu kontrol edin. |
| Düşük güven | Söylenen ifade net anlaşılamadı; komut çalıştırılmadı. |
| Anlaşılamadı | Anlaşılamadı: Bu ifade izinli komutlardan biri değil. |

---

## 4. Doğrulama Kanıtı

- `python -m unittest discover -s tests/integration -p "test_*.py" -v` — **GEÇTİ**, 8 test.
- `python -m py_compile commands\matcher.py commands\executor.py ui\main_window.py` — **GEÇTİ**.
- Allowlist smoke kontrolü — **GEÇTİ**: dört komut, komut modu kapalıyken engelleme, onaysız kritik komut iptali, düşük/NaN güven ve `low_confidence` / `unknown_command` niyetlerinin engellenmesi.
- `git diff --check` — **GEÇTİ**.
- Arayüz ve onay akışının manuel kontrolü: **GEÇTİ** — kullanıcı tüm Hafta 2 senaryolarını doğruladığını bildirdi (28.11.2026).
