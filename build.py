#!/usr/bin/env python3
"""RSS beslemelerini ve RSS'i olmayan sitelerin haber sayfalarını okur, haberleri gruplar ve statik siteyi public/ içine yazar."""
import hashlib, json, os, re, html, shutil, sys, time, urllib.error, urllib.request, urllib.robotparser
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse
from zoneinfo import ZoneInfo

KOK = Path(__file__).parent
TZ = ZoneInfo("Asia/Nicosia")
UA = "AdaBugunBot/0.1 (haber basligi toplayici)"

def kucult(s):
    return s.replace("İ", "i").replace("I", "ı").lower()

DURAK = set("ve ile bir bu da de için son dakika kktc kıbrıs oldu oluyor olacak açıkladı dedi göre sonra yeni".split())

def kelimeler(baslik):
    # Türkçe ekler yüzünden kelimenin ilk 5 harfi kök sayılır.
    return {k[:5] for k in re.findall(r"\w+", kucult(baslik)) if len(k) > 1 and k not in DURAK}

def benzer(a, b, esik):
    if not a or not b:
        return False
    ortak = len(a & b)
    return ortak >= 3 and ortak / len(a | b) >= esik

def grupla(haberler, esik):
    gruplar = []
    for h in sorted(haberler, key=lambda x: x["zaman"]):
        k = kelimeler(h["baslik"])
        for g in gruplar:
            # Grubun ilk haberiyle karşılaştır: zincirleme yanlış birleşmeyi önler.
            if benzer(k, g["kelime"], esik):
                g["haberler"].append(h)
                break
        else:
            gruplar.append({"kelime": k, "haberler": [h]})
    return sorted(gruplar, key=lambda g: max(x["zaman"] for x in g["haberler"]), reverse=True)

BOLGELER = {
    "Lefkoşa": ["lefkoşa", "gönyeli", "hamitköy", "haspolat", "değirmenlik"],
    "Girne": ["girne", "lapta", "alsancak", "çatalköy", "karaoğlanoğlu"],
    "Gazimağusa": ["gazimağusa", "mağusa", "maraş", "yeniboğaziçi"],
    "Güzelyurt": ["güzelyurt", "lefke"],
    "İskele": ["iskele", "kaplıca", "karpaz", "boğaz köyü"],
}
UYARILAR = {
    "Elektrik": r"elektrik (kesinti|veril)|elektriksiz",
    "Su": r"\bsu (kesinti|veril)|sular kesil",
    "Yol": r"yol\w* (trafiğe )?kapa|trafiğe kapa",
    "Fiyat": r"(tüp ?gaz|akaryakıt|benzin|mazot|ekmek)\w*.*(zam|indirim|fiyat)",
}

def bolgeleri_bul(metin):
    m = kucult(metin)
    return [b for b, adlar in BOLGELER.items() if any(re.search(r"\b" + a, m) for a in adlar)]

def uyari_turu(baslik):
    m = kucult(baslik)
    return next((t for t, d in UYARILAR.items() if re.search(d, m)), None)

def guvenli_url(u):
    return urlparse(u).scheme in ("http", "https")

def resim_adresi(adres, taban=""):
    """Boşluk ve Türkçe harf içeren adresleri düzeltir; geçersizse "" döner."""
    adres = html.unescape(adres or "").strip()
    if not adres:
        return ""
    u = quote(urljoin(taban, adres), safe="%/:=&?~#+!$,;'@()*[]")
    return re.sub(r"^http:", "https:", u) if guvenli_url(u) else ""

def rss_resmi(e, link):
    """RSS öğesindeki fotoğraf: önce enclosure/media etiketleri, sonra metindeki ilk <img>. Yoksa None."""
    metin = ""
    for c in e.iter():
        ad = c.tag.rsplit("}", 1)[-1]
        tur = c.get("type") or c.get("medium") or ""
        if ad == "thumbnail" and c.get("url") or ad in ("enclosure", "content") and c.get("url") and (
                tur.startswith("image") or re.search(r"\.(jpe?g|png|webp)(\?|$)", c.get("url"), re.I)):
            return resim_adresi(c.get("url"), link) or None
        if ad in ("description", "encoded", "content", "summary"):
            metin += c.text or ""
    m = re.search(r"""<img\b[^>]*?\ssrc=["']([^"']+)""", metin, re.I)
    return (resim_adresi(m[1], link) or None) if m else None

