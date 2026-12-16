#!/usr/bin/env python3
"""Tuya IP Bekcisi - HA cekirdegi icinde command_line sensoru olarak calisir (--once).

NOT (2026-09-18): once HAOS eklentisi olarak denendi; Pi 3B (1 GB) uzerinde Docker imaj
derlemesi kutuyu iki kez yeniden baslatti. HA core konteynerinde tinytuya zaten var
(tuya_local gereksinimi), o yuzden derleme gerektirmeyen bu yol secildi.

Sorun: router DHCP ile Tuya cihazlarina yeni IP verince Tuya Local (make-all)
eski adrese baglanmaya calisir, cihaz "unavailable" olur. Entegrasyonun kendi
yeniden-bulma taramasi 2026.8.1'de kapali (#5713). Bu betik o boslugu doldurur:

  her <interval> sn:
    1. /config/.storage/core.config_entries -> tuya_local kayitlari (SALT OKUNUR)
    2. LAN taramasi (tinytuya.deviceScan): cihazlar UDP yayininda kendi id'si ve
       GERCEK IP'siyle gorunur. Yayin kaynagi adresi tek guvenilir kaynaktir
       (TCP 6668 testi guvenilmez: IR hub'lar tek istemci kabul eder, HA bagliyken
       ikinci baglanti reddedilir; ping de guvenilmez, eski IP baskasina verilebilir).
    3. Yayindaki IP kayittaki host'tan FARKLIYSA HA REST ile entegrasyonun kendi
       "options flow"u calistirilir (anahtar/protokol formun varsayilanlarindan,
       yalniz host degisir). .storage dosyasina asla dogrudan yazilmaz.
       Yayinda gorunmeyen cihaza dokunulmaz (#5713'teki yanlis guncelleme riski yok).

Ortam: SUPERVISOR_TOKEN (homeassistant_api: true) -> http://supervisor/core/api
"""
import json
import os
import signal
import socket
import sys
import time

socket.setdefaulttimeout(20)      # Tuya bulutu / HA cevap vermezse sonsuza kadar bekleme
if "--once" in sys.argv:
    # HA'nin command_timeout'u (180 sn) sureci OLDURMEZ -> 150 sn'de kendimiz cikariz (ithalat + token yoklamasi
    # dahil). print basarisiz olsa da (HA boruyu kapatmis) os._exit mutlaka calisir. (2026-11-17 denetim 5)
    def _sure_doldu(*_):
        try:
            st = json.load(open("/config/tuya_ip_bekci/state.json", encoding="utf-8"))
            out = {k: v for k, v in st.items() if k not in ("neigh", "seen")}
            out["errors"] = {**(out.get("errors") or {}), "sure": "tur 150 sn'de kesildi"}
            print(json.dumps({"state": "tamam" if not st.get("failed") else "hata", **out}, ensure_ascii=False), flush=True)
        except BaseException:
            pass
        finally:
            os._exit(0)
    signal.signal(signal.SIGALRM, _sure_doldu)
    signal.alarm(150)
import urllib.error
import urllib.request

import tinytuya

# Yapilandirma akisi (config/options flow) ucu yonetici belirteci ister; supervisor
# vekili bazen 401 dondurdu (2026-09-18 01:17). /config/tuya_ip_bekci/.token (0600) varsa
# HA'ya dogrudan uzun omurlu belirtecle gidilir, yoksa supervisor vekili + SUPERVISOR_TOKEN.
_TOKFILE = "/config/tuya_ip_bekci/.token"


def _probe(base, tok):
    try:
        r = urllib.request.Request(base + "/", headers={"Authorization": "Bearer " + tok})
        urllib.request.urlopen(r, timeout=5).read()
        return True
    except Exception:
        return False


# 2026-11-15 DERS: .token'daki anahtar iptal edilince bekci 2 ay boyunca IP kaymasini
# GORUP hicbirini duzeltemedi (her options flow 401). Artik sirayla denenir:
# dosya belirteci (80/8123) -> supervisor vekili + SUPERVISOR_TOKEN. Hangisi calisirsa o.
CORE, TOKEN, AUTH = "http://supervisor/core/api", os.environ.get("SUPERVISOR_TOKEN", ""), "yok"
_cands = []
if os.path.exists(_TOKFILE):
    _ft = open(_TOKFILE, encoding="utf-8").read().strip()
    _cands += [(f"http://127.0.0.1:{_p}/api", _ft, f"dosya:{_p}") for _p in (80, 8123)]
