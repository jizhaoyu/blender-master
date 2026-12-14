[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [string]$PythonExe = "",
    [string]$BlenderExe = "",
    [ValidateSet("User", "Venv", "CurrentPython")]
    [string]$InstallScope = "User",
    [string]$VenvPath = ".venv",
    [switch]$EditableInstall,
    [switch]$ForceReinstall,
    [switch]$Json
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Resolve-Path (Join-Path $ScriptDir "..")).Path
$RequirementsFile = Join-Path $RepoRoot "requirements.txt"
$DoctorScript = Join-Path $ScriptDir "doctor.py"

function Resolve-PythonExecutable {
    param([string]$ExplicitPath)

    $candidates = @()
    if (-not [string]::IsNullOrWhiteSpace($ExplicitPath)) {
        $candidates += $ExplicitPath
    }
    $candidates += "D:\DevEnv\apps\Python\Python311\python.exe"
    $cmdPy = Get-Command python -ErrorAction SilentlyContinue
    if ($null -ne $cmdPy) {
        $candidates += $cmdPy.Source
    }

    foreach ($cand in $candidates) {
        if ([string]::IsNullOrWhiteSpace($cand)) { continue }
        if (Test-Path -LiteralPath $cand -PathType Leaf) {
            $ver = & $cand -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $ver) {
                $parts = $ver.Trim().Split(".")
                if ([int]$parts[0] -gt 3 -or ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 11)) {
                    return @{ Path = (Resolve-Path -LiteralPath $cand).Path; Version = $ver.Trim() }
                }
            }
        }
    }

    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($null -ne $pyLauncher) {
        $resolved = & py -3.11 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $resolved -and (Test-Path -LiteralPath $resolved.Trim())) {
            $ver = & $resolved.Trim() -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')" 2>$null
            return @{ Path = $resolved.Trim(); Version = $ver.Trim() }
        }
    }

    throw "Python 3.11+ was not found. Pass -PythonExe <path> or install Python 3.11+."
}

if (-not $Json) {
    Write-Host "=== Blender Master Ultimate Windows Setup ==="
    Write-Host "RepoRoot     : $RepoRoot"
    Write-Host "Mode         : $(if ($CheckOnly) { 'CheckOnly (non-mutating)' } else { "Install ($InstallScope)" })"
}

$pyInfo = Resolve-PythonExecutable -ExplicitPath $PythonExe
$ActivePython = $pyInfo.Path

if (-not $Json) {
    Write-Host "Python 3.11+ : $($pyInfo.Version) ($ActivePython)"
}

if (-not (Test-Path -LiteralPath $RequirementsFile -PathType Leaf)) {
    throw "Missing requirements.txt at $RequirementsFile"
}
if (-not (Test-Path -LiteralPath $DoctorScript -PathType Leaf)) {
    throw "Missing doctor.py at $DoctorScript"
}

if (-not $CheckOnly) {
    if ($InstallScope -eq "Venv") {
        $ResolvedVenv = if ([System.IO.Path]::IsPathRooted($VenvPath)) { $VenvPath } else { Join-Path $RepoRoot $VenvPath }
        $VenvPython = Join-Path $ResolvedVenv "Scripts\python.exe"
        if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
            Write-Host "Creating virtual environment at $ResolvedVenv ..."
            & $ActivePython -m venv $ResolvedVenv
            if ($LASTEXITCODE -ne 0) {
                throw "Failed to create venv at $ResolvedVenv"
            }
        }
        $ActivePython = (Resolve-Path -LiteralPath $VenvPython).Path
    }

    $missingCore = & $ActivePython -c "import importlib.util; reqs=['PIL','numpy','cv2','pydantic','yaml','pytest']; print(','.join([r for r in reqs if importlib.util.find_spec(r) is None]))"
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to inspect installed Python packages."
    }
    $missingCore = $missingCore.Trim()

    if ($ForceReinstall -or -not [string]::IsNullOrWhiteSpace($missingCore)) {
        $pipArgs = @("-m", "pip", "install", "-r", $RequirementsFile)
        if ($InstallScope -eq "User") {
            $pipArgs += "--user"
        }
        Write-Host "Installing requirements ($InstallScope scope): $ActivePython $($pipArgs -join ' ')"
        & $ActivePython @pipArgs
        if ($LASTEXITCODE -ne 0) {
            throw "pip install -r requirements.txt failed with exit code $LASTEXITCODE"
        }
    } else {
        Write-Host "Core requirements from requirements.txt already satisfied; skipping pip install."
    }

    if ($EditableInstall) {
        $editArgs = @("-m", "pip", "install", "--no-deps", "-e", $RepoRoot)
        if ($InstallScope -eq "User") {
            $editArgs += "--user"
        }
        Write-Host "Installing editable package (--no-deps)..."
        & $ActivePython @editArgs
        if ($LASTEXITCODE -ne 0) {
            throw "Editable install failed with exit code $LASTEXITCODE"
        }
    }
}

$prevBlenderEnv = $env:BLENDER_EXE
try {
    if (-not [string]::IsNullOrWhiteSpace($BlenderExe)) {
        $env:BLENDER_EXE = $BlenderExe
    }

    $blenderDetected = & $ActivePython -c "import sys; sys.path.insert(0, r'$RepoRoot'); from game_character.core.environment import discover_blender; print(discover_blender())" 2>$null
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($blenderDetected)) {
        throw "Blender 5.x executable could not be discovered. Pass -BlenderExe <path> or set BLENDER_EXE."
    }
    if (-not $Json) {
        Write-Host "Blender 5.x  : $($blenderDetected.Trim())"
    }

    $doctorArgs = @($DoctorScript)
    if ($Json) {
        $doctorArgs += "--json"
    }
    if (-not [string]::IsNullOrWhiteSpace($BlenderExe)) {
        $doctorArgs += @("--blender", $BlenderExe)
    }

    & $ActivePython @doctorArgs
    $doctorExit = $LASTEXITCODE
    if ($doctorExit -ne 0) {
        exit $doctorExit
    }
}
finally {
    $env:BLENDER_EXE = $prevBlenderEnv
}

exit 0
