#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IPTV v2 — der große Ausbau der eigenen Playlist.

Was v2 gegenüber v1 zusätzlich macht:
  * viel mehr Live-TV: alle iptv-org-Quellen der 16 Hauptländer (inkl. Sprachlisten),
    alle Free-TV-Listen, dazu 11 weitere Länder (TR, GR, AL, BG, HU, CZ, SK, ES, FR, UK, US)
  * viel mehr Filme & Serien: Samsung TV Plus (DE/AT/CH/IT/US/GB/ES/FR), Pluto TV
    (DE/IT/US/GB/ES/FR), Plex, Roku, Tubi, LG Channels — plus iptv-org Kategorie-Listen
  * bessere Gruppierung: ein Block je Land, direkt darunter "Filme & Serien (XX)";
    für den Rest der Welt 4 Regional-Gruppen + "Filme & Serien (EN)" + "(International)"
  * paralleler, robuster Stream-Test (Retry bei Timeouts), Auflösung, Backup-Quelle
  * mehrere EPG-Quellen im Header (epgshare01 + i.mjh.nz) zusätzlich zur eigenen epg_de.xml

Aufruf:
    python3 build_iptv_v2.py                 -> iptv_v2.m3u + iptv_report_v2.csv (+ Gist-Upload)
    python3 build_iptv_v2.py --no-upload     -> nur lokal bauen
    python3 build_iptv_v2.py --no-epg        -> ohne Programmzeitschrift
    python3 build_iptv_v2.py --pin-best      -> höchste Qualitätsstufe direkt in die Playlist
    python3 build_iptv_v2.py --limit 200     -> nur die ersten 200 Streams testen (zum Ausprobieren)
    python3 build_iptv_v2.py --workers 64
