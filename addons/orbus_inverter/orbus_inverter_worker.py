#!/usr/bin/env python3
"""Orbus inverter bridge -- read the inverter over USB and publish to Home Assistant.

Measured facts this is built on (2026-09-11, against the live unit):

  * The inverter presents a Cypress USB-HID bridge, 0665:5161, with a
    vendor-defined 8-byte Output report for commands and an 8-byte Input report
    for replies.  There is no interrupt-OUT endpoint, so commands go out as HID
    SET_REPORT (bmRequestType 0x21, bRequest 0x09, wValue 0x0200) on the
    control pipe and replies come back on interrupt-IN 0x81.
  * It speaks Voltronic PI30: `QPI` answers `(PI30`.  CRC16-XMODEM is
    mandatory -- without it every command returns `(NAK`.
  * Its buffer holds stale bytes between exchanges, so each query drains the
    interrupt endpoint first.  This is the same problem NUT 2.8.6 added its
    `cypress_drain_quirk` for.
  * Only one process may hold the device.  The NUT add-on was stopped and set
    to manual boot; if it ever runs again this bridge gets "Resource busy" and
    the inverter goes silent.

Publishing goes straight to Home Assistant's REST API through the Supervisor
proxy, so no MQTT broker is needed.  States are re-asserted every cycle, which
means the entities heal themselves after a Home Assistant restart.

Only query commands are sent.  No setting, shutdown or battery-test command is
ever issued.
"""
import json
import os
import time
import urllib.error
import urllib.request

VID, PID = 0x0665, 0x5161
STATE_FILE = "/share/orbus/last_reading.json"
HA_URL = "http://supervisor/core/api"

import usb.core
import usb.util


def log(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)


def supervisor_token():
    """The HA base image runs services under s6, which stages the container
    environment as files rather than exporting it to a plain shebang script."""
    tok = os.environ.get("SUPERVISOR_TOKEN", "").strip()
    if tok:
        return tok
    for path in ("/run/s6/container_environment/SUPERVISOR_TOKEN",
                 "/var/run/s6/container_environment/SUPERVISOR_TOKEN"):
        try:
            with open(path) as f:
                tok = f.read().strip()
            if tok:
                return tok
        except OSError:
            continue
    return ""


SUPERVISOR_TOKEN = supervisor_token()


def options():
    try:
        with open("/data/options.json") as f:
            return json.load(f)
    except Exception:
        return {}


SCAN = max(10, int(options().get("scan_interval", 20)))


# --------------------------------------------------------------------- USB
def crc16_xmodem(data: bytes) -> bytes:
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    hi, lo = (crc >> 8) & 0xFF, crc & 0xFF
    if hi in (0x28, 0x0D, 0x0A):
        hi += 1
    if lo in (0x28, 0x0D, 0x0A):
        lo += 1
    return bytes([hi, lo])


class Bridge:
    def __init__(self):
        self.dev = None

    def open(self):
        self.dev = usb.core.find(idVendor=VID, idProduct=PID)
        if self.dev is None:
            return False, "USB cihazi yok"
        try:
            if self.dev.is_kernel_driver_active(0):
                self.dev.detach_kernel_driver(0)
        except Exception as e:
            return False, f"detach: {e}"
        try:
            self.dev.set_configuration()
        except Exception as e:
            # Busy almost always means another add-on (NUT) holds the device.
            if getattr(e, "errno", None) == 16:
                return False, "USB mesgul (baska bir eklenti tutuyor)"
        try:
            usb.util.claim_interface(self.dev, 0)
        except Exception as e:
            if getattr(e, "errno", None) == 16:
                return False, "USB mesgul (baska bir eklenti tutuyor)"
        return True, None

    def close(self):
        for fn in (lambda: usb.util.release_interface(self.dev, 0),
                   lambda: usb.util.dispose_resources(self.dev)):
            try:
                fn()
            except Exception:
                pass
        self.dev = None

    def drain(self, rounds=12, timeout=25):
        for _ in range(rounds):
            try:
                self.dev.read(0x81, 8, timeout)
            except Exception:
                break

    def query(self, cmd, wait=4.0):
        self.drain()
        payload = cmd.encode() + crc16_xmodem(cmd.encode()) + b"\r"
        for i in range(0, len(payload), 8):
            self.dev.ctrl_transfer(0x21, 0x09, 0x0200, 0,
                                   bytes(payload[i:i + 8]).ljust(8, b"\x00"), 5000)
            time.sleep(0.03)
        buf = b""
        end = time.time() + wait
        while time.time() < end:
            try:
                buf += bytes(self.dev.read(0x81, 8, 500))
            except Exception:
                continue
            if b"\r" in buf:
                break
        if b"\r" not in buf:
            return None
        body = buf.split(b"\r")[0]
        if body.startswith(b"(NAK"):
            return None
        # Drop the two CRC bytes the inverter appends.
        return body[:-2] if len(body) > 3 else body


