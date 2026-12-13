@echo off
title Desktop Organizer
echo Organizing your Desktop...
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "iex ((Get-Content -LiteralPath '%~f0' -Raw) -split '#PSSTART')[2]"
echo.
pause
exit /b

#PSSTART
$desktop = [Environment]::GetFolderPath('Desktop')
$target  = Join-Path $desktop 'Desktop-Organized'
$map = [ordered]@{
  'Images'    = '.jpg','.jpeg','.png','.gif','.bmp','.webp','.heic','.svg','.tif','.tiff','.ico','.psd'
  'Videos'    = '.mp4','.mkv','.avi','.mov','.wmv','.flv','.webm','.3gp'
  'Music'     = '.mp3','.wav','.flac','.aac','.ogg','.m4a','.wma'
  'Documents' = '.pdf','.doc','.docx','.txt','.rtf','.odt','.xls','.xlsx','.csv','.ppt','.pptx'
  'Archives'  = '.zip','.rar','.7z','.tar','.gz'
  'Programs'  = '.exe','.msi'
}
New-Item -ItemType Directory -Force -Path $target | Out-Null
$count = 0
Get-ChildItem -LiteralPath $desktop |
  Where-Object {
    $_.FullName -ne $target -and
    $_.Extension -notin '.lnk','.url','.bat' -and
    $_.Name -ne 'desktop.ini'
  } |
  ForEach-Object {
    $item = $_
    if ($_.PSIsContainer) { $cat = 'Folders'; $base = $_.Name; $ext = '' }
    else {
      $ext = $_.Extension; $base = $_.BaseName; $cat = 'Other'
      foreach ($k in $map.Keys) { if ($map[$k] -contains $ext.ToLower()) { $cat = $k; break } }
    }
    $dir = Join-Path $target $cat
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $dest = Join-Path $dir $_.Name; $i = 1
    while (Test-Path -LiteralPath $dest) {
      $dest = Join-Path $dir ("{0} ({1}){2}" -f $base, $i, $ext); $i++
    }
    try {
      Move-Item -LiteralPath $_.FullName -Destination $dest -ErrorAction Stop
      Write-Host ("  {0,-10} <- {1}" -f $cat, $_.Name)
      $count++
    } catch {
      Write-Host ("  SKIPPED (in use?): {0}" -f $item.Name) -ForegroundColor Yellow
    }
  }
Write-Host ""
Write-Host "Done! $count item(s) moved to: $target" -ForegroundColor Green
