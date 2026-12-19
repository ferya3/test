<#
  ارسال خودکار پیش‌فاکتور از کامپیوتر حسابداری
  ------------------------------------------------
  هر بار که اجرا شود (با Task Scheduler هر ۵ دقیقه):
    ۱) فایل‌های PDF پوشه‌ی outbox را برمی‌دارد (مثلاً «شاکر.pdf»)
    ۲) شماره موبایل را از customers.csv با نام مشتری پیدا می‌کند
    ۳) فایل را به invoice.kiyanbehsaz.com می‌فرستد؛ سرور لینک را پیامک می‌کند
    ۴) فایل را به sent یا error منتقل می‌کند و در log.txt ثبت می‌کند

  اگر نام پیدا نشود یا دو مشتری با این نام باشد، چیزی ارسال نمی‌شود و فایل به error می‌رود.
  برای تلاش دوباره، فایل را از error به outbox برگردانید.

  فقط با Windows PowerShell 5.1 (نصب‌شده روی ویندوز ۱۰ و ۱۱) کار می‌کند؛ نصب چیز دیگری لازم نیست.
#>
param(
  [string]$ConfigPath = (Join-Path $PSScriptRoot 'config.json')
)

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$cfg = Get-Content -Raw -Encoding UTF8 $ConfigPath | ConvertFrom-Json
$root     = $cfg.Folder
$outbox   = Join-Path $root 'outbox'
$sentDir  = Join-Path $root 'sent'
$errorDir = Join-Path $root 'error'
$logFile  = Join-Path $root 'log.txt'
$csvPath  = Join-Path $root 'customers.csv'
foreach ($d in @($outbox, $sentDir, $errorDir)) { New-Item -ItemType Directory -Force -Path $d | Out-Null }

function Write-Log([string]$msg) {
  $line = '{0}  {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
  Add-Content -Path $logFile -Value $line -Encoding UTF8
  Write-Output $line
}

# نام را یکدست می‌کند تا «ي/ك» عربی، نیم‌فاصله و فاصله‌های اضافه باعث پیدا نشدن نشود
function Normalize-Name([string]$s) {
  if ($null -eq $s) { return '' }
  $s = $s -replace [char]0x064A, [char]0x06CC   # ي → ی
  $s = $s -replace [char]0x0649, [char]0x06CC   # ى → ی
  $s = $s -replace [char]0x0643, [char]0x06A9   # ك → ک
  $s = $s -replace [char]0x200C, ' '            # نیم‌فاصله → فاصله
  $s = $s -replace '\s+', ' '
  return $s.Trim()
}

# جابه‌جایی امن: اگر فایلی با همین نام در مقصد باشد، زمان به اسم اضافه می‌شود
function Move-Safe([IO.FileInfo]$file, [string]$destDir, [string]$suffix = '') {
  $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
  $target = Join-Path $destDir ('{0}_{1}{2}{3}' -f $file.BaseName, $stamp, $suffix, $file.Extension)
  Move-Item -LiteralPath $file.FullName -Destination $target
}

# --- جلوگیری از اجرای هم‌زمان دو نسخه ---
$lockPath = Join-Path $root '.lock'
try { $lock = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None') }
catch { Write-Output 'نسخه‌ی دیگری در حال اجراست.'; exit 0 }

try {
  $files = @(Get-ChildItem -LiteralPath $outbox -Filter *.pdf -File)
  if ($files.Count -eq 0) { exit 0 }

  if (-not (Test-Path -LiteralPath $csvPath)) {
    Write-Log "خطا: فایل customers.csv در $root پیدا نشد."
    exit 1
  }

  # customers.csv: ستون‌های «نام» و «موبایل» (Excel → Save As → CSV UTF-8)
  $nameCol   = if ($cfg.NameColumn)   { $cfg.NameColumn }   else { 'نام' }
  $mobileCol = if ($cfg.MobileColumn) { $cfg.MobileColumn } else { 'موبایل' }
  $customers = @{}
  foreach ($row in (Import-Csv -LiteralPath $csvPath -Encoding UTF8)) {
    $n = Normalize-Name $row.$nameCol
    if ($n -eq '') { continue }
    if (-not $customers.ContainsKey($n)) { $customers[$n] = New-Object System.Collections.ArrayList }
    [void]$customers[$n].Add([string]$row.$mobileCol)
  }

  foreach ($file in $files) {
    # فایلی که هنوز در حال نوشته شدن است را رها کن (دفعه‌ی بعد برمی‌داریم)
    if ($file.LastWriteTime -gt (Get-Date).AddSeconds(-20)) { continue }
    try { $s = $file.Open('Open', 'Read', 'None'); $s.Close() } catch { continue }

    $name = Normalize-Name $file.BaseName
    $found = $customers[$name]

    if ($null -eq $found -or $found.Count -eq 0) {
      Write-Log "خطا: «$name» در customers.csv نیست. فایل به error رفت."
      Move-Safe $file $errorDir '_not-found'; continue
    }
    $phones = @($found | Select-Object -Unique)
    if ($phones.Count -gt 1) {
      Write-Log "خطا: برای «$name» بیش از یک شماره هست ($($phones -join '، ')). نام فایل را دقیق‌تر کنید."
      Move-Safe $file $errorDir '_duplicate'; continue
    }
    $mobile = $phones[0]
    if ([string]::IsNullOrWhiteSpace($mobile)) {
      Write-Log "خطا: «$name» شماره موبایل ندارد."
      Move-Safe $file $errorDir '_no-mobile'; continue
    }

    try {
      $headers = @{
        'Authorization'   = "Bearer $($cfg.UploadKey)"
        'X-Customer-Name' = [Uri]::EscapeDataString($name)
        'X-Mobile'        = $mobile
      }
      $resp = Invoke-RestMethod -Method Post -Uri ($cfg.ServerUrl.TrimEnd('/') + '/api/upload') `
        -Headers $headers -ContentType 'application/pdf' -InFile $file.FullName -TimeoutSec 60
      if ($resp.ok) {
        Write-Log "ارسال شد: «$name» به $mobile ← $($resp.url)"
        Move-Safe $file $sentDir
      } else {
        Write-Log "خطا از سرور برای «$name»: $($resp.error)"
        Move-Safe $file $errorDir '_server'
      }
    } catch {
      $detail = $_.Exception.Message
      $status = $null
      if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
      if (($null -eq $status) -or (($status -ge 500) -and ($status -ne 502))) {
        # قطعی شبکه یا سرور: فایل در outbox می‌ماند تا دفعه‌ی بعد دوباره تلاش شود
        Write-Log "تلاش ناموفق برای «$name» (دوباره تلاش می‌شود): $detail"
      } else {
        # 400/401/413/502: با تکرار درست نمی‌شود
        Write-Log "خطا برای «$name» (HTTP $status): $detail. فایل به error رفت."
        Move-Safe $file $errorDir "_http$status"
      }
    }
  }
}
finally {
  $lock.Close()
}
