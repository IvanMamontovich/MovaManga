# Optional repair/bootstrap. The desktop app does not invoke this file.
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot 'runtime\python.exe'
    $scratch = Join-Path $PSScriptRoot 'tmp\setup'
    New-Item -ItemType Directory -Force -Path $scratch | Out-Null
    function Get-MovaAsset([string]$Url,[string]$File,[string]$Digest) {
        if (-not (Test-Path -LiteralPath $File) -or (Get-FileHash -LiteralPath $File).Hash -ne $Digest) {
            Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $File
        }
        if ((Get-FileHash -LiteralPath $File).Hash -ne $Digest) {
            throw "SHA-256 mismatch for $File"
        }
    }
    if (-not (Test-Path -LiteralPath $python)) {
        $package = Join-Path $scratch 'python.zip'
        Get-MovaAsset 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip' $package '4ACBED6DD1C744B0376E3B1CF57CE906F9DC9E95E68824584C8099A63025A3C3'
        Expand-Archive -LiteralPath $package -DestinationPath 'runtime' -Force
    }
    Set-Content -Encoding ascii -LiteralPath 'runtime\python312._pth' -Value @('python312.zip','.','..','Lib\site-packages','import site')
    if (-not (Test-Path -LiteralPath 'runtime\Lib\site-packages\pip\__init__.py')) {
        $wheel = Join-Path $scratch 'pip.zip'
        $metadata = Invoke-RestMethod -Uri 'https://pypi.org/pypi/pip/26.3.1/json'
        $url = ($metadata.urls | Where-Object filename -eq 'pip-26.3.1-py3-none-any.whl').url
        Get-MovaAsset $url $wheel '5A08F47025D7D2502CA1434017098BA9AD26AB253CBFDE8065AA4ACCC0D22AFB'
        Expand-Archive -LiteralPath $wheel -DestinationPath 'runtime\Lib\site-packages' -Force
    }
    & $python -m pip install --only-binary=:all: --disable-pip-version-check --no-warn-script-location --requirement requirements.txt
    if ($LASTEXITCODE) {throw 'Failed to install local Python packages'}
    foreach ($installer in @('get_ocr.py','get_translation.py','get_context.py')) {
        & $python $installer
        if ($LASTEXITCODE) {throw "Model setup failed in $installer"}
    }
    $compiler = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if ((Test-Path -LiteralPath $compiler) -and -not (Test-Path -LiteralPath 'MovaManga.exe')) {
        & $compiler /nologo /target:winexe /codepage:65001 /win32icon:MovaManga.ico /out:MovaManga.exe Launcher.cs
        if ($LASTEXITCODE) {throw 'Could not build the launcher'}
    }
    Write-Output 'Ready. Open MovaManga.exe or run .\runtime\python.exe app.py'
} finally {
    Pop-Location
}
