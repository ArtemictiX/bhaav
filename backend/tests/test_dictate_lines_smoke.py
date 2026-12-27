import wave

import pytest

from app.sarvam import dictate
from app.schemas import DictateItemsResponse
from scripts import smoke_test


def recording(path, frames=16000):
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(b"\x01\x00" * frames)


def test_priced_clip_needs_consent_and_valid_duration(tmp_path, monkeypatch):
    monkeypatch.setattr(dictate, "dictate_line_items", lambda *a, **kw: pytest.fail("unexpected provider work"))
    path = tmp_path / "clip.wav"
    recording(path)
    with pytest.raises(SystemExit) as error:
        smoke_test.check_priced_lines(path, False)
    assert error.value.code == 2
    for frames in (0, 400001):
        recording(path, frames)
        with pytest.raises(SystemExit) as error:
            smoke_test.check_priced_lines(path, True)
        assert error.value.code == 2


@pytest.mark.parametrize("text,source,ok", [
    ("Wiring 1700 and visit fee 300", "live", True),
    ("Wiring 1700 and visit fee 300", "fixture", False),
    ("Wiring 300 and visit fee 1700", "live", False),
    ("Wiring 1700 and labour 300", "live", False),
    ("A verdict without prices", "live", False),
])
def test_priced_clip_is_private_and_strict(tmp_path, monkeypatch, capsys, text, source, ok):
    path = tmp_path / "personal.wav"
    recording(path)
    with path.open("ab") as file:
        file.write(b"private metadata")

    def fake(data, name, mime, lang):
        assert b"private metadata" not in data
        assert (name, mime, lang) == ("items.wav", "audio/wav", "en-IN")
        return DictateItemsResponse(transcript=text, cleaned_text=text, source=source,
                                    items=dictate.parse_dictated_lines(text))

    monkeypatch.setattr(dictate, "dictate_line_items", fake)
    monkeypatch.setattr(smoke_test, "_save_raw", lambda *a: pytest.fail("saved private data"))
    if ok:
        smoke_test.check_priced_lines(path, True)
    else:
        with pytest.raises(SystemExit) as failure:
            smoke_test.check_priced_lines(path, True)
        assert failure.value.code == 1
    assert text not in capsys.readouterr().out
