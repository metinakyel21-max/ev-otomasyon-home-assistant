"""EVIM Tuya kalicilik v4 (2026-11-15) - bagimsiz denetci (critic) bulgularina gore.

- Tek gecisli sablon: her tuya_local girisi icin 'yukari' (en az bir varlik canli) ve
  kopukluk yasi (ilk gorulen varligin last_changed'i; reload last_changed'i SIFIRLAMAZ - dogrulandi).
- Geri cekilme (2026-12-15): kopuk giris 10. dk, 30. dk, 60. dk'da, sonra saatte bir yeniden yuklenir.
- Reload'lar parallel script ile tetiklenir (asili reload bekciyi kilitleyemez).
- Takili giris / yeniden baslatma ayri otomasyonda; ayni giris 15 dk takiliysa ve HA >= 6 saattir
  aciksa (sensor.uptime) yeniden baslatir.
- Bildirim: 30 dk+ kopuk (yuklu-ama-tum-varliklar-kopuk dahil) + IP Bekcisi kimlik hatasi.
"""
import haapi, sys
sys.path.insert(0, r"araclar")

SCAN = """{%- set ns = namespace(all=[], age=[], up=[], skip=[]) -%}
{%- for s in states -%}{%- set e = config_entry_id(s.entity_id) -%}
{%- if e and e not in ns.skip -%}
  {%- if e not in ns.all -%}
    {%- if config_entry_attr(e,'domain') == 'tuya_local' and not config_entry_attr(e,'disabled_by') -%}
      {%- set ns.all = ns.all + [e] -%}{%- set ns.age = ns.age + [(now() - s.last_changed).total_seconds()] -%}
    {%- else -%}{%- set ns.skip = ns.skip + [e] -%}{%- endif -%}
  {%- endif -%}
  {%- if e in ns.all and s.state not in ['unavailable','unknown'] and e not in ns.up -%}{%- set ns.up = ns.up + [e] -%}{%- endif -%}
  {%- if e in ns.all and s.state in ['unavailable','unknown'] -%}{%- set i = ns.all.index(e) -%}{%- set a0 = (now() - s.last_changed).total_seconds() -%}{%- if a0 < ns.age[i] -%}{%- set ns.age = ns.age[:i] + [a0] + ns.age[i+1:] -%}{%- endif -%}{%- endif -%}
{%- endif -%}{%- endfor -%}"""

# yeniden yuklenecek girisler (geri cekilmeli)
RELOAD = SCAN + """{%- set out = namespace(l=[]) -%}
{%- for e in ns.all -%}{%- set st = config_entry_attr(e,'state')|string|lower -%}{%- set a = ns.age[loop.index0] -%}
{#- 2026-12-15 Ev sahibi: 10. dk, 30. dk, 60. dk, sonra saatte bir (cihaz zorlanmasin) -#}
{%- set hit = ([600,1800] | select('>', a - 60) | select('<=', a) | list | count > 0) or (a >= 3600 and (a // 3600) > ((a - 60) // 3600)) -%}
{%- if e not in ns.up and 'progress' not in st and 'failed_unload' not in st and 'migration_error' not in st and hit -%}
{%- set out.l = out.l + [e] -%}{%- endif -%}{%- endfor -%}{{ out.l }}"""

# 30 dk+ kopuk girislerin adlari
NAMES = SCAN + """{%- set out = namespace(l=[]) -%}
{%- for e in ns.all -%}{%- set st = config_entry_attr(e,'state')|string|lower -%}{%- if e not in ns.up and ns.age[loop.index0] > 1800 -%}{%- set out.l = out.l + [config_entry_attr(e,'title') ~ (' (takılı)' if ('unload_in_progress' in st or 'failed_unload' in st) else '')] -%}{%- endif -%}{%- endfor -%}{{ out.l | join(', ') }}"""

# takili (unload/setup in progress, failed_unload) girisler
STUCK = SCAN + """{%- set out = namespace(l=[]) -%}
{%- for e in ns.all -%}{%- set st = config_entry_attr(e,'state')|string|lower -%}
{%- if 'unload_in_progress' in st or 'failed_unload' in st -%}{%- set out.l = out.l + [e] -%}{%- endif -%}{%- endfor -%}{{ out.l }}"""

WATCHDOG_BAD = ("{{ (states.sensor.uptime is none or (now() - (states('sensor.uptime') | as_datetime(now()))).total_seconds() > 900) and "
                "not is_state('sensor.tuya_ip_bekcisi','unavailable') and "
                "(not (state_attr('sensor.tuya_ip_bekcisi','auth') or '').startswith(('dosya','supervisor')) "
                "or (state_attr('sensor.tuya_ip_bekcisi','errors') or {}) | count > 0) }}")

