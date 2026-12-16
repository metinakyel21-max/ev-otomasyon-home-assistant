"""Daikin -> Gunes silk pompasi otomasyonu (EVIM, 2026-12-06, ev sahibinin istegi).

Ev sahibi: (1) "Sadece alttan isitmada Likit hatti sicakligi 35'in altina inince gunes silk pompasi kapansin,
40'in ustune cikinca acilsin." (ilk mesaj 30/35 idi; ev sahibi 18:18'de 35/40 olarak duzeltti) (2) "Boylerde iken gunes silk pompasi kapali olacak."

Veri (2026-12-15'ten beri ESP32 S3 .38, ESPHome varliklari; Pi Zero emekli): likit hatti / cevirici vana / calisma modu / hizli boyler sensorleri -> no 05 LIKIT HATTI SICAKLIGI,
14 CEVIRICI VANA (A.ISITMA | BOYLER), 21 CALISMA MODU (ISITMA | BOYLER | ISITMA+BOYLER ...), 20 HIZLI BOYLER ISITMA.

Kullanim: python daikin_silk_pompa.py test   (sablonlari HA'da dener, hicbir sey degistirmez)
          python daikin_silk_pompa.py yukle  (KAPALI yukler: initial_state false)
          python daikin_silk_pompa.py ac     (otomasyonu acar)
          python daikin_silk_pompa.py kapat  (otomasyonu kapatir)
"""
import sys, json, haapi

# ---- KOLAY DEGISTIRILEBILIR AYARLAR (tek yer) ----
POMPA = "switch.silk_pompa_cevre_isik_switch_1"        # SILK POMPA + CEVRE ISIK cihazi, kanal 1 (tuya_local)
POMPA_YEDEK = "switch.silk_pompa_cevre_isik_anahtar_1"  # ayni kanalin Tuya bulut ikizi (yerel kopukken)
ESIK_KAPAT = 35.0   # likit < 35 -> pompa kapat (ev sahibi 2026-12-06 18:18 duzeltmesi; ilk mesaj 30/35 idi)
ESIK_AC = 40.0      # likit > 40 -> pompa ac ; arada (35-40) mevcut durum korunur
AID = "evim_daikin_gunes_silk_pompa"

# Karar sablonu. test_items / test_ok tanimliysa (yalniz kuru calistirma testi) onlari kullanir.
KARAR = """{%- set ok = test_ok if test_ok is defined else is_state('binary_sensor.tesisat_sensoru_isi_pompasi_isi_pompasi_baglantisi', 'on') -%}
{%- set vana_s = states('binary_sensor.tesisat_sensoru_isi_pompasi_cevirici_vana_boylerde') -%}
{%- set hizli_s = states('binary_sensor.tesisat_sensoru_isi_pompasi_hizli_boyler_isitma') -%}
{%- set mod_s = states('sensor.tesisat_sensoru_isi_pompasi_calisma_modu') -%}
{%- set it = test_items if test_items is defined else [
    {'no': '05', 'value': states('sensor.tesisat_sensoru_isi_pompasi_likit_hatti_sicakligi')},
    {'no': '14', 'value': ('BOYLER' if vana_s == 'on' else 'A.ISITMA') if vana_s in ['on','off'] else ''},
    {'no': '21', 'value': mod_s if mod_s not in ['unavailable','unknown'] else ''},
    {'no': '20', 'value': ('ON' if hizli_s == 'on' else 'OFF') if hizli_s in ['on','off'] else ''}] -%}
{%- macro g(n) -%}{{ ((it | selectattr('no','eq',n) | map(attribute='value') | list) + [''])[0] | string | trim }}{%- endmacro -%}
{%- set likit = g('05') | float(none) -%}
{%- set vana = g('14') | upper -%}
{%- set mod = g('21') | upper -%}
{%- set hizli = g('20') | upper -%}
{%- if not ok or likit is none or likit < -20 or likit > 120 or vana not in ['A.ISITMA','BOYLER'] or mod in ['','-'] or hizli not in ['ON','OFF'] -%}belirsiz
{%- elif vana == 'BOYLER' or 'BOYLER' in mod or hizli == 'ON' -%}boyler
{%- elif vana == 'A.ISITMA' and mod == 'ISITMA' -%}{{ 'kapat' if likit < esik_kapat else ('ac' if likit > esik_ac else 'tut') }}
{%- else -%}diger
{%- endif -%}"""