ANAHTARLAR = {}  # alan adı -> (başlık adı, değer): kaynağın bize verdiği erişim anahtarı

def ac(url):
    istek = urllib.request.Request(url, headers={"User-Agent": UA})
    if anahtar := ANAHTARLAR.get(urlparse(url).netloc):
        istek.add_unredirected_header(*anahtar)  # yönlendirmede başka siteye gitmez
    return urllib.request.urlopen(istek, timeout=20)

@lru_cache(maxsize=None)
def robots(robots_url):
    rp = urllib.robotparser.RobotFileParser()
    try:
        with ac(robots_url) as r:
            rp.parse(r.read().decode("utf-8", "replace").splitlines())
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        rp.parse([])
    return rp

def indir(url):
    if not robots(urljoin(url, "/robots.txt")).can_fetch(UA, url):
        raise PermissionError("robots.txt izin vermiyor")
    with ac(url) as r:
        return r.read(5_000_000)

class Bulucu(HTMLParser):
    def __init__(self):
        super().__init__()
        self.adres = None
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and not self.adres and a.get("type") in ("application/rss+xml", "application/atom+xml"):
            self.adres = a.get("href")

def feed_bul(site):
    p = Bulucu()
    p.feed(indir(site).decode("utf-8", "replace"))
    return urljoin(site, p.adres) if p.adres else None

def tarih(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except (ValueError, TypeError):
        try:
            d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=TZ)

def ozet_temizle(ham, baslik):
    # Bazı kaynaklar özetin başına başlığı ayrı bir bağlantı olarak ekliyor; yalnız onu sil.
    ham = re.sub(r"<a\b[^>]*>([^<]*)</a>\s*</b>\s*<br", lambda x: "<br" if html.unescape(x[1]).strip() == baslik else x[0], ham)
    m = html.unescape(re.sub(r"<[^>]+>", " ", ham))
    m = " ".join(m.split())
    m = re.sub(r"\s*The post .* appeared first on .*$", "", m)  # WordPress'in eklediği son cümle
    return re.sub(r"\s*(\[…\]|\[\.\.\.\]|\.\.\.|…)$", "…", m)

def kisalt(m, n):
    return m if len(m) <= n else m[:n].rsplit(" ", 1)[0].rstrip(".,;:") + "…"

def oku(xml, kaynak):
    kok = ET.fromstring(xml)
    ad = lambda e: e.tag.rsplit("}", 1)[-1]
    sonuc = []
    for e in kok.iter():
        if ad(e) not in ("item", "entry"):
            continue
        a = {}
        for c in e:
            if ad(c) == "link" and c.get("href"):
                if c.get("rel", "alternate") == "alternate":
                    a["link"] = c.get("href")
            else:
                a.setdefault(ad(c), (c.text or "").strip())
        baslik = html.unescape(a.get("title", "")).strip()
        link = a.get("link", "")
        zaman = tarih(a.get("pubDate") or a.get("published") or a.get("updated") or a.get("date"))
        if baslik and zaman and guvenli_url(link):
            sonuc.append({"baslik": baslik, "link": link, "zaman": zaman, "kaynak": kaynak, "resim": rss_resmi(e, link),
                          "ozet": kisalt(ozet_temizle(a.get("description") or a.get("summary") or "", " ".join(baslik.split())), 600)})
    return sonuc