if os.environ.get("SUPERVISOR_TOKEN"):
    _cands.append(("http://supervisor/core/api", os.environ["SUPERVISOR_TOKEN"], "supervisor"))
for _b, _t, _n in _cands:
    if _probe(_b, _t):
        CORE, TOKEN, AUTH = _b, _t, _n
        break
OPTS = {}
try:
    OPTS = json.load(open("/data/options.json"))
except Exception:
    pass
INTERVAL = int(OPTS.get("interval", 120))
SCAN_SECONDS = int(OPTS.get("scan_seconds", 20))
ENTRIES_FILE = "/config/.storage/core.config_entries"
STATE_FILE = "/config/tuya_ip_bekci/state.json"
# Tuya yayini YAPMAYAN ama HA'nin ulasmasi gereken sabit-IP cihazlar (Deco mesh ARP'a cevap
# vermedigi icin bunlara da kalici komsu kaydi gerekir). 2026-09-18: host/core restart sonrasi
# Daikin Pi ping sensoru "off" kaliyordu, cihazlar "cevrimdisi" oluyordu.
STATIC_NEIGH = {
    "192.168.1.26":  "AA:BB:CC:DD:EE:03",   # ESP32 S3 (isi pompasi + tesisat + RTSP :8554), kendi MAC'i. Pi Zero (AA:BB:CC:DD:EE:04) bu IP'yi KULLANMAZ; baska is icin acilabilir
}


def log(msg):
    print(time.strftime("%H:%M:%S ") + msg, flush=True, file=sys.stderr if "--once" in sys.argv else sys.stdout)


