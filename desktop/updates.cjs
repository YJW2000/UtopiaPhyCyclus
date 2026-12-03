const { createHash } = require('node:crypto');
const { createWriteStream } = require('node:fs');
const { mkdir, mkdtemp, readdir, realpath, rename, rm } = require('node:fs/promises');
const path = require('node:path');
const { Readable, Transform } = require('node:stream');
const { pipeline } = require('node:stream/promises');
const { execFile, spawn } = require('node:child_process');
const { promisify } = require('node:util');

const REPOSITORY = 'YJW2000/UtopiaPhyCyclus';
const PRODUCTS = {
  'utopia-phycyclus-desktop': ['physics', 'UtopiaPhyCyclus', 'cdf2ddd4-c16a-5762-88ff-664259f25f77'],
  'utopia-math-desktop': ['math', 'UtopiaMath', '48139844-9273-59e3-8a8c-6dcbbb73070f'],
  'utopia-chem-desktop': ['chemistry', 'UtopiaChem', '60798f48-104d-5ad0-98e1-3545e08ee8ec'],
};
const VERSION = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/;
const DOWNLOAD_HOSTS = new Set(['github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com']);

function compareVersions(left, right) {
  const a = left.split('.').map(BigInt);
  const b = right.split('.').map(BigInt);
  for (let index = 0; index < 3; index++) {
    if (a[index] !== b[index]) return a[index] > b[index] ? 1 : -1;
  }
  return 0;
}

function releaseCandidate(release, subject, product) {
  const prefix = subject + '-v';
  if (release.draft || release.prerelease || !release.published_at ||
      typeof release.tag_name !== 'string' || !release.tag_name.startsWith(prefix)) return null;
  const version = release.tag_name.slice(prefix.length);
  if (!VERSION.test(version)) return null;
  const filename = `${product}-Desktop-Preview-${version}-windows-x64.exe`;
  const url = `https://github.com/${REPOSITORY}/releases/download/${release.tag_name}/${filename}`;
  const asset = release.assets?.find(item => item.name === filename && item.state === 'uploaded');
  if (asset?.browser_download_url !== url || !/^sha256:[a-f0-9]{64}$/i.test(asset?.digest) ||
      !Number.isSafeInteger(asset.size) || asset.size <= 0 || asset.size >= 2 ** 31) return null;
  return {
    version, filename, url, size: asset.size, sha256: asset.digest.slice(7).toLowerCase(),
    notes: typeof release.body === 'string' ? release.body.slice(0, 8000) : '',
    publishedAt: release.published_at,
  };
}

async function findRelease(fetch, subject, product) {
  const signal = AbortSignal.timeout(12_000);
  let best = null;
  for (let page = 1; ; page++) {
    const response = await fetch(
      `https://api.github.com/repos/${REPOSITORY}/releases?per_page=100&page=${page}`,
      { headers: { Accept: 'application/vnd.github+json' }, redirect: 'error', signal },
    );
    if (!response.ok) throw new Error(`GitHub 返回 HTTP ${response.status}。`);
    const releases = await response.json();
    if (!Array.isArray(releases)) throw new Error('GitHub 返回的发行列表无效。');
    for (const release of releases) {
      const candidate = releaseCandidate(release, subject, product);
      if (candidate && (!best || compareVersions(candidate.version, best.version) > 0)) best = candidate;
    }
    if (!/rel="next"/.test(response.headers.get('link') || '')) return best;
  }
}

async function openAsset(fetch, asset, signal) {
  let url = new URL(asset.url);
  for (let hops = 0; hops < 5; hops++) {
    if (url.protocol !== 'https:' || !DOWNLOAD_HOSTS.has(url.hostname) || url.port || url.username || url.password) {
      throw new Error('安装包的下载地址无效。');
    }
    const response = await fetch(url.href, { redirect: 'manual', signal });
    if (response.status >= 300 && response.status < 400 && response.headers.has('location')) {
      const next = new URL(response.headers.get('location'), url);
      await response.body?.cancel();
      url = next;
      continue;
    }
    if (!response.ok || !response.body) throw new Error(`安装包下载失败（HTTP ${response.status}）。`);
    return response.body;
  }
  throw new Error('安装包的下载重定向过多。');
}

