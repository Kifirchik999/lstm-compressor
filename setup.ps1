param(
    [string]$PythonExe = $env:LAB_PYTHON,
    [switch]$ProbeOnly
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

function Test-Python310([string]$Candidate) {
    if (-not $Candidate -or $Candidate -like '*\WindowsApps\*') { return $null }
    if (-not (Test-Path -LiteralPath $Candidate -PathType Leaf)) { return $null }
    try {
        $version = & $Candidate -I -c 'import sys; print(str(sys.version_info.major)+chr(46)+str(sys.version_info.minor))' 2>$null
        if ($LASTEXITCODE -eq 0 -and "$version".Trim() -eq '3.10') {
            return (Resolve-Path -LiteralPath $Candidate).Path
        }
    } catch { }
    return $null
}

try {
    $candidates = New-Object 'System.Collections.Generic.List[string]'
    if ($PythonExe) {
        $selected = Test-Python310 $PythonExe
        if (-not $selected) { throw 'The specified Python executable is not Python 3.10.' }
    } else {
        $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
        if ($launcher) {
            try {
                $location = & $launcher.Source -3.10 -c 'import sys; print(sys.executable)' 2>$null
                if ($LASTEXITCODE -eq 0) { [void]$candidates.Add("$location".Trim()) }
            } catch { }
        }
        foreach ($name in @('python3.10.exe', 'python.exe')) {
            $command = Get-Command $name -ErrorAction SilentlyContinue
            if ($command) { [void]$candidates.Add($command.Source) }
        }
        foreach ($key in @(
            'HKCU:\Software\Python\PythonCore\3.10\InstallPath',
            'HKLM:\Software\Python\PythonCore\3.10\InstallPath',
            'HKLM:\Software\WOW6432Node\Python\PythonCore\3.10\InstallPath'
        )) {
            if (Test-Path $key) {
                $item = Get-Item $key
                $executable = $item.GetValue('ExecutablePath')
                if ($executable) { [void]$candidates.Add($executable) }
                $directory = $item.GetValue('')
                if ($directory) { [void]$candidates.Add((Join-Path $directory 'python.exe')) }
            }
        }
        foreach ($directory in @(
            $env:pythonLocation,
            "$env:LOCALAPPDATA\Programs\Python\Python310",
            "$env:ProgramFiles\Python310",
            "${env:ProgramFiles(x86)}\Python310",
            "$env:SystemDrive\Python310"
        )) {
            if ($directory) { [void]$candidates.Add((Join-Path $directory 'python.exe')) }
        }
        $selected = $null
        foreach ($candidate in ($candidates | Select-Object -Unique)) {
            $selected = Test-Python310 $candidate
            if ($selected) { break }
        }
        if (-not $selected) {
            throw 'Python 3.10 was not found. Install it or run setup.bat -PythonExe "C:\path\python.exe".'
        }
    }
    if ($ProbeOnly) { Write-Output $selected; exit 0 }
    Write-Host "Python 3.10: $selected"
    $venv = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $venv) {
        if (-not (Test-Python310 $venv)) { throw 'The existing .venv uses another Python version. Use a new project folder.' }
    } else {
        & $selected -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Virtual environment creation failed.' }
    }
    & $venv -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
    & $venv main.py selftest
    if ($LASTEXITCODE -ne 0) { throw 'Self-test failed.' }
    Write-Host 'Ready. Run run.bat.'
    exit 0
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