Nur Python 3, keine Zusatzpakete. Am besten im eigenen Netz in Deutschland laufen lassen (Geo-Sperren).
"""
import concurrent.futures as cf
import csv
import hashlib
import json
import os
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = "2.0"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT_M3U = os.path.join(HERE, "iptv_v2.m3u")
OUT_CSV = os.path.join(HERE, "iptv_report_v2.csv")
STATE_FILE = os.path.join(HERE, "iptv_state_v2.json")

BT = "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/%s"
LG = "https://raw.githubusercontent.com/BuddyChewChew/lg-playlist-generator/main/lg_channels_us.m3u"
FT = "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists/playlist_%s.m3u8"
IO = "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/%s.m3u"
CAT = "https://raw.githubusercontent.com/iptv-org/iptv/gh-pages/categories/%s.m3u"
LANG = "https://raw.githubusercontent.com/iptv-org/iptv/gh-pages/languages/%s.m3u"

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
TIMEOUT = 12
WORKERS = 48
CTX = ssl.create_default_context()
try:  # certifi-Bundle nutzen: der Windows-Speicher hat teils ungueltige Ketten (api.github.com: certificate has expired)
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    pass
CTX_NOSSL = ssl._create_unverified_context()

# ---------------------------------------------------------------- Gruppen ----
DE, AT, CH, IT = "🇩🇪 Deutschland", "🇦🇹 Österreich", "🇨🇭 Schweiz", "🇮🇹 Italia"
RS, BA, HR, ME = "🇷🇸 Srbija", "🇧🇦 Bosna i Hercegovina", "🇭🇷 Hrvatska", "🇲🇪 Crna Gora"
SI, MK, RO, MD = "🇸🇮 Slovenija", "🇲🇰 Makedonija", "🇷🇴 România", "🇲🇩 Moldova"
UA, RU, KZ, PL = "🇺🇦 Україна", "🇷🇺 Россия", "🇰🇿 Қазақстан", "🇵🇱 Polska"

CORE_GROUP = {"de": DE, "at": AT, "ch": CH, "it": IT, "rs": RS, "ba": BA, "hr": HR, "me": ME,
              "si": SI, "mk": MK, "ro": RO, "md": MD, "ua": UA, "ru": RU, "kz": KZ, "pl": PL}
FILM_DE, FILM_IT, FILM_RO = "🎬 Filme & Serien (DE)", "🎬 Filme & Serien (IT)", "🎬 Filme & Serien (RO)"
FILM_UA, FILM_RU, FILM_PL = "🎬 Filme & Serien (UA)", "🎬 Filme & Serien (RU)", "🎬 Filme & Serien (PL)"
FILM_EN, FILM_INT = "🎬 Filme & Serien (EN)", "🎬 Filme & Serien (International)"
EU_R, AM_R, AF_R = "🌍 Europa (weitere)", "🌎 Amerika", "🌍 Afrika, Asien & Naher Osten"

CORE_FILM = {"de": FILM_DE, "at": FILM_DE, "ch": FILM_DE, "it": FILM_IT,
             "rs": "🎬 Filme & Serien (RS)", "ba": "🎬 Filme & Serien (BA)", "hr": "🎬 Filme & Serien (HR)",
             "me": "🎬 Filme & Serien (ME)", "si": "🎬 Filme & Serien (SI)", "mk": "🎬 Filme & Serien (MK)",
             "ro": FILM_RO, "md": FILM_RO, "ua": FILM_UA, "ru": FILM_RU, "kz": "🎬 Filme & Serien (KZ)", "pl": FILM_PL}
INTL_GROUPS = {FILM_EN, FILM_INT, EU_R, AM_R, AF_R}
ADULT = "🔞 18+"
CORE_SET = set(CORE_GROUP)

EU_CC = set("al ad at by be ba bg hr cy cz dk ee fi fr de gr hu is ie it xk lv li lt lu mt md mc me nl mk no pl pt ro ru sm rs sk si es se ch tr ua gb va".split())
AM_CC = set("us ca mx gt bz sv hn ni cr pa cu do ht jm pr tt bb bs dm gd kn lc vc ag aw bq cw sx sr ar bo br cl co ec fk gf gv pe py uy ve".split())
ASIA_CC = set("af am az bh bd bt bn kh cn ge hk in id ir iq il jp jo kz kw kg la lb mo my mv mn mm np kp kr om pk ps qa sa sg lk sy tw tj th tl tm ae uz vn ye".split())
EN_CC = {"us", "gb", "uk", "ca", "au", "nz", "ie"}

# Länder, für die es eine eigene Gruppe gibt: (ISO, iptv-org Sprachcode, Free-TV-Name)
CORE = [("de", "deu", "germany"), ("at", "deu", "austria"), ("ch", "deu", "switzerland"), ("it", "ita", "italy"),
        ("rs", "srp", "serbia"), ("ba", "bos", "bosnia_and_herzegovina"), ("hr", "hrv", "croatia"),
        ("me", "cnr", "montenegro"), ("si", "slv", "slovenia"), ("mk", "mkd", "north_macedonia"),
        ("ro", "ron", "romania"), ("md", "ron", "moldova"), ("ua", "ukr", "ukraine"), ("ru", "rus", "russia"),
        ("kz", "kaz", "kazakhstan"), ("pl", "pol", "poland")]

# iptv-org streams-Dateien mit Präfix eines Kernlands (außer der reinen Länderdatei)
CORE_STREAM_FILES = ["at_pluto", "at_samsung", "ba_morescreens", "ch_pluto", "ch_samsung",
                     "de_pluto", "de_rakuten", "de_samsung", "it_pluto", "it_rakuten", "it_samsung",
                     "pl_mediateka", "pl_rakuten", "ru_15plusmg", "ru_bonustv", "ru_catcast",
                     "ru_mylifeisgood", "ru_ntv", "ru_rt", "ru_smotrim", "ru_televizor24",
                     "ru_tvbricks", "ru_tvteleport", "ru_zabava", "si_xploretv"]

EXTRA_CC = ["tr", "gr", "al", "bg", "hu", "cz", "sk", "es", "fr", "uk", "us"]

# FAST-Anbieter über BuddyChewChew (Samsung TV Plus, Pluto TV, Plex, Roku, Tubi, LG) -> (Kind, Land, Datei)
FAST_FILES = [("fast", "de", "samsungtvplus_de"), ("fast", "at", "samsungtvplus_at"),
              ("fast", "ch", "samsungtvplus_ch"), ("fast", "it", "samsungtvplus_it"),
              ("fast", "us", "samsungtvplus_us"), ("fast", "gb", "samsungtvplus_gb"),
              ("fast", "es", "samsungtvplus_es"), ("fast", "fr", "samsungtvplus_fr"),
              ("fast", "de", "plutotv_de"), ("fast", "it", "plutotv_it"),
              ("fast", "us", "plutotv_us"), ("fast", "gb", "plutotv_gb"),
              ("fast", "es", "plutotv_es"), ("fast", "fr", "plutotv_fr"),
              ("fast", None, "plex_all"), ("film", "us", "roku_all"), ("film", "us", "tubi_all")]


def source_list():
    """-> Liste von (kind, land_hinweis, url, kurzname) in Playlist-Reihenfolge."""
    out = []
    for cc, lang, ftn in CORE:
        out.append(("tv", cc, FT % ftn, "free-tv-" + cc))
        out.append(("tv", cc, IO % cc, "iptv-org-" + cc))
        out.append(("tv", cc, LANG % lang, "lang-" + lang))
    for f in CORE_STREAM_FILES:
        cc = f.split("_")[0]
        kind = "fast" if any(k in f for k in ("pluto", "samsung", "rakuten")) else "tv"
        out.append((kind, cc, IO % f, "iptv-org-" + f))
    out.append(("film", None, CAT % "movies", "kategorie-filme"))
    out.append(("film", None, CAT % "series", "kategorie-serien"))
    out.append(("film", None, FT % "zz_movies", "free-tv-filme"))
    out.append(("film", "it", FT % "zz_vod_it", "free-tv-filme-it"))
    for kind, cc, name in FAST_FILES:
        out.append((kind, cc, BT % (name + ".m3u"), name))
    out.append(("film", "us", LG, "lg-channels-us"))
    for cc in EXTRA_CC:
        out.append(("tv", cc, IO % cc, "iptv-org-" + cc))
    # 18+-Bereich (frei empfangbare Adult-Streams) - ganz unten in der Playlist.
    out.append(("adult", None, "https://m3u.cl/lista/XXX.m3u", "adult-m3ucl"))
    out.append(("adult", None, "https://raw.githubusercontent.com/Izanami1618/AdultChannels/main/%2B18%20Channels", "adult-izanami"))
    return out


# ------------------------------------------------------------ Eigenes Wissen ---
# Hauptsender je Land (normalisiert) -> stehen oben, bekommen Backup-Quelle
MAIN = {
    "de": "daserste zdf 3sat arte kika phoenix tagesschau24 zdfneo zdfinfo one ardalpha brfernsehen brnord brsud hrfernsehen "
          "mdrsachsen mdrsachsenanhalt mdrthuringen ndrhamburg ndrniedersachsen ndrschleswigholstein ndrmecklenburgvorpommern "
          "radiobremen rbbberlin rbbbrandenburg sr swrbadenwurttemberg swrrheinlandpfalz wdr welt ntv rtl rtlzwei vox sat1 "
          "prosieben kabeleins dmax tele5 sixx sport1 nitro superrtl disneychannel comedycentral prosiebenmaxx sat1gold kabeleinsdoku "
          "rtlup n24doku deluxemusic servustv",
    "at": "orf1 orf2 orf3 orfiii orfsport servustv puls4 atv",
    "ch": "srf1 srfzwei srfinfo 3plus rsila1 rsila2",
    "it": "rai1 rai2 rai3 rai4 rai5 rainews24 raimovie raipremium raigulp raiyoyo raistoria raiscuola raisport canale5 italia1 "
          "rete4 20mediaset iris la5 cine34 focus topcrime italia2 twentyseven boing cartoonito mediasetextra tgcom24 la7 la7d "
          "tv8 nove cielo realtime dmax giallo foodnetwork hgtv motortrend k2 frisbee skytg24 sportitalia supertennis",
    "rs": "rts1 rts2 rts3 rtssvet rtsdrama prva b92 happy nova novas informer informertv kurir kurirtv blic blictv n1 n1srbija "
          "rtv1 rtv2 euronewssrbija",
    "hr": "hrt1 hrt2 hrt3 hrt4 hrt3hd hrt4hd rtl rtl2 nova novatv doma n1hrvatska",
    "ba": "bht1 ftv rtrs rtrstv televizijarepublikesrpske n1bosnaihercegovina hayat obn facetv tv1",
    "me": "rtcg1 rtcg2 vijesti prvacg novam",
    "si": "slo1 slo2 slo3 poptv kanala planet",
    "mk": "mrt1 mrt2 mrt3 sitel kanal5 alfa telma",
    "ro": "tvr1 tvr2 tvr3 tvrinfo tvrinternational tvrcultural tvrfolclor protv antena1 antena3 antena3cnn kanald romaniatv "
          "realitateaplus digi24 b1tv primatv euronewsromania nationaltv acasa telestar1",
    "md": "moldova1 moldova2 tvrmoldova protvchisinau jurnaltv canal2 canal3 n4",
    "ua": "pershyi 11ukraina suspilnekultura suspilnesport ictv ictv2 inter novyikanal stb tet 22 m1 ntn 5kanal "
          "pryamyi espreso rada ukraina24 плюсплюс",
    "ru": "стс тнт домашний пятница тв3 мир карусель музтв матчтв пятыйканал отр че рбк ctc tnt",
    "kz": "khabar qazaqstan 31kanal astanatv ktk ntk 7kanal channel7 balapan jibekjoly almatytv 24kz",
    "pl": "tvp1 tvp2 tvp3 tvpinfo tvppolonia tvpkultura tvphistoria tvpsport tvpseriale tvprozrywka tvpdokument tvpnauka tvpabc tvpworld "
          "polsat superpolsat tv4 tv6 tvpuls puls2 tvn tvn7 ttv polonia1 tele5 stopklatkatv fokustv nowatv zoomtv atmrozrywka "
          "tvrepublika wydarzenia24 wpolscepl euronews belsat belsattv",
}
MAIN = {k: set(v.split()) for k, v in MAIN.items()}

# Bezahlsender / sanktionierte Sender fliegen raus (gleiche Logik wie v1, um internationale Pay-Sender erweitert)
BLOCK = re.compile(
    r"\b(sky (sport(?! news)|cinema|atlantic|uno|serie|crime|comedy|documentaries|nature|arte|investigation|collection|family|action|suspense|romance|drama|due)|"
    r"dazn(?!.*pluto)|arena ?sport|sport ?klub|pink|eurosport|bein|canal\+ ?\w*|hbo|cinemax|ufc|premier league|milan tv|"
    r"rt (de|news|documentary|espanol|д)|^rt$|russia today|sputnik|"
    r"rossiya|russia ?(1|24|k)\b|rtr.?planeta|perv[iy]+ kanal|channel one russia|ntv mir|^ntv$|ren ?tv|tv ?cent(er|re|r)|zvezda|tsargrad|izvestia|"
    r"россия|ртр|первый канал|нтв|рен ?тв|тв ?центр|звезда|царьград|известия|"
    r"espn|fox sports|tnt sports|tudn|movistar|showtime|starz|paramount network|amc\+?|fxx?|freeform|syfy|usa network|"
    r"bravo|mtv|vh1|bet\b|comedy central|nickelodeon|nick ?jr|disney (channel|junior|xd)|cartoon network|adult swim|"
    r"tlc\b|animal planet|discovery( (channel|science|family))?|investigation discovery|national geographic|nat ?geo|"
    r"history channel|a&e|lifetime|hallmark|food network|hgtv|travel channel|science channel|motor ?trend|tru ?tv|tbs\b|tnt\b|ifc|"
    r"ziggo|viaplay|premier sports|setanta|supersport|eleven sports|match!|sport1 ?plus|bt sport|wow\b|"
    r"balkan music|grand tv|grand 2)\b", re.I)
# Polnische Bezahlsender (frei empfangbar sind z. B. TVP, Polsat, TV4, TV6, TVN, TVN7, TTV, Puls)
BLOCK_PL = re.compile(
    r"^(canal ?\+|teletoon|axn|eleven|polsat (sport|film|seriale|games|music|jimjam|viasat|rodzina|x\b|cafe|play|doku|news( 2)?$)|"
    r"crime ?\+|disney|nick|nat(ional)? ?geo|filmbox|fightbox|paramount|comedy central|discovery|tlc|animal planet|"
    r"tvn ?(24|style|turbo|fabu)|itvn|cbeebies|bbc|fox\b|history|sci ?fi|sundance|romance tv|travel channel|"
    r"viasat (?!explore classic)|kino polska|cartoon|boomerang|minimini|ale kino|planete)", re.I)
# Familienfreundlich: Erotik-/Adult-Kanäle fliegen raus
NSFW = re.compile(r"sinnliche|erotik|xxx|\badult\b|porno|brazzers|\blive ?sex\b", re.I)

FILM_GENRE = re.compile(r"film|movie|serie|series|krimi|crime|action|komödie|comedy|drama|thriller|horror|western|"
                        r"sci-?fi|fantasy|anime|sitcom|marathon|klassiker|classic|telenovela|novela|soap|mystery", re.I)
GENRE_CC = {"united states": "us", "usa": "us", "canada": "ca", "united kingdom": "gb", "uk": "gb",
            "australia": "au", "mexico": "mx", "nz": "nz", "new zealand": "nz", "spain": "es",
            "france": "fr", "germany": "de", "italy": "it", "austria": "at", "switzerland": "ch"}


# --------------------------------------------------------------- Helfer ----
def get(url, headers, limit=300_000, rng=False, ctx=None):
    h = {"User-Agent": USER_AGENT}
    h.update(headers or {})
    if rng:
        h["Range"] = "bytes=0-65535"
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx or CTX) as r:
        return r.status, r.geturl(), r.read(limit)


def parse_m3u(text, kind, hint):
    out, info, opts = [], None, {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            info, opts = line, {}
        elif line.startswith("#EXTVLCOPT:http-user-agent="):
            opts["User-Agent"] = line.split("=", 1)[1]
        elif line.startswith("#EXTVLCOPT:http-referrer="):
            opts["Referer"] = line.split("=", 1)[1]
        elif line and not line.startswith("#") and info:
            name = info.rsplit(",", 1)[-1].strip()
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', info))
            out.append(dict(kind=kind, hint=hint, name=name, url=line, headers=opts,
                            tvg_id=attrs.get("tvg-id", ""), logo=attrs.get("tvg-logo", ""),
                            genre=attrs.get("group-title", "")))
            info, opts = None, {}
    return out


def clean(name):
    n = re.sub(r"\[.*?\]|\(.*?\)|[ⒼⓎⓈⓉ]", "", name)
    return re.sub(r"\s+", " ", n).strip()


def norm(name):
    n = clean(name).lower().replace("ü", "u").replace("ö", "o").replace("ä", "a").replace("+", "plus")
    n = re.sub(r"\b(hd|uhd|4k|fhd|tv hd)\b", "", n)
    return re.sub(r"[^\w]", "", n)


def name_height(name):
    m = re.search(r"(\d{3,4})p", name)
    return int(m.group(1)) if m else 0


# URLs, die eindeutig zu legalen FAST-Anbietern gehören (Pluto, Samsung TV Plus, Roku, Plex, ...)
FAST_URL = re.compile(r"jmp2\.uk/(plu|stvp|rok)-|pluto\.tv|samsungcloud|rakuten|plex\.tv|tubi\.io|wurl\.com|amagi\.tv|roku\.com", re.I)


def blocked(name, cc="", kind="tv", url=""):
    n = clean(name)
    if NSFW.search(n):
        return True
    if kind == "fast" or FAST_URL.search(url or ""):
        return False  # FAST-Sender sind legal -- Marken-Namen (Nick, MTV, Comedy Central ...) dort nicht sperren
    if BLOCK.search(n):
        return True
    if cc == "pl" and BLOCK_PL.search(n):
        return True
    return False


# -------------------------------------------------------------- Stream-Test --
AUDIO_CODECS = ("mp4a", "ac-3", "ec-3", "mp3", "opus", "dts", "aac")
AUDIO_TS_TYPES = {0x03, 0x04, 0x06, 0x0F, 0x11, 0x81, 0x87}
# klare VOD-Links (kein Live-TV). Nur grobe Muster, nicht das Wort "video" im Hostnamen!
VOD_PATH = re.compile(r"/(vod|video-on-demand|movies?|series)/|^/vod\.m3u8?$|\.(mp4|mkv|avi|mov|webm)$", re.I)


def ts_has_audio(data):
    """Liest PAT/PMT eines MPEG-TS-Stücks. True/False, None wenn unklar."""
    i = data.find(b"\x47")
    pmt_pids, types = set(), None
    while i >= 0 and i + 188 <= len(data):
        pkt = data[i:i + 188]
        if pkt[0] != 0x47:
            i = data.find(b"\x47", i + 1)
            continue
        pid = ((pkt[1] & 0x1F) << 8) | pkt[2]
        pusi = pkt[1] & 0x40
        off = 4
        if pkt[3] & 0x20:
            off += 1 + pkt[4]
        if pusi and off < 188:
            off += 1 + pkt[off]  # pointer field
            sec = pkt[off:]
            if pid == 0 and len(sec) > 8 and sec[0] == 0x00:
                slen = ((sec[1] & 0x0F) << 8) | sec[2]
                for j in range(8, min(3 + slen - 4, len(sec) - 3), 4):
                    prog = (sec[j] << 8) | sec[j + 1]
                    if prog:
                        pmt_pids.add(((sec[j + 2] & 0x1F) << 8) | sec[j + 3])
            elif pid in pmt_pids and len(sec) > 12 and sec[0] == 0x02:
                slen = ((sec[1] & 0x0F) << 8) | sec[2]
                pil = ((sec[10] & 0x0F) << 8) | sec[11]
                j, end, types = 12 + pil, min(3 + slen - 4, len(sec)), set()
                while j + 5 <= end:
                    types.add(sec[j])
                    j += 5 + (((sec[j + 3] & 0x0F) << 8) | sec[j + 4])
                break
        i += 188
    if types is None:
        return None
    return bool(types & AUDIO_TS_TYPES)


def _probe(ch, ibo_strict=False, verify=True):
    """-> (ok, height, best_url, info)"""
    url, hd = ch["url"], ch["headers"]
    path = urllib.parse.urlsplit(url).path
    if VOD_PATH.search(path):
        return False, 0, None, "VOD-Link (kein Livestream)"
    if ibo_strict and re.search(r"vod|video|movie|series", url, re.I):
        return False, 0, None, "Link landet in IBO unter Filme"
    if re.search(r"youtube\.com|youtu\.be|twitch\.tv|/clips/", url, re.I):
        return False, 0, None, "YouTube/Twitch/Clips, läuft nicht in IPTV-Apps"
    ctx = CTX if verify else CTX_NOSSL
    try:
        st, final, body = get(url, hd, ctx=ctx)
        txt = body[:4000].decode("utf-8", "ignore")
        if "#EXTM3U" in txt:
            body_t = body.decode("utf-8", "ignore")
            best_h, best_bw, best_u, best_l = 0, 0, None, ""
            lines = body_t.splitlines()
            has_audio_group = "TYPE=AUDIO" in body_t
            for i, l in enumerate(lines):
                if l.startswith("#EXT-X-STREAM-INF"):
                    m = re.search(r"RESOLUTION=\d+x(\d+)", l)
                    h = int(m.group(1)) if m else 0
                    b = re.search(r"[^-]BANDWIDTH=(\d+)", l)
                    bw = int(b.group(1)) if b else 0
                    u = next((x.strip() for x in lines[i + 1:] if x.strip() and not x.startswith("#")), None)
                    if u and (h, bw) > (best_h, best_bw):
                        best_h, best_bw, best_u, best_l = h, bw, urllib.parse.urljoin(final, u), l
            media_url, media = final, body_t
            if best_u:  # Master-Playlist -> beste Variante laden
                _, media_url, mb = get(best_u, hd, ctx=ctx)
                media = mb.decode("utf-8", "ignore")
            seg = [x.strip() for x in media.splitlines() if x.strip() and not x.startswith("#")]
            if not seg:
                return False, 0, None, "leere Playlist"
            seg_url = urllib.parse.urljoin(media_url, seg[-1])
            if seg_url.split("?")[0].endswith((".m3u8", ".m3u")):
                _, su, sb = get(seg_url, hd, ctx=ctx)
                s2 = [x.strip() for x in sb.decode("utf-8", "ignore").splitlines() if x.strip() and not x.startswith("#")]
                if not s2:
                    return False, 0, None, "leere Unterplaylist"
                seg_url = urllib.parse.urljoin(su, s2[-1])
            if "#EXT-X-ENDLIST" in media and media.count("#EXTINF") < 30:
                return False, 0, None, "nur kurzer Clip (kein Livestream)"
            sst, _, sdata = get(seg_url, hd, limit=65536, rng=True, ctx=ctx)
            if len(sdata) < 1000:
                return False, 0, None, "Segment leer"
            ch["seg_hash"] = hashlib.md5(sdata[:65536]).hexdigest()
            audio = None
            cm = re.search(r'CODECS="([^"]+)"', best_l)
            if cm:
                audio = any(a in cm.group(1).lower() for a in AUDIO_CODECS) or ("AUDIO=" in best_l and has_audio_group)
            if audio is None and has_audio_group and best_u:
                audio = True  # Ton kommt als eigene Spur
            if audio is None and sdata[0] == 0x47:
                audio = ts_has_audio(sdata)
            if audio is False:
                return False, 0, None, "kein Ton"
            same_host = urllib.parse.urlsplit(final).netloc == urllib.parse.urlsplit(url).netloc
            return True, best_h, (best_u if best_u and same_host else url), "ok"
        if "<MPD" in txt:
            hs = [int(x) for x in re.findall(r'height="(\d+)"', body.decode("utf-8", "ignore"))]
            return True, max(hs or [0]), url, "ok (DASH)"
        if body[4:8] == b"ftyp" or final.split("?")[0].lower().endswith((".mp4", ".mkv", ".mov", ".avi", ".webm")):
            return False, 0, None, "nur kurzer Clip (z. B. Sperrhinweis)"
        if len(body) > 10000 and body[0] == 0x47 and body[188] == 0x47:
            if ts_has_audio(body) is False:
                return False, 0, None, "kein Ton"
            return True, 0, url, "ok (direkt)"
        return False, 0, None, "keine Live-Videodaten"
    except Exception as e:
        if verify and "CERTIFICATE_VERIFY_FAILED" in str(e):
            return _probe(ch, ibo_strict, verify=False)  # viele kleine Sender haben kaputte Zertifikate
        return False, 0, None, type(e).__name__ + ": " + str(e)[:80]


HOST_LIMIT = 24
_host_sem, _host_sem_lock = {}, threading.Lock()


def host_gate(url):
    """Bremse pro Host: verhindert 429-Bursts (v. a. Plex)."""
    host = urllib.parse.urlsplit(url).netloc.lower()
    limit = 8 if "plex.tv" in host else HOST_LIMIT
    with _host_sem_lock:
        s = _host_sem.get(host)
        if s is None:
            s = threading.Semaphore(limit)
            _host_sem[host] = s
    return s


def probe(ch, ibo_strict=False):
    """_probe mit Host-Bremse, 429-Backoff und einem Retry bei Timeouts."""
    with host_gate(ch["url"]):
        ok, h, best, info = _probe(ch, ibo_strict)
        if not ok and ("429" in info or "Too Many Requests" in info):
            for wait in (3, 7, 15):
                time.sleep(wait)
                ok, h, best, info = _probe(ch, ibo_strict)
                if ok or "429" not in info:
                    break
        if not ok and any(k in info for k in ("timed out", "reset", "closed", "IncompleteRead", "TimeoutError")):
            time.sleep(0.5)
            ok, h, best, info = _probe(ch, ibo_strict)
    return ok, h, best, info


# ------------------------------------------------------- Senderdatenbank -----
def load_meta():
    meta = {"cat": {}, "cc": {}, "logo": {}, "byname": {}}
    base = "https://raw.githubusercontent.com/iptv-org/api/gh-pages/"
    try:
        chs = json.loads(get(base + "channels.json", {}, limit=50_000_000)[2])
        for ch in chs:
            cid = ch["id"].lower()
            if ch.get("is_nsfw"):
                meta["cat"][cid] = ["xxx"]
                continue
            meta["cat"][cid] = ch.get("categories") or []
            meta["cc"][cid] = (ch.get("country") or "").lower()
            for nm in [ch["name"]] + (ch.get("alt_names") or []):
                meta["byname"].setdefault(((ch.get("country") or "").lower(), norm(nm)), cid)
        for lg in json.loads(get(base + "logos.json", {}, limit=50_000_000)[2]):
            k = lg["channel"].lower()
            score = (lg.get("feed") is None, lg.get("width") or 0)
            if k not in meta["logo"] or score > meta["logo"][k][0]:
                meta["logo"][k] = (score, lg["url"])
        print(f"Senderdatenbank geladen: {len(chs)} Sender")
    except Exception as e:
        print("Senderdatenbank (Logos/Kategorien) nicht ladbar:", e)
    return meta


def enrich(c, meta):
    tid = c["tvg_id"].split("@")[0].lower()
    if tid not in meta["cat"]:
        alt = meta["byname"].get((c["hint"] or "", norm(c["name"])))
        if alt:
            tid = alt
    c["cats"] = meta["cat"].get(tid, [])
    if not c["logo"] and tid in meta["logo"]:
        c["logo"] = meta["logo"][tid][1]
    # Land bestimmen: Quellen-Hinweis (Kernländer/Sprachlisten) -> Senderdatenbank -> tvg-id-Endung
    # -> Genre (Plex schreibt dort das Land rein) -> Quellen-Hinweis
    cc = c["hint"] if c["hint"] in CORE_SET else ""
    if not cc:
        cc = meta["cc"].get(tid, "")
    if not cc:
        m = re.search(r"\.([a-z]{2})$", tid)
        cc = m.group(1) if m else ""
    if not cc:
        cc = GENRE_CC.get(c["genre"].strip().lower(), "")
    if not cc:
        cc = c["hint"] or ""
    c["cc"] = cc
    c["canon"] = tid or norm(c["name"])
    c["main"] = cc in MAIN and norm(c["name"]) in MAIN[cc]
    if c["main"] and not tid:
        c["canon"] = norm(c["name"])
    gtag = c["genre"].strip().lower()
    gtag_known = bool(gtag) and gtag not in GENRE_CC  # Plex schreibt das Land in group-title, das ist kein Genre
    c["filmish"] = (c["kind"] == "film" or bool(set(c["cats"]) & {"movies", "series"})
                    or bool(FILM_GENRE.search(gtag)) or (c["kind"] == "fast" and not gtag_known))
    c["low"] = bool(set(c["cats"]) & {"shop", "religious", "legislative", "interactive"})


def assign_group(c):
    """Gruppe bestimmen. None = nicht in die Playlist (NSFW, Bezahlsender, Ballast)."""
    if c["kind"] == "adult":
        # 18+-Bereich ohne Gay-Kanäle (Wunsch des Nutzers)
        if re.search(r"\bgay\b|schwul", c["name"], re.I):
            return None
        return ADULT
    if "xxx" in c["cats"] or blocked(c["name"], c["cc"], c["kind"], c["url"]):
        return None
    cc, filmish = c["cc"], c["filmish"]
    if cc in CORE_SET:
        if filmish and not c["main"]:
            return CORE_FILM[cc]
        return CORE_GROUP[cc]
    if filmish:
        return FILM_EN if cc in EN_CC else FILM_INT
    if c["kind"] == "fast":
        return None  # nicht-englische FAST-Nachrichten/Sport/Musik aus dem Ausland: unnötiger Ballast
    if cc in EU_CC:
        return EU_R
    if cc in AM_CC:
        return AM_R
    return AF_R


def out_order():
    order = [DE, FILM_DE, AT, CH, IT, FILM_IT, RS, CORE_FILM["rs"], BA, CORE_FILM["ba"], HR, CORE_FILM["hr"],
             ME, CORE_FILM["me"], SI, CORE_FILM["si"], MK, CORE_FILM["mk"], RO, FILM_RO, MD,
             UA, FILM_UA, RU, FILM_RU, KZ, CORE_FILM["kz"], PL, FILM_PL,
             FILM_EN, FILM_INT, EU_R, AM_R, AF_R, ADULT]
    return list(dict.fromkeys(order))


# ------------------------------------------------------------------- EPG ----
EPG_REMOTE = ["https://epgshare01.online/epgshare01/epg_ripper_%s1.xml.gz" % c
              for c in ("DE", "AT", "CH", "IT", "RS", "HR", "BA", "RO", "UA", "PL", "RAKUTEN", "PLEX")]
EPG_MJH = ["https://i.mjh.nz/SamsungTVPlus/%s.xml.gz" % c for c in ("de", "at", "ch", "it")] + \
          ["https://i.mjh.nz/PlutoTV/%s.xml.gz" % c for c in ("de", "it")]


def build_epg(channels):
    """Kleine Programmzeitschrift nur für deutsche Hauptsender, die nächsten 2 Tage."""
    import gzip
    import io
    import xml.etree.ElementTree as ET
    link_file = os.path.join(HERE, "playlist_link.txt")
    if not os.path.exists(link_file):
        return ""
    want = {norm(c["name"]): (c["tvg_id"] or norm(c["name"])) for c in channels}
    try:
        st, _, raw = get("https://epgshare01.online/epgshare01/epg_ripper_DE1.xml.gz", {}, limit=400_000_000)
        data = gzip.decompress(raw)
        del raw
    except Exception as e:
        print("Programmzeitschrift nicht ladbar:", e)
        return ""
    idmap, out = {}, ET.Element("tv")
    limit = time.strftime("%Y%m%d%H%M", time.gmtime(time.time() + 2 * 86400))
    for _, el in ET.iterparse(io.BytesIO(data), events=("end",)):
        if el.tag == "channel":
            for dn in el.findall("display-name"):
                k = norm(dn.text or "")
                if k in want and el.get("id") not in idmap and want[k] not in idmap.values():
                    idmap[el.get("id")] = want[k]
                    e = ET.SubElement(out, "channel", id=want[k])
                    ET.SubElement(e, "display-name").text = dn.text
                    break
            el.clear()
        elif el.tag == "programme":
            if el.get("channel") in idmap and el.get("start", "")[:12] <= limit:
                el.set("channel", idmap[el.get("channel")])
                out.append(el)
            else:
                el.clear()
    ET.ElementTree(out).write(os.path.join(HERE, "epg_de.xml"), encoding="utf-8", xml_declaration=True)
    for c in channels:
        if not c["tvg_id"]:
            c["tvg_id"] = norm(c["name"])
    print(f"Programmzeitschrift: {len(idmap)} deutsche Sender")
    if not idmap:
        return ""
    return open(link_file, encoding="utf-8").read().strip().replace("iptv_final.m3u", "epg_de.xml")


# ---------------------------------------------------------------- Upload ----
def upload_gist(path_local):
    """Lädt die Playlist (als iptv_final.m3u + iptv_v2.m3u) und epg_de.xml in den geheimen Gist."""
    tok_file, id_file = os.path.join(HERE, "gist_token.txt"), os.path.join(HERE, "gist_id.txt")
    # GitHub Actions: secrets come from the environment; PC runs use the files.
    token = os.environ.get("GIST_TOKEN", "").strip()
    if not token and os.path.exists(tok_file):
        token = open(tok_file, encoding="utf-8").read().strip()
    if not token:
        print("(Kein GIST_TOKEN -> Upload übersprungen)")
        return
    if not token.startswith(("github_pat_", "ghp_")):
        print("(GIST_TOKEN sieht nicht wie ein GitHub-Token aus -> Upload übersprungen)")
        return
    gid = os.environ.get("GIST_ID", "").strip()
    if not gid and os.path.exists(id_file):
        gid = open(id_file, encoding="utf-8").read().strip()
    content = open(path_local, encoding="utf-8").read()
    files = {"iptv_final.m3u": {"content": content}, "iptv_v2.m3u": {"content": content}}
    epg = os.path.join(HERE, "epg_de.xml")
    if os.path.exists(epg) and time.time() - os.path.getmtime(epg) < 3600:
        files["epg_de.xml"] = {"content": open(epg, encoding="utf-8").read()}
    data = {"description": "Meine IPTV-Playlist (v2)", "files": files}
    if not gid:
        data["public"] = False
    req = urllib.request.Request("https://api.github.com/gists" + (f"/{gid}" if gid else ""),
                                 data=json.dumps(data).encode(), method="PATCH" if gid else "POST",
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "User-Agent": "iptv-builder-v2"})
    try:
        with urllib.request.urlopen(req, timeout=180, context=CTX) as r:
            res = json.load(r)
    except Exception as e:
        print("\nGist-Upload fehlgeschlagen:", e)
        return
    open(id_file, "w", encoding="utf-8").write(res["id"])
    link = f"https://gist.githubusercontent.com/{res['owner']['login']}/{res['id']}/raw/iptv_final.m3u"
    open(os.path.join(HERE, "playlist_link.txt"), "w", encoding="utf-8").write(link + "\n")
    print("\nGist aktualisiert. Link (bleibt immer gleich):\n  " + link)
    print("  v2-Datei einzeln: " + link.replace("iptv_final.m3u", "iptv_v2.m3u"))


# ------------------------------------------------------------------ Main ----
def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    pin = "--pin-best" in sys.argv
    no_epg = "--no-epg" in sys.argv
    no_upload = "--no-upload" in sys.argv
    ibo_strict = "--ibo-strict" in sys.argv
    limit = 0
    for i, a in enumerate(sys.argv):
        if a == "--limit" and i + 1 < len(sys.argv):
            limit = int(sys.argv[i + 1])
        if a == "--workers" and i + 1 < len(sys.argv):
            globals()["WORKERS"] = int(sys.argv[i + 1])
        if a == "--timeout" and i + 1 < len(sys.argv):
            globals()["TIMEOUT"] = int(sys.argv[i + 1])

    for _ in range(30):  # beim Autostart: bis zu 5 Minuten auf Internet warten
        try:
            get("https://raw.githubusercontent.com/", {}, limit=1)
            break
        except urllib.error.HTTPError:
            break
        except Exception:
            print("Warte auf Internet ...")
            time.sleep(10)

    chans = []
    for kind, hint, src, label in source_list():
        try:
            _, _, b = get(src, {}, limit=8_000_000)
            got = parse_m3u(b.decode("utf-8", "ignore"), kind, hint)
            chans += got
            print(f"{len(got):4d} Streams  {label:24s} {src.split('/')[-1]}")
        except Exception as e:
            print("Quelle nicht ladbar:", src, e)
    print(f"\n{len(chans)} Stream-Zeilen geladen")

    seen, uniq = set(), []
    for i, c in enumerate(chans):
        c["pos"] = i
        if c["url"] not in seen:
            seen.add(c["url"])
            uniq.append(c)
    if limit:
        uniq = uniq[:limit]

    # Test-Ergebnisse 12 h wiederverwenden (fuer schnelle Korrektur-Laeufe); --fresh erzwingt neue Tests
    cache_file = os.path.join(HERE, "iptv_probe_cache_v2.json")
    cache = {}
    try:
        cache_ttl = float(os.environ.get("PROBE_CACHE_HOURS", "12")) * 3600
    except ValueError:
        cache_ttl = 12 * 3600
    if "--fresh" not in sys.argv and os.path.exists(cache_file) and time.time() - os.path.getmtime(cache_file) < cache_ttl:
        try:
            cache = json.load(open(cache_file, encoding="utf-8"))
        except Exception:
            cache = {}
    todo = []
    for c in uniq:
        hit = cache.get(c["url"])
        if hit:
            c["ok"], c["h"], c["best"], c["info"] = hit[0], hit[1], hit[2], hit[3]
            if len(hit) > 4 and hit[4]:
                c["seg_hash"] = hit[4]
        else:
            todo.append(c)
    if uniq and todo and len(todo) < len(uniq):
        print(f"Test-Cache: {len(uniq) - len(todo)} Streams bekannt, {len(todo)} werden getestet")
    def save_cache():
        """Zwischenstand sichern, damit ein Abbruch nicht die ganze Testarbeit kostet."""
        try:
            tmp = cache_file + ".tmp"
            json.dump({c["url"]: [c["ok"], c["h"], c["best"], c["info"], c.get("seg_hash", "")]
                       for c in uniq if "ok" in c}, open(tmp, "w", encoding="utf-8"))
            os.replace(tmp, cache_file)
        except Exception:
            pass

    t0 = time.time()
    done = 0
    if todo:
        print(f"Teste {len(todo)} Streams mit {WORKERS} Threads (dauert ein paar Minuten) ...")
        with cf.ThreadPoolExecutor(WORKERS) as ex:
            futs = {ex.submit(probe, c, ibo_strict): c for c in todo}
            for f in cf.as_completed(futs):
                c = futs[f]
                c["ok"], h, c["best"], c["info"] = f.result()
                c["h"] = h or name_height(c["name"])
                done += 1
                if done % 100 == 0:
                    print(f"  {done}/{len(todo)}  ({time.time() - t0:.0f}s)")
                if done % 400 == 0:
                    save_cache()
    save_cache()

    # Standbild/Hinweis-Schleifen: gleiches Videostück bei 3+ verschiedenen Sendernamen
    by_hash = {}
    for c in uniq:
        if c["ok"] and c.get("seg_hash"):
            by_hash.setdefault(c["seg_hash"], set()).add(norm(c["name"]))
    for c in uniq:
        if c["kind"] != "adult" and c["ok"] and c.get("seg_hash") and len(by_hash[c["seg_hash"]]) >= 3:
            c["ok"], c["info"] = False, "Standbild/Hinweis statt Programm"

    meta = load_meta()
    cands = {}
    for c in uniq:
        if not c["ok"]:
            continue
        enrich(c, meta)
        c["out_group"] = assign_group(c)
        if c["out_group"] is None:
            continue
        key = norm(c["name"]) if c["out_group"] in INTL_GROUPS else c["canon"]
        cands.setdefault((c["out_group"], key), []).append(c)

    final = []
    for (grp, k), lst in cands.items():
        lst.sort(key=lambda c: (c["ok"], c["h"]), reverse=True)
        c = lst[0]
        c["pos"] = min(x["pos"] for x in lst)
        final.append(c)
        if c["main"] and c["ok"]:  # Backup-Quelle für Hauptsender
            alt = next((x for x in lst[1:] if x["ok"] and x["url"] != c["url"]), None)
            if alt:
                b = dict(alt, name=clean(c["name"]) + " · Backup", pos=c["pos"] + 0.5,
                         out_group=c["out_group"], logo=c["logo"], tvg_id=c["tvg_id"], main=True)
                final.append(b)

    order = out_order()
    cnt = {}
    for c in final:
        cnt[c["out_group"]] = cnt.get(c["out_group"], 0) + 1
    for c in final:  # winzige Film-Gruppen (unter 3 Sender) zurück ins Land
        if c["out_group"].startswith("🎬") and c["out_group"] not in (FILM_DE, FILM_IT, FILM_RO, FILM_EN, FILM_INT) \
                and cnt.get(c["out_group"], 0) < 3:
            if c["cc"] in CORE_SET:
                c["out_group"] = CORE_GROUP[c["cc"]]
    final = [c for c in final if c["out_group"]]

    def sort_key(c):
        oi = order.index(c["out_group"]) if c["out_group"] in order else 99
        if c["out_group"] in INTL_GROUPS:
            return (oi, not c["main"], c.get("low", False), clean(c["name"]).lower())
        return (oi, not c["main"], c.get("low", False), c["pos"])
    final.sort(key=sort_key)

    epg_url = ""
    if not no_epg:
        epg_url = build_epg([c for c in final if c["out_group"] == DE and c["main"]])
    tvg = ",".join(([epg_url] if epg_url else []) + EPG_REMOTE + EPG_MJH)

    with open(OUT_M3U, "w", encoding="utf-8") as fh:
        fh.write(f'#EXTM3U x-tvg-url="{tvg}" url-tvg="{tvg}"\n')
        for c in final:
            q = f" [{c['h']}p]" if c["h"] else ""
            nm = clean(c["name"]).replace('"', "'")
            fh.write(f'#EXTINF:-1 tvg-id="{c["tvg_id"]}" tvg-name="{nm}" tvg-logo="{c["logo"]}" '
                     f'group-title="{c["out_group"]}",{nm}{q}\n')
            for k2, v in c["headers"].items():
                fh.write(f"#EXTVLCOPT:http-{'user-agent' if k2 == 'User-Agent' else 'referrer'}={v}\n")
            fh.write((c["best"] if pin and c.get("best") else c["url"]) + "\n")

    with open(OUT_CSV, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Gruppe", "Land", "Sender", "OK", "Aufloesung", "Info", "URL"])
        for c in sorted(uniq, key=lambda c: (c.get("out_group") or "-", c["cc"] if "cc" in c else "", clean(c["name"]).lower())):
            w.writerow([c.get("out_group") or "-", c.get("cc", ""), clean(c["name"]), "ja" if c["ok"] else "NEIN",
                        c["h"] or "", c["info"], c["url"]])

    try:
        state = json.load(open(STATE_FILE, encoding="utf-8"))
    except Exception:
        state = {}
    now = time.time()
    for c in uniq:
        if c["ok"]:
            state[c["url"]] = now
    json.dump(state, open(STATE_FILE, "w", encoding="utf-8"))

    ok = sum(c["ok"] for c in uniq)
    print(f"\nFertig: {ok}/{len(uniq)} Streams laufen, {len(final)} Eintraege in iptv_v2.m3u")
    for g in order:
        n = [c for c in final if c["out_group"] == g]
        if n:
            print(f"  {g:32s} {len(n):4d}")
    if limit or len(final) < 300:
        print("\nTestlauf/wenig Sender -> kein Upload.")
        return
    if no_upload:
        print("\n--no-upload: Gist nicht angefasst.")
        return
    upload_gist(OUT_M3U)


if __name__ == "__main__":
    main()
