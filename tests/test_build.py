import sys, tempfile, unittest
from datetime import datetime, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
import build

SIMDI = datetime(2026, 12, 23, 13, 0, tzinfo=build.TZ)
def h(baslik, kaynak, n=1):
    return {"baslik": baslik, "kaynak": kaynak, "link": f"https://ornek.test/{kaynak}/{len(baslik)}/{n}",
            "zaman": SIMDI - timedelta(hours=n), "ozet": ""}

class Test(unittest.TestCase):
    def test_gruplama(self):
        g = build.grupla([h("Tüp gaza 50 TL indirim", "A"), h("10 kilogramlık tüp gaza 50 TL indirim", "B"),
                          h("Lefkoşa'da trafik kazası", "C")], 0.4)
        self.assertEqual(sorted(len(x["haberler"]) for x in g), [1, 2])

    def test_bolge_ve_uyari(self):
        self.assertEqual(build.bolgeleri_bul("LAPTA'DA elektrik"), ["Girne"])
        self.assertEqual(build.bolgeleri_bul("İSKELE Belediyesi"), ["İskele"])
        self.assertEqual(build.uyari_turu("Lapta'da elektrik kesintisi"), "Elektrik")
        self.assertIsNone(build.uyari_turu("Konser ertelendi"))

    def test_rss_ve_atom(self):
        rss = "<rss><channel><item><title>A &amp;amp; B</title><link>https://x.test/1</link><pubDate>Wed, 23 Dec 2026 10:00:00 +0200</pubDate></item><item><title>kötü</title><link>javascript:alert(1)</link><pubDate>Wed, 23 Dec 2026 10:00:00 +0200</pubDate></item></channel></rss>"
        self.assertEqual([x["baslik"] for x in build.oku(rss, "X")], ["A & B"])
        atom = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>C</title><link href="https://x.test/2"/><updated>2026-12-23T10:00:00Z</updated></entry></feed>'
        self.assertEqual(len(build.oku(atom, "Y")), 1)

    def test_cikti_guvenli(self):
        cfg = {"site_adi": "T", "slogan": "s", "ozet_goster": True, "ozet_uzunlugu": 280, "saat_penceresi": 48, "benzerlik_esigi": 0.4}
        with tempfile.TemporaryDirectory() as d:
            build.uret(cfg, [h("<script>x</script> haberi", "A"), h("Eski haber", "B", 100)], [], Path(d), SIMDI)
            s = (Path(d) / "index.html").read_text("utf-8")
            self.assertNotIn("<script>x", s)
            self.assertNotIn("Eski haber", s)
            self.assertIn("haberi", (Path(d) / "bulten.txt").read_text("utf-8"))

    def test_kaynak_kategorileri(self):
        cfg = {"site_adi": "T", "slogan": "s", "kaynaklar": [{"ad": "B"}, {"ad": "Boş"}, {"ad": "A"}]}
        g = build.grupla([h("Tüp gaza 50 TL indirim", "A", 3), h("10 kilogramlık tüp gaza 50 TL indirim", "B", 2),
                          h("Lefkoşa'da trafik kazası", "A", 1)], 0.4)
        k = build.kaynaklara_ayir(cfg, g)
        self.assertEqual(list(k), ["B", "A"])
        self.assertEqual([x["baslik"] for x, _ in k["A"]], ["Lefkoşa'da trafik kazası", "Tüp gaza 50 TL indirim"])
        s = build.sayfa(cfg, g, [], SIMDI)
        self.assertIn('<button data-f="A">A <small>2</small></button>', s)
        self.assertNotIn('data-f="Girne"', s)