class HaberSayfasi(HTMLParser):
    """Sayfanın paylaşım etiketlerini, bağlantılarını ve istenen class'lı kutuların metnini toplar."""
    BOS = {"img", "br", "hr", "meta", "link", "input", "source", "wbr"}
    def __init__(self, siniflar=()):
        super().__init__()
        self.meta, self.linkler = {}, []
        self.siniflar, self.kutu, self.acik, self.derinlik, self.gizli = siniflar, {}, None, 0, 0
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            self.meta.setdefault(a.get("property") or a.get("name"), (a.get("content") or "").strip())
        elif tag == "a" and a.get("href"):
            self.linkler.append(a["href"])
        if tag in ("script", "style"):
            self.gizli += 1
        if self.acik:
            if tag == self.acik[1]:
                self.derinlik += 1
            self.kutu[self.acik[0]] += " " if tag in ("p", "br", "div") else ""
        elif tag not in self.BOS:
            for c in (a.get("class") or "").split():
                if c in self.siniflar and c not in self.kutu:
                    self.acik, self.derinlik, self.kutu[c] = (c, tag), 1, ""
                    break
    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.gizli = max(0, self.gizli - 1)
        if self.acik and tag == self.acik[1]:
            self.derinlik -= 1
            if self.derinlik == 0:
                self.acik = None
    def handle_data(self, d):
        if self.acik and not self.gizli:
            self.kutu[self.acik[0]] += d

def sayfa_resmi(p, metin, link, k):
    if k.get("resim_deseni") and (m := re.search(k["resim_deseni"], metin)):
        return resim_adresi(m[1], link)
    return resim_adresi(p.meta.get("og:image") or p.meta.get("twitter:image"), link)

def haber_sayfasi_oku(metin, link, k):
    """Önce paylaşım etiketlerine, yoksa config'deki baslik/zaman/metin sınıflarına bakar."""
    s = k.get("siniflar", {})
    p = HaberSayfasi(tuple(s.values()))
    p.feed(metin)
    kutu = lambda ad: " ".join(p.kutu.get(s.get(ad), "").split())
    m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', metin)
    zaman = tarih(m[1] if m else p.meta.get("article:published_time"))
    if not zaman and (t := re.search(r"(\d\d)\.(\d\d)\.(\d{4})\D+(\d\d):(\d\d)", kutu("zaman"))):
        g, a, y, sa, dk = map(int, t.groups())
        zaman = datetime(y, a, g, sa, dk, tzinfo=TZ)
    baslik = " ".join((p.meta.get("og:title") or "").split()) or kutu("baslik")
    if not baslik or not zaman:
        return None
    ozet = " ".join((p.meta.get("og:description") or p.meta.get("description") or "").split()) or kutu("metin")
    if k.get("ozetten_sil"):
        ozet = re.sub(k["ozetten_sil"], "", ozet).strip()
    return {"baslik": baslik, "link": link, "zaman": zaman, "kaynak": k["ad"], "ozet": kisalt(ozet, 600),
            "resim": sayfa_resmi(p, metin, link, k)}

def sayfadan_topla(k, gorulen, bekle=1.0):
    """Ana sayfadaki haber bağlantılarını bulur, yalnızca daha önce açılmamış olanları açar."""
    p = HaberSayfasi()
    p.feed(indir(k["site"]).decode("utf-8", "replace"))
    alan = urlparse(k["site"]).netloc
    linkler = list(dict.fromkeys(urljoin(k["site"], l).split("#")[0] for l in p.linkler))
    linkler = [l for l in linkler if urlparse(l).netloc == alan and re.search(k["haber_deseni"], l)]
    if not linkler:
        raise ValueError("ana sayfada haber bağlantısı bulunamadı; site tasarımı değişmiş olabilir")
    simdi = datetime.now(TZ).isoformat()
    for l in linkler:
        if l in gorulen:
            gorulen[l] = simdi  # hâlâ ana sayfada: kaydı unutma
    yeni, bozuk = [], 0
    for l in [l for l in linkler if l not in gorulen][:k.get("en_fazla", 40)]:
        time.sleep(bekle)  # siteyi yormamak için
        try:
            h = haber_sayfasi_oku(indir(l).decode("utf-8", "replace"), l, k)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):  # site "dur" diyorsa üstelemeyelim
                if yeni:
                    break
                raise
            h = None
        except OSError:  # geçici bağlantı sorunu: sonraki turda yeniden denenir
            continue
        gorulen[l] = simdi
        if h:
            yeni.append(h)
        else:
            bozuk += 1
    if bozuk >= 3 and not yeni:
        raise ValueError(f"{bozuk} haber sayfası okunamadı; site tasarımı değişmiş olabilir")
    return yeni