if "--test" in sys.argv:
    for n, t in (("RELOAD", RELOAD), ("NAMES", NAMES), ("STUCK", STUCK), ("WATCHDOG_BAD", WATCHDOG_BAD)):
        print(n, repr(haapi.api("/template", {"template": t})))
    sys.exit()


def setv(ent, val):
    return {"action": "input_text.set_value", "target": {"entity_id": ent}, "data": {"value": val}}


def phone(title, msg):
    # 2026-11-17: "Ev sahibi" (iPhone14,2) acilistan beri gorunmuyor; asil kullanilan telefon notify.iphone (iPhone17,2) -> ikisine de
    # aktif telefon ONCE: eski "Ev sahibi" kaydi silinirse (servis yok -> continue_on_error yakalamaz) iPhone yine alsin
    return {"sequence": [
        {"action": "notify.send_message", "target": {"entity_id": "notify.iphone"},
         "data": {"title": title, "message": msg}, "continue_on_error": True},
        {"action": "notify.mobile_app_telefon", "data": {"title": title, "message": msg, "data": {"tag": "evim_tuya"}},
         "continue_on_error": True}]}


script_reload = {
    "alias": "EVIM Tuya giriş yeniden yükle",
    "description": ("Bekçinin kullandığı iş: önce `gecikme` sn bekler (toplu kopmada girişler sırayla, 3 sn arayla "
                    "yüklensin, el sıkışma fırtınası olmasın), sonra bir tuya_local girişini yeniden yükler. parallel → "
                    "asılı bir reload bekçiyi kilitlemez."),
    "mode": "parallel", "max": 60, "trace": {"stored_traces": 20},
    "fields": {"entry_id": {"description": "config entry id", "example": "01M..."},
               "gecikme": {"description": "yüklemeden önce bekleme (sn)", "example": 0}},
    "sequence": [
        {"delay": {"seconds": "{{ gecikme | int(0) }}"}},
        {"condition": "template", "value_template":
         "{% set ns = namespace(up=false) %}{% for s in states if not ns.up and s.state not in ['unavailable','unknown'] and config_entry_id(s.entity_id) == entry_id %}{% set ns.up = true %}{% endfor %}{% set es = config_entry_attr(entry_id,'state') | string | lower %}{{ not ns.up and 'progress' not in es and 'failed_unload' not in es and 'migration_error' not in es }}"},
        {"action": "homeassistant.reload_config_entry", "data": {"entry_id": "{{ entry_id }}"}, "continue_on_error": True},
        {"action": "logbook.log", "data": {"name": "Tuya Bekçisi",
                                           "message": "yeniden yüklendi: {{ config_entry_attr(entry_id,'title') }}"},
         "continue_on_error": True}]}

script_tara = {
    "alias": "EVIM Tuya IP taraması",
    "description": "IP Bekçisi'ni bir kez çalıştırır (sabit IP'li cihazların adresini düzeltir). single → aynı anda tek tarama.",
    "mode": "single", "max_exceeded": "silent",
    "sequence": [{"action": "homeassistant.update_entity", "target": {"entity_id": "sensor.tuya_ip_bekcisi"},
                  "continue_on_error": True}]}

bekci = {
    "id": "evim_tuya_yerel_bekcisi", "alias": "EVIM Tuya Yerel Bekçisi v7",
    "description": ("v7 2026-12-15. Her dakika bakar; kopan tuya_local girişini kopmadan 10 dk sonra yeniden yükler, "
                    "olmazsa 30. dk'da, 60. dk'da, sonra saatte bir (cihaz zorlanmasın). Aynı anda IP Bekçisi taraması "
                    "başlar (cihazın IP'si değiştiyse kaydı düzeltir). HA açılalı 10 dk olmadan çalışmaz."),
    "mode": "single", "max_exceeded": "silent", "trace": {"stored_traces": 20},
    "triggers": [{"trigger": "time_pattern", "minutes": "/1"}],
    "conditions": [],
    "actions": [
        {"condition": "template", "value_template":
         "{{ states.sensor.uptime is none or (now() - (states('sensor.uptime') | as_datetime(now()))).total_seconds() > 600 }}"},
        {"variables": {"kopuk": RELOAD}},
        {"condition": "template", "value_template": "{{ kopuk | count > 0 }}"},
        {"action": "script.turn_on", "target": {"entity_id": "script.evim_tuya_ip_tara"}},
        {"repeat": {"for_each": "{{ kopuk }}", "sequence": [
            {"action": "script.turn_on", "target": {"entity_id": "script.evim_tuya_reload"},
             "data": {"variables": {"entry_id": "{{ repeat.item }}", "gecikme": "{{ (repeat.index - 1) * 3 }}"}}}]}}]}