class Bant(unittest.TestCase):
    ECZ = ('<div class="x">\n G&#220;ZELYURT BÖLGESİ\n</div><article><h1>IŞIL <b></b>\n ECZANESİ<td>{gun} (Çarşamba)</td><td>08:00 - 00:00</td>'
           '<a href="tel:(0392) 714 20 00">\n(0392) 714 20 00</a><a href="tel:"> </a><td>Lala <Sok. No: 1</td>'
           '<a href="/PharmacyDetail.aspx?lang=tr&pdp=62">KONUM VE DETAYLI BİLGİ</a></h1></article>').replace("<b></b>\n", "").replace("Lala <Sok", "Lala Sok")
    DOVIZ = '{"exra":{"update_time":"2026-12-23 11:15:12"},"gise":{"kur":{"usd_alis":"51.38","usd_satis":"51.65","eur_alis":"54.90","eur_satis":"55.25","gbp_alis":"65.65","gbp_satis":"66.00"}}}'

    def test_eczane(self):
        e = build.eczane_oku(self.ECZ.replace("{gun}", "23.12.2026"), "https://kteb.org/dp/", SIMDI)
        self.assertEqual(e["liste"], [{"bolge": "Güzelyurt", "ad": "Işıl Eczanesi", "saat": "08:00 - 00:00", "tel": ["(0392) 714 20 00"],
                                       "adres": "Lala Sok. No: 1", "konum": "https://kteb.org/PharmacyDetail.aspx?lang=tr&pdp=62"}])
        with self.assertRaises(ValueError):  # dünkü liste kabul edilmez
            build.eczane_oku(self.ECZ.replace("{gun}", "22.12.2026"), "https://kteb.org/dp/", SIMDI)
        with self.assertRaises(ValueError):
            build.eczane_oku("<p>bakım</p>", "https://kteb.org/dp/", SIMDI)

    def test_doviz(self):
        self.assertEqual(build.doviz_oku(self.DOVIZ, "", SIMDI)["kur"]["USD"], [51.38, 51.65])
        with self.assertRaises(ValueError):
            build.doviz_oku(self.DOVIZ.replace("51.38", "0"), "", SIMDI)

    def test_kaynak_bozulursa_son_kayit(self):
        from unittest import mock
        cfg = {"bant": {"eczane": "https://e.test/", "doviz": "https://d.test/"}}
        sayfa = {"https://e.test/": self.ECZ.replace("{gun}", "23.12.2026").encode(), "https://d.test/": self.DOVIZ.encode()}
        with tempfile.TemporaryDirectory() as d:
            dosya = Path(d) / "veri" / "bant.json"
            with mock.patch.object(build, "indir", side_effect=sayfa.__getitem__):
                self.assertEqual(set(build.bant_topla(cfg, dosya, SIMDI)[0]), {"eczane", "doviz"})
            with mock.patch.object(build, "indir", side_effect=OSError("yok")):
                self.assertEqual(set(build.bant_topla(cfg, dosya, SIMDI)[0]), {"eczane", "doviz"})
                bant, durum = build.bant_topla(cfg, dosya, SIMDI + timedelta(days=1))
                self.assertEqual(set(bant), {"doviz"})  # ertesi gün eski eczane listesi gösterilmez
                self.assertTrue(all(x.startswith("HATA") for x in durum))
                self.assertEqual(build.bant_topla(cfg, dosya, SIMDI + timedelta(days=9))[0], {})
        self.assertEqual(build.bant_html({}), "")
        self.assertNotIn("<b>x", build.eczane_html({"eczane": {"gun": "2026-12-23", "liste": [{"bolge": "A", "ad": "<b>x", "saat": "1", "tel": [], "adres": "", "konum": "https://k.test/"}]}})[1])
        self.assertEqual(build.eczane_html({}), ("", ""))

