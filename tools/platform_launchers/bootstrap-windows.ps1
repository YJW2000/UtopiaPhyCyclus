# Bootstrap only when there is no compatible local interpreter.
$ErrorActionPreference = 'Stop'
$tag = '20261201'
$version = '3.12.16'
$cache = $env:UTOPIA_SHARED_ENV_DIR
if (!$cache) { $cache = Join-Path $env:LOCALAPPDATA 'UtopiaCyclus\Python' }
# Use the x64 distribution: the pinned Python dependencies provide win_amd64 wheels.
$name = "cpython-$version+$tag-x86_64-pc-windows-msvc-install_only_stripped"
$expected = '952f83b16f7e8023bac5e1c48dba9e4c1b9a14d63341eb5433c05869093acb97'
$cache = [IO.Path]::GetFullPath((Join-Path $cache 'interpreters'))
$runtime = Join-Path $cache $name
$python = Join-Path $runtime 'python.exe'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
    [void][IO.Directory]::CreateDirectory($cache)
    $stage = Join-Path $cache ([guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($stage)
    try {
        Write-Host "Downloading Python $version for this user..."
        $url = "https://github.com/astral-sh/python-build-standalone/releases/download/$tag/$name.tar.gz"
        # curl honors its proxy environment, but not Windows Internet Options.
        $proxyArgs = @()
        if (!$env:HTTPS_PROXY -and !$env:ALL_PROXY) {
            try {
                $uri = [Uri]$url
                $route = [Net.WebRequest]::GetSystemWebProxy().GetProxy($uri)
                if ($route -and $route -ne $uri -and !$route.UserInfo -and $route.Scheme -in 'http','https','socks4','socks4a','socks5','socks5h') {
                    $proxyArgs = @('--proxy', $route.GetComponents([UriComponents]::SchemeAndServer, [UriFormat]::UriEscaped))
                }
            } catch {
                Write-Host 'System proxy discovery unavailable; using curl defaults.'
            }
        }
        $system = [Environment]::SystemDirectory
        for ($attempt = 1; $attempt -le 3; $attempt++) {
            $archive = Join-Path $stage "python-$attempt.tar.gz"
            & (Join-Path $system 'curl.exe') --fail --location --connect-timeout 20 --speed-limit 1024 --speed-time 60 --max-time 600 @proxyArgs --output $archive $url
            if ($LASTEXITCODE -eq 0) { break }
            if ($attempt -eq 3) { throw 'Python download failed. Check the connection and retry.' }
            Start-Sleep -Seconds $attempt
        }
        $sha = [Security.Cryptography.SHA256]::Create()
        $stream = [IO.File]::OpenRead($archive)
        try { $actual = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') }
        finally { $stream.Dispose(); $sha.Dispose() }
        if ($actual -ne $expected) { throw 'Python archive checksum mismatch.' }
        & (Join-Path $system 'tar.exe') -xzf $archive -C $stage
        if ($LASTEXITCODE) { throw 'Cannot extract the Python archive.' }
        try { [IO.Directory]::Move((Join-Path $stage 'python'), $runtime) }
        catch [IO.IOException] { if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw } }
    } finally {
        $resolved = (Resolve-Path -LiteralPath $stage).Path
        if ([IO.Path]::GetDirectoryName($resolved) -eq $cache) {
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
}
& $python (Join-Path $PSScriptRoot 'launch.py') @args
exit $LASTEXITCODE
