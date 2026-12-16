"""Evim Klima - Tuya bulut kizilotesi (infrared_ac) klima platformu.

configuration.yaml:
  climate:
    - platform: evim_klima
      name: Yatak Odası Klima
      unique_id: evim_klima_yatak_odasi
      object_id: yatak_odasi_klima          # entity_id = climate.yatak_odasi_klima
      device_id: <Tuya'daki "GREE KLİMA" alt cihazinin id'si>
      temperature_sensor: sensor.yatak_odasi_sicaklik
      humidity_sensor: sensor.yatak_odasi_nem
      remote_entity: remote.yatak_odasi     # (istege bagli) ayni odanin YEREL tuya_local IR kutusu

Yerel once (2026-12-04): Isitma/Sogutma/Kapat tam-durum Gree IR kodu (gree_ir.py, gercek kumandadan
ogrenilmis sablon) once odanin yerel tuya_local IR kutusundan gonderilir; kutu yoksa/hata verirse bulut.
Otomatik/Nem/Fan modlari (yerel sablon yok) bulut ile gider.

Kimlik: /config/evim_tuya/tuya_iot.json {access_id, access_secret, region} (klima ve depo betikleriyle ortak).
Tuya standart komutlari: PowerOn, PowerOff, M (mod 0-4), T (16-30), F (fan 0-3).
Durum: power/mode/temp/wind - kumandanin son gonderdigi durum (Tuya uygulamasindan yapilan
degisiklikler de buraya yansir). Bulut cagri kotasi icin durum 5 dk'da, cevrimici bilgisi 15 dk'da
bir TOPLU (tek cagri) okunur; komuttan sonra 8 sn icinde bir kez tazelenir.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import logging

import voluptuous as vol

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    PLATFORM_SCHEMA,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, CONF_NAME, CONF_UNIQUE_ID, UnitOfTemperature
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)

from . import DOMAIN
from .tuya_api import TuyaCloud, TuyaCloudError
from . import gree_ir

_LOGGER = logging.getLogger(__name__)

CONF_DEVICE_ID = "device_id"
CONF_OBJECT_ID = "object_id"
CONF_TEMP_SENSOR = "temperature_sensor"
CONF_HUM_SENSOR = "humidity_sensor"
CONF_CREDENTIALS = "credentials"
CONF_REMOTE = "remote_entity"
DEFAULT_CREDENTIALS = "/config/evim_tuya/tuya_iot.json"

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend({
    vol.Required(CONF_NAME): cv.string,
    vol.Required(CONF_DEVICE_ID): cv.string,
    vol.Optional(CONF_UNIQUE_ID): cv.string,
    vol.Optional(CONF_OBJECT_ID): cv.string,
    vol.Optional(CONF_TEMP_SENSOR): cv.entity_id,
    vol.Optional(CONF_HUM_SENSOR): cv.entity_id,
    vol.Optional(CONF_CREDENTIALS, default=DEFAULT_CREDENTIALS): cv.string,
    vol.Optional(CONF_REMOTE): cv.entity_id,
})

STATUS_EVERY = timedelta(seconds=300)
ONLINE_EVERY = timedelta(seconds=900)
OFFLINE_EVERY = timedelta(seconds=60)   # cevrimdisi gorunen kumanda varsa: hizli geri alma
AFTER_CMD = 8          # sn: komuttan sonra durum tazeleme
CMD_GAP = 1.0          # sn: arka arkaya IR komutlari arasi (klima kacirmasin)
FAIL_LIMIT = 2         # ust uste bu kadar bulut hatasi -> ulasilamiyor

MODE_FROM_TUYA = {0: HVACMode.COOL, 1: HVACMode.HEAT, 2: HVACMode.AUTO, 3: HVACMode.FAN_ONLY, 4: HVACMode.DRY}
MODE_TO_TUYA = {v: k for k, v in MODE_FROM_TUYA.items()}
FAN_FROM_TUYA = {0: "auto", 1: "low", 2: "medium", 3: "high"}
FAN_TO_TUYA = {v: k for k, v in FAN_FROM_TUYA.items()}
# GREE kumandasinin Tuya kutuphanesinde Otomatik/Nem alma/Fan modunda derece kodu YOK
# (2026-11-17 canli: auto modunda T -> "the infrared code corresponding to the key does not exist").
TEMP_MODES = {HVACMode.HEAT, HVACMode.COOL}
MIN_T, MAX_T = 16, 30


def _int(v, d=None):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return d


def _bool(v):
    return str(v).strip().lower() in ("1", "true", "on")


class Hub:
    """Tum klimalar icin tek bulut istemcisi + toplu durum okuma."""

    def __init__(self, hass: HomeAssistant, cloud: TuyaCloud):
        self.hass = hass
        self.cloud = cloud
        self.entities: dict[str, EvimKlima] = {}
        self.status: dict[str, dict] = {}
        self.online: dict[str, bool] = {}
        self.fails = 0
        self._refresh_unsub = None
        self._first_unsub = None
        self._started = False

    @property
    def ok(self) -> bool:
        return self.fails < FAIL_LIMIT

    def start(self):
        # YAML platformlari paralel kurulur: ilk okuma, SON klima da eklendikten sonra (5 sn
        # sessizlik) tek toplu cagriyla yapilsin; yoksa gec eklenen klima 5 dk "ulasilamiyor" kalir.
        if self._first_unsub:
            self._first_unsub()
        self._first_unsub = async_call_later(self.hass, 5, self._first)
        if self._started:
            return
        self._started = True
        async_track_time_interval(self.hass, self._tick_status, STATUS_EVERY)
        async_track_time_interval(self.hass, self._tick_online, ONLINE_EVERY)
        async_track_time_interval(self.hass, self._tick_offline, OFFLINE_EVERY)

    async def _tick_offline(self, _now=None):
        if any(self.online.get(d) is False for d in self.entities):
            await self.refresh_online()

    async def _first(self, _now=None):
        self._first_unsub = None
        await self.refresh_online()
        await self.refresh_status()

    async def _tick_status(self, _now=None):
        await self.refresh_status()

    async def _tick_online(self, _now=None):
        await self.refresh_online()

    def _ids(self):
        return ",".join(self.entities)

    def _push(self):
        for ent in self.entities.values():
            try:
                ent.from_hub()
            except Exception:  # bir klimanin hatasi digerlerini durdurmasin
                _LOGGER.exception("%s durumu yazilamadi", ent.entity_id)

    async def refresh_status(self):
        if not self.entities:
            return
        try:
            res = await self.cloud.request("GET", "/v1.0/devices/status", {"device_ids": self._ids()})
        except (TuyaCloudError, asyncio.TimeoutError, OSError, ValueError) as e:
            self.fails += 1
            _LOGGER.warning("Tuya bulut durum okunamadi (%s. kez): %s", self.fails, e)
            self._push()
            return
        self.fails = 0
        for dev, items in (res or {}).items():
            self.status[dev] = {i.get("code"): i.get("value") for i in items or []}
        self._push()

    async def refresh_online(self):
        if not self.entities:
            return
        try:
            res = await self.cloud.request("GET", "/v1.0/devices", {"device_ids": self._ids()})
        except (TuyaCloudError, asyncio.TimeoutError, OSError, ValueError) as e:
            _LOGGER.warning("Tuya bulut cevrimici bilgisi okunamadi: %s", e)
            return
        if isinstance(res, dict):
            res = res.get("devices") or res.get("list") or []
        back = False
        for d in res or []:
            if d.get("id"):
                on = bool(d.get("online"))
                back |= on and self.online.get(d["id"]) is False
                self.online[d["id"]] = on
        self._push()
        if back:   # geri gelen kumandanin guncel durumunu hemen al
            self.schedule_refresh()

    def schedule_refresh(self):
        if self._refresh_unsub:
            self._refresh_unsub()

        async def _run(_now):
            self._refresh_unsub = None
            await self.refresh_status()

        self._refresh_unsub = async_call_later(self.hass, AFTER_CMD, _run)

    async def command(self, dev: str, code: str, value):
        await self.cloud.request("POST", f"/v1.0/devices/{dev}/commands",
                                 body={"commands": [{"code": code, "value": value}]})


async def _get_hub(hass: HomeAssistant, cred_path: str) -> Hub:
    data = hass.data.setdefault(DOMAIN, {})
    lock = data.setdefault("lock", asyncio.Lock())
    async with lock:
        hub = data.get(cred_path)
        if hub:
            return hub

        def _load():
            with open(cred_path, encoding="utf-8") as f:
                return json.load(f)

        cfg = await hass.async_add_executor_job(_load)
        cloud = TuyaCloud(async_get_clientsession(hass), cfg["access_id"], cfg["access_secret"],
                          cfg.get("region", "eu"))
        hub = data[cred_path] = Hub(hass, cloud)
        return hub


async def async_setup_platform(hass: HomeAssistant, config, async_add_entities, discovery_info=None):
    hub = await _get_hub(hass, config[CONF_CREDENTIALS])
    ent = EvimKlima(hub, config)
    hub.entities[config[CONF_DEVICE_ID]] = ent
    async_add_entities([ent])
    hub.start()


class EvimKlima(ClimateEntity):
    _attr_should_poll = False
    _attr_assumed_state = True
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = MIN_T
    _attr_max_temp = MAX_T
    _attr_target_temperature_step = 1
    _attr_precision = 1.0
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT, HVACMode.COOL, HVACMode.AUTO, HVACMode.DRY,
                        HVACMode.FAN_ONLY]
    _attr_fan_modes = ["auto", "low", "medium", "high"]
    _attr_supported_features = (ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.FAN_MODE
                                | ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF)

    def __init__(self, hub: Hub, config):
        self.hub = hub
        self.dev = config[CONF_DEVICE_ID]
        self._attr_name = config[CONF_NAME]
        self._attr_unique_id = config.get(CONF_UNIQUE_ID) or f"evim_klima_{self.dev}"
        if config.get(CONF_OBJECT_ID):
            self.entity_id = f"climate.{config[CONF_OBJECT_ID]}"
        self._temp_sensor = config.get(CONF_TEMP_SENSOR)
        self._hum_sensor = config.get(CONF_HUM_SENSOR)
        self._remote = config.get(CONF_REMOTE)
        self._last_path = None
        self._cloud_snap = None
        self._lock = asyncio.Lock()
        self._power = False
        self._mode = 1
        self._temp = 24
        self._wind = 0
        self._have = False
        self._pending: dict[str, int] = {}

    # ---- durum ----------------------------------------------------------------------------
    async def async_added_to_hass(self):
        ids = [e for e in (self._temp_sensor, self._hum_sensor) if e]
        if ids:
            self.async_on_remove(async_track_state_change_event(self.hass, ids, self._sensor_changed))
        self._read_sensors()

    @callback
    def _sensor_changed(self, _event: Event):
        self._read_sensors()
        self.async_write_ha_state()

    def _read_sensors(self):
        def val(eid):
            s = eid and self.hass.states.get(eid)
            try:
                return float(s.state) if s else None
            except (TypeError, ValueError):
                return None
        self._attr_native_current_temperature = val(self._temp_sensor)
        self._attr_current_humidity = val(self._hum_sensor)

    @callback
    def from_hub(self):
        st = self.hub.status.get(self.dev)
        if st and self._cloud_snap is not None:
            if dict(st) == self._cloud_snap:
                st = None                  # bulut eski durumu tekrar ediyor: yerel durumu koru
            else:
                self._cloud_snap = None    # bulutta yeni komut (Smart Life): onu kabul et
        if st and not self._lock.locked():
            self._power = _bool(st.get("power"))
            self._mode = _int(st.get("mode"), self._mode)
            self._temp = _int(st.get("temp"), self._temp)
            self._wind = _int(st.get("wind"), self._wind)
            self._have = True
            if self._power:
                self._pending.clear()
        if self.hass:
            self.async_write_ha_state()

    def _local_ok(self) -> bool:
        s = self._remote and self.hass and self.hass.states.get(self._remote)
        return bool(s) and s.state not in ("unavailable", "unknown")

    def _cloud_ok(self) -> bool:
        return self._have and self.hub.ok and self.hub.online.get(self.dev, True)

    @property
    def available(self) -> bool:
        return self._cloud_ok() or self._local_ok()

    @property
    def hvac_mode(self):
        return MODE_FROM_TUYA.get(self._mode, HVACMode.HEAT) if self._power else HVACMode.OFF

    def _temp_ok(self):
        return self.hvac_mode in TEMP_MODES or self.hvac_mode == HVACMode.OFF

    @property
    def supported_features(self):
        f = ClimateEntityFeature.FAN_MODE | ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        return f | ClimateEntityFeature.TARGET_TEMPERATURE if self._temp_ok() else f

    @property
    def native_target_temperature(self):
        return self._pending.get("T", self._temp) if self._temp_ok() else None

    @property
    def fan_mode(self):
        return FAN_FROM_TUYA.get(self._pending.get("F", self._wind), "auto")

    @property
    def extra_state_attributes(self):
        return {"last_on_operation": MODE_FROM_TUYA.get(self._pending.get("M", self._mode), HVACMode.HEAT),
                "kaynak": ("Önce yerel IR kutusu, olmazsa Tuya bulut" if self._remote else "Tuya bulut kızılötesi (GREE KLİMA)"),
                "son_komut_yolu": self._last_path}

    @staticmethod
    def _apply(state, code, val):
        p, m, t, w = state
        if code == "PowerOn":
            p = True
        elif code == "PowerOff":
            p = False
        elif code == "M":
            m = val
        elif code == "T":
            t = val
        elif code == "F":
            w = val
        return p, m, t, w

    @staticmethod
    def _local_code(state):
        """Yerel IR kodu; sablonu olmayan modda (Otomatik/Nem/Fan) None -> bulut."""
        p, m, t, w = state
        mode = str(MODE_FROM_TUYA.get(m, HVACMode.HEAT))
        if not p and mode not in gree_ir.MODE:
            mode = "heat"          # kapatma kodu: mod onemsiz
        return gree_ir.kod(p, mode, t, FAN_FROM_TUYA.get(w, "auto"))

    async def _send_local(self, state):
        code = self._local_code(state)
        if code is None:
            raise ValueError("bu mod için yerel kod yok")
        await self.hass.services.async_call("remote", "send_command",
                                            {"entity_id": self._remote, "command": ["b64:" + code]},
                                            blocking=True)

    # ---- komut ----------------------------------------------------------------------------
    async def _send(self, cmds):
        async with self._lock:
            hedef = (self._power, self._mode, self._temp, self._wind)
            for code, val in cmds:
                hedef = self._apply(hedef, code, val)
            # 2026-12-04 Ev sahibi: ONCE YEREL (kutu ayni evde, internetsiz) -> olmazsa bulut.
            if self._local_ok() and self._local_code(hedef) is not None:
                try:
                    await self._send_local(hedef)
                except Exception as e:  # noqa: BLE001 - bulut yedegine dus
                    _LOGGER.warning("%s: yerel IR başarısız, bulut deneniyor: %s", self.entity_id, e)
                else:
                    self._local_done(hedef, "yerel IR")
                    return
            if not self._cloud_ok() and self._local_ok():
                # bulut ulasilamiyor (internet kesik): beklemeden yerel IR
                await self._local_or_raise(hedef, "bulut ulaşılamıyor")
                return
            for i, (code, val) in enumerate(cmds):
                if i:
                    await asyncio.sleep(CMD_GAP)
                try:
                    await self.hub.command(self.dev, code, val)
                except (TuyaCloudError, asyncio.TimeoutError, OSError, ValueError) as e:
                    self.hub.schedule_refresh()
                    if self._local_ok():
                        await self._local_or_raise(hedef, f"bulut hatası: {e}")
                        return
                    raise HomeAssistantError(f"{self.name}: klima komutu gönderilemedi ({e})") from e
                if code == "PowerOn":
                    self._power = True
                elif code == "PowerOff":
                    self._power = False
                elif code == "M":
                    self._mode = val
                elif code == "T":
                    self._temp = val
                elif code == "F":
                    self._wind = val
            self._last_path = "bulut"
            self._cloud_snap = None
        if self._power:
            self._pending.clear()
        self.async_write_ha_state()
        self.hub.schedule_refresh()

    async def _local_or_raise(self, hedef, neden):
        """Kilit icinde cagrilir. Tam durumu yerel IR ile gonderir ve durumu gunceller."""
        try:
            await self._send_local(hedef)
        except Exception as e:  # noqa: BLE001 - servis hatasi kullaniciya acik mesajla donsun
            raise HomeAssistantError(f"{self.name}: bulut ve yerel IR başarısız ({neden}; yerel: {e})") from e
        _LOGGER.warning("%s: yerel IR ile gönderildi (%s)", self.entity_id, neden)
        self._local_done(hedef, "yerel IR (yedek)")

    def _local_done(self, hedef, yol):
        """Yerel gonderimden sonra durumu yaz. Bulut bu komutu bilmez: buluttaki durum
        degismedikce (Smart Life'tan yeni komut yoksa) 5 dk'lik bulut okumasi bunu ezmesin."""
        self._power, self._mode, self._temp, self._wind = hedef
        self._cloud_snap = dict(self.hub.status.get(self.dev) or {})
        self._last_path = yol
        if self._power:
            self._pending.clear()
        self.async_write_ha_state()

    async def async_set_hvac_mode(self, hvac_mode):
        hvac_mode = HVACMode(hvac_mode)
        if hvac_mode == HVACMode.OFF:
            await self._send([("PowerOff", "PowerOff")])
            return
        m = MODE_TO_TUYA[hvac_mode]
        cmds = []
        if not self._power:
            cmds.append(("PowerOn", "PowerOn"))
        if m != self._mode:
            cmds.append(("M", m))
        for code, cur in (("T", self._temp), ("F", self._wind)):
            if code == "T" and hvac_mode not in TEMP_MODES:
                continue
            if code in self._pending and self._pending[code] != cur:
                cmds.append((code, self._pending[code]))
        if not cmds:
            # HA "acik" saniyor ama emin degiliz (IR geri bildirim vermez): ayni modu secmek
            # tam durumu yeniden gonderir, klima elle kapatilmissa da acilir.
            cmds.append(("PowerOn", "PowerOn"))
        await self._send(cmds)

    async def async_turn_on(self):
        await self.async_set_hvac_mode(MODE_FROM_TUYA.get(self._pending.get("M", self._mode), HVACMode.HEAT))

    async def async_turn_off(self):
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_temperature(self, **kwargs):
        hv = kwargs.get(ATTR_HVAC_MODE)
        t = kwargs.get(ATTR_TEMPERATURE)
        if t is not None:
            t = max(MIN_T, min(MAX_T, int(round(float(t)))))
        if hv is not None:
            # Istenen moda gore karar ver (simdiki moda gore degil): derece kabul eden modda
            # derece mod komutuyla birlikte gider; Otomatik/Nem/Fan'da derece yok sayilir.
            hv = HVACMode(hv)
            if t is not None and (hv in TEMP_MODES or hv == HVACMode.OFF):
                self._pending["T"] = t
            await self.async_set_hvac_mode(hv)
            return
        if t is None:
            return
        if not self._temp_ok():
            raise HomeAssistantError(f"{self.name}: bu modda derece ayarlanamaz (yalnız Isıtma/Soğutma)")
        if self._power:
            if t != self._temp:
                await self._send([("T", t)])
        else:
            self._pending["T"] = t
            self.async_write_ha_state()

    async def async_set_fan_mode(self, fan_mode):
        f = FAN_TO_TUYA.get(fan_mode)
        if f is None:
            raise HomeAssistantError(f"Desteklenmeyen fan modu: {fan_mode}")
        if self._power:
            if f != self._wind:
                await self._send([("F", f)])
        else:
            self._pending["F"] = f
            self.async_write_ha_state()