def kaynak_oku(k, gorulen, bekle):
    """Tek kaynağı okur: (haberler, durum satırı)."""
    if not k.get("aktif", True):
        return [], f"KAPALI {k['ad']}: {k.get('not', '')}"
    try:
        if deger := os.environ.get(k.get("anahtar_env", ""), "").strip():
            ANAHTARLAR[urlparse(k["site"]).netloc] = (k["anahtar_basligi"], deger)
        adres = k.get("feed")
        if not adres and (k.get("once_rss") or not k.get("haber_deseni")):
            adres = feed_bul(k["site"])
        if not adres and k.get("haber_deseni"):
            yeni = sayfadan_topla(k, gorulen, bekle)
        else:
            if not adres:
                raise ValueError("RSS adresi bulunamadı, config.json içine elle yazın")
            yeni = oku(indir(adres), k["ad"])
        return yeni, f"OK    {k['ad']}: {len(yeni)} haber"
    except urllib.error.HTTPError as e:
        return [], f"HATA  {k['ad']}: " + (f"site programın erişimine izin vermiyor ({e.code})" if e.code in (401, 403, 429) else str(e))
    except Exception as e:  # bir kaynak bozulursa site yine üretilsin
        return [], f"HATA  {k['ad']}: {e}"

def topla(cfg, gorulen=None, bekle=1.0):
    """Kaynaklar aynı anda okunur; her sitenin kendi sayfaları yine sırayla ve aralıklı açılır."""
    gorulen = {} if gorulen is None else gorulen
    with ThreadPoolExecutor(max_workers=max(1, len(cfg["kaynaklar"]))) as havuz:
        sonuc = list(havuz.map(lambda k: kaynak_oku(k, gorulen, bekle), cfg["kaynaklar"]))
    return [h for yeni, _ in sonuc for h in yeni], [durum for _, durum in sonuc]

def resimleri_tamamla(cfg, haberler, bekle=1.0):
    """RSS'te fotoğrafı olmayan haberlerin sayfasını bir kez açıp paylaşım görselini alır.
    resim: None = henüz bakılmadı, "" = bakıldı ama yok. Kaynaklar aynı anda, her sitenin sayfaları sırayla açılır."""
    def kaynak_icin(k):
        eksik = [h for h in haberler if h["kaynak"] == k["ad"] and h.get("resim") is None]
        for h in sorted(eksik, key=lambda h: h["zaman"], reverse=True)[:k.get("en_fazla", 40)]:
            time.sleep(bekle)
            try:
                metin = indir(h["link"]).decode("utf-8", "replace")
                p = HaberSayfasi()
                p.feed(metin)
                h["resim"] = sayfa_resmi(p, metin, h["link"], k)
            except urllib.error.HTTPError as e:
                if e.code in (403, 429):  # site "dur" diyorsa üstelemeyelim
                    return
                h["resim"] = ""
            except OSError:  # geçici sorun ya da robots.txt izni yok
                continue
            except Exception:
                h["resim"] = ""
    kaynaklar = [k for k in cfg["kaynaklar"] if k.get("aktif", True)]
    with ThreadPoolExecutor(max_workers=max(1, len(kaynaklar))) as havuz:
        list(havuz.map(kaynak_icin, kaynaklar))

def baslik_yaz(s):
    """BÜYÜK HARFLİ adı Türkçe kurallarla düzeltir: GİRNE -> Girne."""
    return " ".join(k[:1].replace("i", "İ").upper() + k[1:] for k in kucult(s).split())

