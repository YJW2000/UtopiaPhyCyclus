"""Start an extracted host package and exercise its live Streamlit session."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.request import build_opener, ProxyHandler
import zipfile


def verify_ipad(url, subject):
    from playwright.sync_api import expect, sync_playwright

    title = {'physics': '物理', 'math': '数学', 'chemistry': '化学'}[subject]
    with sync_playwright() as playwright:
        browser = playwright.webkit.launch()
        for device in ('iPad Mini', 'iPad Mini landscape'):
            context = browser.new_context(**playwright.devices[device], locale='zh-CN')
            page = context.new_page()
            page.set_default_timeout(45000)
            page.goto(url)
            search = page.locator('label[data-mc-flyout][aria-label$="题目查找"]')
            search.tap()
            menu = page.get_by_role('menuitem', name='精确查找')
            expect(menu).to_be_visible()
            bounds = menu.bounding_box()
            viewport = page.viewport_size
            assert bounds and bounds['height'] >= 44 and bounds['x'] >= 0
            assert bounds['x'] + bounds['width'] <= viewport['width'] + 1
            menu.tap()
            expect(page.get_by_role('heading', name='精确查找', exact=False)).to_be_visible(timeout=45000)
            assert title in page.title(), page.title()
            assert page.locator('[data-testid="stException"]').count() == 0
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
            print(f'{subject} {device}: search opened by touch', flush=True)
            context.close()
        browser.close()


def smoke(archive, webkit=False):
    with TemporaryDirectory() as folder:
        if os.name == 'nt':
            with zipfile.ZipFile(archive) as package:
                package.extractall(folder)
        else:
            # Match Finder extraction, including executable permissions.
            subprocess.run(['unzip', '-q', str(archive.resolve()), '-d', folder], check=True)
        app = Path(folder) / archive.stem
        subject = json.loads((app / 'release-manifest.json').read_text(encoding='utf-8'))['subject']
        if os.name == 'nt':
            launcher = [os.environ['COMSPEC'], '/d', '/c', 'Start-Windows.cmd']
            python = app / '.venv/Scripts/python.exe'
        else:
            launcher = ['./Start-Mac.command']
            python = app / '.venv/bin/python'
        subprocess.run([*launcher, '--check'], cwd=app, stdin=subprocess.DEVNULL, check=True, timeout=900)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        opener = build_opener(ProxyHandler({}))
        process = subprocess.Popen([str(python), 'tools/platform_launchers/launch.py', '--no-browser',
                                    '--port', str(port)], cwd=app)
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f'Server exited with {process.returncode}')
                try:
                    with opener.open(url + '/_stcore/health', timeout=1) as response:
                        if response.read() == b'ok':
                            break
                except OSError:
                    time.sleep(.25)
            else:
                raise TimeoutError('The extracted application did not become ready')
            subprocess.run([str(python), '-c', 'import asyncio,sys; from tools.verify_release import frozen_session; '
                            'print(asyncio.run(frozen_session(int(sys.argv[1]))))', str(port)], cwd=app, check=True)
            if webkit:
                verify_ipad(url, subject)
            assert not list((app / 'chapters').rglob('*.tex'))
        finally:
            process.terminate()
            process.wait(timeout=30)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--webkit', action='store_true', help='Exercise portrait and landscape iPad touch navigation')
    args = parser.parse_args()
    smoke(args.archive, args.webkit)
