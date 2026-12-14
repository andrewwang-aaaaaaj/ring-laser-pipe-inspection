# Run with PowerShell 7. Tool downloads stay in the ignored build directory.
param([string]$AppExe, [string]$OutputDir)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$oldTemp, $oldTmp = $env:TEMP, $env:TMP
Push-Location $root
try {
    if (!$AppExe) { $AppExe = Join-Path (Split-Path $root -Parent) '3D scaner.exe' }
    if (!$OutputDir) { $OutputDir = Split-Path $root -Parent }
    $app = Get-Item -LiteralPath $AppExe
    $version = ([version]$app.VersionInfo.FileVersion).ToString(3)
    $tools = Join-Path $root 'build\wix'
    $stage = Join-Path $root 'build\installer'
    New-Item -ItemType Directory -Force -Path $tools,$stage,$OutputDir | Out-Null
    $env:TEMP = Join-Path $stage 'temp'
    $env:TMP = $env:TEMP
    New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
    $wix = Join-Path $tools 'wix.exe'
    if (!(Test-Path -LiteralPath $wix)) {
        dotnet tool install wix --version 5.0.2 --tool-path $tools --source https://api.nuget.org/v3/index.json
        if ($LASTEXITCODE) { throw 'WiX installation failed.' }
    }
    $package = Join-Path $tools 'ui.zip'
    if (!(Test-Path -LiteralPath $package)) {
        Invoke-WebRequest 'https://api.nuget.org/v3-flatcontainer/wixtoolset.ui.wixext/5.0.2/wixtoolset.ui.wixext.5.0.2.nupkg' -OutFile $package
    }
    if ((Get-FileHash -LiteralPath $package).Hash -ne '5EF2C707614B9F70B6BBADD2D4ABCB4124EFEE215E9B16BFBC80113079A604C7') {
        throw 'WiX UI package checksum failed.'
    }
    Expand-Archive -LiteralPath $package -DestinationPath "$tools\ui" -Force
    $guide = Get-Content -LiteralPath 'docs\v2.2\接入指南.md' -Raw -Encoding utf8
    $guide = $guide -replace '\[([^\]]+)\]\([^\)]+\)', '$1' -replace '(?m)^#+ ','' -replace '\*\*',''
    $guide = $guide -replace '(?m)^```[a-z]*\r?\n',''
    $guide = $guide -replace '(?m)^批量界面 · .*\r?\n',''
    $guide = $guide.Replace('项目示例图片','项目源码仓库中的示例图像目录（需生成仿真数据）')
    [IO.File]::WriteAllText("$stage\guide.txt",($guide -replace '\r?\n', "`r`n"),[Text.UTF8Encoding]::new($true))
    $name = "3D-scaner-$version-win-x64.msi"
    $msi = Join-Path $OutputDir $name
    & $wix build installer\Setup.wxs -arch x64 -culture zh-CN -ext "$tools\ui\wixext5\WixToolset.UI.wixext.dll" @(
        '-d',"AppExe=$($app.FullName)",'-d',"Version=$version",'-intermediateFolder',$stage,'-pdbtype','none','-o',"$stage\$name")
    if ($LASTEXITCODE) { throw 'Installer build failed.' }
    Copy-Item -LiteralPath "$stage\$name" -Destination $msi -Force
    $hash = (Get-FileHash -LiteralPath $msi -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $name" | Set-Content -LiteralPath "$msi.sha256" -Encoding ascii
    Get-Item -LiteralPath $msi | Select-Object FullName,Length
} finally { $env:TEMP, $env:TMP = $oldTemp, $oldTmp; Pop-Location }
