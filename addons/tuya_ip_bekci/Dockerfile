ARG BUILD_FROM
FROM ${BUILD_FROM}
# Derleme YOK (Pi 3B, 1 GB RAM): sifreleme ve HTTP paketleri apk'den, tinytuya saf-Python
# tekerlek --no-deps ile. 2026-09-17: pip'in pycryptodome'u derlemesi kutuyu yeniden baslatti.
RUN apk add --no-cache python3 py3-pip py3-pycryptodome py3-requests py3-colorama \
    && pip3 install --no-cache-dir --no-deps --break-system-packages tinytuya \
    && python3 -c "import tinytuya, Crypto; print('tinytuya', tinytuya.__version__)"
COPY run.sh /run.sh
RUN chmod a+x /run.sh
CMD [ "/run.sh" ]
