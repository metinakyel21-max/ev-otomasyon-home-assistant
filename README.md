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

## Örnek kullanım: güvenlik özellikleri (genel örnekler)

> Bu bölüm **yalnızca genel örneklerdir**. Depodaki koda, panoya ve otomasyonlara dahil değildir; varlık adları, adresler ve
> değerler uydurmadır. Kendi sisteminize uyarlarken yetkisiz erişim riskini düşünün: bu tür varlıkları internete açmayın,
> yalnızca güvenilir kullanıcılara yetki verin ve kimlik bilgilerini `secrets.yaml` içinde saklayın.

### Kilit (`lock.ornek_kapi`)
Bir bulut veya yerel API'yi çağıran komutla çalışan şablon kilit:
```yaml
shell_command:
  ornek_kilit_ac: "python3 /config/ornek/kilit_ac.py"   # betik kendi kilit API'nizi çağırır

template:
  - lock:
      - name: "Örnek Kapı"
        unique_id: ornek_kapi_kilit
        state: "{{ is_state('binary_sensor.ornek_kapi_kontak', 'off') }}"
        lock:
          - action: shell_command.ornek_kilit_kapat
        unlock:
          - action: shell_command.ornek_kilit_ac
```

### Kapı / pencere sensörü (`binary_sensor.ornek_kapi_kontak`)
```yaml
automation:
  - alias: "Örnek: kapı açık kalırsa bildir"
    triggers:
      - trigger: state
        entity_id: binary_sensor.ornek_kapi_kontak
        to: "on"
        for: { minutes: 10 }
    actions:
      - action: notify.ornek_telefon
        data: { title: "Kapı açık", message: "Örnek kapı uzun süredir açık." }
```

### Kayar / bahçe kapısı (`cover.ornek_bahce_kapisi`)
```yaml
script:
  ornek_bahce_kapisi_degistir:
    alias: "Örnek bahçe kapısını aç/kapat"
    sequence:
      - action: cover.toggle
        target: { entity_id: cover.ornek_bahce_kapisi }
```

### Kamera (`camera.ornek_kamera`)
```yaml
# configuration.yaml: RTSP kamera (adres ve kimlik bilgileri örnektir; gerçek değerleri secrets.yaml'a yazın)
camera:
  - platform: generic
    name: "Örnek Kamera"
    stream_source: !secret ornek_kamera_rtsp   # ör. rtsp://KULLANICI:PAROLA@192.0.2.50:554/akis
    still_image_url: !secret ornek_kamera_foto
```

### Alarm (`alarm_control_panel.ornek_alarm`)
```yaml
alarm_control_panel:
  - platform: manual
    name: "Örnek Alarm"
    code: !secret ornek_alarm_kodu
    arming_time: 30
    delay_time: 20
    trigger_time: 120

automation:
  - alias: "Örnek: alarm tetiklenince bildir"
    triggers:
      - trigger: state
        entity_id: alarm_control_panel.ornek_alarm
        to: "triggered"
    actions:
      - action: notify.ornek_telefon
        data: { title: "Alarm", message: "Örnek alarm tetiklendi." }
```

### Evde var/yok bilgisi (`person.ornek_kisi`)
```yaml
automation:
  - alias: "Örnek: herkes evden çıkınca ışıkları kapat"
    triggers:
      - trigger: state
        entity_id: zone.home
        to: "0"
    actions:
      - action: light.turn_off
        target: { entity_id: all }
```

Kişi takibi telefon uygulamasının konum bilgisine dayanır. Bu bilginin kimlerle ve hangi hizmetlerle paylaşıldığını kendiniz denetleyin.

## Otomasyon örnekleri (adım adım uyarlama)

