#!/bin/sh
# On the Pi: install and enable the pasco v2 services, and I2C at boot.
# sculptures_zoe's sculpture / ir_volume services are left disabled.
set -e
cd "$(dirname "$0")"
echo i2c-dev | sudo tee /etc/modules-load.d/i2c-dev.conf >/dev/null
gcc -O2 -o ../eq/jeq ../eq/jeq.c /usr/lib/arm-linux-gnueabihf/libjack.so.0 -lm
for s in pasco-v2-bridge pasco-v2-health pasco-v2-ir pasco-v2-eq; do
    sudo cp "$s.service" /etc/systemd/system/
done
# RNBO asks its update service a question as it starts. That service runs an apt
# update at boot, and with slow or no internet RNBO waited 2 min for it, silent.
# To update RNBO again: sudo systemctl unmask rnbo-update-service
sudo systemctl disable --now rnbo-update-service 2>/dev/null || true
sudo systemctl mask rnbo-update-service
sudo systemctl daemon-reload
sudo systemctl enable pasco-v2-bridge pasco-v2-health pasco-v2-ir pasco-v2-eq
echo "enabled; start with: sudo systemctl start pasco-v2-health pasco-v2-ir pasco-v2-eq pasco-v2-bridge"
