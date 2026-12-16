"""Gree klima IR kodu -> tuya_local IR kutusu (remote.send_command "b64:<kod>"). Saf Python.

2026-12-04 (canli dogrulandi, Misafir Odasi): Evdeki Gree kumandasi 3 mesaj gonderir
(blok1 ...0x50 / ...0x70 / ...0xA0), kutu HAM 16-bit LE sure listesi bekler (FastLZ YOK).
Eski tek-mesaj YAW1F + FastLZ uretec klimada hic calismadi. Bu yuzden GERCEK kumandadan
ogrenilmis kodlar SABLON: yalniz guc/mod/fan/derece bitleri degisir, Gree checksum yeniden
hesaplanir; zamanlama ve diger baytlar kumandayla birebir ayni kalir.
Dogrulanan: isitma 26/27 + kapat + ac (bip + ekran). Sablon yalniz Isitma ve Sogutma icin var;
Otomatik/Nem/Fan modlari bulut ile gider (kod(...) None dondurur).
"""
import base64
import struct

ISITMA_SABLON = "JyOnEVICUgJxAlICcQKYBlICmAZyAlICcQJSAlICUgJxAlICcgKYBlICUgJxApgGcgKYBnECMwJxAlICcQIzAnECUgJxAlICcQIyAnICUgJxAjMCcQJSAnECmAZyApgGcQIzAnECUgJxAlICUgJSAnICUQJSArgGUgJSAnECmAZyAlICUQJSAnICmAZxAlICUgJITnECMwJxAlICcQIzAnECUgJxAlICcgIzAnECUgJxAjMCcQJSAnECmAZxAjMCcgJRAnICUgJSAlICcQKYBnECmAZyAjICcgJSAnECUgJSAlICcQJSAnECMwJxAlICcQJSAlICUwJxAlICcQIzAnECUgJxApgGcgJ5BnECmAZxApgGcgJQnA0jthFSAlICcQJSAnEClwZRApcGcQJSAnECUQJxAjMCcQJRAnEClwZxAjICcQKXBnECmAZxAlECcQIyAnECUgJxAlICUQJSAnECUQJxAjICcQJSAnACUgJxApcGUQKYBnECUgJwAlICUgJRAnECUgJwAjMCcQKXBnEClwZxApcGcQJRAlICUgJxApcGcQJRAnECHk5xAlECcQIyAnECUgJxAlECcQIyAnECUQJxAlICUgJRAnECUgJwAjICcQJSAnECUQJxAjICcQJRAnECUQJSAlECcQJSAnECMgJxAlICcQJRAlICUQJxAlICcQIyAnECUQJxAlICcAIzAnECUQJxAlICUQKYBnEClwZxAlECcQIyAnECWJwHI7ERcQJRAlICUQJxAlICcQIyAnECUQJxAlICcQIyAnECUgJxAjICcQJSAnECUQJxAjICcQJSAnACMwJxAlICcAJSAnECMgJxAlICcQJRAlICUQJxAlICcQIyAnECUgJxAlECUgJSAnACUgJxAjICcQJSAnECUgJRArYGUQJSAnEClwZxAlECUgKXBnECUgJxAjtOcQIyAnECUgJxAlICUQJSAnACUgJxAjMCcQJRAnECUgJRAlICcQJRAnECMgJxAlICcQJRAlICUgJyAlICcQIzAnECUgJyAlECUgJSAnICUgJxAjMCcQJSAnECMwJxAlICcgJRAlICUwJxAlECcgIyAnECUgJxApgGcgIyAnICmAZxAjB1"
SOGUTMA_SABLON = "UyOEEXECmQZxAlICUgJQAnECmAZxApcGcQKYBnICMgJxAlECcQKXBnECUgJTAlECcgKWBnECUgJRAlICcQJSAnMCMgJxAlICcQJRAlICUAJxAlICcQIzAnIClgZxApoGbgJUAnECMgJxAlICbwJSAlICUQJxApgGcQJSAlgCsQZRAlICcQJSAnEClwZSAlECcQJATlECmQZxApYGcQJSAnICUQJSAlECcQJSAnECMQJ0AlACcQJRAlICmAZyAlICcQJSAlECUgJxAlECcgKWBnECegZxAlECcQJSAnECMgJxAlICcQJSAlACUQJxAlICcQIyAnECUwJxAlICUgJUAnECUQJSAlMCcQJSAnECMwJxApkGcQJWnBAjlRFxApkGcQJSAnECMwJxApkGcQKYBnECmQZyAjICcgJSAnECmQZxAjMCcQJSAnICmgZxAjICcQJRAnICUQJTAlICcQJSAnICMgJyAlICcQIzAnICUQJ0ApYGcgKYBlICUgJyAlICcQIzAnICUgJxAlQCUQKYBnECmQZyApoGcQJRAlICUQJyApoGbwJSAlICSk5UAlICcQJRAnICMwJxAlICcQJSAlICUgJyAlICcQI2Am4CUgJyAjMCcQJTAnECUQJSAlMCcQJSAnECMwJyAlICcQJTAlECUgJyAlICcgI0AnEClwZxApgGcgJRAlQCUgJxAlECUgJSAnICUgJxAjUCcAKYBnECmQZxApoGcQKXBlICdpzuIrYRcQIzAnECUgJyAlICUgJRAnQCUQJxAjICcgJTAnECMgJxAlICcQJSAnECMgJyAlECcQIyAnECUgJxAlECcQIzAnECUgJwAlICUQJSAnECUQJxAjMCcQJRAnECUgJSAlECcQJSAnECMgJxAlICcQJRAnECMwJxApcGcQJSAlECtwZSAlECcQKZBnECUQJSAjtOcQJSAnECMgJyAlICcQJRAlICUQJyAlACcgIyAnECUQJyAlICcQIyAnECUgJxAjICcQJSAnECUQJxAjICcQJSAnACUQJSAlICcgJSAnECMgJxAlECcgJQAlICUgJxAlECcQIyAnICUQJxAlICUQJSAnECUgJxApcGcQIyAnECmgZxAjB1"
MODE = {"cool": 1, "heat": 4}
SABLON = {4: ISITMA_SABLON, 1: SOGUTMA_SABLON}
FAN = {"auto": 0, "low": 1, "medium": 2, "high": 3}
ONE, ZERO = 1689, 540


