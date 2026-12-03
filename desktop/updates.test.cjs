const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { mkdir, mkdtemp, readFile, rm, stat, writeFile } = require('node:fs/promises');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { test } = require('node:test');
const { findRelease, downloadInstaller, protectInstallation } = require('./updates.cjs');

const contents = Buffer.from('fixture installer');
const sha256 = createHash('sha256').update(contents).digest('hex');
const product = { physics: 'UtopiaPhyCyclus', math: 'UtopiaMath', chemistry: 'UtopiaChem' };

function release(subject, version) {
  const tag_name = `${subject}-v${version}`;
  const name = `${product[subject]}-Desktop-Preview-${version}-windows-x64.exe`;
  const browser_download_url = `https://github.com/YJW2000/UtopiaPhyCyclus/releases/download/${tag_name}/${name}`;
  return { tag_name, published_at: '2026-12-04T00:00:00Z', body: '更新说明',
    assets: [{ name, browser_download_url, state: 'uploaded', size: contents.length, digest: 'sha256:' + sha256 }] };
}

test('chooses the highest compatible public release across pages', async () => {
  const withoutDigest = release('physics', '1.2.40');
  delete withoutDigest.assets[0].digest;
  const pages = [
    [{ ...release('physics', '1.2.30'), draft: true }, { ...release('physics', '1.2.20'), prerelease: true },
      release('math', '1.2.15'), release('chemistry', '1.2.10'), release('physics', '1.2.9'), withoutDigest],
    [release('physics', '1.2.10')],
  ];
  let calls = 0;
  const fetch = async url => {
    assert.equal(new URL(url).hostname, 'api.github.com');
    return new Response(JSON.stringify(pages[calls++]), {
      headers: calls === 1 ? { link: '<https://api.github.com/example>; rel="next"' } : {},
    });
  };
  const candidate = await findRelease(fetch, 'physics', product.physics);
  assert.equal(candidate.version, '1.2.10');
  assert.equal(candidate.notes, '更新说明');
  assert.equal(candidate.sha256, sha256);
});

test('downloads via the expected asset host and verifies before exposing an installer', async () => {
  const directory = await mkdtemp(path.join(tmpdir(), '版本更新 - '));
  try {
    const { assets: [asset] } = release('math', '1.2.1');
    const candidate = { filename: asset.name, size: asset.size, url: asset.browser_download_url, sha256 };
    const url = 'https://release-assets.githubusercontent.com/example';
    const fetch = async request => request === url ? new Response(contents) : Response.redirect(url);
    const steps = [];
    const file = await downloadInstaller(fetch, candidate, directory, step => steps.push(step));
    assert.deepEqual(await readFile(file), contents);
    assert.equal(steps.at(-1), 100);
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});

test('refuses corrupt packages and download redirects to untrusted hosts', async () => {
  const directory = await mkdtemp(path.join(tmpdir(), 'utopia-test-'));
  try {
    const { assets: [asset] } = release('chemistry', '1.2.1');
    const candidate = { filename: asset.name, size: asset.size, url: asset.browser_download_url, sha256 };
    await assert.rejects(downloadInstaller(
      async () => new Response(Buffer.alloc(asset.size)), candidate, directory, () => {},
    ), /完整性校验失败/);
    await assert.rejects(stat(path.join(directory, asset.name)), { code: 'ENOENT' });
    await assert.rejects(downloadInstaller(
      async () => Response.redirect('https://example.org/untrusted.exe'), candidate, directory, () => {},
    ), /下载地址无效/);
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});

test('leaves local banks intact and rejects copies of a registered Windows installation', async () => {
  const directory = await mkdtemp(path.join(tmpdir(), '题库安全 - '));
  try {
    const root = path.join(directory, '应用程序');
    const data = path.join(directory, '个人题库');
    const nested = path.join(root, 'resources', 'workspaces');
    const exe = path.join(root, 'Bank.exe');
    await mkdir(nested, { recursive: true });
    await mkdir(data);
    await writeFile(exe, '');
    await writeFile(path.join(root, 'Uninstall Bank.exe'), '');
    await protectInstallation(exe, root, [data]);
    await assert.rejects(protectInstallation(exe, data, [data]), /无法确认当前路径/);
    await assert.rejects(protectInstallation(exe, root, [nested]), /工作稿位于程序安装目录/);
    await mkdir(path.join(root, 'chapters'));
    await assert.rejects(protectInstallation(exe, root, [data]), /额外文件或目录「chapters」/);
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});
