#!/usr/bin/env bash
# نصب سرویس لینک پیش‌فاکتور روی سرور سایت (Ubuntu + nginx + Node 22 + certbot)
# اجرا با root:  bash setup-server.sh
# دوباره اجرا کردنش امن است: کلید و داده‌های قبلی حفظ می‌شوند.
set -euo pipefail

DOMAIN="${DOMAIN:-invoice.kiyanbehsaz.com}"
PORT="${PORT:-3100}"
APP_DIR=/opt/proforma-invoice
DATA_DIR=/var/lib/proforma-invoice
ENV_FILE=/etc/proforma-invoice.env
RAW="${RAW:-https://raw.githubusercontent.com/ferya3/test/${BRANCH:-claude/project-thread-y9j6qc}/proforma-link/server/server.mjs}"

say() { echo; echo "### $*"; }

NODE=$(command -v node || true)
[ -n "$NODE" ] || { say "Node.js پیدا نشد"; exit 1; }
"$NODE" -e 'process.exit(+process.versions.node.split(".")[0] >= 22 ? 0 : 1)' || { say "Node.js باید نسخه ۲۲ یا بالاتر باشد"; exit 1; }

if ss -ltn "sport = :$PORT" | grep -q LISTEN && ! systemctl is-active -q proforma-invoice; then
  say "پورت $PORT را برنامه‌ی دیگری گرفته است"; ss -ltnp "sport = :$PORT"; exit 1
fi

say "۱) دریافت برنامه"
mkdir -p "$APP_DIR"
curl -fsSL "$RAW" -o "$APP_DIR/server.new.mjs"
"$NODE" --check "$APP_DIR/server.new.mjs"
mv "$APP_DIR/server.new.mjs" "$APP_DIR/server.mjs"

say "۲) کاربر سیستمی و پوشه‌ی داده"
id proforma >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin proforma
mkdir -p "$DATA_DIR"; chown proforma:proforma "$DATA_DIR"; chmod 750 "$DATA_DIR"

say "۳) تنظیمات ($ENV_FILE)"
if [ ! -f "$ENV_FILE" ]; then
  cat > "$ENV_FILE" <<EOF
UPLOAD_KEY=$(openssl rand -hex 32)
PUBLIC_URL=https://$DOMAIN
COMPANY_NAME=کیان بهساز
LINK_DAYS=3
PORT=$PORT
DATA_DIR=$DATA_DIR
# dry-run: پیامک فرستاده نمی‌شود و فقط در $DATA_DIR/events.log ثبت می‌شود.
# برای ارسال واقعی: SMS_MODE=afe و سه مقدار پنل واید را پر کنید، بعد: systemctl restart proforma-invoice
SMS_MODE=dry-run
SMS_USERNAME=
SMS_PASSWORD=
SMS_SENDER=
EOF
  echo "ساخته شد"
else
  echo "از قبل وجود دارد؛ دست نخورد"
fi
chown root:proforma "$ENV_FILE"; chmod 640 "$ENV_FILE"

say "۴) سرویس systemd"
cat > /etc/systemd/system/proforma-invoice.service <<EOF
[Unit]
Description=Proforma invoice links ($DOMAIN)
After=network-online.target
Wants=network-online.target

[Service]
User=proforma
Group=proforma
EnvironmentFile=$ENV_FILE
WorkingDirectory=$APP_DIR
ExecStart=$NODE $APP_DIR/server.mjs
Restart=always
RestartSec=3
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=$DATA_DIR

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable -q proforma-invoice
systemctl restart proforma-invoice
sleep 2
curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null || { say "سرویس بالا نیامد"; journalctl -u proforma-invoice -n 20 --no-pager; exit 1; }
echo "سرویس روی پورت $PORT بالاست"

say "۵) nginx"
SITE=/etc/nginx/sites-available/proforma-invoice
if [ ! -f "$SITE" ]; then
  cat > "$SITE" <<EOF
# سرویس لینک پیش‌فاکتور (proforma-invoice.service)
limit_req_zone \$binary_remote_addr zone=invoice_view:10m rate=10r/s;
limit_req_zone \$binary_remote_addr zone=invoice_api:10m rate=2r/s;

map \$http_cf_connecting_ip \$invoice_client_ip {
    ""      \$remote_addr;
    default \$http_cf_connecting_ip;
}

server {
    listen 80;
    server_name $DOMAIN;

    client_max_body_size 12m;
    access_log /var/log/nginx/proforma-invoice.access.log;
    error_log  /var/log/nginx/proforma-invoice.error.log;

    location /api/ {
        limit_req zone=invoice_api burst=20 nodelay;
        proxy_pass http://127.0.0.1:$PORT;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$invoice_client_ip;
    }

    location / {
        limit_req zone=invoice_view burst=20 nodelay;
        proxy_pass http://127.0.0.1:$PORT;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$invoice_client_ip;
    }
}
EOF
fi
ln -sf "$SITE" /etc/nginx/sites-enabled/proforma-invoice
nginx -t
systemctl reload nginx

say "۶) گواهی SSL (Let's Encrypt)"
if [ -d "/etc/letsencrypt/live/$DOMAIN" ]; then
  echo "گواهی از قبل هست"
  certbot install --nginx --cert-name "$DOMAIN" -d "$DOMAIN" --redirect --non-interactive >/dev/null 2>&1 || true
else
  certbot --nginx -d "$DOMAIN" --redirect --non-interactive --agree-tos --register-unsafely-without-email --keep-until-expiring \
    || { say "گرفتن گواهی ناموفق بود. سرویس روی http کار می‌کند؛ خطای بالا را بفرستید"; }
fi
nginx -t && systemctl reload nginx

say "۷) آزمایش نهایی"
echo -n "از داخل سرور: "; curl -sS --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN/health" -k || true; echo
echo -n "از اینترنت:   "; curl -sS --max-time 15 "https://$DOMAIN/health" || true; echo

say "کلید آپلود (برای config.json کامپیوتر حسابداری):"
grep '^UPLOAD_KEY=' "$ENV_FILE" | cut -d= -f2
