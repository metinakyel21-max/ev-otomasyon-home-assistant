"""Komsu (ARP) tablosuna netlink ile dogrudan yazma - bagimliliksiz.

HA cekirdek konteynerindeki busybox `ip` yalniz `neigh show` biliyor (add/del/replace
yok, 2026-09-18). Bu modul RTM_NEWNEIGH / RTM_DELNEIGH mesajlarini elle paketler.
"""
import socket
import struct

RTM_NEWNEIGH, RTM_DELNEIGH = 28, 29
NLM_F_REQUEST, NLM_F_ACK, NLM_F_REPLACE, NLM_F_CREATE = 0x1, 0x4, 0x100, 0x400
NUD_PERMANENT = 0x80
NDA_DST, NDA_LLADDR = 1, 2
NLMSG_ERROR = 2


def _rta(rtype, data):
    ln = 4 + len(data)
    return struct.pack("HH", ln, rtype) + data + b"\0" * ((4 - ln % 4) % 4)


def _send(msg_type, flags, ip, mac, ifindex, state=NUD_PERMANENT):
    # struct ndmsg: family(u8) pad1(u8) pad2(u16) ifindex(i32) state(u16) flags(u8) type(u8)
    ndm = struct.pack("BBHiHBB", socket.AF_INET, 0, 0, ifindex, state, 0, 0)
    payload = ndm + _rta(NDA_DST, socket.inet_aton(ip))
    if mac:
        payload += _rta(NDA_LLADDR, bytes.fromhex(mac.replace(":", "")))
    hdr = struct.pack("IHHII", 16 + len(payload), msg_type, flags, 1, 0)
    s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE)
    try:
        s.bind((0, 0))
        s.send(hdr + payload)
        resp = s.recv(4096)
    finally:
        s.close()
    mtype = struct.unpack("H", resp[4:6])[0]
    err = struct.unpack("i", resp[16:20])[0] if mtype == NLMSG_ERROR else 0
    return err  # 0 = tamam, negatif = -errno


def neigh_set(ip, mac, iface):
    """Kalici komsu kaydi (varsa degistir). 0 = OK, aksi -errno."""
    return _send(RTM_NEWNEIGH, NLM_F_REQUEST | NLM_F_ACK | NLM_F_CREATE | NLM_F_REPLACE,
                 ip, mac, socket.if_nametoindex(iface))


def neigh_del(ip, iface):
    return _send(RTM_DELNEIGH, NLM_F_REQUEST | NLM_F_ACK, ip, None, socket.if_nametoindex(iface))


if __name__ == "__main__":
    import sys
    op, ip, iface = sys.argv[1], sys.argv[2], sys.argv[3]
    if op == "set":
        print("rc=", neigh_set(ip, sys.argv[4], iface))
    else:
        print("rc=", neigh_del(ip, iface))