def eczane_oku(metin, adres, simdi):
    """KTEB'in günlük sayfasından nöbetçi eczaneler. Liste bugüne ait değilse hata verir."""
    bolge, liste = "", []
    for m in re.finditer(r">\s*([^<>]+?)\s+BÖLGESİ\s*<|<article\b[^>]*>(.*?)</article>", html.unescape(metin), re.S):
        if m[1]:
            bolge = baslik_yaz(m[1]).replace("Mağusa", "Gazimağusa").replace("Gazigazi", "Gazi")
            continue
        satir = [" ".join(x.split()) for x in re.sub(r"<[^>]+>", "\n", m[2]).split("\n") if x.strip()]
        gun = next((x[:10] for x in satir if re.match(r"\d\d\.\d\d\.\d{4}", x)), "")
        saat = next((x for x in satir if re.match(r"\d\d:\d\d", x)), "")
        son = next((i for i, x in enumerate(satir) if x.startswith("KONUM")), len(satir))
        if gun != f"{simdi:%d.%m.%Y}":
            raise ValueError(f"nöbet listesi bugüne ait değil ({gun or 'tarih yok'})")
        if not bolge or not saat:
            raise ValueError("sayfa tasarımı değişmiş olabilir")
        tel = [t.strip() for t in re.findall(r'href="tel:([^"]*\d[^"]*)"', m[2])]
        konum = re.search(r'href="([^"]*PharmacyDetail[^"]*)"', m[2])
        yer = satir[son - 1] if son else ""
        liste.append({"bolge": bolge, "ad": baslik_yaz(satir[0]), "saat": saat, "tel": tel,
                      "adres": "" if yer in tel or yer == saat else yer, "konum": urljoin(adres, konum[1]) if konum else adres})
    if not liste:
        raise ValueError("eczane bulunamadı; sayfa tasarımı değişmiş olabilir")
    return {"gun": f"{simdi:%Y-%m-%d}", "liste": liste}

def doviz_oku(metin, adres, simdi):
    v = json.loads(metin)
    kur = {}
    for k in ("usd", "eur", "gbp"):
        alis, satis = (float(v["gise"]["kur"][f"{k}_{y}"]) for y in ("alis", "satis"))
        if not 0 < alis <= satis:
            raise ValueError(f"{k} kuru geçersiz")
        kur[k.upper()] = [alis, satis]
    return {"gun": v["exra"]["update_time"][:10], "kur": kur}

def bant_topla(cfg, dosya, simdi):
    """Üst bandın verileri. Kaynak okunamazsa son kayıt, eskimemişse kullanılır: eczane yalnız aynı gün, döviz en çok 4 gün."""
    eski = json.loads(dosya.read_text("utf-8")) if dosya.exists() else {}
    sonuc, durum = {}, []
    for ad, oku_, omur in (("eczane", eczane_oku, 0), ("doviz", doviz_oku, 4)):
        if not (adres := cfg.get("bant", {}).get(ad)):
            continue
        try:
            veri = oku_(indir(adres).decode("utf-8", "replace"), adres, simdi)
            durum.append(f"OK    bant/{ad}")
        except Exception as e:
            veri = eski.get(ad)
            durum.append(f"HATA  bant/{ad}: {e}")
        if veri and veri["gun"] >= f"{simdi - timedelta(days=omur):%Y-%m-%d}":
            sonuc[ad] = veri
    dosya.parent.mkdir(exist_ok=True)
    dosya.write_text(json.dumps(sonuc, ensure_ascii=False), "utf-8")
    return sonuc, durum

E = html.escape

def gun_yaz(g):
    return f"{g[8:10]}.{g[5:7]}.{g[:4]}"

def bant_html(bant):
    if not (d := (bant or {}).get("doviz")):
        return ""
    kurlar = "".join(f'<span><b>{k}</b> {a:.2f} / {b:.2f}</span>' for k, (a, b) in d["kur"].items())
    return (f'<div class="bant"><div><span>Döviz <small>alış / satış</small></span>{kurlar}'
            f'<a href="https://sundoviz.com/" rel="noopener" target="_blank">Sun Döviz · {gun_yaz(d["gun"])}</a></div></div>')

