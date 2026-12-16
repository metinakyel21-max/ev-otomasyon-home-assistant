"""EVIM: Tuya cihazi bulutta yeniden cevrimici olunca, yerel (tuya_local) baglantisi kopuksa HEMEN yeniden bagla.

2026-12-02 Ev sahibi: "yerelden dusseler de yerel olarak hemen geri eklensinler bulutta kalmasinlar".
Mevcut bekci (otomasyonlar.py, dakikalik + geri cekilmeli) aynen kalir; bu otomasyon yalniz hizlandirir:
- Tetik: Tuya bulut entegrasyonundaki varliklarin 'unavailable' durumundan cikmasi (bulut cihazi cevrimici gordu, MQTT anlik).
- Eslesme: bulut cihazinin Tuya kimligi ('tuya', id) == yerel cihazin ('tuya_local', id).
- Is: 15 sn bekle (cihaz yerel baglantiyi kabul etsin) -> script.evim_tuya_reload (script yalniz HALA kopuksa yukler);
  2 dk sonra hala kopuksa IP taramasi + bir deneme daha. Yerel zaten canliysa hicbir sey yapmaz (bulut dalgalanmalari zararsiz).
- Pi'ye yuk: olay tetikli, yoklama yok. HA acilisinin ilk 10 dk'sinda calismaz (o is ana bekcinin).

Kullanim: python bulut_dondu_yerel.py test   -> eslesme tablosunu canli sablonla dogrular (yukleme yok)
          python bulut_dondu_yerel.py yukle  -> otomasyonu yukler
"""
import sys, json
sys.stdout.reconfigure(encoding="utf-8")
import haapi

AID = "evim_tuya_bulut_dondu_yerel"

# bulut varligi -> ayni Tuya kimlikli tuya_local girisi (yoksa bos)
ESLE = """{%- set d0 = device_id(ENT) -%}
{%- set ids = (device_attr(d0,'identifiers') | list) if d0 else [] -%}
{%- set tid = (ids | selectattr(0,'eq','tuya') | map(attribute=1) | list + [''])[0] -%}
{%- set ns = namespace(e='') -%}
{%- if tid -%}{%- for s in integration_entities('tuya_local') -%}{%- set d = device_id(s) -%}
{%- if not ns.e and d and tid in (device_attr(d,'identifiers') | list | selectattr(0,'eq','tuya_local') | map(attribute=1) | list) -%}
{%- set ns.e = config_entry_id(s) -%}{%- endif -%}{%- endfor -%}{%- endif -%}{{ ns.e }}"""

# giris kopuk mu (hicbir varligi canli degil)
KOPUK = """{%- set ns = namespace(up=false) -%}{%- for s in states if not ns.up and s.state not in ['unavailable','unknown'] and config_entry_id(s.entity_id) == giris -%}{%- set ns.up = true -%}{%- endfor -%}{{ giris != '' and not ns.up }}"""


def bulut_varliklari():
    r = haapi.api("/template", {"template": "{{ integration_entities('tuya') | to_json }}"})
    return sorted(json.loads(r) if isinstance(r, str) else r)


def otomasyon(ents):
    return {
        "id": AID, "alias": "EVIM Tuya bulutta döndü → yerel hemen",
        "description": ("Tuya cihazı bulutta yeniden çevrimiçi olunca (anlık), aynı cihazın yerel bağlantısı kopuksa 15 sn sonra "
                        "yeniden bağlar; 2 dk sonra hâlâ kopuksa IP taraması + bir deneme daha. Yerel canlıysa hiçbir şey yapmaz. "
                        "Ana bekçi (EVIM Tuya Yerel Bekçisi) aynen çalışır; bu yalnız hızlandırır. Kaynak: tools/automations/bulut_dondu_yerel.py"),
        "mode": "parallel", "max": 30, "trace": {"stored_traces": 20},
        "triggers": [{"trigger": "state", "entity_id": ents, "from": "unavailable"}],
        "conditions": [{"condition": "template", "value_template":
                        "{{ trigger.to_state is not none and trigger.to_state.state not in ['unavailable','unknown'] and "
                        "(states.sensor.uptime is none or (now() - (states('sensor.uptime') | as_datetime(now()))).total_seconds() > 600) }}"}],
        "actions": [
            {"variables": {"giris": ESLE.replace("ENT", "trigger.entity_id")}},
            {"condition": "template", "value_template": KOPUK},
            {"delay": {"seconds": 15}},
            {"action": "script.evim_tuya_reload", "data": {"entry_id": "{{ giris }}", "gecikme": 0}, "continue_on_error": True},
            {"delay": {"minutes": 2}},
            {"condition": "template", "value_template": KOPUK},
            {"action": "script.turn_on", "target": {"entity_id": "script.evim_tuya_ip_tara"}, "continue_on_error": True},
            {"delay": {"seconds": 45}},
            {"action": "script.evim_tuya_reload", "data": {"entry_id": "{{ giris }}", "gecikme": 0}, "continue_on_error": True},
        ]}


def test(ents):
    hata = 0
    for e in ents:
        r = haapi.api("/template", {"template": ESLE.replace("ENT", repr(e)).replace(
            "{{ ns.e }}", "{{ ns.e }}|{{ config_entry_attr(ns.e,'title') if ns.e else '-' }}|{{ device_attr(d0,'name') }}")})
        if not isinstance(r, str) or "Error" in r: hata += 1
        print(f"{e:62} -> {r}")
    # KOPUK sablonu: canli bir giris icin False, bos giris icin False beklenir
    r1 = haapi.api("/template", {"template": "{% set giris = '' %}" + KOPUK})
    print("KOPUK(bos giris) =", r1, "(beklenen False)")
    if str(r1).strip() != "False": hata += 1
    return hata


if __name__ == "__main__":
    ents = bulut_varliklari()
    print("bulut varligi:", len(ents))
    if "test" in sys.argv:
        sys.exit(1 if test(ents) else 0)
    if "yukle" in sys.argv:
        print(haapi.api("/config/automation/config/" + AID, otomasyon(ents)))
