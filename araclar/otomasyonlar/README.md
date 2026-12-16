# EVIM HA otomasyonlari (kaynak)

Canli otomasyonlarin TEK kaynagi. Degisiklik: once yedek (`GET /api/config/automation/config/<id>` -> json),
sonra bu dosyayi duzenle, sablonlari `/api/template` ile test et, `python otomasyonlar.py` ile yukle.

- `otomasyonlar.py` — evim_tuya_yerel_bekcisi (dakikalik reload bekcisi), evim_tuya_cevrimdisi_bildirimi
  (30 dk+ kopuk bildirimi, telefona yalniz YENI cihazda, iki telefona), script.evim_tuya_reload, script.evim_tuya_ip_tara.
  evim_tuya_takili_bekcisi kullanici tarafindan SILINDI (2026-11-16) — GERI YARATMA.
- evim_sondaj_yerel_bekcisi de burada. Daikin ve bellek uyarilari canlida duzenlendi (iPhone once) (bellek_eski_v3.py ESKI surumdur, yukleme).
- `denetci.py` — salt-okur izleyici: `python -u denetci.py 1750` (Monitor). KOPTU/DONDU/OTOMASYON HATASI satirlari.
- `haapi.py` — REST yardimcisi (token: .ha_token, git disi).
