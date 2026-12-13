const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');
const { createEnvironment } = require('./environment.cjs');

const windowsOnly = { skip: process.platform !== 'win32' };

async function fixture(t) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'utopia-env-test-'));
  t.after(() => fs.rm(root, { recursive: true, force: true }));
  const files = new Map();
  const launched = [];
  const env = {
    PATH: path.join(root, 'bin'), USERPROFILE: root, APPDATA: path.join(root, 'roaming'),
    LOCALAPPDATA: path.join(root, 'local'), SystemRoot: path.join(root, 'windows'), SystemDrive: 'Q:',
    ProgramFiles: path.join(root, 'programs'),
  };
  const resources = path.join(root, 'resources');
  const host = { paths: {}, run: undefined };
  const reply = (output = '', code = 0) => ({ code, output });
  async function file(filename, version) {
    await fs.mkdir(path.dirname(filename), { recursive: true });
    await fs.writeFile(filename, '');
    files.set(filename, version);
    return filename;
  }
  const powershell = await file(path.join(env.SystemRoot, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe'));
  const winget = await file(path.join(env.LOCALAPPDATA, 'Microsoft', 'WindowsApps', 'winget.exe'), 'v1.12.0');
  async function run(executable, args, options) {
    const versionTarget = options.env.UTOPIA_TOOL_VERSION_PATH || executable;
    launched.push({ executable, args, versionTarget });
    if (executable === powershell && args.at(-1).includes('Get-AppxPackage -Name OpenAI.Codex')) return reply(JSON.stringify(host.paths));
    if (args.at(-1) === '--version' || options.env.UTOPIA_TOOL_VERSION_PATH) {
      const version = files.get(versionTarget);
      return typeof version === 'object' ? version : version ? reply(version) : reply('broken', 1);
    }
    assert.ok(host.run, `Unexpected launch of ${executable}`);
    return host.run(executable, args, options);
  }
  return { env, resources, launched, host, winget, powershell, file, reply,
    environment: createEnvironment({ env, resources, platform: 'win32', run }) };
}

test('prefers bundled XeLaTeX, distinguishes SyncTeX, and ignores the generic agent alias', windowsOnly, async t => {
  const { env, resources, environment, file, launched } = await fixture(t);
  const tex = await file(path.join(resources, 'runtimes', 'texlive', 'bin', 'windows', 'xelatex.exe'), 'XeTeX (TeX Live 2026)');
  const agent = await file(path.join(env.PATH, 'agent.exe'), 'A different agent');
  const system = await file(path.join(env.PATH, 'xelatex.exe'), 'XeTeX (MiKTeX)');
  const { tools } = await environment.detect();
  assert.equal(tools.latex.path, tex);
  assert.equal(tools.latex.source, 'bundled');
  assert.equal(tools.latex.syncTeX, false);
  assert.equal(tools.cursor.installed, false);
  assert.ok(!launched.some(launch => [agent, system].includes(launch.executable)));
  assert.throws(() => environment.helpUrl('file:///elsewhere'));
  await assert.rejects(environment.install('Git.Git && something'));
});

test('reports Node prerequisites against the version required by each npm CLI', windowsOnly, async t => {
  const { environment, env, file } = await fixture(t);
  const node = path.join(env.PATH, 'node.exe');
  await file(path.join(env.PATH, 'node_modules', 'npm', 'bin', 'npm-cli.js'));
  await file(node, 'v16.20.0');
  const older = (await environment.detect()).tools;
  assert.doesNotMatch(older.codex.detail || '', /Node.js LTS/);
  assert.match(older.gemini.detail, /Node.js LTS/);
  assert.match(older.codebuddy.detail, /Node.js LTS/);
  await file(node, 'v18.20.8');
  const compatible = (await environment.detect()).tools;
  assert.doesNotMatch(compatible.codebuddy.detail || '', /Node.js LTS/);
  assert.match(compatible.gemini.detail, /Node.js LTS/);
  await file(node, 'v24.0.0');
  const newer = (await environment.detect()).tools;
  assert.doesNotMatch(newer.codex.detail || '', /Node.js LTS/);
  assert.doesNotMatch(newer.gemini.detail || '', /Node.js LTS/);
});

test('installs and redetects Qoder and Antigravity using their official installers', windowsOnly, async t => {
  const { env, environment, file, host, powershell, reply } = await fixture(t);
  host.run = async (executable, args) => {
    assert.equal(executable, powershell);
    const script = args.at(-1);
    if (script.includes("'https://qoder.com/install.ps1'")) {
      await file(path.join(env.USERPROFILE, '.local', 'bin', 'qodercli.exe'), '1.1.95');
    } else {
      assert.match(script, /https:\/\/antigravity.google\/cli\/install.ps1/);
      await file(path.join(env.LOCALAPPDATA, 'agy', 'bin', 'agy.exe'), '1.4.4');
    }
    return reply();
  };
  assert.equal((await environment.install('qoder')).ok, true);
  assert.equal((await environment.install('agy')).ok, true);
  const { tools } = await environment.detect();
  assert.match(tools.qoder.path, /qodercli\.exe$/);
  assert.match(tools.agy.path, /agy\.exe$/);
  assert.equal(tools.qoder.canInstall, false);
  assert.equal(tools.agy.canInstall, false);
  assert.match(environment.helpUrl('workbuddy'), /^https:\/\/cloud.tencent.com\//);
  assert.equal((await environment.install('workbuddy')).ok, false);
});

test('detects Papilot launchers, including fresh registry overrides and the DeepSeek desktop CLI', windowsOnly, async t => {
  const { environment, env, host, file, launched } = await fixture(t);
  const defaultPi = await file(path.join(env.APPDATA, 'npm', 'pi.cmd'), '0.60.0');
  const pi = await file(path.join(env.USERPROFILE, 'Pi With Spaces', 'pi.cmd'), '1.2.0');
  const grok = await file(path.join(env.USERPROFILE, '.grok', 'bin', 'grok.exe'), 'Grok 0.3');
  const kimi = await file(path.join(env.USERPROFILE, '.kimi-code', 'bin', 'kimi.exe'), 'Kimi 1.0');
  const dsh = await file(path.join(env.LOCALAPPDATA, 'Programs', 'DeepSeek Harness', 'resources', 'runtime', 'cli', 'bin', 'dsh.cmd'), '0.2.2-rc.3');
  const qwen = await file(path.join(env.PATH, 'qwen-custom.cmd'), 'Qwen 1.0');
  await file(path.join(env.PATH, 'qwen.cmd'), 'Qwen 0.9');
  host.paths.userLaunchers = { UTOPIA_PI_BIN: `"${pi}"`, PAPILOT_QWEN_BIN: 'qwen-custom.cmd' };
  env.PAPILOT_PI_BIN = defaultPi;
  const { tools } = await environment.detect();
  assert.equal(tools.pi.path, pi);
  assert.equal(tools.grok.path, grok);
  assert.equal(tools.kimi.path, kimi);
  assert.equal(tools.qwen.path, qwen);
  assert.equal(tools.deepseek.path, dsh);
  assert.equal((await environment.runtimeEnvironment()).PAPILOT_PI_BIN, pi);

  env.UTOPIA_PI_BIN = '../pi.cmd';
  const { pi: invalid } = (await environment.detect()).tools;
  assert.equal(invalid.installed, false);
  assert.equal(invalid.canInstall, false);
  assert.match(invalid.detail, /UTOPIA_PI_BIN/);
  assert.ok(!launched.some(launch => launch.versionTarget === defaultPi));
});

test('distinguishes the Grok Build editor from the CLI without starting the editor', windowsOnly, async t => {
  const { env, environment, file, launched, host } = await fixture(t);
  const bin = path.join(env.USERPROFILE, 'Cursor', 'resources', 'app', 'bin');
  host.paths.user = bin;
  await file(path.join(bin, 'cursor.cmd'), '3.33.23');
  assert.ok(!(await environment.detect()).tools.grok.desktopDetected);

  const editor = await file(path.join(bin, 'grok-build.cmd'), '3.33.23');
  const desktop = (await environment.detect()).tools.grok;
  assert.equal(desktop.desktopDetected, true);
  assert.equal(desktop.installed, false);
  assert.equal(desktop.path, null);
  assert.equal(desktop.canInstall, true);
  assert.match(desktop.detail, /桌面版.*grok/);

  const cli = await file(path.join(env.LOCALAPPDATA, 'Microsoft', 'WinGet', 'Links', 'grok.exe'), 'grok 1.0.106');
  const ready = (await environment.detect()).tools.grok;
  assert.equal(ready.installed, true);
  assert.equal(ready.path, cli);
  assert.equal(ready.detail, null);
  assert.equal(ready.canInstall, false);

  env.UTOPIA_GROK_BIN = editor;
  const invalid = (await environment.detect()).tools.grok;
  assert.equal(invalid.installed, false);
  assert.match(invalid.detail, /UTOPIA_GROK_BIN/);
  assert.equal((await environment.runtimeEnvironment()).PAPILOT_GROK_BIN, undefined);
  assert.ok(!launched.some(launch => launch.versionTarget === editor));
});

test('refreshes GROK_HOME for detection and runtime, respecting PATH and explicit launchers', windowsOnly, async t => {
  const { env, environment, file, host } = await fixture(t);
  const home = path.join(env.USERPROFILE, 'Grok Home');
  const custom = await file(path.join(home, 'bin', 'grok.exe'), 'grok 1.0.106');
  assert.equal((await environment.detect()).tools.grok.installed, false);
  host.paths.userLaunchers = { GROK_HOME: home };
  assert.equal((await environment.detect()).tools.grok.path, custom);
  const runtime = await environment.runtimeEnvironment();
  assert.equal(runtime.GROK_HOME, home);
  assert.ok(runtime.PATH.split(path.delimiter).includes(path.dirname(custom)));
  const system = await file(path.join(env.PATH, 'grok.exe'), 'grok 1.0.105');
  assert.equal((await environment.detect()).tools.grok.path, system);
  env.UTOPIA_GROK_BIN = custom;
  assert.equal((await environment.detect()).tools.grok.path, custom);
});

test('uses managed Papilot launchers after PATH and keeps WorkBuddy on its own launcher', windowsOnly, async t => {
  const { environment, env, launched, file } = await fixture(t);
  const managed = path.join(env.LOCALAPPDATA, 'Papilot', 'agents');
  const pi = await file(path.join(managed, 'pi', 'node_modules', '.bin', 'pi.cmd'), '1.2.0');
  const agy = await file(path.join(managed, 'antigravity', 'agy.exe'), '1.4.4');
  const qoder = await file(path.join(managed, 'qoder', 'node_modules', '.bin', 'qodercli.cmd'), '1.1.95');
  const codebuddy = await file(path.join(managed, 'launchers', 'codebuddy.cmd'), '2.0.0');
  const workbuddy = await file(path.join(managed, 'launchers', 'workbuddy.cmd'), 'WorkBuddy ACP launcher');
  const gui = await file(path.join(env.PATH, 'workbuddy.exe'), 'WorkBuddy desktop');

  const { tools } = await environment.detect();
  assert.equal(tools.pi.path, pi);
  assert.equal(tools.agy.path, agy);
  assert.equal(tools.qoder.path, qoder);
  assert.equal(tools.codebuddy.path, codebuddy);
  assert.equal(tools.workbuddy.path, workbuddy);
  const runtime = await environment.runtimeEnvironment();
  assert.equal(runtime.PAPILOT_WORKBUDDY_BIN, workbuddy);
  assert.equal(runtime.PATH.split(path.delimiter).at(-1), path.dirname(agy));
  assert.ok(launched.some(launch => launch.versionTarget === workbuddy && launch.args.at(-1).includes('--help')));
  assert.ok(!launched.some(launch => launch.versionTarget === gui));

  const native = await file(path.join(env.PATH, 'qodercli.exe'), '1.2.0');
  env.PAPILOT_WORKBUDDY_BIN = path.join(env.USERPROFILE, 'missing-workbuddy.cmd');
  const { tools: updated } = await environment.detect();
  assert.equal(updated.qoder.path, native);
  assert.equal(updated.workbuddy.installed, false);
  assert.equal((await environment.runtimeEnvironment()).PAPILOT_WORKBUDDY_BIN, env.PAPILOT_WORKBUDDY_BIN);
});

test('installs additional Agents through their documented Windows installers', windowsOnly, async t => {
  const { environment, env, file, host, winget, powershell, reply } = await fixture(t);
  const scripts = new Map([
    ['https://pi.dev/install.ps1', path.join(env.USERPROFILE, '.local', 'bin', 'pi.cmd')],
    ['https://code.kimi.com/kimi-code/install.ps1', path.join(env.USERPROFILE, '.kimi-code', 'bin', 'kimi.exe')],
    ['https://qwen-code-assets.oss-cn-hangzhou.aliyuncs.com/installation/install-qwen-standalone.ps1', path.join(env.USERPROFILE, '.local', 'bin', 'qwen.cmd')],
  ]);
  await file(path.join(env.PATH, 'git.exe'), 'git version 2.50.0');
  host.run = async (executable, args) => {
    if (executable === winget) {
      assert.deepEqual(args.slice(0, 3), ['install', '--id', 'xAI.GrokBuild']);
      await file(path.join(env.USERPROFILE, '.grok', 'bin', 'grok.exe'), '1.0');
    } else {
      assert.equal(executable, powershell);
      const filename = [...scripts].find(([url]) => args.at(-1).includes(`'${url}'`))?.[1];
      assert.ok(filename, 'Uses an official PowerShell installer');
      await file(filename, '1.0');
    }
    return reply();
  };
  for (const id of ['pi', 'grok', 'kimi', 'qwen']) assert.equal((await environment.install(id)).ok, true, id);
  assert.equal((await environment.install('deepseek')).ok, false);
});

test('reports located Agent launchers when their version checks time out', windowsOnly, async t => {
  const { environment, env, file } = await fixture(t);
  const timeout = { code: null, output: '', timedOut: true };
  const pi = await file(path.join(env.PATH, 'pi.cmd'), timeout);
  await file(path.join(env.PATH, 'git.exe'), timeout);
  const { tools } = await environment.detect();
  assert.equal(tools.pi.path, pi);
  assert.equal(tools.pi.installed, true);
  assert.equal(tools.pi.version, null);
  assert.match(tools.pi.detail, /超时/);
  assert.equal(tools.git.installed, false);
});

test('installs CodeBuddy through the official npm package', windowsOnly, async t => {
  const { env, environment, file, host, reply } = await fixture(t);
  const node = await file(path.join(env.PATH, 'node.exe'), 'v18.20.8');
  await file(path.join(env.PATH, 'node_modules', 'npm', 'bin', 'npm-cli.js'));
  host.run = async (executable, args) => {
    assert.equal(executable, node);
    assert.equal(args.at(-1), '@tencent-ai/codebuddy-code');
    await file(path.join(env.APPDATA, 'npm', 'codebuddy.cmd'), '2.185.0');
    return reply();
  };
  assert.equal((await environment.install('codebuddy')).ok, true);
  assert.equal((await environment.detect()).tools.codebuddy.version, '2.185.0');
});

test('serializes installation and checks the updated registry PATH before reporting success', windowsOnly, async t => {
  const { env, environment, file, host, winget, reply } = await fixture(t);
  const registered = path.join(env.LOCALAPPDATA, 'fresh Git installation');
  let allowInstallation;
  let started;
  const installing = new Promise(resolve => { started = resolve; });
  const proceed = new Promise(resolve => { allowInstallation = resolve; });
  host.run = async (executable, args, { onOutput }) => {
    assert.equal(executable, winget);
    assert.deepEqual(args.slice(0, 6), ['install', '--id', 'Git.Git', '--exact', '--source', 'winget']);
    onOutput('\x1b[32mInstalling Git for Windows\x1b[0m');
    started();
    await proceed;
    host.paths.user = registered;
    await file(path.join(registered, 'git.exe'), 'git version 2.56.1');
    return reply('Done');
  };
  const operation = environment.install('git');
  await installing;
  assert.equal((await environment.install('latex')).ok, false);
  const during = await environment.detect();
  assert.equal(during.tools.git.installing, true);
  assert.equal(during.tools.git.progress, 'Installing Git for Windows');
  assert.equal(during.tools.latex.canInstall, false);
  allowInstallation();
  assert.equal((await operation).ok, true);
  const { tools } = await environment.detect();
  assert.equal(tools.git.path, path.join(registered, 'git.exe'));
  assert.equal(tools.git.installing, false);
});

test('bootstraps Node LTS and installs the allowlisted npm package through Node', windowsOnly, async t => {
  const { env, environment, file, host, winget, reply } = await fixture(t);
  const nodeDirectory = path.join(env.ProgramFiles, 'nodejs');
  const nodePath = path.join(nodeDirectory, 'node.exe');
  const cliScript = path.join(nodeDirectory, 'node_modules', 'npm', 'bin', 'npm-cli.js');
  const prefix = path.join(env.APPDATA, 'npm');
  host.run = async (executable, args) => {
    if (executable === winget) {
      assert.deepEqual(args.slice(0, 3), ['install', '--id', 'OpenJS.NodeJS.LTS']);
      await file(nodePath, 'v24.20.0');
      await file(cliScript);
    } else {
      assert.equal(executable, nodePath);
      assert.deepEqual(args.slice(0, 6), [cliScript, 'install', '--global', '--prefix', prefix, '--registry=https://registry.npmjs.org']);
      assert.equal(args.at(-1), '@google/gemini-cli');
      await file(path.join(prefix, 'gemini.cmd'), '0.70.0');
    }
    return reply();
  };
  assert.equal((await environment.install('gemini')).ok, true);
  assert.equal((await environment.detect()).tools.gemini.version, '0.70.0');
});

test('keeps verification failures visible when an installer exits successfully without installing', windowsOnly, async t => {
  const { environment, host, reply } = await fixture(t);
  host.run = async () => reply();
  const result = await environment.install('claude');
  assert.equal(result.ok, false);
  assert.match(result.message, /仍无法启动 Claude Code/);
  assert.equal((await environment.detect()).tools.claude.detail, result.message);
});

test('preserves a broken Cursor installation directory from the clean-install script', windowsOnly, async t => {
  const { env, environment, file, launched } = await fixture(t);
  const marker = await file(path.join(env.LOCALAPPDATA, 'cursor-agent', 'existing-config'));
  const { tools } = await environment.detect();
  assert.equal(tools.cursor.canInstall, false);
  assert.match(tools.cursor.detail, /已有 Cursor CLI 安装目录/);
  assert.equal((await environment.install('cursor')).ok, false);
  assert.ok(!launched.some(launch => launch.args.at(-1).includes('https://cursor.com/install?win32=true')));
  assert.equal(await fs.readFile(marker, 'utf8'), '');
});