def eczane_html(bant):
    """Nöbetçi eczaneler kategorisi: (menü düğmesi, bölüm)."""
    if not (e := (bant or {}).get("eczane")):
        return "", ""
    bolgeler = {}
    for x in e["liste"]:
        bolgeler.setdefault(x["bolge"], []).append(x)
    ic = ""
    for b, l in bolgeler.items():
        ic += f"<h3>{E(b)}</h3><ul>"
        for x in l:
            tel = " · ".join(f'<a href="tel:{re.sub(r"[^0-9+]", "", t)}">{E(t)}</a>' for t in x["tel"])
            ic += (f'<li><a href="{E(x["konum"])}" rel="noopener" target="_blank"><b>{E(x["ad"])}</b></a><br>{E(x["saat"])}'
                   + (f" · {tel}" if tel else "") + (f'<br><small>{E(x["adres"])}</small>' if x["adres"] else "") + "</li>")
        ic += "</ul>"
    ktb = '<a href="https://kteb.org/dp/?lang=tr" rel="noopener" target="_blank">'
    return (f'<button data-f="eczane">Nöbetçi eczaneler <small>{len(e["liste"])}</small></button>',
            f'<section class="eczane" data-k="eczane" data-gun="{e["gun"]}" hidden><h2>Nöbetçi eczaneler <small>{gun_yaz(e["gun"])}</small></h2>'
            f'<p class="eski" hidden>Bu liste {gun_yaz(e["gun"])} gününe ait. Bugünkü liste için {ktb}kteb.org</a> adresine bak.</p>'
            f'<div class="bolgeler">{ic}</div><p>Kaynak: {ktb}Kıbrıs Türk Eczacılar Birliği</a>. Gitmeden önce telefonla doğrula.</p></section>')

def resim_html(cfg, haberler, tembel=True):
    """Haberlerden fotoğrafı olan ilkini gösterir; yoksa kaynağın adını taşıyan boş bir alan."""
    adres = next((h["resim"] for h in haberler if h.get("resim")), "") if cfg.get("resim_goster", True) else ""
    img = f'<img src="{E(adres)}" alt="" {"loading=lazy " if tembel else ""}decoding="async" onerror="this.remove()">' if adres else ""
    return f'<span class="resim" data-ad="{E(haberler[0]["kaynak"])}">{img}</span>'

def kimlik(g):
    return hashlib.sha256(g["haberler"][0]["link"].encode()).hexdigest()[:12]

def doldur(dosya, deger):
    return re.sub(r"\{\{(\w+)\}\}", lambda m: deger[m[1]], (KOK / dosya).read_text("utf-8"))

def detay(cfg, g):
    h = g["haberler"][0]
    tur = uyari_turu(h["baslik"])
    bolum = ""
    for x in g["haberler"]:
        ozet = kisalt(x["ozet"], cfg["ozet_uzunlugu"]) if cfg["ozet_goster"] else ""
        bolum += (f'<article><p class="ust"><b>{E(x["kaynak"])}</b> · {x["zaman"].astimezone(TZ):%d.%m.%Y %H:%M}</p>'
                  + (f'<h2>{E(x["baslik"])}</h2>' if x is not h else "")
                  + (f'<p>{E(ozet)}</p>' if ozet else "<p class=ust>Bu kaynak özet vermemiş.</p>")
                  + f'<a class="git" href="{E(x["link"])}" rel="noopener" target="_blank">Haberin tamamı: {E(x["kaynak"])} ↗</a></article>')
    ust = (f"<span class=etiket>{tur}</span>" if tur else "") + E(" · ".join(bolgeleri_bul(" ".join(x["baslik"] for x in g["haberler"])))
          )
    return doldur("detay.html", {"BASLIK": E(h["baslik"]), "AD": E(cfg["site_adi"]), "UST": ust, "KAYNAKLAR": bolum,
                                  "RESIM": resim_html(cfg, g["haberler"], False) if cfg.get("resim_goster", True) and any(x.get("resim") for x in g["haberler"]) else ""})

