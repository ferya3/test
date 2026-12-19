# ارسال لینک پیش‌فاکتور با پیامک (invoice.kiyanbehsaz.com)

حسابدار پیش‌فاکتور را در راهکاران صادر می‌کند و PDF آن را با نام مشتری (مثلاً `شاکر.pdf`) در پوشه‌ی `outbox` ذخیره می‌کند. بقیه‌ی کار خودکار است:

1. اسکریپت `agent/send-proformas.ps1` روی کامپیوتر حسابداری هر ۵ دقیقه پوشه را نگاه می‌کند.
2. شماره‌ی موبایل را با نام مشتری از `customers.csv` پیدا می‌کند.
3. فایل را با HTTPS و کلید محرمانه به `invoice.kiyanbehsaz.com` می‌فرستد.
4. سرور یک لینک تصادفی ۳ روزه می‌سازد و آن را با پیامک واید برای مشتری می‌فرستد.
5. مشتری لینک را باز می‌کند و PDF را می‌بیند یا دانلود می‌کند. بعد از ۳ روز لینک از کار می‌افتد و فایل پاک می‌شود.

راهکاران و شبکه‌ی داخلی هیچ پورت باز رو به اینترنت ندارند. کامپیوتر حسابداری فقط به بیرون وصل می‌شود.

```
outbox/  ← حسابدار PDF را اینجا می‌گذارد
sent/    ← ارسال‌شده‌ها
error/   ← نام پیدا نشد، نام تکراری بود، شماره نداشت یا سرور رد کرد
log.txt  ← گزارش هر ارسال (با لینک)
customers.csv
```

## ۱. سرور (همان سرور سایت kiyanbehsaz.com)

سرور: Ubuntu با nginx، Node.js 22 و certbot. با root این را اجرا کنید:

```
curl -fsSL https://raw.githubusercontent.com/ferya3/test/claude/project-thread-y9j6qc/proforma-link/deploy/setup-server.sh -o /tmp/invoice-setup.sh && bash /tmp/invoice-setup.sh
```

اسکریپت [`deploy/setup-server.sh`](deploy/setup-server.sh) این کارها را می‌کند و اجرای دوباره‌اش امن است:
- `server.mjs` را در `/opt/proforma-invoice` می‌گذارد و سرویس systemd `proforma-invoice` را با کاربر محدود `proforma` روی پورت ۳۱۰۰ اجرا می‌کند.
- تنظیمات را در `/etc/proforma-invoice.env` می‌سازد (کلید آپلود تصادفی، پیامک در حالت `dry-run`).
- سایت nginx `invoice.kiyanbehsaz.com` را اضافه می‌کند و با certbot گواهی SSL می‌گیرد. به سایت‌های دیگر دست نمی‌زند.
- در پایان کلید آپلود را چاپ می‌کند.

ارسال واقعی پیامک: در `/etc/proforma-invoice.env` مقدار `SMS_MODE=afe` و `SMS_USERNAME`، `SMS_PASSWORD`، `SMS_SENDER` (همان مقادیر پنل واید در سامانه‌ی فیش حقوقی) را بگذارید و `systemctl restart proforma-invoice` بزنید.

پاک شدن در پایان روز: با `LINK_UNTIL=day-end` در `/etc/proforma-invoice.env` هر لینک و فایلش ساعت ۲۳:۵۹ همان روز (به وقت تهران) منقضی و پاک می‌شود. بدون آن، لینک `LINK_DAYS` روز (پیش‌فرض ۳) معتبر است.

دیدن لاگ: `tail -f /var/lib/proforma-invoice/events.log` و `journalctl -u proforma-invoice`

تست‌ها: `cd server && node --test`

## ۲. کامپیوتر حسابداری (ویندوز)

1. یک پوشه بسازید، مثلاً `D:\Proforma`، و پوشه‌ی `agent` را در آن کپی کنید.
2. `config.example.json` را به `config.json` تغییر نام دهید و `Folder` و `UploadKey` را پر کنید.
3. از راهکاران فهرست طرف‌حساب‌ها را با دو ستون **نام** و **موبایل** به اکسل بگیرید و با **Save As → CSV UTF-8** در `D:\Proforma\customers.csv` ذخیره کنید (نمونه: `customers.example.csv`). نام در این فایل باید دقیقاً همان نامی باشد که روی PDF می‌گذارید.
4. یک بار دستی اجرا کنید:
   ```
   powershell -ExecutionPolicy Bypass -File D:\Proforma\agent\send-proformas.ps1
   ```
5. زمان‌بندی هر ۵ دقیقه (یک بار در PowerShell با دسترسی Administrator):
   ```
   $a = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File D:\Proforma\agent\send-proformas.ps1'
   $t = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)
   Register-ScheduledTask -TaskName 'ارسال پیش‌فاکتور' -Action $a -Trigger $t -Description 'outbox → invoice.kiyanbehsaz.com'
   ```

## رفتار در خطا

| وضعیت | چه می‌شود |
| --- | --- |
| نام فایل در `customers.csv` نیست | فایل به `error` با پسوند `_not-found` می‌رود، پیامکی نمی‌رود |
| دو ردیف با یک نام و شماره‌های متفاوت | `_duplicate`؛ نام فایل یا CSV را دقیق‌تر کنید |
| اینترنت یا سرور قطع است | فایل در `outbox` می‌ماند و دفعه‌ی بعد دوباره تلاش می‌شود |
| پنل پیامک خطا داد | لینک ساخته نمی‌ماند و فایل به `error` با پسوند `_http502` می‌رود |
| فایل کمتر از ۲۰ ثانیه پیش ذخیره شده | دفعه‌ی بعد برداشته می‌شود (تا ذخیره کامل شود) |

برای ارسال دوباره، فایل را از `error` به `outbox` برگردانید (پسوند اضافه‌شده را از نام پاک کنید).

نام‌ها پیش از مقایسه یکدست می‌شوند: «ي/ك» عربی به «ی/ک» فارسی، نیم‌فاصله به فاصله و فاصله‌های اضافه حذف می‌شوند.

## امنیت

- لینک یک توکن تصادفی ۲۵۶ بیتی است و قابل حدس نیست. بعد از ۳ روز (`LINK_DAYS`) منقضی و پاک می‌شود.
- آپلود فقط با `UPLOAD_KEY` ممکن است. اگر IP ثابت اینترنت شرکت را دارید، در nginx آپلود را به همان IP محدود کنید.
- صفحه‌ها `noindex` هستند و موتورهای جستجو آن‌ها را نمی‌بینند. تعداد بازدید هر IP محدود است.
- لغو یک لینک پیش از انقضا: `POST /api/revoke/<token>` با همان کلید.
- گزارش آپلود، پیامک و پاک‌سازی در `/data/events.log` روی سرور ثبت می‌شود. تعداد بازدید و زمان اولین بازدید در فایل json هر پیش‌فاکتور است.
