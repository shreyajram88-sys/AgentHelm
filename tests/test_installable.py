"""AgentHelm can be installed on phones and computers, and keeps nothing private on them."""

import re
import struct

import pytest
from fastapi.testclient import TestClient

from api.routes.demo import WEB
from app.config import Settings
from app.main import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(_env_file=None, workspace_dir=str(tmp_path)))
    yield TestClient(app)
    app.state.desk.close()
    app.state.accounts.close()


def test_the_manifest_describes_an_app_that_opens_on_its_own(client):
    reply = client.get("/manifest.webmanifest")
    assert reply.headers["content-type"].startswith("application/manifest+json")
    manifest = reply.json()
    assert (manifest["name"], manifest["short_name"]) == ("AgentHelm", "AgentHelm")
    assert (manifest["id"], manifest["start_url"], manifest["scope"]) == ("/app", "/app", "/")
    assert manifest["display"] == "standalone"


def test_every_icon_exists_in_the_size_it_claims(client):
    icons = client.get("/manifest.webmanifest").json()["icons"]
    for purpose in ("any", "maskable"):
        assert {i["sizes"] for i in icons if i["purpose"] == purpose} == {"192x192", "512x512"}
    for icon in icons:
        image = client.get(icon["src"])
        assert image.headers["content-type"] == icon["type"] == "image/png"
        assert "{}x{}".format(*struct.unpack(">II", image.content[16:24])) == icon["sizes"]


@pytest.mark.parametrize("path", ["/login", "/app"])
def test_the_app_pages_offer_the_install(client, path):
    if path == "/app":
        client.post(
            "/api/sign-up", json={"email": "ada@example.com", "password": "only for these tests"}
        )
    page = client.get(path).text
    assert '<link rel="manifest" href="/manifest.webmanifest">' in page
    assert '<script src="/static/install.js" defer></script>' in page
    icon = re.search(r'<link rel="apple-touch-icon" href="([^"]+)">', page)[1]
    assert client.get(icon).status_code == 200


def test_the_worker_covers_the_whole_site_and_is_never_kept_old(client):
    reply = client.get("/sw.js")
    assert reply.headers["content-type"].startswith("text/javascript")
    assert reply.headers["cache-control"] == "no-cache"


def test_only_public_files_are_kept_on_the_device(client):
    worker = client.get("/sw.js").text
    kept = re.findall(r'"(/[^"]*)"', re.search(r"const KEPT = \[(.*?)\];", worker, re.S)[1])
    assert "/offline" in kept
    for path in kept:
        assert path == "/offline" or path.startswith("/static/")
        assert client.get(path).status_code == 200, path  # One missing file stops the install.
    # The only way anything is stored is that list.
    assert ".put(" not in worker and ".add(" not in worker and worker.count(".addAll(") == 1


def test_the_offline_page_needs_nothing_that_is_not_kept(client):
    worker = client.get("/sw.js").text
    page = client.get("/offline")
    assert "You are offline" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    for path in re.findall(r'(?:src|href)="(/static/[^"]+)"', page.text):
        assert f'"{path}"' in worker


def test_the_demo_only_server_has_no_app_to_install():
    client = TestClient(create_app(Settings(_env_file=None, page_only=True)))
    assert client.get("/manifest.webmanifest").status_code == 404
    assert "manifest" not in (WEB / "index.html").read_text(encoding="utf-8")


def test_the_walkthrough_linked_in_the_readme_plays_from_the_site(client):
    """GitHub cannot play a video this large, so the public site does."""
    readme = (WEB.parent / "README.md").read_text(encoding="utf-8")
    links = set(re.findall(r"https://agenthelm\.onrender\.com(/[\w/.-]+\.mp4)", readme))
    assert links == {"/static/walkthrough.mp4"}
    part = client.get(links.pop(), headers={"Range": "bytes=0-99"})
    assert part.status_code == 206  # Lets a player skip ahead.
    assert part.headers["content-type"] == "video/mp4"
    assert part.content[4:8] == b"ftyp"