Aşağıdaki örneklerin hepsi **genel**dir: varlık adları (`*.ornek_*`), eşikler ve süreler uydurmadır. Eşik ve süreleri koda yazmak
yerine yardımcı varlıklarla (`input_number`) tutmak, değerleri arayüzden değiştirmenizi sağlar. Kendi sisteminize uyarlamak için
**(1)** örnek varlık adlarını kendi varlıklarınızla değiştirin, **(2)** yardımcı varlıkları (Ayarlar → Cihazlar ve hizmetler → Yardımcılar)
oluşturup değerlerini siz girin, **(3)** otomasyonu önce kapalı yükleyip *Otomasyon izleme* ekranından deneyin.

Yardımcı varlıklar (örnek):
```yaml
input_number:
  ornek_acma_seviyesi: { name: "Açma seviyesi", min: 0, max: 100, step: 1, unit_of_measurement: "%" }
  ornek_kapatma_seviyesi: { name: "Kapatma seviyesi", min: 0, max: 100, step: 1, unit_of_measurement: "%" }
  ornek_esik_alt: { name: "Alt eşik", min: 0, max: 100, step: 0.5 }
  ornek_esik_ust: { name: "Üst eşik", min: 0, max: 100, step: 0.5 }
  ornek_sure_dk: { name: "Bekleme süresi (dk)", min: 1, max: 120, step: 1 }
input_boolean:
  ornek_otomatik: { name: "Otomatik kontrol" }
```

### 1. Kopan yerel entegrasyonu yeniden yükleme (Yerel Bekçi)
**Ne işe yarar:** Yerel (LAN) bağlanan bir entegrasyon koptuğunda, bir süre bekleyip girişi otomatik yeniden yükler; cihazı sürekli zorlamamak için denemeler arasını açar.
```yaml
automation:
  - alias: "Örnek: kopan yerel girişi yeniden yükle"
    mode: single
    triggers:
      - trigger: state
        entity_id: binary_sensor.ornek_cihaz_baglanti
        to: "off"
        for: { minutes: "{{ states('input_number.ornek_sure_dk') | int }}" }
    actions:
      - action: homeassistant.reload_config_entry
        data: { entry_id: "ORNEK_ENTRY_ID" }      # Ayarlar → Cihazlar → girişin adresindeki kimlik
        continue_on_error: true
```
**Uyarlama:** `entry_id` değerini kendi girişinizin kimliğiyle değiştirin; ilk denemeden sonra aralığı büyütmek için ikinci bir otomasyon veya `repeat` ekleyin.

### 2. Depo seviyesine göre pompa (Dolum Pompası)
**Ne işe yarar:** Doluluk açma seviyesinin altına inince pompayı açar, kapatma seviyesine gelince kapatır. Yalnızca "Otomatik kontrol" açıkken çalışır.
```yaml
automation:
  - alias: "Örnek: depo dolum pompası"
    mode: queued
    triggers:
      - trigger: numeric_state
        entity_id: sensor.ornek_depo_doluluk
        below: input_number.ornek_acma_seviyesi
        id: dusuk
      - trigger: numeric_state
        entity_id: sensor.ornek_depo_doluluk
        above: input_number.ornek_kapatma_seviyesi
        id: dolu
    conditions:
      - condition: state
        entity_id: input_boolean.ornek_otomatik
        state: "on"
    actions:
      - choose:
          - conditions: "{{ trigger.id == 'dusuk' }}"
            sequence: [{ action: switch.turn_on, target: { entity_id: switch.ornek_pompa } }]
          - conditions: "{{ trigger.id == 'dolu' }}"
            sequence: [{ action: switch.turn_off, target: { entity_id: switch.ornek_pompa } }]
```
**Uyarlama:** Sensör ve anahtar adlarını değiştirin; pompa için ayrıca azami çalışma süresi koruması (aşağıdaki bekçi) ekleyin.

