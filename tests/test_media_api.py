"""The media files of src/furry_agent/media_api.py: the video tab's, by name, with Range; and uploaded audio."""

import httpx
import pytest

from furry_agent import coder_gate, media_api

NAME = "0123456789abcdef0123456789abcdef.mp4"


@pytest.fixture
def videos(tmp_path):
    (tmp_path / NAME).write_bytes(b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 4)
    (tmp_path / "secret.txt").write_text("no")
    coder_gate.app.state.videos_dir = tmp_path
    yield tmp_path
    del coder_gate.app.state.videos_dir


async def _get(path, headers=None):
    transport = httpx.ASGITransport(app=coder_gate.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://host") as client:
        return await client.get(path, headers=headers or {})


async def test_serves_a_video(videos):
    response = await _get(f"/media/video/{NAME}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert response.content == (videos / NAME).read_bytes()
    assert "content-disposition" not in response.headers


async def test_answers_range_requests(videos):
    response = await _get(f"/media/video/{NAME}", {"Range": "bytes=0-15"})
    assert response.status_code == 206
    assert response.headers["content-range"].startswith("bytes 0-15/")
    assert len(response.content) == 16


async def test_download_asks_the_browser_to_save(videos):
    response = await _get(f"/media/video/{NAME}?download=1")
    assert response.status_code == 200
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment") and "video_" in disposition and ".mp4" in disposition


@pytest.mark.parametrize("name", ["secret.txt", "0123456789ABCDEF0123456789ABCDEF.mp4", "abc.mp4",
                                  "..%2Fsecret.txt", "%2E%2E%2Fsecret.txt", "fedcba9876543210fedcba9876543210.mp4"])
async def test_anything_else_is_not_found(videos, name):
    response = await _get(f"/media/video/{name}")
    assert response.status_code == 404


# --- audio (docs/audio-input-design.md §5.2) ---------------------------------------------------------------------------


@pytest.fixture
def audio(tmp_path):
    folder = tmp_path / "audio"
    coder_gate.app.state.audio_dir = folder
    yield folder
    del coder_gate.app.state.audio_dir


async def _post(name, data, headers=None):
    transport = httpx.ASGITransport(app=coder_gate.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://host") as client:
        return await client.post("/media/audio", params={"name": name}, content=data, headers=headers or {})


async def test_an_upload_is_stored_under_a_name_the_host_picks(audio):
    data = bytes(range(256)) * 9000
    response = await _post("../../会議 メモ.M4A", data)
    body = response.json()
    assert response.status_code == 200 and body["mimeType"] == "audio/mp4" and body["size"] == len(data)
    name = body["url"].removeprefix("/media/audio/")
    assert media_api.AUDIO_NAME.fullmatch(name) and [p.name for p in audio.iterdir()] == [name]
    played = await _get(body["url"], {"Range": "bytes=0-15"})
    assert played.status_code == 206 and played.content == data[:16]
    assert played.headers["content-type"] == "audio/mp4" and played.headers["x-content-type-options"] == "nosniff"
    assert media_api.audio_file(f"http://192.168.0.2:2024{body['url']}", audio) == audio / name


async def test_uploads_that_are_refused_leave_nothing(audio, monkeypatch):
    from dataclasses import replace

    from furry_agent.model_catalog import load_catalog

    catalog = load_catalog()
    small = replace(catalog, audio=replace(catalog.audio, max_mb=0.001))
    monkeypatch.setattr(coder_gate.app.state, "host_catalog", small, raising=False)
    assert (await _post("a.html", b"<script>")).status_code == 415
    assert (await _post("a.wav", b"")).status_code == 400
    assert (await _post("a.wav", b"x" * 2000)).status_code == 413

    async def chunks():  # no content-length: counted while it arrives
        for _ in range(4):
            yield b"x" * 500

    assert (await _post("a.wav", chunks())).status_code == 413
    assert list(audio.iterdir()) == []


@pytest.mark.parametrize("url", ["/media/audio/..%2F..%2F.env", "/media/audio/abc.wav", "file:///etc/passwd", "", None,
                                 "/media/audio/" + "0" * 32 + ".exe", "http://evil/" + "0" * 32 + "/../x.wav"])
def test_only_our_own_names_are_files(tmp_path, url):
    assert media_api.audio_file(url, tmp_path) is None
