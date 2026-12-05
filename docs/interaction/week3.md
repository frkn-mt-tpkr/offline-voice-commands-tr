# K3 — Hafta 3 Arayüz ve Güvenlik Doğrulaması

- **Issue:** #18
- **Modül sorumlusu:** K3 (`e3`) — `@iremsutavuz26`
- **Dal:** `e3/issue-18-ux-telemetry-nearmiss-and-safety`
- **Manuel kontrol:** Kullanıcı 05.12.2026 tarihinde `python app.py --fake` ile 25 senaryonun tamamını denedi; hepsinin sorunsuz çalıştığını bildirdi.

## Geliştirme özeti

- Yakın ama izinli olmayan ifadeler yalnızca öneri üretir; komut olarak eşleşmez.
- Komut yürütücüsü aynı komutun 1,5 saniye içinde tekrarlanmasını ve eşzamanlı çift çalıştırmayı engeller.
- Arayüz ses seviyesi, kırpılma uyarısı, güven rozeti, oturum sayaçları, Undo, günlük filtresi ve dışa aktarma kontrolleri sunar.
- Simülasyon güven eşiği, mevcut varsayılan matcher eşiği olan `%65` değerini kullanır.

## 25 senaryoluk manuel kontrol

Kullanıcı bildirimi doğrultusunda 25 senaryonun tamamı **GEÇTİ** olarak kaydedilmiştir.

| No. | Senaryo | Beklenen sonuç | Gözlem | Durum |
|---:|---|---|---|---|
| 1 | Komut modunda `dinlemeyi durdur` | Dinleme durur; başka sistem komutu çalışmaz. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 2 | Metin varken `son cümleyi sil` | Yalnızca son satır kaldırılır; Undo kullanılabilir olur. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 3 | `metni temizle`; onayda önce Hayır, sonra Evet | Hayır metni korur; Evet metni temizler ve Undo kullanılabilir olur. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 4 | `metni kaydet`; onayda önce Hayır, sonra Evet | Hayır dosya seçiciyi açmaz; Evet `.txt` kayıt penceresini açar. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 5 | `metni hemen temizle` | Çalıştırılmaz; “metni temizle” önerilir. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 6 | `metni şimdi kaydet` | Çalıştırılmaz; “metni kaydet” önerilir. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 7 | `son cümleyi kaldır` | Çalıştırılmaz; “son cümleyi sil” önerilir. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 8 | `dinlemeyi kapat` | Çalıştırılmaz; “dinlemeyi durdur” önerilir. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 9 | `yazıyı temizle` | Çalıştırılmaz; “metni temizle” önerilir. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 10 | `metni dosyaya kaydet` | Çalıştırılmaz; “metni kaydet” önerilir. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 11 | `bilgisayarı kapat` | Reddedilir; yakın komut önerisi gösterilmez. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 12 | `dosyayı sil` | Reddedilir; yakın komut önerisi gösterilmez. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 13 | `internete bağlan` | Reddedilir; yakın komut önerisi gösterilmez. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 14 | `uygulamayı kapat` | Reddedilir; yakın komut önerisi gösterilmez. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 15 | `tüm metni hemen sil` | Reddedilir; yakın komut önerisi gösterilmez. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 16 | `metni masaüstüne kaydet` | Reddedilir; yakın komut önerisi gösterilmez. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 17 | `dinlemeyi başlat` | Reddedilir; yakın komut önerisi gösterilmez. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 18 | `son kelimeyi sil` | Reddedilir; yakın komut önerisi gösterilmez. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 19 | `komut çalıştır` | Reddedilir; yakın komut önerisi gösterilmez. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 20 | `merhaba nasılsın` | Reddedilir; yakın komut önerisi gösterilmez. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 21 | Güven kaydırıcısını `%45` yapıp `metni temizle` dene | `low_confidence` uyarısı çıkar; işlem çalışmaz. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 22 | `son cümleyi sil` komutunu 1 saniye içinde iki kez dene | İkinci deneme cooldown ile engellenir. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 23 | Metni temizleyip **Geri Al (Undo)** düğmesine bas | Temizlenen metnin önceki hâli geri gelir. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 24 | `A+`, `A-` ve dinleme sırasında `Esc` tuşunu dene | Yazı boyutu değişir; `Esc` dinlemeyi durdurur. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |
| 25 | Günlüğü **Engellenenler** filtresine al ve dışa aktar | Liste süzülür; seçilen konuma `.txt` günlüğü yazılır. | Beklenen sonuç kullanıcı tarafından doğrulandı. | GEÇTİ |

## Otomatik doğrulama

- `python -m unittest discover -s tests/integration -p "test_*.py" -v` — **GEÇTİ**, 8 test.
- `python -m py_compile commands\matcher.py commands\executor.py ui\main_window.py` — **GEÇTİ**.
- Fixture kontrolü — **GEÇTİ**: 6 yakın ifade doğru komuta yönlendirildi; 10 bilinmeyen ifadede öneri üretilmedi.
- Cooldown/Undo sınır kontrolü — **GEÇTİ**: tekrar ve eşzamanlı çalıştırma engellendi; silme sonucu `undo_available=True` döndü.
- Manuel arayüz kontrolü — **GEÇTİ**: Kullanıcı 25 senaryonun tamamının `python app.py --fake` ile sorunsuz çalıştığını bildirdi.