def kart(cfg, g, manset=False):
    h = g["haberler"][0]
    son = max(x["zaman"] for x in g["haberler"])
    diger = "".join(f'<li><b>{E(x["kaynak"])}</b> <a href="{E(x["link"])}" rel="noopener" target="_blank">{E(x["baslik"])}</a></li>' for x in g["haberler"][1:])
    return kart_html(cfg, h, g["haberler"], kimlik(g), son, manset,
                     f'<details><summary>{len(g["haberler"])-1} haber daha</summary><ul>{diger}</ul></details>' if diger else "")

def kaynak_karti(cfg, h, sayfa_adi, manset=False):
    return kart_html(cfg, h, [h], sayfa_adi, h["zaman"], manset)

def kart_html(cfg, h, resimler, sayfa_adi, zaman, manset, ek=""):
    tur = uyari_turu(h["baslik"])
    adres = f"haber/{sayfa_adi}.html"
    ozet = kisalt(h["ozet"], 220) if manset and cfg.get("ozet_goster") else ""
    return (f'<article{" class=manset" if manset else ""} data-uyari="{E(tur or "")}">'
            f'<a href="{adres}" tabindex="-1" aria-hidden="true">{resim_html(cfg, resimler, not manset)}</a><div class="govde">'
            f'<p class="ust">{f"<span class=etiket>{tur}</span>" if tur else ""}<b>{E(h["kaynak"])}</b> · {zaman.astimezone(TZ):%d.%m %H:%M}</p>'
            f'<h2><a href="{adres}">{E(h["baslik"])}</a></h2>'
            + (f'<p class="ozet">{E(ozet)}</p>' if ozet else "") + ek + "</div></article>")

def kaynaklara_ayir(cfg, gruplar):
    """Her kaynağın bütün haberleri, yeniden eskiye; kaynaklar config.json sırasıyla, haberi olmayan kaynak yok."""
    sonuc = {k["ad"]: [] for k in cfg.get("kaynaklar", [])}
    for g in gruplar:
        for h in g["haberler"]:
            sonuc.setdefault(h["kaynak"], []).append((h, kimlik(g)))
    return {ad: sorted(l, key=lambda x: x[0]["zaman"], reverse=True) for ad, l in sonuc.items() if l}

def sayfa(cfg, gruplar, duyurular, simdi, bant=None):
    kaynaklar = kaynaklara_ayir(cfg, gruplar)
    dugme = "".join(f'<button data-f="{E(ad)}">{E(ad)} <small>{len(l)}</small></button>' for ad, l in kaynaklar.items())
    bolum = "".join(f'<section data-k="{E(ad)}" hidden>{"".join(kaynak_karti(cfg, h, s, i == 0) for i, (h, s) in enumerate(l))}</section>' for ad, l in kaynaklar.items())
    duyuru = "".join(f'<li>{E(d["metin"])}</li>' for d in duyurular if d.get("bitis", "9999") >= f"{simdi:%Y-%m-%d}")
    deger = {
        "AD": E(cfg["site_adi"]), "SLOGAN": E(cfg["slogan"]), "KAYNAKLAR": dugme, "KAYNAK_HABERLERI": bolum,
        "BANT": bant_html(bant), "ECZANE_DUGME": eczane_html(bant)[0], "ECZANELER": eczane_html(bant)[1],
        "DUYURU": f"<ul class=duyuru>{duyuru}</ul>" if duyuru else "",
        "HABERLER": "".join(kart(cfg, g, i == 0) for i, g in enumerate(gruplar)) or "<p>Şu an haber yok.</p>",
        "ZAMAN": f"{simdi:%d.%m.%Y %H:%M}",
    }
    return doldur("sablon.html", deger)