class Resim(unittest.TestCase):
    def test_rss_resmi(self):
        def r(ic):
            return build.oku(f'<rss xmlns:media="http://search.yahoo.com/mrss/"><item><title>A</title><link>https://x.test/1</link><pubDate>Wed, 23 Dec 2026 10:00:00 +0200</pubDate>{ic}</item></rss>', "X")[0]["resim"]
        self.assertEqual(r('<enclosure url="http://x.test/a b.jpg" type="image/jpeg"/>'), "https://x.test/a%20b.jpg")
        self.assertEqual(r('<media:content url="https://x.test/m.webp"/>'), "https://x.test/m.webp")
        self.assertEqual(r('<description>&lt;p&gt;&lt;img width="1" src="/k.jpg"&gt;</description>'), "https://x.test/k.jpg")
        self.assertIsNone(r('<enclosure url="https://x.test/ses.mp3" type="audio/mpeg"/>'))
        self.assertIsNone(r('<enclosure url="javascript:alert(1)" type="image/png"/>'))

    def test_tak_resmi(self):
        import json
        k = next(x for x in json.loads((build.KOK / "config.json").read_text("utf-8"))["kaynaklar"] if x["ad"] == "TAK")
        m = '<img src="https://x.test/assets/images/logo.png"><img src="https://x.test/upload/news/1GRİP.jpg"\n class="img-fluid">'
        bos = build.HaberSayfasi()
        self.assertEqual(build.sayfa_resmi(bos, m, "https://x.test/1", k), "https://x.test/upload/news/1GR%C4%B0P.jpg")
        self.assertEqual(build.sayfa_resmi(bos, '<img src="/assets/images/logo.png">', "https://x.test/1", k), "")

    def test_havadis_resmi(self):
        import json
        k = next(x for x in json.loads((build.KOK / "config.json").read_text("utf-8"))["kaynaklar"] if x["ad"] == "Havadis")
        p = build.HaberSayfasi()
        m = '<img data-src="https://x.test/banner.png"><a class="post-image penci-x" href="https://x.test/f.jpg"><img></a>'
        self.assertEqual(build.sayfa_resmi(p, m, "https://x.test/1", k), "https://x.test/f.jpg")
        p.meta["og:image"] = "https://x.test/og.jpg"
        self.assertEqual(build.sayfa_resmi(p, "<p>x</p>", "https://x.test/1", k), "https://x.test/og.jpg")

    def test_tamamla_bir_kez_bakar(self):
        from unittest import mock
        a, b, c = h("Bir", "A"), h("İkiii", "A"), h("Üçüncü", "A"); c["resim"] = "https://x.test/var.jpg"
        sayfa = {a["link"]: b'<meta property="og:image" content="/f.jpg">', b["link"]: b"<p>yok</p>"}
        with mock.patch.object(build, "indir", side_effect=sayfa.__getitem__) as indir:
            for _ in range(2):
                build.resimleri_tamamla({"kaynaklar": [{"ad": "A"}]}, [a, b, c], bekle=0)
            self.assertEqual(indir.call_count, 2)
        self.assertEqual((a["resim"], b["resim"], c["resim"]), ("https://ornek.test/f.jpg", "", "https://x.test/var.jpg"))

    def test_arsiv_resmi_korur_ve_kapatilir(self):
        with tempfile.TemporaryDirectory() as d:
            dosya = Path(d) / "veri" / "a.json"
            build.arsivle([{**h("Haber", "A"), "resim": "https://x.test/f.jpg"}], dosya, SIMDI - timedelta(hours=48))
            k = build.arsivle([{**h("Haber", "A"), "resim": None}], dosya, SIMDI - timedelta(hours=48))
        self.assertEqual(k[0]["resim"], "https://x.test/f.jpg")
        self.assertIn("f.jpg", build.resim_html({}, k))
        self.assertNotIn("f.jpg", build.resim_html({"resim_goster": False}, k))

