"""Su deposu: Tuya bulut otomasyonlarini HA ayarlariyla AYNI tutar (2026-12-03, Ev sahibi istegi).
Pi'de calisir: shell_command.tuya_depo_esitle -> python3 /config/evim_depo/tuya_depo_esitle.py <acma> <kapatma> <otomatik> <azami_dk>
  - (2026-12-15: -X Ac / +X Kapat kurallari artik Ev sahibinin Smart Life kurallari; bu betik dokunmaz, yalniz YWjP)
  - "Su Deposu +X Dalgic Kapat" : doluluk >= kapatma       ; YALNIZ otomatik acikken etkin (2026-12-15 Ev sahibi: otomatik KAPALIYKEN
    elle calistirilan pompa depo doluluguna bakilmadan calissin; sondaj ayri aciliyor)
HA'daki dolum otomasyonuyla ayni esikler -> ikisi ayni karari verir; HA calismazken Tuya devam eder.
Cikti tek satir JSON (HA response_variable/log icin). Kimlik: /config/evim_tuya/tuya_iot.json"""
import json, sys
import tinytuya

CREDS = "/config/evim_tuya/tuya_iot.json"
SPACE = "235189002"
DEPO = "ornek_tuya_cihaz_id_06"      # SU DEPOSU (ESP32 TuyaLink)
DALGIC = "ornek_tuya_cihaz_id_07"    # DALGIC AC KAPA (switch_1)
AC_ID = "vA2b8R8VY2WGk12O"
KAPA_ID = "S2qOUGT5CWz68txQ"
DOLU_ID = "YWjP4zxQ4XgcHH1w"          # dalgic ACILIRSA ve depo doluysa -> kapat (HA kapaliyken elle acmaya karsi)


def kural(ad, kosul, deger, geri_sayim=None):
    eylem = [{"entity_id": DALGIC, "action_executor": "device_issue",
              "executor_property": {"function_code": "switch_1", "function_value": deger}}]
    if geri_sayim:   # HA'daki "azami sure" korumasinin Tuya karsiligi: role kendi zamanlayicisiyla kapanir
        eylem.append({"entity_id": DALGIC, "action_executor": "device_issue",
                      "executor_property": {"function_code": "countdown_1", "function_value": geri_sayim}})
    return {"space_id": SPACE, "name": ad, "type": "automation", "decision_expr": "and",
            "conditions": [{"code": 1, "entity_id": DEPO, "entity_type": "device_report", "expr": kosul}],
            "actions": eylem}


def main(acma, kapatma, otomatik, azami=120, cloud=None):
    """2026-12-15: Ev sahibinin Smart Life kurallari (SU -40 / SU +95) ve eski gizli kopyalar (vA2b, S2qO) artik API ile
    YONETILMEZ (silinmisti: 'No linkage permissions'). Yalniz gizli koruma kurali YWjP yonetilir:
    'Dalgic ACIK ve Depo dolu (DP depo_dolu)' -> kapat; YALNIZ Otomatik Kontrol acikken etkin
    (Otomatik KAPALIYKEN elle calistirilan pompa depo doluluguna bakilmadan calissin)."""
    otomatik = str(otomatik).lower() in ("on", "true", "1")
    if cloud is None:
        cfg = json.load(open(CREDS, encoding="utf-8"))
        cloud = tinytuya.Cloud(apiRegion=cfg.get("region", "eu"), apiKey=cfg["access_id"], apiSecret=cfg["access_secret"])
    sonuc = {"otomatik": otomatik}
    dolu_kural = kural("Su Deposu dolu: Dalgıç açılırsa kapat",
                       {"status_code": "depo_dolu", "comparator": "==", "status_value": True}, False)
    dolu_kural["conditions"].insert(0, {"code": 1, "entity_id": DALGIC, "entity_type": "device_report",
                                        "expr": {"status_code": "switch_1", "comparator": "==", "status_value": True}})
    dolu_kural["conditions"][1]["code"] = 2
    r = cloud.cloudrequest(f"/v2.0/cloud/scene/rule/{DOLU_ID}", action="PUT", post=dolu_kural)
    sonuc["guncelle_YWjP"] = bool(r.get("success")) or r.get("msg")
    r = cloud.cloudrequest("/v2.0/cloud/scene/rule/state", action="PUT", post={"ids": DOLU_ID, "is_enable": otomatik})
    sonuc["etkin_YWjP"] = (otomatik if r.get("success") else r.get("msg"))
    d = (cloud.cloudrequest(f"/v2.0/cloud/scene/rule/{DOLU_ID}").get("result") or {})
    sonuc["tuya_YWjP"] = f"{d.get('name')} | {[c.get('expr', {}).get('status_code') for c in d.get('conditions', [])]} | {d.get('status')}"
    sonuc["tamam"] = sonuc["guncelle_YWjP"] is True and sonuc["etkin_YWjP"] is otomatik
    return sonuc


def ha_azami():
    """4. arguman verilmezse azami sureyi HA'dan okur (Pi'de, bekcinin token'i ile)."""
    import urllib.request
    tok = open("/config/tuya_ip_bekci/.token").read().strip()
    req = urllib.request.Request("http://127.0.0.1:80/api/states/number.su_deposu_pompa_azami_suresi",
                                 headers={"Authorization": "Bearer " + tok})
    return json.loads(urllib.request.urlopen(req, timeout=10).read())["state"]


if __name__ == "__main__":
    try:
        a = sys.argv[1:5]
        if len(a) == 3:
            try:
                a.append(ha_azami())
            except Exception:
                a.append(120)
        print(json.dumps(main(*a), ensure_ascii=False))
    except Exception as e:
        print(json.dumps({"tamam": False, "hata": f"{type(e).__name__}: {str(e)[:200]}"}, ensure_ascii=False))
