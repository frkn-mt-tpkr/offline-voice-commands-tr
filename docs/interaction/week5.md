# K3 — Hafta 5 UI Hata Düzeltmeleri ve Doğrulama

## Yapılan düzeltmeler

- Dikte modunda `LOW_CONFIDENCE` sonucu metni ekler; komut engeli bildirimi, engellenen sayacı ve engellenenler günlüğü oluşturmaz.
- Komut modundaki düşük güven reddinde, ortalama güven skorundan düşükse en zayıf kelime skoru rozette gösterilir.
- `LOW_CONFIDENCE` ve `UNKNOWN_COMMAND` uyarıları mikrofonun mevcut durumunu korur. Donanım ve model hataları `ERROR` durumuna geçmeye devam eder.
- `IDLE` durumunda ses seviyesi `Ses: %0` olarak, kırpılma uyarısı temizlenmiş olarak ve kısmi metin `Kısmi metin: —` olarak sıfırlanır.
- Başlangıç pencere boyutu `960x660`, minimum boyut `860x560` olarak ayarlanmıştır. Canlı güven rozeti, simülasyon kaydıracı etiketini değiştirmez.

## Otomatik doğrulama

- `.\.venv\Scripts\python.exe -m py_compile ui\main_window.py` — başarılı.
- `.\.venv\Scripts\python.exe -m unittest discover -s tests/integration -p "test_*.py" -v` — başarılı; 8 test geçti.
- `git diff --check` — başarılı.
- Geçici, yalıtılmış UI metot kontrolleri — başarılı: dikte LOW_CONFIDENCE akışı, kelime skoru rozeti, etiket bağımsızlığı, uyarının mikrofon durumunu koruması ve IDLE sıfırlamaları.

## Manuel uygulama kontrolü

Kullanıcı canlı testi `py app.py` ile 2026-12-19 tarihinde tamamladığını ve aşağıdaki dört hatanın tamamının çözüldüğünü doğruladı:

1. Pencere düzeninde güven rozeti ve günlük dışa aktarma düğmesi kesilmeden görünüyor.
2. Dinleme durunca ses seviyesi ve kısmi metin sıfırlanıyor, kırpılma uyarısı temizleniyor.
3. Dikte modundaki düşük güven sonucu normal metin olarak yazılıyor; engellenen sayaç ve günlük artmıyor.
4. Komut modundaki düşük güven reddi en zayıf kelime skorunu gösteriyor ve mikrofon durumu korunuyor; canlı rozet simülasyon kaydıracı etiketini değiştirmiyor.

Sonuç, kullanıcının bildirdiği canlı QA doğrulamasıdır; ekran görüntüsü bu rapora eklenmedi.
