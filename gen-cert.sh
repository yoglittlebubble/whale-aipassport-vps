#!/usr/bin/env bash
# 生成自签证书，SAN 写公网 IP（或域名）。私钥只留本机。
set -euo pipefail

HOST="${1:-}"
if [ -z "$HOST" ]; then
  echo "用法: $0 <公网IP或域名>" >&2
  exit 1
fi

BASE="/opt/aipassport"
mkdir -p "$BASE/certs"

if [ -f "$BASE/certs/server.key" ]; then
  echo "证书已存在：$BASE/certs/server.key，如需重签先自行备份并删除" >&2
  exit 1
fi

case "$HOST" in
  *[a-zA-Z]*) SAN="DNS:$HOST" ;;
  *)          SAN="IP:$HOST" ;;
esac

openssl req -x509 -newkey rsa:2048 -nodes -days 825 \
  -keyout "$BASE/certs/server.key" \
  -out "$BASE/certs/server.crt" \
  -subj "/CN=$HOST" \
  -addext "subjectAltName=$SAN" 2>/dev/null

chmod 600 "$BASE/certs/server.key"
chmod 644 "$BASE/certs/server.crt"
cp "$BASE/certs/server.crt" "$BASE/server.crt"

echo "已生成："
echo "  证书 $BASE/certs/server.crt  ($SAN)"
echo "  私钥 $BASE/certs/server.key  (600，勿外传)"
