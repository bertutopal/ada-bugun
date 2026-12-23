# Ada Bugün (çalışma adı)

## Bilgisayarında dene
Python 3.10+ gerekir, ek paket gerekmez. Windows'ta önce: `pip install tzdata`

    python build.py
    python -m unittest discover -s tests

Sonra `public/index.html` dosyasını aç. Sabah bülteni: `public/bulten.txt` (WhatsApp'a yapıştır).

İlk çalıştırmada her kaynağın yanında OK ya da HATA yazar. RSS adresi bulunamayan kaynak için
adresi `config.json` içindeki `feed` alanına yaz. RSS'i olmayan kaynaktan izin ve besleme iste.

## İnternete koy (GitHub Pages)
1. GitHub'da herkese açık bir depo aç ve bu klasörün tamamını (`.github` dahil) yükle.
2. Settings > Pages > Source: **GitHub Actions**.
3. Actions sekmesinden "Siteyi güncelle"yi çalıştır. Sonra yaklaşık 5 dakikada bir kendisi yenilenir
   (her güncelleme bir sonrakini başlatır, zamanlayıcı yedektir). Durdurmak için: Actions > Siteyi güncelle > ... > Disable workflow.

## RSS'i olmayan kaynaklar
- `haber_deseni` yazılı kaynaklarda (Kıbrıs Postası, Haber Kıbrıs, TAK) program ana sayfadaki haber bağlantılarını bulur ve yalnız
  yeni haberleri birer saniye arayla açar. Site tasarımı değişirse HATA yazar.
- **BRT** açık, ama brtk.net programa izin verene kadar "erişimine izin vermiyor (403)" yazar. BRT'nin teknik
  ekibinden şunlardan birini iste:
  1. Bir RSS adresi (`config.json` içinde BRT'nin `feed` alanına yaz), veya
  2. Cloudflare'de `X-AdaBugun-Key` başlığında gizli bir anahtar taşıyan isteklere izin. Anahtarı GitHub'da
     Settings > Secrets and variables > Actions altında `BRT_ANAHTAR` adıyla kaydet, koda yazma.
     (Program her seferinde farklı IP'den çalıştığı için IP ile izin vermek uygun değil.)

## Elle duyuru (nöbetçi eczane, sınır kapısı vb.)
`duyurular.json`:

    [{"metin": "Duyuru metni", "bitis": "2026-12-24"}]

## Döviz bandı ve nöbetçi eczaneler
Üst banttaki döviz kurları (gişe) Sun Döviz'den, menüdeki nöbetçi eczaneler kteb.org'dan alınır; adresler `config.json` içinde `bant` altındadır.
Birini kapatmak için adresini `""` yap. Eczane listesi bugüne ait değilse gösterilmez.

## Ayarlar
- `ozet_goster`: haber sayfalarında kaynağın RSS özetini gösterir (`false` yaparsan yalnız başlık ve bağlantı kalır).
- `resim_goster`: haber fotoğraflarını gösterir (`false` yaparsan hiç gösterilmez). Fotoğraflar kopyalanmaz, kaynağın
  sitesinden yüklenir. RSS'te fotoğraf yoksa haber sayfası bir kez açılıp paylaşım görseli alınır.
- `ozet_uzunlugu`: özet en fazla kaç karakter olsun.
- `saat_penceresi`: haberler ve sayfaları kaç saat sitede kalsın.
- `benzerlik_esigi`: yanlış haberler birleşiyorsa yükselt, aynı haber ayrı kalıyorsa düşür.

## Yayından önce
Kaynaklardan yazılı izin iste, gizlilik ve iletişim sayfası ekle, KKTC'de bir avukata danış.