### 3. Pompa bekçisi (yalnız bildirim)
**Ne işe yarar:** Pompaya komut vermez; kapanması gerekirken kapanmadıysa telefona haber verir.
```yaml
automation:
  - alias: "Örnek: pompa bekçisi"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.ornek_depo_doluluk
        above: input_number.ornek_kapatma_seviyesi
        for: { minutes: "{{ states('input_number.ornek_sure_dk') | int }}" }
    conditions:
      - condition: state
        entity_id: switch.ornek_pompa
        state: "on"
    actions:
      - action: notify.ornek_telefon
        data: { title: "Pompa uyarısı", message: "Depo dolu görünüyor ama pompa hâlâ açık." }
```
**Uyarlama:** Ters durum (seviye düşük, pompa kapalı) için aynı kalıpta ikinci bir otomasyon yazın; azami çalışma süresi için `for:` ile açık kalma süresini izleyin.

### 4. Bulutta geri dönen cihazı yerelde hemen bağlama
**Ne işe yarar:** Cihaz bulutta yeniden çevrimiçi olunca yerel bağlantı hâlâ kopuksa yerel girişi hemen yeniden bağlar.
```yaml
automation:
  - alias: "Örnek: bulutta döndü, yerel bağlan"
    triggers:
      - trigger: state
        entity_id: binary_sensor.ornek_cihaz_bulut
        to: "on"
    conditions:
      - condition: state
        entity_id: binary_sensor.ornek_cihaz_baglanti
        state: "off"
    actions:
      - delay: { seconds: "{{ states('input_number.ornek_sure_dk') | int }}" }
      - action: homeassistant.reload_config_entry
        data: { entry_id: "ORNEK_ENTRY_ID" }
```

### 5. Ayarları iki sistemde eşitleme (bulut kuralları)
**Ne işe yarar:** HA'daki eşikler değişince, aynı değerleri başka bir sistemdeki (ör. bulut hizmetindeki) kurallara betikle yazar.
```yaml
shell_command:
  ornek_esitle: "python3 /config/ornek/esitle.py {{ acma }} {{ kapatma }} {{ otomatik }}"

automation:
  - alias: "Örnek: eşikleri eşitle"
    triggers:
      - trigger: state
        entity_id: [input_number.ornek_acma_seviyesi, input_number.ornek_kapatma_seviyesi, input_boolean.ornek_otomatik]
    actions:
      - action: shell_command.ornek_esitle
        data:
          acma: "{{ states('input_number.ornek_acma_seviyesi') }}"
          kapatma: "{{ states('input_number.ornek_kapatma_seviyesi') }}"
          otomatik: "{{ states('input_boolean.ornek_otomatik') }}"
```
**Uyarlama:** `esitle.py` betiği kendi hizmetinizin API'sini çağırmalıdır; kimlik bilgilerini betik dosyasına değil ayrı bir gizli dosyaya koyun.

### 6. Sıcaklığa göre ikinci pompayı aç/kapat (ısı pompası yardımcı pompası)
**Ne işe yarar:** Bir sıcaklık okuması alt eşiğin altına inince yardımcı pompayı kapatır, üst eşiğin üstüne çıkınca açar; arada durumu korur. Veri eski/yoksa pompaya dokunmaz, sürerse bildirir.
```yaml
automation:
  - alias: "Örnek: yardımcı pompa sıcaklık kuralı"
    triggers:
      - trigger: state
        entity_id: sensor.ornek_hat_sicakligi
    conditions:
      - condition: template
        value_template: "{{ states('sensor.ornek_hat_sicakligi') not in ['unknown', 'unavailable'] }}"
    actions:
      - choose:
          - conditions: "{{ states('sensor.ornek_hat_sicakligi') | float < states('input_number.ornek_esik_alt') | float }}"
            sequence: [{ action: switch.turn_off, target: { entity_id: switch.ornek_yardimci_pompa } }]
          - conditions: "{{ states('sensor.ornek_hat_sicakligi') | float > states('input_number.ornek_esik_ust') | float }}"
            sequence: [{ action: switch.turn_on, target: { entity_id: switch.ornek_yardimci_pompa } }]
  - alias: "Örnek: veri gelmiyorsa bildir"
    triggers:
      - trigger: state
        entity_id: sensor.ornek_hat_sicakligi
        to: "unavailable"
        for: { minutes: "{{ states('input_number.ornek_sure_dk') | int }}" }
    actions:
      - action: notify.ornek_telefon
        data: { message: "Sıcaklık verisi gelmiyor; yardımcı pompaya dokunulmadı." }
```

