#!/usr/bin/env bash
# 装配置、建账号、起服务。改动机器前请先通读一遍。
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
BASE="/opt/aipassport"
DEV_USER="${DEV_USER:-whale-p0-01}"
DEV_PASS="${DEV_PASS:-}"
BACK_USER="${BACK_USER:-aipassport-p0}"
BACK_PASS="${BACK_PASS:-}"

[ "$(id -u)" -eq 0 ] || { echo "请用 sudo 运行" >&2; exit 1; }
[ -f "$BASE/certs/server.key" ] || { echo "先跑 ./gen-cert.sh <IP>" >&2; exit 1; }
[ -n "$DEV_PASS" ] && [ -n "$BACK_PASS" ] || { echo "用法: DEV_PASS=... BACK_PASS=... sudo -E ./install.sh" >&2; exit 1; }

install -d -m 755 /etc/mosquitto/conf.d
install -m 644 "$HERE/mqtt/aipassport.conf" /etc/mosquitto/conf.d/aipassport.conf
install -m 644 "$HERE/mqtt/aipassport.acl"  /etc/mosquitto/aipassport.acl

# 账号口令：只在加入时写一次，之后改口令用 mosquitto_passwd
mosquitto_passwd -b -c /etc/mosquitto/aipassport.passwd "$DEV_USER"  "$DEV_PASS"
mosquitto_passwd -b    /etc/mosquitto/aipassport.passwd "$BACK_USER" "$BACK_PASS"
chown mosquitto:mosquitto /etc/mosquitto/aipassport.passwd
chmod 640 /etc/mosquitto/aipassport.passwd

install -m 644 "$HERE/stunnel/aipassport.conf" /etc/stunnel/aipassport.conf
install -m 644 "$HERE/asr/aipassport-asr.service" /etc/systemd/system/aipassport-asr.service

systemctl daemon-reload
systemctl enable --now stunnel4@aipassport.service mosquitto
systemctl enable --now aipassport-asr.service

echo "完成。检查："
echo "  systemctl status stunnel4@aipassport mosquitto aipassport-asr"
echo "  ss -tlnp | grep -E '8883|1883|18790'"