# ----------------------------------------------------------------- parsing
def num(tok):
    try:
        return float(tok)
    except (TypeError, ValueError):
        return None


# QMOD returns a single letter.
MODES = {
    "P": "Açılıyor", "S": "Bekleme", "L": "Şebeke", "B": "Akü",
    "F": "Arıza", "H": "Güç Tasarrufu", "D": "Kapalı", "Y": "Bypass",
    "E": "Eko",
}


def parse_qpigs(raw: bytes):
    """PI30 QPIGS, 21 fields.  Field order per the PI30 protocol document."""
    f = raw.decode("ascii", "ignore").lstrip("(").split()
    if len(f) < 17:
        return None
    v = {
        "input_voltage": num(f[0]),
        "input_frequency": num(f[1]),
        "output_voltage": num(f[2]),
        "output_frequency": num(f[3]),
        "output_apparent_power": num(f[4]),
        "output_power": num(f[5]),
        "load": num(f[6]),
        "bus_voltage": num(f[7]),
        "battery_voltage": num(f[8]),
        "battery_charge_current": num(f[9]),
        "battery_charge": num(f[10]),
        "heatsink_raw": num(f[11]),
        "pv_current": num(f[12]),
        "pv_voltage": num(f[13]),
        "scc_battery_voltage": num(f[14]),
        "battery_discharge_current": num(f[15]),
    }
    if len(f) >= 20:
        v["pv_power"] = num(f[19])
    if len(f) >= 17 and len(f[16]) >= 8:
        v["_status_bits"] = f[16]
    # This unit reports the heat sink field as tenths: it reads ~0480-0487,
    # which is impossible as degrees C but sits right where a lightly loaded
    # inverter's heat sink should be once scaled.  The raw figure is kept as an
    # attribute so the scaling stays checkable.
    hr = v.get("heatsink_raw")
    if hr is not None:
        v["temperature"] = round(hr / 10.0, 1) if hr > 100 else hr
    return {k: x for k, x in v.items() if x is not None}


# -------------------------------------------------------------- publishing
SENSORS = {
    "status":                  ("sensor.orbus_durum", "İnvertör Durumu", None, None, None),
    "input_voltage":           ("sensor.orbus_giris_voltaji", "İnvertör Giriş Voltajı", "V", "voltage", "measurement"),
    "input_frequency":         ("sensor.orbus_giris_frekansi", "İnvertör Giriş Frekansı", "Hz", "frequency", "measurement"),
    "output_voltage":          ("sensor.orbus_cikis_voltaji", "İnvertör Çıkış Voltajı", "V", "voltage", "measurement"),
    "output_frequency":        ("sensor.orbus_cikis_frekansi", "İnvertör Çıkış Frekansı", "Hz", "frequency", "measurement"),
    "output_power":            ("sensor.orbus_cikis_gucu", "İnvertör Çıkış Gücü", "W", "power", "measurement"),
    "output_apparent_power":   ("sensor.orbus_gorunur_guc", "İnvertör Görünür Güç", "VA", "apparent_power", "measurement"),
    "load":                    ("sensor.orbus_yuk", "İnvertör Yük", "%", None, "measurement"),
    "bus_voltage":             ("sensor.orbus_bus_voltaji", "İnvertör Bus Voltajı", "V", "voltage", "measurement"),
    "battery_voltage":         ("sensor.orbus_aku_voltaji", "Akü Voltajı", "V", "voltage", "measurement"),
    "battery_charge":          ("sensor.orbus_aku_doluluk", "Akü Doluluk", "%", "battery", "measurement"),
    "battery_charge_current":  ("sensor.orbus_aku_sarj_akimi", "Akü Şarj Akımı", "A", "current", "measurement"),
    "battery_discharge_current": ("sensor.orbus_aku_desarj_akimi", "Akü Deşarj Akımı", "A", "current", "measurement"),
    "scc_battery_voltage":     ("sensor.orbus_scc_aku_voltaji", "Şarj Ünitesi Akü Voltajı", "V", "voltage", "measurement"),
    "pv_voltage":              ("sensor.orbus_pv_voltaji", "PV Voltajı", "V", "voltage", "measurement"),
    "pv_current":              ("sensor.orbus_pv_akimi", "PV Akımı", "A", "current", "measurement"),
    "pv_power":                ("sensor.orbus_pv_gucu", "PV Gücü", "W", "power", "measurement"),
    "temperature":             ("sensor.orbus_sicaklik", "İnvertör Sıcaklığı", "°C", "temperature", "measurement"),
}

DEVICE_INFO = {}