### Güvenlik otomasyonu örnekleri (genel)
Bunlar depodaki kodda **yer almaz**; yalnızca uyarlayabileceğiniz örneklerdir.

**Kapı açık kalınca bildir**
```yaml
automation:
  - alias: "Örnek: kapı açık kalınca bildir"
    triggers:
      - trigger: state
        entity_id: binary_sensor.ornek_kapi_kontak
        to: "on"
        for: { minutes: "{{ states('input_number.ornek_sure_dk') | int }}" }
    actions:
      - action: notify.ornek_telefon
        data: { title: "Kapı açık", message: "Örnek kapı uzun süredir açık." }
```

**Evden çıkınca kilitle**
```yaml
automation:
  - alias: "Örnek: evden çıkınca kilitle"
    triggers:
      - trigger: state
        entity_id: person.ornek_kisi
        from: "home"
    conditions:
      - condition: state
        entity_id: lock.ornek_kapi
        state: "unlocked"
    actions:
      - action: lock.lock
        target: { entity_id: lock.ornek_kapi }
      - action: notify.ornek_telefon
        data: { message: "Kapı otomatik kilitlendi." }
```

**Hareket algılanınca ışığı yak, sonra söndür**
```yaml
automation:
  - alias: "Örnek: harekette ışık"
    triggers:
      - trigger: state
        entity_id: binary_sensor.ornek_hareket
        to: "on"
    conditions:
      - condition: numeric_state
        entity_id: sensor.ornek_aydinlik
        below: input_number.ornek_esik_alt     # yeterince karanlıksa
    actions:
      - action: light.turn_on
        target: { entity_id: light.ornek_isik }
      - delay: { minutes: "{{ states('input_number.ornek_sure_dk') | int }}" }
      - action: light.turn_off
        target: { entity_id: light.ornek_isik }
```

**Herkes çıkınca alarmı kur**
```yaml
automation:
  - alias: "Örnek: herkes çıkınca alarmı kur"
    triggers:
      - trigger: numeric_state
        entity_id: zone.home
        below: 1
    actions:
      - action: alarm_control_panel.alarm_arm_away
        target: { entity_id: alarm_control_panel.ornek_alarm }
        data: { code: !secret ornek_alarm_kodu }
```

**Alarm tetiklenince siren ve kamera görüntüsü**
```yaml
automation:
  - alias: "Örnek: alarm tetiklendi"
    triggers:
      - trigger: state
        entity_id: alarm_control_panel.ornek_alarm
        to: "triggered"
    actions:
      - action: siren.turn_on
        target: { entity_id: siren.ornek_siren }
      - action: camera.snapshot
        target: { entity_id: camera.ornek_kamera }
        data: { filename: "/config/www/ornek_goruntu.jpg" }
      - action: notify.ornek_telefon
        data: { title: "Alarm", message: "Örnek alarm tetiklendi." }
```

**Bahçe kapısı açık unutulursa kapat**
```yaml
automation:
  - alias: "Örnek: bahçe kapısını kapat"
    triggers:
      - trigger: state
        entity_id: cover.ornek_bahce_kapisi
        to: "open"
        for: { minutes: "{{ states('input_number.ornek_sure_dk') | int }}" }
    actions:
      - action: cover.close_cover
        target: { entity_id: cover.ornek_bahce_kapisi }
```
**Uyarlama:** Bu varlıkları internete açmayın; kilit ve alarm komutlarında bildirimi ve yetkiyi (kimler tetikleyebilir) ayrıca sınırlayın.

## Lisans
MIT, bkz. `LICENSE`.