async function downloadInstaller(fetch, release, directory, progress, abortSignal) {
  const file = path.join(directory, release.filename);
  const hash = createHash('sha256');
  const controller = new AbortController();
  const signal = abortSignal ? AbortSignal.any([abortSignal, controller.signal]) : controller.signal;
  let bytes = 0;
  let previousProgress = -1;
  let idle;
  const refreshTimeout = () => {
    clearTimeout(idle);
    idle = setTimeout(() => controller.abort(new Error('安装包下载超时，请重试。')), 30_000);
  };
  refreshTimeout();
  try {
    const stream = await openAsset(fetch, release, signal);
    await pipeline(Readable.fromWeb(stream), new Transform({
      transform(chunk, _encoding, done) {
        refreshTimeout();
        bytes += chunk.length;
        if (bytes > release.size) return done(new Error('安装包的文件大小不正确。'));
        hash.update(chunk);
        const percent = Math.min(99, Math.floor(bytes * 100 / release.size));
        if (percent !== previousProgress) progress(previousProgress = percent);
        done(null, chunk);
      },
    }), createWriteStream(file + '.part', { flags: 'wx' }), { signal });
    if (bytes !== release.size || hash.digest('hex') !== release.sha256) {
      throw new Error('安装包完整性校验失败，请重新下载。');
    }
    await rename(file + '.part', file);
    progress(100);
    return file;
  } catch (error) {
    throw signal.reason || error;
  } finally {
    clearTimeout(idle);
  }
}

// These GUIDs are the existing electron-builder NSIS identifiers derived from each appId.
const REGISTRY_SCRIPT = String.raw`
$key = '\Software\' + $env:UTOPIA_UPDATE_GUID
$registeredUser = [Microsoft.Win32.Registry]::GetValue(('HKEY_CURRENT_USER' + $key), 'InstallLocation', $null)
$registeredMachine = [Microsoft.Win32.Registry]::GetValue(('HKEY_LOCAL_MACHINE' + $key), 'InstallLocation', $null)
`;

function powerShell() {
  return path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
}

function powerShellArgs(script) {
  return ['-NoProfile', '-NonInteractive', '-EncodedCommand', Buffer.from(script, 'utf16le').toString('base64')];
}

async function registeredDirectory(guid) {
  const script = REGISTRY_SCRIPT + `
[Console]::WriteLine([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$registeredUser)))
[Console]::WriteLine([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$registeredMachine)))
`;
  const { stdout } = await promisify(execFile)(powerShell(), powerShellArgs(script), {
    windowsHide: true, timeout: 10_000, env: { ...process.env, UTOPIA_UPDATE_GUID: guid },
  });
  const [user, machine] = stdout.split(/\r?\n/).map(value => Buffer.from(value, 'base64').toString('utf8'));
  return user || machine;
}

const ELECTRON_FILES = new Set([
  'chrome_100_percent.pak', 'chrome_200_percent.pak', 'd3dcompiler_47.dll', 'dxcompiler.dll', 'dxil.dll',
  'electron_wer.dll', 'ffmpeg.dll', 'icudtl.dat', 'libegl.dll', 'libglesv2.dll', 'license', 'license.electron.txt',
  'licenses.chromium.html', 'resources.pak', 'snapshot_blob.bin', 'v8_context_snapshot.bin', 'version',
  'vk_swiftshader_icd.json', 'vk_swiftshader.dll', 'vulkan-1.dll', 'uninstallericon.ico',
]);

async function protectInstallation(executable, registered, dataPaths) {
  const root = await realpath(path.dirname(executable));
  const registeredRoot = registered ? await realpath(registered).catch(() => null) : null;
  if (!registeredRoot || path.relative(root, registeredRoot)) {
    throw new Error('无法确认当前路径是已安装的桌面版。请打开已安装的题库，再从设置更新。');
  }
  for (const dataPath of dataPaths.filter(Boolean)) {
    const relative = path.relative(root, await realpath(dataPath));
    if (!path.isAbsolute(relative) && relative !== '..' && !relative.startsWith('..' + path.sep)) {
      throw new Error('本地题库或工作稿位于程序安装目录。请先将资料移到安装目录之外，再更新。');
    }
  }
  const appExe = path.basename(executable).toLowerCase();
  for (const item of await readdir(root, { withFileTypes: true })) {
    const name = item.name.toLowerCase();
    if (item.isDirectory() && ['resources', 'locales'].includes(name)) continue;
    if (item.isFile() && (name === appExe || name === `uninstall ${appExe}` || ELECTRON_FILES.has(name))) continue;
    throw new Error(`安装目录含额外文件或目录「${item.name}」。请先将个人资料移到安装目录之外，再更新。`);
  }
}

