"""Evim Klima: GREE klimalari Tuya bulutundaki kizilotesi kumanda uzerinden suren klima platformu.

Neden: SmartIR'in Gree kod dosyasi (1187) bu klimalari acmiyordu. Tuya uygulamasindaki
"GREE KLIMA" kumandalari (infrared_ac, her odanin IR kutusunun alt cihazi) ise calisiyor;
bu platform ayni kumandaya standart komut (PowerOn/PowerOff/M/T/F) gonderir.
"""

DOMAIN = "evim_klima"