takili = {
    "id": "evim_tuya_takili_bekcisi", "alias": "EVIM Tuya takılı giriş bekçisi",
    "description": ("Bir tuya_local girişi 15 dk boyunca AYNI şekilde 'unload/setup in progress' veya 'failed_unload' "
                    "durumunda kalırsa HA'yı yeniden başlatır. Yalnız HA ≥6 saattir açıksa (sensor.uptime) ve yedek "
                    "alınmıyorsa → yeniden başlatma fırtınası olmaz."),
    "mode": "single", "max_exceeded": "warning",
    "triggers": [{"trigger": "time_pattern", "minutes": "/5"}],
    "conditions": [],
    "actions": [
        {"variables": {"tk": STUCK, "kayit": "{{ states('input_text.evim_tuya_takili') }}"}},
        {"choose": [
            {"conditions": [{"condition": "template", "value_template": "{{ tk | count == 0 }}"}],
             "sequence": [{"if": [{"condition": "template", "value_template": "{{ kayit not in ['', 'unknown'] }}"}],
                           "then": [setv("input_text.evim_tuya_takili", "")]}]},
            {"conditions": [{"condition": "template", "value_template":
                             "{{ kayit in ['', 'unknown'] or (kayit.split('|')[1] if '|' in kayit else '') not in tk }}"}],
             "sequence": [setv("input_text.evim_tuya_takili", "{{ now().timestamp() | int }}|{{ tk[0] }}")]}],
         "default": [
            {"condition": "template", "value_template":
             "{{ (now().timestamp() - (kayit.split('|')[0] | int(0))) > 900 }}"},
            {"condition": "template", "value_template":
             "{{ (now() - (states('sensor.uptime') | as_datetime(now()))).total_seconds() > 21600 }}"},
            {"condition": "template", "value_template":
             "{{ states('sensor.backup_backup_manager_state') in ['idle', 'unknown', 'unavailable'] }}"},
            setv("input_text.evim_tuya_takili", ""),
            {"action": "logbook.log", "data": {"name": "Tuya Bekçisi",
                                               "message": "{{ config_entry_attr(tk[0],'title') }} 15 dk+ takılı → HA yeniden başlatılıyor"}},
            {"action": "persistent_notification.create", "data": {
                "notification_id": "evim_tuya_restart", "title": "Tuya bekçisi HA'yı yeniden başlattı",
                "message": "{{ now().strftime('%d.%m %H:%M') }} — {{ config_entry_attr(tk[0],'title') }} 15 dk takılı kaldı."}},
            {"action": "homeassistant.restart"}]}]}

# listede ONCEKI bildirimde olmayan bir cihaz var mi (etiketler yok sayilir) - telefon yalniz o zaman
YENI_AD = r"""{%- set old = (son | replace('~','')).split(', ') | map('regex_replace', ' \(.*\)$', '') | list -%}
{{ adlar[:250].split(', ') | map('regex_replace', ' \(.*\)$', '') | reject('in', old) | list | count > 0 }}"""

# kopuk cihaz Tuya bulutunda da cevrimdisiysa sorun cihazin elektrigi/Wi-Fi'si (IP Bekcisi sorgular)
TESHIS = ("{% set b = state_attr('sensor.tuya_ip_bekcisi','bulut_cevrimdisi') or [] %}"
          "{% if b %}\nTuya bulutunda da çevrimdışı (elektrik/Wi-Fi yok): {{ b | join(', ') }}{% endif %}")

