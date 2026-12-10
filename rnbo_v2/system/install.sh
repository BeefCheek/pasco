#!/bin/sh
# On the Pi: install and enable the pasco v2 services, and I2C at boot.
# sculptures_zoe's sculpture / ir_volume services are left disabled.
set -e
cd "$(dirname "$0")"
echo i2c-dev | sudo tee /etc/modules-load.d/i2c-dev.conf >/dev/null
for s in pasco-v2-bridge pasco-v2-health pasco-v2-ir; do
    sudo cp "$s.service" /etc/systemd/system/
done
sudo systemctl daemon-reload
sudo systemctl enable pasco-v2-bridge pasco-v2-health pasco-v2-ir
echo "enabled; start with: sudo systemctl start pasco-v2-health pasco-v2-ir pasco-v2-bridge"