class Ozet(unittest.TestCase):
    def test_wordpress(self):
        self.assertEqual(build.ozet_temizle('<p>Koşu yarın &#8217;başlıyor...</p>\n<p>The post <a href="x">K</a> appeared first on <a href="y">H</a>.</p>', "K"), "Koşu yarın ’başlıyor…")

    def test_tablo_ve_baslik_tekrari(self):
        self.assertEqual(build.ozet_temizle('<table><tr><td><img alt="B"/></td><td><b><a>Başlık</a></b><br />Asıl özet.</td></tr></table>', "Başlık"), "Asıl özet.")

    def test_kisalt(self):
        self.assertEqual(build.kisalt("bir iki üç", 8), "bir iki…")

    def test_arsiv_ve_detay(self):
        cfg = {"site_adi": "T", "slogan": "s", "ozet_goster": True, "ozet_uzunlugu": 280, "saat_penceresi": 48, "benzerlik_esigi": 0.4}
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); sinir = SIMDI - timedelta(hours=48)
            a = h("Birinci haber", "A"); a["ozet"] = "<b>özet</b>"
            build.arsivle([a, h("Çok eski", "B", 90)], d / "veri" / "a.json", sinir)
            hepsi = build.arsivle([h("İkinci konu", "C")], d / "veri" / "a.json", sinir)
            self.assertEqual({x["baslik"] for x in hepsi}, {"Birinci haber", "İkinci konu"})
            build.uret(cfg, hepsi, [], d / "public", SIMDI)
            ana = (d / "public" / "index.html").read_text("utf-8")
            sayfalar = list((d / "public" / "haber").glob("*.html"))
            self.assertEqual(len(sayfalar), 2)
            for s in sayfalar:
                self.assertIn(f"haber/{s.name}", ana)
            self.assertTrue(any("&lt;b&gt;özet" in s.read_text("utf-8") for s in sayfalar))

class Site(unittest.TestCase):
    """Gerçek HTTP üzerinden: RSS'siz site okunur, engelleyen site HATA verir ama diğerlerini durdurmaz."""
    def setUp(self):
        import http.server, threading
        istek = self.istek = []
        makale = ('<html><head><meta property="og:title" content="Tüp gaza indirim"><meta property="og:description" content="Fiyat d&uuml;şt&uuml;.">'
                  '<script type="application/ld+json">{"datePublished": "2026-12-23T09:42:00+02:00"}</script></head></html>')
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                istek.append(self.path)
                govde = {"/": '<a href="/c1-X/n1-a">a</a><a href="/c1-X/n1-a">a</a><a href="/c1-X/n2-b">b</a><a href="/kunye">k</a><a href="https://baska.test/c1-X/n3-c">c</a>',
                         "/c1-X/n1-a": makale, "/c1-X/n2-b": makale}.get(self.path)
                self.send_response(403 if self.path == "/engelli" else 200 if govde else 404)
                self.end_headers()
                self.wfile.write((govde or "").encode())
            def log_message(self, *a): pass
        self.s = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.kok = f"http://127.0.0.1:{self.s.server_port}"

    def tearDown(self):
        self.s.shutdown(); self.s.server_close()

    def test_topla(self):
        cfg = {"kaynaklar": [{"ad": "Engelli", "site": self.kok, "feed": self.kok + "/engelli"},
                             {"ad": "Kapalı", "site": self.kok + "/kapali", "aktif": False},
                             {"ad": "P", "site": self.kok + "/", "haber_deseni": r"/c\d+-[^/]+/n\d+-"}]}
        haber, durum = build.topla(cfg, {self.kok + "/c1-X/n2-b": "2026-12-23T00:00:00+02:00"}, bekle=0)
        self.assertEqual([(x["baslik"], x["ozet"], x["zaman"].hour) for x in haber], [("Tüp gaza indirim", "Fiyat düştü.", 9)])
        self.assertEqual([d.split()[0] for d in durum], ["HATA", "KAPALI", "OK"])
        self.assertNotIn("/c1-X/n2-b", self.istek)  # bilinen haber tekrar açılmaz
        self.assertNotIn("/kapali", self.istek)