bildirim = {
    "id": "evim_tuya_cevrimdisi_bildirimi", "alias": "EVIM Tuya cihaz 30 dk kopuk bildirimi",
    "description": ("HA açılalı 35 dk'yı geçtikten sonra (yeniden başlatma sonrası yanlış 'geri geldi' olmasın), her 5 dk: 30 dk+ kopuk tuya_local girişi (yüklenmemiş VEYA tüm varlıkları kopuk) varsa "
                    "telefona + kalıcı bildirim; liste değişince günceller; hepsi dönünce kaldırır. IP Bekçisi kimlik "
                    "hatasını da bildirir."),
    "mode": "single", "max_exceeded": "warning", "trace": {"stored_traces": 50},
    "triggers": [{"trigger": "time_pattern", "minutes": "/5"}],
    "conditions": [],
    "actions": [
        {"variables": {"adlar": NAMES, "son": "{{ states('input_text.evim_tuya_kopuk_son') }}"}},
        {"choose": [
            {"conditions": [{"condition": "template", "value_template": "{{ (states.sensor.uptime is none or (states('sensor.uptime') not in ['unknown','unavailable'] and (now() - (states('sensor.uptime') | as_datetime(now()))).total_seconds() > 2100)) and adlar | length > 0 and (son | replace('~','')) != adlar[:250] }}"}],
             "sequence": [
                 setv("input_text.evim_tuya_kopuk_son", "{{ adlar[:250] }}"),
                 {"action": "persistent_notification.create", "data": {
                     "notification_id": "evim_tuya_cevrimdisi", "title": "Tuya cihaz 30 dk+ kopuk",
                     "message": "{{ adlar }}" + TESHIS + "\n\nBekçi otomatik yeniden deniyor. Düzelmezse o cihazın sigortasını 15 sn kapatıp açın."}},
                 {"if": [{"condition": "template", "value_template": YENI_AD}],
                  "then": [phone("⚠️ Tuya cihaz kopuk", "{{ adlar }}" + TESHIS)]}]},
            {"conditions": [{"condition": "template", "value_template": "{{ (states.sensor.uptime is none or (states('sensor.uptime') not in ['unknown','unavailable'] and (now() - (states('sensor.uptime') | as_datetime(now()))).total_seconds() > 2100)) and adlar | length == 0 and son not in ['', 'unknown'] and not son.startswith('~') }}"}],
             "sequence": [setv("input_text.evim_tuya_kopuk_son", "{{ ('~' ~ son)[:255] }}")]},
            {"conditions": [{"condition": "template", "value_template": "{{ (states.sensor.uptime is none or (states('sensor.uptime') not in ['unknown','unavailable'] and (now() - (states('sensor.uptime') | as_datetime(now()))).total_seconds() > 2100)) and adlar | length == 0 and son.startswith('~') }}"}],
             "sequence": [
                 setv("input_text.evim_tuya_kopuk_son", ""),
                 {"action": "persistent_notification.dismiss", "data": {"notification_id": "evim_tuya_cevrimdisi"}},
                 phone("✅ Tuya cihazları geri geldi", "Tüm yerel Tuya cihazları çalışıyor.")]}]},
        {"if": [{"condition": "template", "value_template": WATCHDOG_BAD}],
         "then": [{"action": "persistent_notification.create", "data": {
             "notification_id": "evim_ip_bekci", "title": "Tuya IP Bekçisi sorunlu",
             "message": "auth={{ state_attr('sensor.tuya_ip_bekcisi','auth') }} hatalar={{ state_attr('sensor.tuya_ip_bekcisi','errors') }}"}}],
         "else": [{"action": "persistent_notification.dismiss", "data": {"notification_id": "evim_ip_bekci"}}]}]}

print("script", haapi.api("/config/script/config/evim_tuya_reload", script_reload))
print("script tara", haapi.api("/config/script/config/evim_tuya_ip_tara", script_tara))
sondaj = {
    "id": "evim_sondaj_yerel_bekcisi", "alias": "EVIM Sondaj yerel bağlantı bekçisi",
    "description": ("Sondaj (Sonoff RE5V1C) SonoffLAN bağlantısı 20 dk+ 'cloud'/'none' kalırsa SonoffLAN girişini yeniden "
                    "yükler (yerel keşif yenilenir; 2026-11-16'da reload ile duplex'e döndüğü görüldü). En sık saatte bir."),
    "mode": "single", "max_exceeded": "silent", "trace": {"stored_traces": 20},
    "triggers": [{"trigger": "state", "entity_id": "sensor.sondaj_sonoff_ornek_tuya_cihaz_id_99_connection",
                  "to": ["cloud", "none"], "for": {"minutes": 20}},
                 {"trigger": "time_pattern", "minutes": "/10"}],
    "conditions": [
        {"condition": "state", "entity_id": "sensor.sondaj_sonoff_ornek_tuya_cihaz_id_99_connection", "state": ["cloud", "none"],
         "for": {"minutes": 20}},
        {"condition": "template", "value_template":
         "{{ this.attributes.last_triggered is none or (now() - this.attributes.last_triggered).total_seconds() > 3000 }}"}],
    "actions": [
        {"action": "homeassistant.reload_config_entry", "data": {"entry_id": "ORNEK_ENTRY_ID"},
         "continue_on_error": True},
        {"action": "logbook.log", "data": {"name": "Sondaj Bekçisi",
                                           "message": "SonoffLAN yeniden yüklendi (bağlantı: {{ trigger.to_state.state if trigger.to_state is defined else states('sensor.sondaj_sonoff_ornek_tuya_cihaz_id_99_connection') }})"},
         "continue_on_error": True}]}

for a in (bekci, bildirim):   # takili: kullanici 2026-11-16 sildi; sondaj 2026-12-15 HA.dan tamamen kaldirildi, GERI YARATMA
    print(a["id"], haapi.api("/config/automation/config/" + a["id"], a))
