"""Open a packaged Windows desktop app with a clean bank and compile its sample."""
import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
import websockets

from desktop_maintenance_probe import launch, native_close, park_test_window, wait_for
from desktop_speed_probe import Page, target


async def check_sidebar(page):
    await page.js("document.fonts.ready.then(() => true)")
    measure = """Array.from(document.querySelectorAll(
        '.app-nav .brand img, .app-nav .nav-icon, .collapse-nav span:first-child'
    ), icon => {
        const {x, y, width, height} = icon.getBoundingClientRect();
        return [x, y, width, height, getComputedStyle(icon).fontSize];
    })"""
    original = await page.js(measure)
    assert len(original) > 2
    caption = "document.querySelector('.nav-caption').checkVisibility({visibilityProperty: true})"
    for expanded in ("false", "true"):
        await page.js("document.querySelector('.collapse-nav').click()")
        await page.until(f"""!!document.querySelector('.collapse-nav[aria-expanded="{expanded}"]')""")
        assert await page.js(caption) == (expanded == "true")
        current = await page.js(measure)
        assert current == original, (expanded, original, current)


async def check(executable):
    with TemporaryDirectory(prefix="utopia-desktop-smoke-") as folder:
        root = Path(folder)
        bank = root / "新题库"
        (bank / "chapters").mkdir(parents=True)

        async def open_and_compile(process, port):
            url = await wait_for(process, lambda: target(port), seconds=60)
            async with websockets.connect(url) as socket:
                page = Page(socket)
                await page.until("!!document.querySelector('button[data-page=browse]')", seconds=60)
                park_test_window(process.pid)
                await check_sidebar(page)
                ping = await page.js("window.utopia.call('system.ping')")
                assert Path(ping["library"]).samefile(bank), ping
                sample = await page.js("window.utopia.call('library.demo')")
                document = await page.js("window.utopia.call('workspace.create'," + json.dumps(sample) + ")")
                # Request an edited sample so the prebuilt demo PDF cannot satisfy this check.
                source = document["source"] + "\n% desktop release smoke\n"
                params = json.dumps({"id": document["id"], "source": source})
                task = await page.js("window.utopia.call('workspace.compile'," + params + ")")
                request = "window.utopia.call('task.get'," + json.dumps({"id": task["taskId"]}) + ")"
                async with asyncio.timeout(150):
                    while True:
                        state = await page.js(request)
                        if state["status"] in ("succeeded", "failed", "cancelled"):
                            break
                        await asyncio.sleep(.25)
                assert state["status"] == "succeeded", state
                pdf = Path(state["result"]["previewPath"])
                assert pdf.resolve() != Path(sample["previewPath"]).resolve()
                with pymupdf.open(pdf) as rendered:
                    assert len(rendered) > 0 and any(page.get_text().strip() for page in rendered)
                print(f"Opened {sample['title']} and compiled {pdf.stat().st_size} PDF bytes.", flush=True)
                await wait_for(process, lambda: native_close(process.pid))

        await launch(executable, False, root, bank, open_and_compile, shutdown_timeout=60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    asyncio.run(check(parser.parse_args().executable.resolve(strict=True)))
