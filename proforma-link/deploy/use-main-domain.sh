#!/usr/bin/env bash
# لینک پیامک را از invoice.kiyanbehsaz.com به https://kiyanbehsaz.com/pf/<token>.pdf می‌برد.
# فقط یک مسیر /pf/ به سایت nginx سایت اصلی اضافه می‌کند؛ اگر nginx -t خطا بدهد، فایل قبلی برگردانده می‌شود.
# اجرای دوباره امن است.
set -euo pipefail

MAIN="${MAIN:-kiyanbehsaz.com}"
SITE="${SITE:-$(readlink -f /etc/nginx/sites-enabled/kian)}"
SNIPPET=/etc/nginx/snippets/proforma-pf.conf
ENV_FILE=/etc/proforma-invoice.env
APP_DIR=/opt/proforma-invoice
RAW="${RAW:-https://raw.githubusercontent.com/ferya3/test/${BRANCH:-claude/project-thread-y9j6qc}/proforma-link/server/server.mjs}"
TEST_MOBILE="${TEST_MOBILE:-}"

say() { echo; echo "### $*"; }
[ -f "$SITE" ] || { say "فایل nginx سایت اصلی پیدا نشد: $SITE"; ls -l /etc/nginx/sites-enabled; exit 1; }

say "۱) به‌روزرسانی برنامه"
curl -fsSL "$RAW" -o "$APP_DIR/server.new.mjs"
node --check "$APP_DIR/server.new.mjs"
mv "$APP_DIR/server.new.mjs" "$APP_DIR/server.mjs"

say "۲) مسیر /pf/ در nginx سایت اصلی"
mkdir -p /etc/nginx/snippets
cat > "$SNIPPET" <<'EOF'
# لینک‌های پیش‌فاکتور: /pf/<token>.pdf → سرویس proforma-invoice
location ^~ /pf/ {
    limit_req zone=invoice_view burst=20 nodelay;
    proxy_pass http://127.0.0.1:3100/p/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
}
EOF
if grep -q 'snippets/proforma-pf.conf' "$SITE"; then
  echo "از قبل اضافه شده است"
else
  BAK="$SITE.bak-$(date +%Y%m%d-%H%M%S)"
  cp -a "$SITE" "$BAK"
  echo "نسخه‌ی پشتیبان: $BAK"
  # بعد از هر خط server_name که دامنه‌ی اصلی را دارد، include اضافه می‌شود
  awk -v main="$MAIN" '
    { print }
    $1 == "server_name" {
      for (i = 2; i <= NF; i++) { h = $i; sub(/;$/, "", h); if (h == main) { print "    include /etc/nginx/snippets/proforma-pf.conf;"; break } }
    }' "$BAK" > "$SITE"
  n=$(grep -c 'snippets/proforma-pf.conf' "$SITE" || true)
  if [ "$n" -eq 0 ]; then
    cp -a "$BAK" "$SITE"; say "در $SITE خطی با server_name $MAIN پیدا نشد؛ چیزی تغییر نکرد"; grep -n server_name "$SITE"; exit 1
  fi
  if ! nginx -t; then
    cp -a "$BAK" "$SITE"; say "nginx خطا داد؛ فایل قبلی برگردانده شد و سایت دست نخورد"; exit 1
  fi
  echo "در $n بلوک server اضافه شد"
fi
nginx -t
systemctl reload nginx

say "۳) تنظیم آدرس لینک"
sed -i '/^LINK_BASE=/d' "$ENV_FILE"
echo "LINK_BASE=https://$MAIN/pf" >> "$ENV_FILE"
systemctl restart proforma-invoice
sleep 2
curl -s http://127.0.0.1:3100/health; echo

say "۴) آزمایش"
K=$(grep '^UPLOAD_KEY=' "$ENV_FILE" | cut -d= -f2)
printf '%%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%%%EOF\n' > /tmp/pf-test.pdf
if [ -n "$TEST_MOBILE" ]; then
  R=$(curl -s http://127.0.0.1:3100/api/upload -H "Authorization: Bearer $K" -H "X-Customer-Name: %D8%AA%D8%B3%D8%AA" \
      -H "X-Mobile: $TEST_MOBILE" -H "Content-Type: application/pdf" --data-binary @/tmp/pf-test.pdf)
  echo "$R"
  URL=$(echo "$R" | sed -n 's/.*"url":"\([^"]*\)".*/\1/p')
  [ -n "$URL" ] && echo -n "دسترسی به لینک از اینترنت: " && curl -s -o /dev/null -w '%{http_code} %{content_type}\n' "$URL"
fi
rm -f /tmp/pf-test.pdf
