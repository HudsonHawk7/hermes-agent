"""A failed attempt must not leave a full-size .part holding none of the work (t_ee200b0e)."""
from __future__ import annotations

import hashlib
import shutil
import types

import pytest

from pm import downloader
from pm.downloader import Download, DownloadError, Source
from tests.pm._range_server import RangeHandler, dl_server as dl_server, url  # noqa: PLC0414 -- pytest fixture re-export


def test_preallocation_refuses_a_volume_that_cannot_hold_the_file(tmp_path, dl_server, monkeypatch):
    payload = bytes(range(256)) * (3 << 12)
    RangeHandler.payloads["/model.gguf"] = payload
    destination = tmp_path / "model.gguf"
    partials = tmp_path / "partials"
    download = Download([Source(url(dl_server, "/model.gguf"), destination)], connections=1, partials_dir=partials)
    real = shutil.disk_usage

    def starved(path):
        measured = real(path)
        return types.SimpleNamespace(total=measured.total, used=measured.total - 1024, free=1024)

    monkeypatch.setattr(downloader.shutil, "disk_usage", starved)

    with pytest.raises(DownloadError, match="not enough free space"):
        download.run()

    assert not destination.exists()
    assert not list(partials.glob("*.part")), "refused before preallocation, so nothing was reserved"
    assert not list(partials.glob("*.ranges"))


def test_failure_before_the_first_saved_range_leaves_no_partial(tmp_path, dl_server, monkeypatch):
    payload = bytes(range(256)) * (8 << 10)
    RangeHandler.payloads["/model.gguf"] = payload
    RangeHandler.abort_after = 0  # the probe answers; every range request dies before a byte
    partials = tmp_path / "partials"
    destination = tmp_path / "model.gguf"
    with_saved_ranges = hashlib.sha256(payload).hexdigest()
    download = Download(
        [Source(url(dl_server, "/model.gguf"), destination, with_saved_ranges)],
        connections=1, partials_dir=partials,
    )
    monkeypatch.setattr(download, "_wait_retry", lambda _: None)

    with pytest.raises(Exception):
        download.run()

    assert not destination.exists()
    assert not list(partials.glob("*.part")), "a reservation with no saved range must not outlive the attempt"
    assert not list(partials.glob("*.ranges"))


def test_a_download_clears_an_abandoned_partial_on_its_way_in(tmp_path, dl_server):
    payload = bytes(range(256)) * (4 << 10)
    RangeHandler.payloads["/model.gguf"] = payload
    destination = tmp_path / "model.gguf"
    partials = tmp_path / "partials"
    partials.mkdir()
    stale = hashlib.sha256(b"https://huggingface.co/abandoned/resolve/main/x.gguf").hexdigest()
    with (partials / f"{stale}.part").open("wb") as stream:
        stream.truncate(8 << 20)  # the shape of the leftover: size reserved, no ranges
    (partials / f"{stale}.ranges").write_text('{"total": 8388608, "ranges": []}', encoding="utf-8")

    Download([Source(url(dl_server, "/model.gguf"), destination)], connections=1, partials_dir=partials).run()

    assert destination.read_bytes() == payload
    assert not (partials / f"{stale}.part").exists()
    assert not (partials / f"{stale}.ranges").exists()


def test_a_failure_after_saved_ranges_keeps_the_partial(tmp_path, dl_server, monkeypatch):
    payload = bytes(range(256)) * (8 << 10)
    RangeHandler.payloads["/model.gguf"] = payload
    RangeHandler.chunk = 4096
    RangeHandler.abort_after = 4096  # one chunk lands, the rest of the stream dies
    RangeHandler.slow_per_chunk = 0.05
    partials = tmp_path / "partials"
    destination = tmp_path / "model.gguf"
    download = Download(
        [Source(url(dl_server, "/model.gguf"), destination, hashlib.sha256(payload).hexdigest())],
        connections=1, partials_dir=partials,
    )
    monkeypatch.setattr(download, "_wait_retry", lambda _: None)
    monkeypatch.setattr(downloader, "_CHECKPOINT_SECONDS", 0.0)

    with pytest.raises(Exception):
        download.run()

    saved = list(partials.glob("*.ranges"))
    assert list(partials.glob("*.part")), "real saved bytes are resumable work; keep them"
    assert saved, "and keep the sidecar that says which bytes"
    assert '"ranges": [[0, ' in saved[0].read_text(encoding="utf-8")
