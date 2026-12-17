# Run in a fresh build directory. Extract the pinned OCR files without installing them.
param([Parameter(Mandatory)][string]$Destination)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$ProgressPreference = 'SilentlyContinue'
$base = [IO.Path]::GetFullPath($Destination)
New-Item -ItemType Directory -Path $base -Force | Out-Null
dotnet tool install vpk --tool-path "$base/tools" --version 1.2.161
$archive = "$base/tesseract-5.5.0.exe"
Invoke-WebRequest -Uri 'https://github.com/tesseract-ocr/tesseract/releases/download/5.5.0/tesseract-ocr-w64-setup-5.5.0.20241111.exe' -OutFile $archive
if ((Get-FileHash -LiteralPath $archive).Hash -ne 'F3FC4236425B690C8BE756F35793F77394EE004BE0A6460A440C754D892F68BC') {
    throw 'Tesseract installer checksum mismatch'
}
7z x $archive "-o$base/ocr" -y | Select-Object -Last 8
New-Item -ItemType Directory -Force -Path "$base/ocr/tessdata" | Out-Null
$english = "$base/ocr/tessdata/eng.traineddata"
Invoke-WebRequest -Uri 'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/eng.traineddata' -OutFile $english
if ((Get-FileHash -LiteralPath $english).Hash -ne '7D4322BD2A7749724879683FC3912CB542F19906C83BCC1A52132556427170B2') {
    throw 'English OCR model checksum mismatch'
}
& "$base/ocr/tesseract.exe" --list-langs
