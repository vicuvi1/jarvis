"""Files dropped on the window: which ones Jarvis takes, and that only those become readable."""
import pytest
from PIL import Image

from tests.test_first_plugins import jarvis  # noqa: F401


@pytest.fixture
def files(jarvis):  # noqa: F811
    return jarvis.manager.plugins["files"].plugin


async def test_a_dropped_file_can_be_read_until_it_is_taken_away(files, tmp_path):
    letter, other = tmp_path / "letter.txt", tmp_path / "other.txt"
    letter.write_text("Pay 40 euro by Friday.")
    other.write_text("secret")
    assert (await files.read({"path": str(letter)})).is_error
    assert files.give(str(letter)) is None
    result = await files.read({"path": str(letter)})
    assert "40 euro" in result.content and result.untrusted
    assert (await files.read({"path": str(other)})).is_error
    assert str(letter.resolve()) in files.prompt_context()
    files.take_back(files.given_files()[0]["path"])
    assert files.prompt_context() == "" and (await files.read({"path": str(letter)})).is_error


async def test_what_jarvis_does_not_take(files, tmp_path):
    program = tmp_path / "setup.exe"
    program.write_bytes(b"MZ")
    assert "Not .exe files" in files.give(str(program))
    assert "folder" in files.give(str(tmp_path))
    assert "can't find" in files.give(str(tmp_path / "gone.pdf"))
    assert files.given_files() == []


async def test_claude_looks_at_a_dropped_picture(files, tmp_path):
    photo, broken = tmp_path / "photo.png", tmp_path / "broken.png"
    Image.new("RGBA", (3000, 100), "red").save(photo)
    broken.write_bytes(b"not a picture")
    for path in (photo, broken):
        assert files.give(str(path)) is None
    assert files.given_files()[0]["picture"]
    result = await files.look({"path": str(photo)})
    assert result.image.startswith(b"\xff\xd8")
    assert (await files.look({"path": str(broken)})).is_error


async def test_the_newest_five_count_and_the_last_one_is_this_file(files, tmp_path):
    for number in [*range(7), 4]:
        path = tmp_path / f"{number}.txt"
        path.write_text("x")
        files.give(str(path))
    assert [file["name"] for file in files.given_files()] == ["2.txt", "3.txt", "5.txt", "6.txt", "4.txt"]