def checksum(st):
    s = 10 + sum(b & 0xF for b in st[:4]) + sum(b >> 4 for b in st[4:7])
    st[7] = ((s & 0xF) << 4) | (st[7] & 0xF)
    return st


def sureler(code):
    return [v for (v,) in struct.iter_unpack("<H", base64.b64decode(code))]


def bit_konumlari():
    """3 mesaj x 64 veri biti: her bitin 'bosluk' suresinin listedeki yeri."""
    i, msgs = 0, []
    for _ in range(3):
        i += 2                      # baslik 9000/4500
        pos = []
        for _ in range(32):
            pos.append(i + 1); i += 2
        i += 8                      # 010 altbilgi (3 bit) + 20 ms bosluk
        for _ in range(32):
            pos.append(i + 1); i += 2
        i += 2                      # mesaj arasi 40 ms
        msgs.append(pos)
    return msgs


def baytlar(p, msgs):
    return [[sum(1 << k for k in range(8) if p[pos[8 * j + k]] > 1100) for j in range(8)] for pos in msgs]


def kod(power, mode="heat", temp=24, fan="auto"):
    """Tam durum kodu (b64). Sablonu olmayan modda None."""
    m = MODE.get(mode)
    if m is None:
        return None
    p = sureler(SABLON[m])
    msgs = bit_konumlari()
    by = baytlar(p, msgs)
    for st in by[:2]:
        st[0] = (st[0] & ~0x3F) | m | (int(bool(power)) << 3) | (FAN.get(fan, 0) << 4)
        st[1] = (st[1] & 0xF0) | (max(16, min(30, int(temp))) - 16)
        st[2] = (st[2] & ~0x40) | (int(bool(power)) << 6)
        checksum(st)
    for pos, st in zip(msgs, by):
        for j in range(8):
            for k in range(8):
                p[pos[8 * j + k]] = ONE if (st[j] >> k) & 1 else ZERO
    return base64.b64encode(b"".join(struct.pack("<H", v) for v in p)).decode()
