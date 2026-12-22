import io
import os
import zipfile

from astrbot_plugin_read_the_room.core.face_pictures import unpack_face
from astrbot_plugin_read_the_room.core.pictures import PictureFiles, make_preview
from PIL import Image


def gif(frames=8, size=(300, 200)):
    images = [Image.new("RGB", size, (i * 5 % 250, 0, 0)) for i in range(frames)]
    buffer = io.BytesIO()
    images[0].save(
        buffer, "GIF", save_all=True, append_images=images[1:], duration=50, loop=0
    )
    return buffer.getvalue()


def test_the_page_gets_the_original_and_models_the_shrunk_one(tmp_path):
    files, data = PictureFiles(tmp_path), gif()
    shrunk = files.keep("k", data, None)
    assert files.original("k").read_bytes() == data
    with Image.open(shrunk) as image:
        assert image.format == "JPEG" and getattr(image, "n_frames", 1) == 1
    assert files.size("k", str(shrunk)) == (300, 200)

    # From before originals were kept: the page shows one frame of the strip,
    # until the same picture is sent again.
    files.original("k").unlink()
    files.sizes.clear()
    width, height = files.size("k", str(shrunk))
    assert abs(width / height - 1.5) < 0.05
    with Image.open(io.BytesIO(files.preview("k", str(shrunk), True))) as image:
        assert getattr(image, "n_frames", 1) == 1
    files.keep("k", data, shrunk)
    with Image.open(io.BytesIO(files.preview("k", str(shrunk), True))) as image:
        assert image.n_frames > 1


def test_long_animations_keep_their_speed_in_the_preview(tmp_path):
    path = tmp_path / "long.gif"
    path.write_bytes(gif(frames=100))
    total = 0
    with Image.open(io.BytesIO(make_preview(path, 120))) as image:
        assert image.size == (120, 80) and image.n_frames <= 40
        for index in range(image.n_frames):
            image.seek(index)
            image.load()
            total += image.info["duration"]
    assert total == 100 * 50


def test_when_space_runs_out_the_models_lose_their_pictures_last(tmp_path):
    files = PictureFiles(tmp_path)
    for age, key in enumerate(("new", "old")):
        shrunk = files.keep(key, gif(frames=20 + age), None)
        files.preview(key, str(shrunk), True)
        for path in (shrunk, files.original(key), tmp_path / f"previews/{key}.webp"):
            os.utime(path, (1000 - age, 1000 - age))
    needed = sum(path.stat().st_size for path in tmp_path.glob("*.jpg"))
    newest = files.original("new").stat().st_size
    files.trim(needed + newest + files.previews.joinpath("new.webp").stat().st_size)
    assert files.original("old") is None and files.original("new") is not None
    files.trim(needed)
    assert len(list(tmp_path.glob("*.jpg"))) == 2 and files.original("new") is None


def test_a_face_comes_out_of_its_archive_small_and_see_through():
    drawn, archive = io.BytesIO(), io.BytesIO()
    Image.new("RGBA", (128, 128), (255, 200, 0, 0)).save(drawn, "PNG")
    with zipfile.ZipFile(archive, "w") as files:
        # Some archives hold a second picture for lists.
        files.writestr("5/png/5_0.png", b"not this one")
        files.writestr("5/png/5.png", drawn.getvalue())
    face = unpack_face("5_base_1712825561", archive.getvalue())
    with Image.open(io.BytesIO(face)) as image:
        assert image.format == "WEBP" and image.size == (84, 84)
        assert image.convert("RGBA").getpixel((40, 40))[3] == 0
