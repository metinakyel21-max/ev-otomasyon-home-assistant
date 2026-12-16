# Ev Otomasyonu: Home Assistant yapılandırması (Pi 3B)

Raspberry Pi 3B (HAOS, 1 GB RAM) üzerinde çalışan bir evin Home Assistant (HA) yapılandırması, otomasyonları,
özel panosu ve yardımcı araçları. Kimlik, ağ ve kişi bilgileri **örnek değerlerle** değiştirilmiştir
(`192.168.1.x`, `AA:BB:CC:DD:EE:xx`, `ornek_tuya_cihaz_id_xx`). Depo olduğu gibi çalışmaz; kendi eviniz için bir başlangıç noktasıdır.

## İlgili depolar
- Su deposu seviye ölçer (ESP32): [`su-deposu-esp32`](https://github.com/metinakyel21-max/su-deposu-esp32)
- Tesisat + Daikin ısı pompası okuyucu (ESP32-S3): [`tesisat-isipompasi-esp32s3`](https://github.com/metinakyel21-max/tesisat-isipompasi-esp32s3)

## Sistem özeti
```
 Tuya cihazları (klima, priz, vana, sensör) ─┐
 ESP32  Su deposu ───────────────────────────┤──► Home Assistant (Pi 3B) ──► otomasyonlar, pano, telefon bildirimi
 ESP32-S3  Tesisat + ısı pompası ────────────┘
```

## Klasörler
| Yol | İçerik |
|---|---|
| `configuration.yaml`, `automations.yaml`, `scripts.yaml`, `scenes.yaml` | Ana yapılandırma (Pi'nin belleğini korumak için `default_config` yerine açık bileşen listesi) |
| `www/evim/evim-dashboard.js` | Tek dosyalık özel pano kartı |
| `custom_components/evim_klima/` | GREE klima kumandasını (Tuya IR kutusu) bulut ve yerel IR ile süren özel `climate` entegrasyonu |
| `addons/tuya_ip_bekci/` | Tuya Local cihazlarının DHCP ile değişen IP'sini LAN yayınından bulup HA kaydını güncelleyen add-on |
| `addons/orbus_inverter/` | USB-HID invertör köprüsü add-on'u |
| `scripts/evim_depo/` | Su deposu eşiklerini Tuya bulut kurallarıyla eşitleyen betik |
| `araclar/` | Otomasyonları Python ile üretip yükleyen, izleyen araçlar |

## Otomasyonlar (`automations.yaml`)
| Otomasyon | Görevi |
|---|---|
| Tuya Yerel Bekçisi | Her dakika bakar; kopan `tuya_local` girişini 10 dk sonra yeniden yükler, olmazsa 30. dk, 60. dk, sonra saatte bir dener. |
| Su deposu dolum pompası | Doluluk açma eşiğinin altına inince dalgıç pompayı açar, kapatma eşiğinde kapatır. |
| Su deposu bekçisi | Pompaya komut vermez; açma/kapama gerekirken yapılmıyorsa telefona bildirir. |
| Tuya bulutta döndü → yerel | Cihaz bulutta yeniden çevrimiçi olunca yerel bağlantı kopuksa yeniden bağlar. |
| Su deposu Tuya eşitle | Eşikler veya "Otomatik Kontrol" değişince Tuya bulut kurallarını aynı değerlere getirir. |
| Daikin güneş silk pompası | Alttan ısıtmada likit hattı < 35 °C ise pompayı kapatır, > 40 °C ise açar; boyler çalışırken kapalı tutar. Veri eskiyse dokunmaz, 15 dk sürerse bildirir. |

Betikler (`scripts.yaml`): `tuya_reload` (Tuya girişlerini yeniden yükle), `tuya_ip_tara` (IP taramasını başlat).
Otomasyon kaynak kodu `araclar/otomasyonlar/otomasyonlar.py` içindedir; YAML bu araçla üretilir ve denetlenir.

## Kurulum
1. `secrets.example.yaml` ve `tuya_iot.example.json` dosyalarını `secrets.yaml` ve `/config/evim_tuya/tuya_iot.json` olarak
   kopyalayıp doldurun (kimlik dosyası izni 0600).
2. Depo içeriğini HA `/config` klasörüne kopyalayın. `evim` öneki örnektir; kendi adınızla değiştirebilirsiniz
   (klasör, `platform:` ve `unique_id` birlikte).
3. `configuration.yaml` ve `addons/tuya_ip_bekci/worker.py` içindeki `ornek_tuya_cihaz_id_xx` değerlerini kendi
   cihaz kimliklerinizle, örnek IP'leri kendi ağınızla değiştirin; sabit adresleri DHCP rezervasyonuyla verin.
4. `addons/` klasörünü HA yerel add-on deposuna kopyalayıp kurun.
5. `www/evim/evim-dashboard.js` dosyasını `/config/www/` altına koyup Lovelace kaynaklarına ekleyin.
6. `araclar/otomasyonlar/` altındaki betikler PC'den HA REST API'sine bağlanır; `.ha_token` dosyasına uzun ömürlü
   erişim anahtarınızı yazın (dosya depoya girmez) ve `haapi.py` içindeki adresi düzenleyin.

## Notlar
- **Güvenlik önerisi:** Kapı kilidi, alarm, kamera erişimi ve kişilerin evde olup olmadığı gibi güvenlikle ilgili yapılandırmaları herkese açık bir depoda paylaşmayın. Bu depoda bu tür bileşenler bilerek yer almaz.
- Üçüncü taraf `tuya_local` eklentisi bu depoda yoktur; HACS ile ayrıca kurulur.
- Pi 3B için hafifletme ayarları (`recorder` 3 gün, `commit_interval: 30`, gürültülü varlıkların dışlanması) `configuration.yaml` içindedir.

## Lisans
MIT, bkz. `LICENSE`.