def tpl_eq(val):
    return "{%- set karar -%}" + KARAR.strip() + "{%- endset -%}{{ karar | trim == '" + val + "' }}"


def phone(title, msg):
    return {"sequence": [
        {"action": "notify.send_message", "target": {"entity_id": "notify.iphone"},
         "data": {"title": title, "message": msg}, "continue_on_error": True},
        {"action": "notify.mobile_app_telefon", "data": {"title": title, "message": msg, "data": {"tag": "evim_daikin_silk"}},
         "continue_on_error": True}]}


def build():
    # ONEMLI: trigger_variables sabit olmali; sablonda esik adlari kullaniliyor
    trig = lambda i, val, sec: {"id": i, "trigger": "template", "value_template": tpl_eq(val), "for": {"seconds": sec}}
    cfg = {
        "id": AID,
        "alias": "Daikin güneş silk pompası",
        "description": ("Ev sahibinin isteği 2026-12-06. Alttan ısıtmada (çevirici vana A.ISITMA + mod ISITMA) likit hattı <35 → pompa KAPAT, "
                        ">40 → AÇ, arada durum korunur. Boylerde (vana BOYLER / mod BOYLER / hızlı boyler) pompa KAPALI. "
                        "Veri belirsiz/eski ise pompaya DOKUNMAZ, 15 dk sürerse telefona bildirir. "
                        "Pompa değişkeni: araclar/otomasyonlar/daikin_silk_pompa.py (POMPA)."),
        "mode": "single", "max_exceeded": "silent",
        "trigger_variables": {"esik_kapat": ESIK_KAPAT, "esik_ac": ESIK_AC},
        "triggers": [
            trig("boyler", "boyler", 30),
            trig("kapat", "kapat", 60),
            trig("ac", "ac", 60),
            trig("belirsiz", "belirsiz", 900),
            {"id": "kontrol", "trigger": "time_pattern", "minutes": "/5"},
            {"id": "kontrol", "trigger": "homeassistant", "event": "start"},
        ],
        "actions": [
            {"variables": {
                "esik_kapat": ESIK_KAPAT, "esik_ac": ESIK_AC,
                "pompa": POMPA, "pompa_yedek": POMPA_YEDEK,
                "hedef": "{{ pompa if not is_state(pompa, ['unavailable','unknown']) else pompa_yedek }}",
                "karar": KARAR.strip(),
                "acik": "{{ is_state(hedef, 'on') }}",
                "kapali": "{{ is_state(hedef, 'off') }}",
                # pompa son 2 dk'da degistiyse yeniden ACMA (kapatan yol her zaman serbest)
                "yeni_degisti": "{{ states[hedef] is not none and (now() - states[hedef].last_changed).total_seconds() < 120 }}",
            }},
            {"choose": [
                {"conditions": "{{ karar == 'belirsiz' and trigger.id == 'belirsiz' }}",
                 "sequence": phone("Daikin / silk pompası", "Daikin verisi 15 dakikadır okunamıyor ya da eski; güneş silk pompasına DOKUNULMUYOR. ESP32 S3 (ısı pompası okuyucu) / Wi-Fi kontrol edilmeli.")["sequence"]},
                {"conditions": "{{ karar == 'boyler' and acik }}",
                 "sequence": [{"action": "switch.turn_off", "target": {"entity_id": "{{ hedef }}"}},
                              {"action": "logbook.log", "data": {"name": "Silk pompası", "message": "Boyler çalışıyor → güneş silk pompası kapatıldı", "entity_id": "{{ hedef }}"}}]},
                {"conditions": "{{ karar == 'kapat' and acik }}",
                 "sequence": [{"action": "switch.turn_off", "target": {"entity_id": "{{ hedef }}"}},
                              {"action": "logbook.log", "data": {"name": "Silk pompası", "message": "Alttan ısıtma, likit hattı < " + str(int(ESIK_KAPAT)) + " °C → güneş silk pompası kapatıldı", "entity_id": "{{ hedef }}"}}]},
                {"conditions": "{{ karar == 'ac' and kapali and not yeni_degisti }}",
                 "sequence": [{"action": "switch.turn_on", "target": {"entity_id": "{{ hedef }}"}},
                              {"action": "logbook.log", "data": {"name": "Silk pompası", "message": "Alttan ısıtma, likit hattı > " + str(int(ESIK_AC)) + " °C → güneş silk pompası açıldı", "entity_id": "{{ hedef }}"}}]},
            ]},
        ],
    }
    return cfg


