"""Otomasyon denetcisi: HA'yi 60 sn'de bir yoklar; yalniz OLAY ve OTOMASYON HATASI satiri yazar.
Elle mudahale ETMEZ. Kural: bir tuya_local girisi kopunca bekci (evim_tuya_yerel_bekcisi) ~1 dk icinde
reload denemeli; 30 dk+ kopuklukta bildirim (input_text.evim_tuya_kopuk_son) dolmali; cihaz donunce kayit."""
import json, os, sys, time, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, r"araclar")
import haapi
from ha_ws import ws_session

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "denetci_state.json")


def emit(m):
    print(time.strftime("%H:%M ") + m, flush=True)


def load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {"down": {}, "api_down": 0}


def save(s):
    json.dump(s, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def reloads_since(title, since_iso):
    try:
        lb = haapi.api(f"/logbook/{since_iso}", timeout=30)
        return sum(1 for e in lb if e.get("name") == "Tuya Bekçisi" and (e.get("message") or "").strip() == "yeniden yüklendi: " + title)
    except Exception:
        return -1


def one(s):
    try:
        entries = haapi.api("/config/config_entries/entry?domain=tuya_local", timeout=15)
        states = haapi.api("/states", timeout=30)
        assert isinstance(entries, list) and isinstance(states, list)
    except Exception:
        s["api_down"] = s.get("api_down", 0) + 1
        if s["api_down"] == 3:
            emit("HA API 3 dk'dir cevap vermiyor (HA yeniden basliyor ya da Pi takildi)")
        return
    if s.get("api_down", 0) >= 3:
        emit("HA API geri geldi")
    s["api_down"] = 0
    res, _ = ws_session("192.168.1.10", 80, haapi.TOK, [{"type": "config/entity_registry/list"}])
    ent_entry = {e["entity_id"]: e.get("config_entry_id") for e in res[0]["result"]}
    up = {ent_entry.get(x["entity_id"]) for x in states if x["state"] not in ("unavailable", "unknown")}
    st = {x["entity_id"]: x for x in states}
    try:
        uptime = (utcnow() - dt.datetime.fromisoformat(st["sensor.uptime"]["state"])).total_seconds()
    except Exception:
        uptime = 99999
    now = utcnow()
    titles = {e["entry_id"]: e["title"] for e in entries}
    downnow = {e["entry_id"] for e in entries if not e.get("disabled_by") and (e["state"] != "loaded" or e["entry_id"] not in up)}
    # yeni kopmalar
    for eid in downnow:
        if eid not in s["down"]:
            # kopma ani: HA'daki varliklarin last_changed'i (izleyici sonradan baslasa da dogru yas)
            lc = [x["last_changed"] for x in states if ent_entry.get(x["entity_id"]) == eid and x["state"] in ("unavailable", "unknown")]
            t0 = min(lc) if lc else now.isoformat()
            s["down"][eid] = {"t": t0, "title": titles.get(eid, eid), "flags": []}
            emit(f"KOPTU: {titles.get(eid, eid)} (giris durumu: {next(e['state'] for e in entries if e['entry_id'] == eid)})")
    # devam eden kopmalar: otomasyon kontrolu
    for eid, d in list(s["down"].items()):
        t0 = dt.datetime.fromisoformat(d["t"]); age = (now - t0).total_seconds()
        if eid not in downnow:
            n = reloads_since(d["title"], d["t"])
            emit(f"DONDU: {d['title']} {age/60:.1f} dk sonra (bekci denemesi: {n})")
            s["down"].pop(eid)
            continue
        if uptime < 780:
            continue                           # acilis: bekci bilerek bekliyor
        estate = next((e["state"] for e in entries if e["entry_id"] == eid), "")
        if estate == "setup_in_progress" and age < 900 and "ilk" not in d["flags"]:
            continue                           # HA hala kuruyor: reload yapilamaz, bekci bilerek bekler
        # acilistan sonra bekci 600 sn bilerek bekler, ilk deneme ~10-11. dk (tasarim, 2026-11-17 Ev sahibi istegi) -> uptime<780 atlanir
        if age > (330 if uptime < 900 else 150) and "ilk" not in d["flags"]:
            n = reloads_since(d["title"], d["t"])
            if n == 0:
                emit(f"OTOMASYON HATASI: {d['title']} {age/60:.1f} dk kopuk, bekci HIC denemedi")
            d["flags"].append("ilk")
        if age > 2100 and "bildirim" not in d["flags"] and uptime > 2400:
            son = st.get("input_text.evim_tuya_kopuk_son", {}).get("state", "")
            if d["title"] not in (son or ""):
                emit(f"OTOMASYON HATASI: {d['title']} 35 dk kopuk, bildirim listesinde YOK (son='{son}')")
            d["flags"].append("bildirim")
        if age > 3600 and "saat" not in d["flags"]:
            emit(f"UZUN KOPUKLUK: {d['title']} 60 dk+ (bekci denemesi: {reloads_since(d['title'], d['t'])}) - cihaz/Wi-Fi kaynakli olabilir")
            d["flags"].append("saat")
    # IP bekcisi sagligi
    ib = st.get("sensor.tuya_ip_bekcisi", {})
    bad = ib.get("state") in ("hata",) or (ib.get("attributes", {}).get("errors") or {})
    if bad and not s.get("ipbad"):
        emit(f"IP BEKCISI SORUNLU: {ib.get('state')} {ib.get('attributes', {}).get('errors')}")
    s["ipbad"] = bool(bad)


def main():
    s = load()
    end = time.time() + float(sys.argv[1]) if len(sys.argv) > 1 else None
    while end is None or time.time() < end:
        try:
            one(s)
        except Exception as e:
            emit(f"denetci ic hata: {type(e).__name__}: {str(e)[:120]}")
        save(s)
        time.sleep(60)


if __name__ == "__main__":
    main()
