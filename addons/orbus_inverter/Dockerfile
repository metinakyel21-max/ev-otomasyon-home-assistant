ARG BUILD_FROM
FROM ${BUILD_FROM}

# libusb + pyusb: the inverter's Cypress HID bridge is reached through
# /dev/bus/usb, not through a tty or hidraw node.  The Alpine package is
# py3-usb; fall back to pip if this base image does not carry it.
RUN apk add --no-cache python3 libusb \
    && ( apk add --no-cache py3-usb \
         || ( apk add --no-cache py3-pip \
              && pip3 install --no-cache-dir --break-system-packages pyusb ) ) \
    && python3 -c "import usb.core; print('pyusb OK')"

COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD [ "/run.sh" ]
