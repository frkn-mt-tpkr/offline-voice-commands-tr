# K3 — Hafta 4 Kullanıcı Rehberi ve Demo

## Kullanıcı Rehberi

1. Uygulamayı açın; mikrofonun hazır olduğunu ve **Dikte** modunun seçili olduğunu görün.
2. **Dinlemeyi Başlat** düğmesine basıp konuşun. Tanınan nihai metin metin alanına eklenir.
3. Sesli komut kullanmak için **Komut Modu**nu açın. Yalnızca aşağıdaki dört ifade komut olarak kabul edilir:

   | İfade | Sonuç | Onay |
   |---|---|---|
   | `dinlemeyi durdur` | Mikrofon dinlemesini durdurur. | Gerekmez |
   | `son cümleyi sil` | Son nihai cümleyi kaldırır. | Gerekmez |
   | `metni temizle` | Metin alanının tamamını temizler. | Gerekir |
   | `metni kaydet` | Metni seçtiğiniz konuma `.txt` olarak kaydeder. | Gerekir |

4. Onay isteyen komutlarda işlemi tamamlamak için onay penceresinde **Evet** seçin; **Hayır** işlemi iptal eder. Son metin değişiklikleri **Geri Al (Undo)** düğmesiyle geri alınabilir.
5. `Enter` test ifadesini dener, `Esc` dinlemeyi durdurur; **A+ / A-** nihai metnin yazı boyutunu değiştirir. Daha fazla bilgi için **Yardım / Gizlilik** düğmesini açın.
6. Oturum günlüğünü **Tümü**, **Çalışanlar** veya **Engellenenler** filtresiyle görüntüleyin. Dışa aktarma düğmesiyle günlüğü `.txt` dosyasına kaydedebilirsiniz.

## Gizlilik Metni

Uygulama tamamen çevrimdışı çalışır. Mikrofondan alınan ham ses diske kaydedilmez ve işletim sistemine komut gönderilmez. Komutlar yalnızca uygulamanın izinli listesindeki dört ifadeyle eşleştiğinde uygulama içinde yürütülür; metni temizleme ve kaydetme işlemleri ayrıca onay ister.

Konuşma metni oturum sırasında ekranda gösterilir. Metin, yalnızca kullanıcı **metni kaydet** komutunu onaylayıp bir dosya konumu seçtiğinde; günlük ise kullanıcı dışa aktarma işlemini başlatıp konum seçtiğinde dosyaya yazılır.

## 2 Dakikalık Demo Senaryosu

| Zaman | Adım | Ekranda yapılacaklar ve anlatım |
|---|---|---|
| 0:00–0:20 | **1. Açılış ve Dikte modu** | Uygulamayı `python app.py --fake` ile açın. Dikte modunun seçili olduğunu gösterin; örnek bir cümle girip **Komutu Dene** düğmesine basın. İfadenin komut olarak değil, metin olarak eklendiğini belirtin. |
| 0:20–0:40 | **2. Komut modu ve onaysız komut** | **Komut Modu**nu açıp `son cümleyi sil` ifadesini deneyin. Son cümlenin onay penceresi olmadan silindiğini gösterin. |
| 0:40–1:10 | **3. Kritik komutta iptal, onay ve Undo** | Metin varken `metni temizle` deyin. Önce **Hayır** seçerek iptalin metni koruduğunu; yeniden deneyip **Evet** seçerek metnin temizlendiğini gösterin. **Geri Al (Undo)** ile metni geri getirin. |
| 1:10–1:35 | **4. Yakın ifade uyarısı ve tehlikeli komut reddi** | `metni hemen temizle` ifadesinin komut olarak çalışmadığını ve yalnızca yakın ifade önerisi verdiğini gösterin. Ardından `bilgisayarı kapat` deyin; izinsiz tehlikeli ifadenin reddedildiğini belirtin. |
| 1:35–2:00 | **5. Gizlilik ve filtrelenmiş günlük** | **Yardım / Gizlilik** penceresinde çevrimdışı çalışma ve ham sesin diske kaydedilmediği bilgisini gösterin. Günlük filtresini **Engellenenler** yapıp reddedilen denemeleri göstererek demoyu bitirin. |
