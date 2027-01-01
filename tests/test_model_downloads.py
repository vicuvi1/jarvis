"""A voice model whose download broke off is fetched again, never taken for the whole file."""
import pytest

from voice import speech


def test_a_download_that_breaks_off_leaves_nothing_that_looks_like_the_model(monkeypatch, tmp_path):
    def breaks_off(_url, path):
        path.write_bytes(b"half")
        raise ConnectionError("gone")

    model = tmp_path / "kokoro.onnx"
    monkeypatch.setattr("pipecat.services.kokoro.tts._download_file", breaks_off)
    with pytest.raises(ConnectionError):
        speech._download_whole("https://example.invalid/kokoro.onnx", model)
    assert not model.exists()

    monkeypatch.setattr("pipecat.services.kokoro.tts._download_file", lambda _url, path: path.write_bytes(b"whole"))
    speech._download_whole("https://example.invalid/kokoro.onnx", model)
    assert model.read_bytes() == b"whole" and list(tmp_path.iterdir()) == [model]