def api(path, body=None, method=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(CORE + path, data=data,
                                 method=method or ("POST" if data is not None else "GET"),
                                 headers={"Authorization": "Bearer " + TOKEN,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        return {"http_error": e.code, "body": e.read().decode(errors="replace")[:200]}
    except Exception as e:                 # zaman asimi/baglanti kopmasi turu cokertmesin (2026-11-16 denetim)
        return {"error": f"{type(e).__name__}: {str(e)[:150]}"}


def tuya_local_entries():
    try:
        ce = json.load(open(ENTRIES_FILE, encoding="utf-8"))
    except Exception as e:
        log(f"config_entries okunamadi: {e}")
        return []
    out = []
    for e in ce.get("data", {}).get("entries", []):
        if e.get("domain") != "tuya_local" or e.get("disabled_by"):
            continue
        d = {**e.get("data", {}), **e.get("options", {})}
        if d.get("device_id") and d.get("host"):
            out.append({"entry_id": e["entry_id"], "title": e.get("title"),
                        "device_id": d["device_id"], "host": d["host"],
                        "local_key": d.get("local_key"), "version": d.get("protocol_version")})
    return out



# ------------------------------------------------------------------ ARP / komsu tablosu
# Tuya modulleri ARP isteklerine cevap vermiyor (2026-09-18 kaniti: HAOS'ta .118/.213/.156/
# .236 icin "probes 6 FAILED", PC'den ayni cihazlara baglanilabiliyor). Kernel komsu kaydini
# yalniz ARP cevabindan ogrenir; cihazin kendi UDP yayinindan OGRENMEZ. Cozum: yayin
# cercevelerini ham soketten dinleyip kaynak MAC'i almak ve komsu tablosuna KALICI yazmak.
# Eski/degisen kayitlar state.json'daki listeden takip edilip silinir.
import struct
import subprocess
import threading

def default_iface():
    try:
        out = subprocess.run(["ip", "-4", "route", "show", "default"], capture_output=True, text=True, timeout=5).stdout
        for tok_i, tok in enumerate(out.split()):
            if tok == "dev":
                return out.split()[tok_i + 1]
    except Exception:
        pass
    return "eth0"


def sniff_macs(seconds, result):
    """UDP 6666/6667 yayinlarinin kaynak IP -> MAC eslesmesini toplar (AF_PACKET, root)."""
    try:
        sk = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800))
        sk.settimeout(1.0)
    except Exception as e:
        log(f"ham soket acilamadi: {e}")
        return
    end = time.time() + seconds
    while time.time() < end:
        try:
            frame, meta = sk.recvfrom(2048)
        except socket.timeout:
            continue
        except OSError:
            break
        if len(frame) < 42:
            continue
        src_mac = ":".join(f"{b:02x}" for b in frame[6:12])
        ihl = (frame[14] & 0x0F) * 4
        if frame[23] != 17:            # UDP degil
            continue
        udp = 14 + ihl
        dport = struct.unpack("!H", frame[udp + 2:udp + 4])[0]
        if dport not in (6666, 6667, 7000):
            continue
        src_ip = ".".join(str(b) for b in frame[26:30])
        result[src_ip] = src_mac + "@" + (meta[0] if meta else "?")
    sk.close()


def neigh_show(ip):
    try:
        return subprocess.run(["ip", "neigh", "show", ip], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        return ""


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nl_neigh   # busybox ip'de neigh add/replace yok -> netlink


def neigh_set(ip, mac, iface):
    try:
        return nl_neigh.neigh_set(ip, mac, iface) == 0
    except Exception as e:
        log(f"neigh_set {ip}: {e}")
        return False


def neigh_del(ip, iface):
    try:
        nl_neigh.neigh_del(ip, iface)
    except Exception:
        pass


def load_state():
    try:
        return json.load(open(STATE_FILE, encoding="utf-8"))
    except Exception:
        return {}


def scan():
    """device_id -> ip ve ip -> mac (yayin dinleme ayni surede)."""
    macs = {}
    t = threading.Thread(target=sniff_macs, args=(SCAN_SECONDS + 2, macs), daemon=True)
    t.start()
    try:
        devs = tinytuya.deviceScan(False, SCAN_SECONDS, poll=False)  # poll=False: cihaza TCP acma (tek oturum yuvasini calmaz)
    except OSError as e:
        log(f"tarama hatasi: {e}")
        devs = {}
    t.join(timeout=SCAN_SECONDS + 5)
    return {d.get("gwId"): ip for ip, d in devs.items() if d.get("gwId")}, macs


def form_defaults(r):
    d = {}
    for f in r.get("data_schema", []):
        if "default" in f:
            d[f["name"]] = f["default"]
        elif isinstance(f.get("description"), dict) and "suggested_value" in f["description"]:
            d[f["name"]] = f["description"]["suggested_value"]
    return d


LAST_ERR = {}


def relocate(entry, new_ip):
    return set_options(entry, {"host": new_ip})


def set_options(entry, changes):
    """tuya_local options flow ile alan(lar) degistir (host / local_key). HA baglantiyi test eder."""
    r = api("/config/config_entries/options/flow", {"handler": entry["entry_id"]})
    fid = r.get("flow_id")
    if not fid or r.get("step_id") != "user":
        LAST_ERR[entry["title"]] = f"options flow acilamadi: {str(r)[:120]}"
        log(f"  {entry['title']}: {LAST_ERR[entry['title']]}")
        return False
    r = api(f"/config/config_entries/options/flow/{fid}", {**form_defaults(r), **changes}, timeout=60)
    n = 0
    while r.get("type") == "form" and not r.get("errors") and n < 4:
        n += 1
        r = api(f"/config/config_entries/options/flow/{fid}", form_defaults(r))
    if r.get("type") == "create_entry":
        # options degisince tuya-local girisi kendisi yeniden yukler; yalniz 20 sn icinde "loaded"
        # olmazsa elle yukle (cift reload yeni kurulan baglantiyi kesmesin - 2026-11-16 denetim)
        for _ in range(10):
            time.sleep(2)
            cur = api("/config/config_entries/entry?domain=tuya_local")
            stt = next((c.get("state") for c in cur if c.get("entry_id") == entry["entry_id"]), None)                 if isinstance(cur, list) else None
            if stt == "loaded":
                return True
        api(f"/config/config_entries/entry/{entry['entry_id']}/reload", {})
        return True
    LAST_ERR[entry["title"]] = f"flow {r.get('type')} errors={r.get('errors')}"
    log(f"  {entry['title']}: {LAST_ERR[entry['title']]} -> sonraki turda tekrar")
    if r.get("type") == "form":
        api(f"/config/config_entries/options/flow/{fid}", method="DELETE")
    return False


# ------------------------------------------------------------------ AKTIF IP ARAMA (2026-11-16)
# Yayin YAPMAYAN sabit-IP'li cihaz (vanalar, Dalgic) kopunca yeni IP'si yayindan ogrenilemez.
# Cozum: LAN'daki BILINMEYEN adreslerde 6668'i dene, acik olanda cihazin KENDI local_key'i ile
# durum iste -> anahtari kabul eden adres o cihazdir (baska cihazla karisamaz).
# Calisan cihazlarin adreslerine DOKUNULMAZ (tek oturum yuvalarini calmamak icin).
PROBE_EVERY = 540        # ayni cihaz icin ~10 dk'da bir (scan_interval 600 ile cakisip 20 dk'ya kaymasin)


def _subnet_prefix():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("192.168.1.1", 9))
        ip = s.getsockname()[0]; s.close()
        return ip.rsplit(".", 1)[0] + ".", ip
    except Exception:
        return "192.168.2.", "192.168.1.10"


def _port_open(ip, port=6668, t=1.2):
    s = socket.socket(); s.settimeout(t)
    try:
        s.connect((ip, port)); return True
    except Exception:
        return False
    finally:
        s.close()


def _is_device_once(ip, e, v):
    d = tinytuya.Device(e["device_id"], ip, e["local_key"], version=v)
    d.set_socketTimeout(3); d.set_socketRetryLimit(2)
    try:
        d.set_socketRetryDelay(0)
    except Exception:
        pass
    try:
        r = d.status()
    finally:
        try:
            d.close()
        except Exception:
            pass
    return isinstance(r, dict) and "dps" in r


def _is_device(ip, e, pool, deadline):
    """Her surum denemesi en cok 6 sn; toplam butce `deadline`i asmaz."""
    # Kayitli surum varsa YALNIZ o denenir: yanlis anahtar o surumde kesin 914 verir, diger
    # surumleri denemek butceyi bosa harcar (2026-11-16 testi: .177'de 18 sn yandi).
    try:
        vers = [float(e["version"])] if e.get("version") not in (None, "", "auto") else [3.5, 3.4, 3.3]
    except (TypeError, ValueError):
        vers = [3.5, 3.4, 3.3]
    for v in vers:
        left = deadline - time.time()
        if left <= 1:
            return False
        try:
            if pool.submit(_is_device_once, ip, e, v).result(timeout=min(6, left)):
                return True
        except Exception:
            pass
    return False


def active_probe(entries, found, states, prev):
    """Kopuk + sabit IP'li + yayinda olmayan girisler icin LAN'da cihazi anahtariyla bul."""
    from concurrent.futures import ThreadPoolExecutor
    last = dict(prev.get("probe_last", {}))
    now = time.time()
    deadline = now + 35                  # TUM arama (port taramasi dahil) 35 sn'yi asmaz
    targets = [e for e in entries
               if str(e["host"]).lower() != "auto" and e["device_id"] not in found
               and e.get("local_key") and states.get(e["entry_id"]) != "loaded"
               and now - float(last.get(e["entry_id"], 0)) > PROBE_EVERY]
    if not targets:
        return [], last
    targets.sort(key=lambda e: float(last.get(e["entry_id"], 0)))
    pre, me = _subnet_prefix()
    # calisan cihazlarin adresleri ASLA denenmez: bu turda yayindakiler + ONCEKI turlarda gorulen
    # tum cihaz adresleri + komsu kayitlari (bagli Tuya cihazi yayini kesebilir; 2026-11-16 denetim)
    tids = {e["device_id"] for e in targets}
    seen = {**prev.get("seen", {}), **prev.get("found", {})}
    busy = set(found.values()) | {ip for did, ip in seen.items() if did not in tids}
    busy |= {me, pre + "1", pre + "26"}
    busy |= {e["host"] for e in entries
             if str(e["host"]).lower() != "auto" and states.get(e["entry_id"]) == "loaded"}
    cands = [pre + str(i) for i in range(2, 255) if pre + str(i) not in busy]
    with ThreadPoolExecutor(64) as ex:
        open_ips = [ip for ip, ok in zip(cands, ex.map(_port_open, cands)) if ok]
    result = []
    pool = ThreadPoolExecutor(4)
    try:
        for e in targets:
            if time.time() > deadline:
                break                    # aranmayan hedef "arandi" sayilmaz -> sonraki turda once o
            last[e["entry_id"]] = now
            for ip in list(open_ips):
                if time.time() > deadline:
                    break
                if _is_device(ip, e, pool, deadline):
                    result.append((e, ip))
                    open_ips.remove(ip)
                    break
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return result, last


# ------------------------------------------------------------------ ANAHTAR YENILEME (2026-11-16)
# Cihaz Tuya uygulamasinda sifirlanip yeniden eslenirse local_key degisir: IP dogru olsa da HA baglanamaz.
# Kopuk girisler icin guncel anahtar Tuya bulutundan alinir; farkliysa options flow ile yazilir.
KEY_EVERY = 1800         # ayni cihaz icin en sik 30 dk'da bir bulut sorgusu
KEY_CREDS = "/config/evim_tuya/tuya_iot.json"


def key_refresh(entries, states, prev, found=None):
    last = dict(prev.get("key_last", {}))
    now = time.time()
    # bulut durumu henuz bilinmeyen kopuk cihaz hemen sorgulanir (teshis satiri eksik kalmasin), digerleri 30 dk'da bir
    targets = [e for e in entries if states.get(e["entry_id"]) not in (None, "loaded")
               and (now - float(last.get(e["entry_id"], 0)) > KEY_EVERY or e["title"] not in prev.get("bulut", {}))]
    online = {}                           # baslik -> Tuya bulutuna gore cevrimici mi (teshis: elektrik/Wi-Fi)
    if not targets:
        return [], last, online
    try:
        cfg = json.load(open(KEY_CREDS, encoding="utf-8"))
        cloud = tinytuya.Cloud(apiRegion=cfg.get("region", "eu"), apiKey=cfg["access_id"],
                               apiSecret=cfg["access_secret"])
    except Exception as ex:
        LAST_ERR["anahtar"] = f"bulut baglantisi yok: {str(ex)[:100]}"
        return [], last, online
    done = []
    for e in targets:
        last[e["entry_id"]] = now
        try:
            r = cloud.cloudrequest(f"/v1.0/devices/{e['device_id']}")
            k = (r or {}).get("result", {}).get("local_key") if (r or {}).get("success") else None
            if (r or {}).get("success") and "online" in r.get("result", {}):
                online[e["title"]] = bool(r["result"]["online"])
        except Exception:
            k = None
        if not k or k == e.get("local_key"):
            continue                      # anahtar ayni -> sorun anahtar degil (IP/guc/Wi-Fi)
        log(f"{e['title']}: local_key degismis (cihaz yeniden eslenmis) -> guncelleniyor")
        ch = {"local_key": k}
        ip = (found or {}).get(e["device_id"])
        if ip and str(e.get("host", "")).lower() != "auto" and ip != e.get("host"):
            ch["host"] = ip                   # yeniden eslenen cihaz yeni IP de almis olabilir
        if set_options(e, ch):
            done.append(e["title"])
        else:
            LAST_ERR[e["title"] + " (anahtar)"] = "yeni anahtar yazilamadi (cihaz ulasilamiyor olabilir)"
    return done, last, online


# ------------------------------------------------------------------ pano icin cihaz IP haritasi
# (2026-12-03 Ev sahibi: "HA'daki tum kartlarin icine IP adresleri yazsin, anlik, gercek")
# HA cihaz kimligi -> IP. Oncelik: canli Tuya yayini > canli ARP/komsu (MAC) > entegrasyon
# adresi (host) > son gorulen yayin > bilinen sabit. Yalniz okur; hicbir seyi degistirmez.
DEVREG_FILE = "/config/.storage/core.device_registry"
# Tuya yerel yayini OLMAYAN cihazlarin MAC'i (IP her turda ARP tablosundan canli okunur)
TUYA_MAC = {
    "ornek_tuya_cihaz_id_08": "AA:BB:CC:DD:EE:04",   # PI ZERO 2 W (TuyaLink, Daikin Pi)
    "ornek_tuya_cihaz_id_06": "AA:BB:CC:DD:EE:03",   # SU SEVIYESI (ESP32 TuyaLink)
    "ornek_tuya_cihaz_id_18": "AA:BB:CC:DD:EE:08",   # GUNES ENERJISI SU SICAKLIGI (pilli; MAC Smart Life cihaz bilgisinden 2026-12-03)
    "ornek_tuya_cihaz_id_19": "AA:BB:CC:DD:EE:09",   # Havuz Suyu Sicakligi (pilli)
}
# Tuya IR alt cihazlari (klima/TV kumandasi) kendi IP'si olmaz -> komutu ileten IR kutusunun IP'si
# (bulut gateway_id, 2026-12-03)
IR_HUB = {
    "ornek_tuya_cihaz_id_03": "ornek_tuya_cihaz_id_13",   # GREE KLIMA -> Ek oda
    "ornek_tuya_cihaz_id_16": "ornek_tuya_cihaz_id_11",   # SAMSUNG TV -> Oturma
    "ornek_tuya_cihaz_id_17": "ornek_tuya_cihaz_id_11",   # OTURMA TV -> Oturma
    "ornek_tuya_cihaz_id_02": "ornek_tuya_cihaz_id_11",   # GREE KLIMA -> Oturma
    "ornek_tuya_cihaz_id_04": "ornek_tuya_cihaz_id_09",   # GREE KLIMA -> Ev sahibi oda (Bodrum)
    "ornek_tuya_cihaz_id_05": "ornek_tuya_cihaz_id_10",   # GREE KLIMA -> Ust arka
    "ornek_tuya_cihaz_id_01": "ornek_tuya_cihaz_id_12",   # GREE KLIMA -> Yatak
    "ornek_tuya_cihaz_id_14": "ornek_tuya_cihaz_id_12",   # LG TV -> Yatak
    "ornek_tuya_cihaz_id_15": "ornek_tuya_cihaz_id_12",   # YATAK TV -> Yatak
}
# ARP'ta gorunmezse son bilinen (Ev sahibi 2026-12-03: gunes .217)
BILINEN_IP = {"ornek_tuya_cihaz_id_18": "192.168.1.31", "ornek_tuya_cihaz_id_99": "192.168.1.32"}
import html
_IP_RE = __import__("re").compile(r"(?:\d{1,3}\.){3}\d{1,3}")


def _arp_table():
    """mac -> ip (yalniz IPv4, FAILED/INCOMPLETE haric)."""
    out = {}
    try:
        txt = subprocess.run(["ip", "-4", "neigh", "show"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return out
    for ln in txt.splitlines():
        p = ln.split()
        if "lladdr" in p and not any(s in p for s in ("FAILED", "INCOMPLETE")):
            out[p[p.index("lladdr") + 1].lower()] = p[0]
    return out


def _host_ip():
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", default_iface()],
                             capture_output=True, text=True, timeout=5).stdout
        m = _IP_RE.search(out.split("inet", 1)[1]) if "inet" in out else None
        return m.group(0) if m else None
    except Exception:
        return None


def device_ips(entries, found, seen):
    try:                                   # pano bilgisi bekcinin asil isini asla bozmasin
        return _device_ips(entries, found, seen)
    except Exception as ex:
        LAST_ERR["ipler"] = str(ex)[:120]
        return {}


def _device_ips(entries, found, seen):
    try:
        devs = json.load(open(DEVREG_FILE, encoding="utf-8"))["data"]["devices"]
        ces = {e["entry_id"]: e for e in json.load(open(ENTRIES_FILE, encoding="utf-8"))["data"]["entries"]}
    except Exception as ex:
        LAST_ERR["ipler"] = str(ex)[:120]
        return {}
    arp = _arp_table()
    host = {e["device_id"]: e["host"] for e in entries if str(e["host"]).lower() != "auto"}
    hip = _host_ip()
    canli = set(found.values()) | set(arp.values())
    res = {}
    for d in devs:
        if d.get("disabled_by"):
            continue
        ip = None
        ids = [tuple(i) for i in d.get("identifiers") or []]
        doms = {i[0] for i in ids}
        for dom, ident in ids:
            if dom in ("tuya", "tuya_local"):
                ident = IR_HUB.get(ident, ident)
                ip = found.get(ident) or (arp.get(TUYA_MAC[ident]) if ident in TUYA_MAC else None) \
                    or host.get(ident) or seen.get(ident) or BILINEN_IP.get(ident)
            elif ident in BILINEN_IP:
                ip = BILINEN_IP[ident]
            if ip:
                break
        if not ip:
            for kind, val in d.get("connections") or []:
                if kind == "mac" and str(val).lower() in arp:
                    ip = arp[str(val).lower()]
                    break
        if not ip:
            ents = list(d.get("config_entries") or [d.get("primary_config_entry") or d.get("config_entry_id")])
            nm = str(d.get("name_by_user") or d.get("name") or "").strip().lower()
            if "cast" in doms and nm:    # Cast TV'nin IP'si yok -> ayni adli TV entegrasyonu girisi
                ents += [k for k, e in ces.items() if e.get("domain") in ("webostv", "samsungtv")
                         and html.unescape(str(e.get("title") or "")).strip().lower().startswith(nm)]
            for eid in ents:
                e = ces.get(eid) or {}
                dd = {**e.get("data", {}), **e.get("options", {})}
                if str(dd.get("mac") or "").lower() in arp:
                    ip = arp[str(dd["mac"]).lower()]
                    break
                for k in ("host", "ip_address", "ip", "url"):
                    m = _IP_RE.search(str(dd.get(k) or ""))
                    # kayittaki eski adres su an baska (canli) bir cihazdaysa yanlis IP yazma
                    if m and m.group(0) not in canli:
                        ip = m.group(0)
                        break
                if ip:
                    break
        if not ip:
            m = _IP_RE.search(str(d.get("configuration_url") or "")) or _IP_RE.fullmatch(str(d.get("name") or ""))
            ip = m.group(0) if m else None
        if not ip and doms & {"hassio", "rpi_power", "systemmonitor", "uptime", "backup"}:
            ip = hip
        if ip:
            res[d["id"]] = ip
    return res


def save_state(st):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        tmp = STATE_FILE + ".tmp"          # yarim yazilmis dosya kalmasin (elektrik kesintisi)
        with open(tmp, "w") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass


def one_round(fixed_total=0, verbose=True):
    prev = load_state()
    entries = tuya_local_entries()
    found, macs = scan()
    iface = default_iface()
    # --- komsu tablosu: yayinda gorulen her tuya_local cihazi icin kalici MAC kaydi
    neigh_created = dict(prev.get("neigh", {}))   # ip -> mac (bizim yazdiklarimiz)
    neigh_fixed = []
    want = {}
    for e in entries:
        ip = found.get(e["device_id"])
        mac = macs.get(ip) if ip else None
        if ip and mac:
            want[ip] = mac.split("@")[0]
    for ip, mac in STATIC_NEIGH.items():
        want.setdefault(ip, mac)
    for ip, mac in want.items():
        cur = neigh_show(ip)
        if (f"lladdr {mac}" in cur) and ("PERMANENT" in cur or "REACHABLE" in cur):
            neigh_created[ip] = mac
            continue
        if neigh_set(ip, mac, iface):
            neigh_created[ip] = mac
            neigh_fixed.append(f"{ip}={mac}")
            if verbose:
                log(f"komsu kaydi yazildi: {ip} -> {mac} ({iface})")
    # Eski kalici kaydi YALNIZ celiski gorulurse sil (2026-11-15 denetim): o IP'de baska MAC
    # goruldu ya da bu MAC baska IP'de goruldu. "20 sn yayin duyulmadi" silme sebebi DEGIL -
    # bagli Tuya cihazlari yayini keser; kaydi silmek ARP'a cevap vermeyen cihazi koparir.
    seen_ip_for_mac = {v.split("@")[0]: k for k, v in macs.items()}
    for ip, mac in list(neigh_created.items()):
        if ip in STATIC_NEIGH:
            continue
        other = macs.get(ip, "").split("@")[0]
        if (other and other != mac) or (mac in seen_ip_for_mac and seen_ip_for_mac[mac] != ip):
            neigh_del(ip, iface)
            neigh_created.pop(ip, None)
            if verbose:
                log(f"eski komsu kaydi silindi (celiski): {ip}")
    # --- IP degisimi: kayittaki host != yayindaki ip
    # host "Auto" = tuya_local cihazi her baglantida UDP yayinindan kendisi bulur (token'siz,
    # kalici yol, 2026-11-15). Bunlara DOKUNMA; yalniz sabit IP'li girisler duzeltilir.
    moved = [(e, found[e["device_id"]]) for e in entries
             if str(e["host"]).lower() != "auto"
             and found.get(e["device_id"]) and found[e["device_id"]] != e["host"]]
    missing = [e["title"] for e in entries if e["device_id"] not in found]
    # aktif arama: kopuk + yayinda olmayan sabit-IP'li cihazlar
    try:
        cur = api("/config/config_entries/entry?domain=tuya_local")
        states = {c["entry_id"]: c["state"] for c in cur} if isinstance(cur, list) else {}
    except Exception:
        states = {}
    # yuklu gorunup TUM varliklari kopuk olan girisler de hedef (2026-11-16 denetim)
    try:
        upl = api("/template", {"template": "{% set ns = namespace(up=[]) %}{% for s in states if s.state != 'unavailable' %}"
                                            "{% set e = config_entry_id(s.entity_id) %}{% if e and e not in ns.up %}"
                                            "{% set ns.up = ns.up + [e] %}{% endif %}{% endfor %}{{ ns.up | to_json }}"})
        upl = json.loads(upl) if isinstance(upl, str) else upl
        if isinstance(upl, list):
            for eid in list(states):
                if states[eid] == "loaded" and eid not in upl:
                    states[eid] = "loaded_but_down"
    except Exception:
        pass
    probed, probe_last = ([], prev.get("probe_last", {}))
    if states:
        try:
            probed, probe_last = active_probe(entries, found, states, prev)
        except Exception as ex:
            LAST_ERR["aktif_arama"] = str(ex)[:120]
    for e, ip in probed:
        if ip != e["host"]:
            moved.append((e, ip))
    keyed, key_last, online = ([], prev.get("key_last", {}), {})
    down = {e["title"] for e in entries if states and states.get(e["entry_id"]) not in (None, "loaded")}
    if states:
        try:
            keyed, key_last, online = key_refresh(entries, states, prev, found)
        except Exception as ex:
            LAST_ERR["anahtar"] = str(ex)[:120]
    fixed, failed = [], []
    t_start = time.time()
    for e, new_ip in moved:
        if time.time() - t_start > 55:
            failed.append(e["title"] + " (sure doldu, sonraki tur)")
            continue
        if verbose:
            log(f"{e['title']}: {e['host']} -> {new_ip} guncelleniyor")
        if relocate(e, new_ip):
            fixed.append(f"{e['title']} -> {new_ip}")
        else:
            failed.append(e["title"])
    st = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "iface": iface, "entries": len(entries),
          "lan_devices": len(found), "macs_seen": len(macs), "neigh_fixed": neigh_fixed,
          "macs": macs, "found": found,
          "neigh": neigh_created, "moved": [e["title"] for e, _ in moved],
          "fixed": fixed, "failed": failed, "not_broadcasting": missing,
          "auth": AUTH, "errors": dict(LAST_ERR), "probe_last": probe_last,
          "key_last": key_last, "keyed": keyed,
          # kopuk cihazin bulut durumu (dondugunde listeden duser) -> bildirimde "elektrik/Wi-Fi yok" teshisi
          "bulut": {t: v for t, v in {**prev.get("bulut", {}), **online}.items() if t in down},
          "bulut_cevrimdisi": sorted(t for t, v in {**prev.get("bulut", {}), **online}.items() if t in down and v is False),
          "seen": {**prev.get("seen", {}), **found},
          "ipler": device_ips(entries, found, {**prev.get("seen", {}), **found}),
          "probed": [f"{e['title']} -> {ip}" for e, ip in probed],
          "fixed_total": (prev.get("fixed_total", 0) if fixed_total == 0 else fixed_total) + len(fixed)}
    save_state(st)
    return st


DIAG_FLAG = "/config/tuya_ip_bekci/diag.cmd"


def run_diag():
    """Bakim: diag.cmd dosyasindaki kabuk komutlarini HA cekirdek konteynerinde calistirir,
    ciktiyi diag.out'a yazar. (HAOS'ta core konteynerine baska yoldan girilemiyor.)"""
    if not os.path.exists(DIAG_FLAG):
        return
    try:
        cmd = open(DIAG_FLAG, encoding="utf-8").read()
        os.remove(DIAG_FLAG)
        r = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, timeout=60)
        open("/config/tuya_ip_bekci/diag.out", "w", encoding="utf-8").write(
            time.strftime("%H:%M:%S") + chr(10) + r.stdout + ((chr(10) + "[stderr]" + chr(10) + r.stderr) if r.stderr else ""))
    except Exception as e:
        open("/config/tuya_ip_bekci/diag.out", "w").write(f"diag hata: {e}")