class Anahtar(unittest.TestCase):
    """BRT ayarı: anahtarsız 403 -> net HATA; anahtarla önce RSS, RSS yoksa haber sayfası."""
    def test_brt(self):
        import http.server, json, os, threading
        from unittest import mock
        rss = {"var": True}
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                ok = self.headers.get("X-AdaBugun-Key") == "gizli" and "AdaBugunBot" in self.headers["User-Agent"]
                govde = {"/": ('<link type="application/rss+xml" href="/rss">' if rss["var"] else "") + '<a href="/lefkosada-trafik-kazasi-dort-yarali">x</a><a href="/hakkimizda">h</a>',
                         "/rss": "<rss><item><title>RSS haberi</title><link>https://x.test/1</link><pubDate>Wed, 23 Dec 2026 10:00:00 +0200</pubDate></item></rss>",
                         "/lefkosada-trafik-kazasi-dort-yarali": '<meta property="og:title" content="Sayfa haberi"><meta property="article:published_time" content="2026-12-23T10:00:00+02:00">'}.get(self.path)
                self.send_response(403 if not ok else 200 if govde else 404); self.end_headers()
                self.wfile.write((govde or "").encode() if ok else b"")
            def log_message(self, *a): pass
        s = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close); self.addCleanup(s.shutdown); self.addCleanup(build.ANAHTARLAR.clear)
        k = next(x for x in json.loads((build.KOK / "config.json").read_text("utf-8"))["kaynaklar"] if x["ad"] == "BRT")
        kok = f"http://127.0.0.1:{s.server_port}/"
        k["haber_deseni"] = k["haber_deseni"].replace(r"https://brtk\.net/", kok); k["site"] = kok
        dene = lambda: build.topla({"kaynaklar": [k]}, {}, bekle=0)
        with mock.patch.dict(os.environ, {"BRT_ANAHTAR": ""}):
            self.assertEqual(dene(), ([], ["HATA  BRT: site programın erişimine izin vermiyor (403)"]))
        with mock.patch.dict(os.environ, {"BRT_ANAHTAR": "gizli"}):
            self.assertEqual([x["baslik"] for x in dene()[0]], ["RSS haberi"])
            rss["var"] = False
            self.assertEqual([x["baslik"] for x in dene()[0]], ["Sayfa haberi"])

class Siniflar(unittest.TestCase):
    def test_etiketsiz_sayfa(self):
        k = {"ad": "TAK", "siniflar": {"baslik": "bas", "zaman": "zam", "metin": "met"}}
        m = ('<div class="x zam">23.12.2026 - 12:06:39</div><div class="bas">Covid&#039;den 16 ölüm</div>'
             '<div class="met"><style>p{}</style><p>Birinci<br>satır.</p><div>İç</div><img src=x><p>Son.</p></div><p>dışarısı</p>')
        x = build.haber_sayfasi_oku(m, "https://x.test/1", k)
        self.assertEqual((x["baslik"], x["ozet"], x["zaman"].strftime("%d %H:%M")), ("Covid'den 16 ölüm", "Birinci satır. İç Son.", "23 12:06"))

    def test_tak_ayari(self):
        import json
        k = next(x for x in json.loads((build.KOK / "config.json").read_text("utf-8"))["kaynaklar"] if x["ad"] == "TAK")
        for yer in ("Lefkoşa, 24 Aralık 26(TAK): ", "Tahran, 23 Aralık 26 (TAK): "):
            m = ('<div class="news-details-publish-date">23.12.2026 - 12:06:39</div><div class="news-title-h1">B</div><div class="bulk-content">'
                 f"<p class=MsoNormal><span>{yer}Asıl metin.</span><br><p><b class='font-italic'>İçeriğin devamı için abone olmanız gerekmektedir.</b></p></div>")
            self.assertEqual(build.haber_sayfasi_oku(m, "https://x.test/1", k)["ozet"], "Asıl metin.")

if __name__ == "__main__":
    unittest.main()