def bulten(cfg, gruplar, simdi):
    son = [g for g in gruplar if max(x["zaman"] for x in g["haberler"]) > simdi - timedelta(hours=24)]
    # Önce uyarılar, sonra en çok kaynağın yazdığı haberler.
    son.sort(key=lambda g: (uyari_turu(g["haberler"][0]["baslik"]) is None, -len({x["kaynak"] for x in g["haberler"]})))
    satir = [f"*{cfg['site_adi']} · {simdi:%d.%m.%Y}*", "Bugün bilmen gereken 5 şey:", ""]
    for i, g in enumerate(son[:5], 1):
        h = g["haberler"][0]
        satir += [f"{i}. {h['baslik']}", f"{h['kaynak']}: {h['link']}", ""]
    return "\n".join(satir)

def arsiv_oku(dosya):
    eski = json.loads(dosya.read_text("utf-8")) if dosya.exists() else []
    return [{**h, "zaman": datetime.fromisoformat(h["zaman"])} for h in eski]

def arsivle(yeni, dosya, sinir):
    """Kaynaklar yalnızca son haberleri verir; öncekileri kaybetmemek için birleştirip saklar."""
    hepsi = {}
    for h in arsiv_oku(dosya) + yeni:
        if h.get("resim") is None:  # daha önce bulunan fotoğrafı koru
            h = {**h, "resim": hepsi.get(h["link"], {}).get("resim")}
        hepsi[h["link"]] = h
    kalan = [h for h in hepsi.values() if h["zaman"] > sinir]
    arsiv_yaz(kalan, dosya)
    return kalan

def arsiv_yaz(haberler, dosya):
    dosya.parent.mkdir(exist_ok=True)
    dosya.write_text(json.dumps([{**h, "zaman": h["zaman"].isoformat()} for h in haberler], ensure_ascii=False), "utf-8")

def uret(cfg, haberler, duyurular, cikti, simdi, bant=None):
    sinir = simdi - timedelta(hours=cfg["saat_penceresi"])
    tekil = {h["link"]: h for h in haberler if sinir < h["zaman"] <= simdi + timedelta(hours=1)}
    gruplar = grupla(tekil.values(), cfg["benzerlik_esigi"])
    shutil.rmtree(cikti / "haber", ignore_errors=True)
    (cikti / "haber").mkdir(parents=True)
    shutil.copy(KOK / "stil.css", cikti / "stil.css")
    for g in gruplar:
        (cikti / "haber" / f"{kimlik(g)}.html").write_text(detay(cfg, g), "utf-8")
    (cikti / "index.html").write_text(sayfa(cfg, gruplar, duyurular, simdi, bant), "utf-8")
    (cikti / "bulten.txt").write_text(bulten(cfg, gruplar, simdi), "utf-8")
    return gruplar

if __name__ == "__main__":
    cfg = json.loads((KOK / "config.json").read_text("utf-8"))
    duyurular = json.loads((KOK / "duyurular.json").read_text("utf-8"))
    arsiv = KOK / "veri" / "arsiv.json"
    gorulen_dosya = KOK / "veri" / "gorulen.json"
    gorulen = json.loads(gorulen_dosya.read_text("utf-8")) if gorulen_dosya.exists() else {}
    haberler, durum = topla(cfg, gorulen)
    print("\n".join(durum))
    if not any(d.startswith("OK") for d in durum):
        sys.exit("Hiçbir kaynağa ulaşılamadı; eski site korunuyor.")
    simdi = datetime.now(TZ)
    haberler = arsivle(haberler, arsiv, simdi - timedelta(hours=cfg["saat_penceresi"]))
    if cfg.get("resim_goster", True):
        resimleri_tamamla(cfg, haberler)
        arsiv_yaz(haberler, arsiv)
        print(f"{sum(bool(h.get('resim')) for h in haberler)}/{len(haberler)} haberin fotoğrafı var")
    hafta = simdi - timedelta(days=7)
    gorulen_dosya.write_text(json.dumps({l: z for l, z in gorulen.items() if datetime.fromisoformat(z) > hafta}), "utf-8")
    bant, durum = bant_topla(cfg, KOK / "veri" / "bant.json", simdi)
    print("\n".join(durum))
    g = uret(cfg, haberler, duyurular, KOK / "public", simdi, bant)
    print(f"{len(g)} başlık yazıldı: public/index.html")
