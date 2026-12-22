"""Run inside the HACS action image. Read-only GitHub and loopback archive tests."""
import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace as Record
from unittest.mock import patch
from zipfile import ZipFile

from aiohttp import ClientSession, web
from custom_components.hacs.base import HacsBase
from custom_components.hacs.repositories.base import HacsRepository


class Client:
    async_download_file = HacsBase.async_download_file
    async_save_file = HacsBase.async_save_file
    log = logging.getLogger("download")
    hass = Record(async_add_executor_job=asyncio.to_thread)


async def download(client, ref):
    folder = Path("/tmp") / ref
    repo = Record(hacs=client, ref=ref, data=Record(full_name="mariobrosch/balans-energie-ha"),
                  repository_manifest=Record(filename="source.zip"), logger=client.log, string=ref,
                  content=Record(path=Record(remote="custom_components/balans_energie", local=folder)))
    await HacsRepository.download_repository_zip(repo)
    print(ref, json.loads((folder/"manifest.json").read_text())["version"], flush=True)
    return folder


async def main():
    async def serve(request):
        return web.FileResponse("/candidate.zip")
    app = web.Application()
    app.router.add_get("/candidate.zip", serve)
    runner = web.AppRunner(app)
    await runner.setup()
    async with ClientSession() as session:
        await web.TCPSite(runner,"127.0.0.1",8124).start()
        client = Client()
        client.session = session
        with patch("custom_components.hacs.repositories.base.github_archive",
                   return_value="http://127.0.0.1:8124/candidate.zip"):
            folder = await download(client, "candidate")
        with ZipFile("/candidate.zip") as archive:
            prefix = "candidate/custom_components/balans_energie/"
            expected = {p[len(prefix):]:archive.read(p) for p in archive.namelist()
                        if p.startswith(prefix) and not p.endswith("/")}
            assert expected and expected == {str(p.relative_to(folder)):p.read_bytes()
                                            for p in folder.rglob("*") if p.is_file()}
            print(len(expected), "files verified", flush=True)
        await download(client, "main")
    await runner.cleanup()


asyncio.run(main())