def main():
    # ayni anda tek worker (10 dk dongu + bekci tetigi cakismasin); kilit doluysa son durumu yayinla
    import fcntl
    lock = open("/config/tuya_ip_bekci/.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        if "--once" in sys.argv:
            st = load_state()
            out = {k: v for k, v in st.items() if k not in ("neigh", "seen")}
            print(json.dumps({"state": "tamam" if not st.get("failed") else "hata", **out}, ensure_ascii=False))
        return 0
    run_diag()
    if not TOKEN:
        log("token yok - yalniz komsu tablosu bakimi yapilacak")
    if "--once" in sys.argv:
        st = one_round(verbose=False)
        # command_line sensoru: tek satir JSON
        out = {k: v for k, v in st.items() if k not in ("neigh", "seen")}
        out["neigh_count"] = len(st.get("neigh", {}))
        print(json.dumps({"state": "duzeltildi" if (st["fixed"] or st["neigh_fixed"] or st.get("keyed")) else ("hata" if st["failed"] else "tamam"), **out},
                         ensure_ascii=False))
        return 0
    log(f"basladi: interval={INTERVAL}s scan={SCAN_SECONDS}s")
    total = 0
    while True:
        st = one_round(total)
        total = st["fixed_total"]
        if not st["moved"]:
            log(f"tamam: {st['entries']} kayit, LAN'da {st['lan_devices']} cihaz, IP degisikligi yok")
        time.sleep(INTERVAL)


if __name__ == "__main__":
    sys.exit(main())