def post(entity_id, state, attrs):
    body = json.dumps({"state": state, "attributes": attrs}).encode()
    req = urllib.request.Request(
        f"{HA_URL}/states/{entity_id}", data=body, method="POST",
        headers={"Authorization": f"Bearer {SUPERVISOR_TOKEN}",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15):
            return True
    except urllib.error.HTTPError as e:
        log(f"  {entity_id} HTTP {e.code}")
    except Exception as e:
        log(f"  {entity_id} {type(e).__name__}: {e}")
    return False


def publish(values):
    ok = 0
    for key, val in values.items():
        if key.startswith("_") or key not in SENSORS:
            continue
        eid, name, unit, dc, sc = SENSORS[key]
        a = {"friendly_name": name, "source": "orbus_inverter_bridge"}
        a.update(DEVICE_INFO)
        if key == "temperature" and "heatsink_raw" in values:
            a["ham_deger"] = values["heatsink_raw"]
            a["olcek"] = "ham/10"
        if unit:
            a["unit_of_measurement"] = unit
        if dc:
            a["device_class"] = dc
        if sc:
            a["state_class"] = sc
        if post(eid, val, a):
            ok += 1
    return ok


def publish_status(state, attrs=None):
    a = {"friendly_name": "İnvertör Köprüsü", "source": "orbus_inverter_bridge"}
    a.update(DEVICE_INFO)
    a.update(attrs or {})
    return post("sensor.orbus_kopru_durumu", state, a)


# -------------------------------------------------------------------- main
def identify(bridge):
    """One-off device facts, folded into every entity's attributes."""
    info = {}
    for cmd, key in (("QPI", "protokol"), ("QID", "seri_no"),
                     ("QVFW", "firmware")):
        try:
            raw = bridge.query(cmd)
        except Exception:
            continue
        if raw:
            info[key] = raw.decode("ascii", "ignore").lstrip("(").strip()
    if "QPIRI" not in info:
        try:
            raw = bridge.query("QPIRI")
            if raw:
                f = raw.decode("ascii", "ignore").lstrip("(").split()
                if len(f) >= 8:
                    info["nominal_va"] = f[5]
                    info["nominal_w"] = f[6]
                    info["aku_nominal_v"] = f[7]
        except Exception:
            pass
    return info


def main():
    global DEVICE_INFO
    log(f"orbus bridge basliyor; tarama araligi {SCAN}s")
    if not SUPERVISOR_TOKEN:
        log("UYARI: SUPERVISOR_TOKEN yok, Home Assistant'a yazilamayacak")

    bridge = Bridge()
    fail_since = None

    while True:
        try:
            if bridge.dev is None:
                ok, err = bridge.open()
                if not ok:
                    fail_since = fail_since or time.time()
                    publish_status("Bağlanamadı", {
                        "hata": err,
                        "sessiz_suresi_dk": round((time.time() - fail_since) / 60, 1),
                        "son_deneme": time.strftime("%Y-%m-%d %H:%M:%S")})
                    log(f"acilamadi: {err}; 30 sn sonra tekrar")
                    bridge.dev = None
                    time.sleep(30)
                    continue
                DEVICE_INFO = identify(bridge)
                log(f"cihaz kimligi: {DEVICE_INFO}")

            raw = bridge.query("QPIGS")
            if not raw:
                fail_since = fail_since or time.time()
                publish_status("İnvertör cevap vermiyor", {
                    "usb_koprusu": "bagli (0665:5161)",
                    "sessiz_suresi_dk": round((time.time() - fail_since) / 60, 1),
                    "son_deneme": time.strftime("%Y-%m-%d %H:%M:%S")})
                log("QPIGS cevapsiz; baglanti yenileniyor")
                bridge.close()
                time.sleep(10)
                continue

            values = parse_qpigs(raw)
            if not values:
                log(f"cozumlenemeyen cevap: {raw[:70]!r}")
                time.sleep(SCAN)
                continue

            mode = bridge.query("QMOD")
            if mode:
                letter = mode.decode("ascii", "ignore").lstrip("(").strip()[:1]
                values["status"] = MODES.get(letter, f"Bilinmiyor ({letter})")

            fail_since = None
            n = publish(values)
            publish_status("Bağlı", {
                "protokol": DEVICE_INFO.get("protokol", "PI30"),
                "deger_sayisi": len(values),
                "durum_bitleri": values.get("_status_bits", ""),
                "son_okuma": time.strftime("%Y-%m-%d %H:%M:%S")})
            log(f"{n} sensor guncellendi | aku {values.get('battery_voltage')}V "
                f"%{values.get('battery_charge')} | cikis {values.get('output_power')}W "
                f"| mod {values.get('status')}")

            try:
                with open(STATE_FILE, "w") as f:
                    json.dump({"ts": time.time(),
                               "raw": raw.decode("ascii", "replace"),
                               "device": DEVICE_INFO,
                               "values": values}, f, ensure_ascii=False, indent=1)
            except Exception:
                pass

        except Exception as e:
            log(f"dongu hatasi: {type(e).__name__}: {e}")
            try:
                bridge.close()
            except Exception:
                pass
            time.sleep(10)
            continue

        time.sleep(SCAN)


if __name__ == "__main__":
    main()