def scenarios():
    def items(likit, vana="A.ISITMA", mod="ISITMA", hizli="OFF"):
        return [{"no": "05", "value": likit}, {"no": "14", "value": vana}, {"no": "21", "value": mod}, {"no": "20", "value": hizli}]
    return [
        ("canli (gercek veri)", {}),
        ("likit 34.9 / A.ISITMA -> kapat (31 dahil)", {"test_ok": True, "test_items": items("34.9")}),
        ("likit 31.0 (ekrandaki deger) -> kapat", {"test_ok": True, "test_items": items("31.0")}),
        ("likit 35.0 (esit) -> tut", {"test_ok": True, "test_items": items("35.0")}),
        ("likit 38 -> tut", {"test_ok": True, "test_items": items("38")}),
        ("likit 40.1 / A.ISITMA -> ac", {"test_ok": True, "test_items": items("40.1")}),
        ("likit 40.0 (esit) -> tut", {"test_ok": True, "test_items": items("40.0")}),
        ("likit 40 / BOYLER vana -> boyler", {"test_ok": True, "test_items": items("40", vana="BOYLER")}),
        ("likit 20 / mod ISITMA+BOYLER -> boyler", {"test_ok": True, "test_items": items("20", mod="ISITMA+BOYLER")}),
        ("hizli boyler ON -> boyler", {"test_ok": True, "test_items": items("40", hizli="ON")}),
        ("mod KAPALI -> diger (dokunma)", {"test_ok": True, "test_items": items("25", mod="KAPALI")}),
        ("veri eski/offline -> belirsiz", {"test_ok": False, "test_items": items("20")}),
        ("likit YOK -> belirsiz", {"test_ok": True, "test_items": items("YOK")}),
        ("vana bos -> belirsiz", {"test_ok": True, "test_items": items("40", vana="")}),
    ]


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "test"
    cfg = build()
    if cmd == "test":
        bad = 0
        for ad, extra in scenarios():
            ctx = {"esik_kapat": ESIK_KAPAT, "esik_ac": ESIK_AC, **extra}
            r = haapi.api("/template", {"template": KARAR.strip(), "variables": ctx})
            print(f"{ad:42s} => {r!r}")
        # tetikleyici sablonlari (trigger_variables ile) gercek veriye karsi
        for t in cfg["triggers"]:
            if t["trigger"] == "template":
                r = haapi.api("/template", {"template": t["value_template"], "variables": {"esik_kapat": ESIK_KAPAT, "esik_ac": ESIK_AC}})
                print("tetik", t["id"], "=>", r)
        for v in ("acik", "kapali", "yeni_degisti", "hedef"):
            ctx = {"pompa": POMPA, "pompa_yedek": POMPA_YEDEK, "hedef": POMPA}
            print(v, "=>", haapi.api("/template", {"template": cfg["actions"][0]["variables"][v], "variables": ctx}))
    elif cmd == "yukle":
        cfg["initial_state"] = False
        print("yukle:", haapi.api("/config/automation/config/" + AID, cfg))
    elif cmd == "ac":
        print("yukle:", haapi.api("/config/automation/config/" + AID, cfg))
        print("ac:", haapi.api("/services/automation/turn_on", {"entity_id": "automation.daikin_gunes_silk_pompasi"}) is not None)
    elif cmd == "kapat":
        print(haapi.api("/services/automation/turn_off", {"entity_id": "automation.daikin_gunes_silk_pompasi"}) is not None)
    elif cmd == "json":
        print(json.dumps(cfg, ensure_ascii=False, indent=1))
