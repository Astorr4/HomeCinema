param(
    [Parameter(Mandatory = $true)][string]$Java,
    [Parameter(Mandatory = $true)][string]$BuildTools,
    [Parameter(Mandatory = $true)][string]$Keystore,
    [Parameter(Mandatory = $true)][string]$PasswordFile,
    [string]$KeyAlias = 'homecinema',
    [string]$PreviousApk
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$release = Join-Path $PSScriptRoot 'build/release'
$signer = Join-Path $BuildTools 'lib/apksigner.jar'
$aapt = Join-Path $BuildTools 'aapt.exe'
$unsigned = Join-Path $PSScriptRoot 'build/outputs/apk/release/HomeCinemaTV-release-unsigned.apk'

function ApkIdentity($path) {
    $package = (& $aapt dump badging $path | Select-String '^package:' | Select-Object -First 1).Line
    if ($package -notmatch "^package: name='org\.homecinema\.tv' versionCode='(\d+)' versionName='([A-Za-z0-9][A-Za-z0-9._+-]{0,39})'") {
        throw 'Unexpected HomeCinema package or version'
    }
    return @{ code = [long]$Matches[1]; name = $Matches[2] }
}

function ApkSigner($path) {
    $certificates = @(& $Java -jar $signer verify --print-certs $path |
        Select-String '^Signer #\d+ certificate SHA-256 digest:' | ForEach-Object { ($_.Line -split ': ')[1] })
    if ($certificates.Count -ne 1) { throw 'Expected exactly one verified APK signing certificate' }
    return $certificates[0]
}

$next = ApkIdentity $unsigned
$apk = Join-Path $release 'HomeCinema.apk'
if (!$PreviousApk -and (Test-Path -LiteralPath $apk)) { $PreviousApk = $apk }
$expectedSigner = $null
if ($PreviousApk) {
    $previous = ApkIdentity $PreviousApk
    if ($next.code -le $previous.code) { throw 'Increase versionCode before publishing a new release' }
    $expectedSigner = ApkSigner $PreviousApk
}

New-Item -ItemType Directory -Force -Path $release | Out-Null
$aligned = Join-Path $release 'HomeCinema-aligned.apk'
$candidate = Join-Path $release 'HomeCinema-candidate.apk'
& (Join-Path $BuildTools 'zipalign.exe') -f -P 16 4 $unsigned $aligned
& $Java -jar $signer sign --ks $Keystore --ks-key-alias $KeyAlias --ks-pass ('file:' + $PasswordFile) --v4-signing-enabled false --out $candidate $aligned
$candidateSigner = ApkSigner $candidate
if ($expectedSigner -and ($candidateSigner -ne $expectedSigner)) { throw 'Release signing certificate differs from the previous APK' }

$size = (Get-Item -LiteralPath $candidate).Length
if ($size -gt 128MB) { throw 'APK exceeds the in-app update limit' }
$metadata = [ordered]@{
    versionCode = $next.code
    versionName = $next.name
    size = $size
    sha256 = (Get-FileHash -LiteralPath $candidate -Algorithm SHA256).Hash.ToLowerInvariant()
}
$manifest = Join-Path $release 'latest.json'
Move-Item -LiteralPath $candidate -Destination $apk -Force
[IO.File]::WriteAllText($manifest, ($metadata | ConvertTo-Json -Compress) + [Environment]::NewLine)
Write-Output "Signed HomeCinema $($next.name), versionCode $($next.code)"
Write-Output $apk
Write-Output $manifest