// Run outside the app so Windows can replace the executable and its bundled resources.
const INSTALL_SCRIPT = String.raw`
$ErrorActionPreference = 'Stop'
$installer = $env:UTOPIA_UPDATE_INSTALLER
$exe = $env:UTOPIA_UPDATE_APP
$verified = $false
try {
  $previous = Get-Process -Id ([int]$env:UTOPIA_UPDATE_PID) -ErrorAction SilentlyContinue
  if ($previous -and !$previous.WaitForExit(180000)) { throw 'Application did not exit' }
  ${REGISTRY_SCRIPT}
  $target = [IO.Path]::GetDirectoryName($exe)
  $registered = $registeredUser
  $installMode = '/currentuser'
  if (!$registered) {
    $registered = $registeredMachine
    $installMode = '/allusers'
  }
  if (!$registered -or [IO.Path]::GetFullPath($registered).TrimEnd('\') -ne [IO.Path]::GetFullPath($target).TrimEnd('\')) {
    throw 'Registered installation differs from the running application'
  }
  $stream = [IO.File]::OpenRead($installer)
  $sha256 = [Security.Cryptography.SHA256]::Create()
  try { $hash = [BitConverter]::ToString($sha256.ComputeHash($stream)).Replace('-', '') }
  finally { $stream.Dispose(); $sha256.Dispose() }
  if ($hash -ne $env:UTOPIA_UPDATE_SHA256) { throw 'Installer checksum mismatch' }
  $verified = $true
  $process = Start-Process -FilePath $installer -ArgumentList @('/S','--updated',$installMode,"/D=$target") -Wait -PassThru
  if ($process.ExitCode -ne 0) { throw "Installer exit code $($process.ExitCode)" }
  Start-Process -FilePath $exe -WorkingDirectory $target
} catch {
  if (Test-Path -LiteralPath $exe -PathType Leaf) {
    try { Start-Process -FilePath $exe -ArgumentList '--utopia-update-failed' } catch {}
  }
  if ($verified) {
    Add-Type -AssemblyName System.Windows.Forms
    [void][System.Windows.Forms.MessageBox]::Show("更新未完成。可运行这个已校验的安装包修复安装。" + [Environment]::NewLine + $installer, "UtopiaCyclus")
    exit 1
  }
}
Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
try { [IO.Directory]::Delete([IO.Path]::GetDirectoryName($installer)) } catch {}
`;

function startInstaller(executable, installer, sha256, guid) {
  const child = spawn(powerShell(), powerShellArgs(INSTALL_SCRIPT), {
    stdio: 'ignore', detached: true, windowsHide: true,
    env: { ...process.env, UTOPIA_UPDATE_APP: executable, UTOPIA_UPDATE_INSTALLER: installer,
      UTOPIA_UPDATE_SHA256: sha256, UTOPIA_UPDATE_PID: String(process.pid), UTOPIA_UPDATE_GUID: guid },
  });
  return new Promise((resolve, reject) => {
    child.once('error', reject);
    child.once('spawn', () => { child.unref(); resolve(); });
  });
}

function createUpdates({ app, fetch, notify, packageName, failedInstallation }) {
  const currentVersion = app.getVersion();
  const product = PRODUCTS[packageName];
  const supported = Boolean(product && app.isPackaged && process.platform === 'win32' && process.arch === 'x64');
  let latest = null;
  let check;
  let prompted = failedInstallation;
  let downloading;
  let downloadControl;
  let staged;
  const available = () => latest && compareVersions(latest.version, currentVersion.split('-')[0]) > 0;
  const status = error => ({
    currentVersion, supported, available: Boolean(available()),
    latest: latest && { version: latest.version, notes: latest.notes, publishedAt: latest.publishedAt, size: latest.size },
    error: error || (failedInstallation ? '上次安装未完成，已尝试重新打开题库。请检查安装目录空间后重试。' : ''),
  });
  async function clearInstaller() {
    if (staged) await rm(staged.directory, { recursive: true, force: true }).catch(() => {});
    staged = null;
  }
  const ready = () => Boolean(staged && staged.release.version === latest?.version);

  return {
    async check(startup) {
      if (!supported) return status();
      check ??= findRelease(fetch, ...product).then(release => {
        latest = release;
        return status();
      }, error => status(`无法检查更新。${error.message}`)).finally(() => { check = null; });
      const result = await check;
      if (startup === true && result.available && !result.error && !prompted) {
        prompted = true;
        return { ...result, prompt: true };
      }
      return result;
    },
    download() {
      if (!supported || !available()) throw new Error('没有可安装的更新。');
      if (staged?.release.version === latest.version) return Promise.resolve();
      if (downloading) return downloading;
      const release = latest;
      downloadControl = new AbortController();
      downloading = (async () => {
        const home = path.join(app.getPath('userData'), 'updates');
        await mkdir(home, { recursive: true });
        const directory = await mkdtemp(path.join(home, 'download-'));
        try {
          const installer = await downloadInstaller(fetch, release, directory, notify, downloadControl.signal);
          await clearInstaller();
          staged = { directory, installer, release };
        } catch (error) {
          await rm(directory, { recursive: true, force: true }).catch(() => {});
          throw error;
        }
      })().finally(() => { downloading = null; downloadControl = null; });
      return downloading;
    },
    ready,
    async protect(dataPaths) {
      if (!supported) throw new Error('当前安装不支持自动更新。');
      await protectInstallation(process.execPath, await registeredDirectory(product[2]), dataPaths);
    },
    async apply() {
      if (!ready()) throw new Error('安装包还没有准备好。');
      await startInstaller(process.execPath, staged.installer, staged.release.sha256, product[2]);
    },
    async clear() {
      downloadControl?.abort();
      await downloading?.catch(() => {});
      await clearInstaller();
    },
  };
}

module.exports = { createUpdates, compareVersions, findRelease, releaseCandidate, downloadInstaller, protectInstallation };
