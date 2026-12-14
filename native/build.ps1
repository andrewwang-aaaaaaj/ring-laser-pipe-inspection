param([string]$Output, [switch]$ReuseData)
$ErrorActionPreference='Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    if (!$Output) { $Output = Join-Path (Split-Path $root -Parent) '3D scaner.exe' }
    $demo = Join-Path $root 'build\native\demo.rscan'
    if (!$ReuseData -or !(Test-Path -LiteralPath $demo)) {
        & .\tools\engineering_python.bat native\pack.py
        if ($LASTEXITCODE) { throw "Cannot build data bundle." }
    }
    $sdk = (dotnet --list-sdks | Select-Object -Last 1)
    if ($sdk -notmatch '^(\S+) \[(.+)\]') { throw 'A .NET SDK with Roslyn is required.' }
    $compiler = Join-Path $Matches[2] "$($Matches[1])\Roslyn\bincore\csc.dll"
    $refRoot = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Reference Assemblies\Microsoft\Framework\.NETFramework\v4.7.2'
    $refs = 'mscorlib','System.Windows.Forms','System.Drawing','System','System.Core','WindowsBase','PresentationFramework','PresentationCore','System.Xaml','System.Xml','System.IO.Compression','System.Runtime.Serialization'
    $references = foreach ($name in $refs) { "/reference:$refRoot\$name.dll" }
    $code = (Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs').FullName
    $stage = Join-Path $root 'build\native\scanner.exe'
    dotnet $compiler /nologo /nostdlib+ /langversion:latest /target:winexe /platform:x64 /optimize+ /deterministic+ /codepage:65001 /win32icon:assets\icon.ico "/resource:$demo,demo.rscan" /resource:assets\icon_64.png,logo.png "/out:$stage" @references @code
    if ($LASTEXITCODE) { throw 'Compilation failed.' }
    Copy-Item -LiteralPath $stage -Destination $Output -Force
    Get-Item -LiteralPath $Output | Select-Object FullName,Length
} finally { Pop-Location }
