import io
import os
import zipfile

from astrbot_plugin_read_the_room.core.face_pictures import unpack_face
from astrbot_plugin_read_the_room.core.pictures import (
    SIDE,
    PictureFiles,
    cut_long,
    look_closely,
    make_preview,
)
from PIL import Image


def gif(frames=8, size=(300, 200)):
    images = [Image.new("RGB", size, (i * 5 % 250, 0, 0)) for i in range(frames)]
    buffer = io.BytesIO()
    images[0].save(
        buffer, "GIF", save_all=True, append_images=images[1:], duration=50, loop=0
    )
    return buffer.getvalue()


def picture(width, height):
    """A picture whose colour tells how far down, and how far right, a spot is."""
    small = Image.new("RGB", (16, 256))
    small.putdata([(y, x * 16, 0) for y in range(256) for x in range(16)])
    buffer = io.BytesIO()
    small.resize((width, height)).save(buffer, "PNG")
    return buffer.getvalue()


def seen(view):
    """Size of a view, and where its top left and bottom right corners lie."""
    with Image.open(io.BytesIO(view)) as image:
        spots = (0, 0), (image.width - 1, image.height - 1)
        return image.size, *(image.convert("RGB").getpixel(spot)[:2] for spot in spots)


def test_pieces_of_a_long_picture_cover_it_all_and_overlap():
    for width, height in ((1440, 3200), (1440, 16004), (9000, 1000), (500, 1400)):
        boxes = cut_long(width, height)
        assert boxes[0][:2] == (0, 0) and boxes[-1][2:] == (width, height)
        axis = 1 if height > width else 0
        for before, after in zip(boxes, boxes[1:], strict=False):
            assert before[axis] < after[axis] < before[axis + 2] < after[axis + 2]
        long_sides = [box[axis + 2] - box[axis] for box in boxes]
        assert max(long_sides) <= 1.6 * min(width, height)
        assert max(long_sides) - min(long_sides) <= 2


def test_a_closer_look_shows_long_pictures_piece_by_piece(tmp_path):
    path = tmp_path / "shot.png"
    path.write_bytes(picture(1440, 3200))
    look = look_closely(path)
    assert look.names == ["第 1 段", "第 2 段"] and "2 段" in look.more
    (size, top, middle), (_, _, bottom) = map(seen, look.views)
    assert max(size) == SIDE and top[0] < 3 and 120 < middle[0] < 145
    assert bottom[0] > 250

    path.write_bytes(picture(720, 8002))
    first, last = look_closely(path), look_closely(path, 7)
    assert len(first.views) == 3 and "part 填成 4" in first.more
    assert last.names == ["第 7 段", "第 8 段"] and "后面还有" not in last.more
    # Asked for more than there is.
    assert look_closely(path, 99).names == ["第 8 段"]


def test_a_closer_look_can_zoom_into_large_pictures_only(tmp_path):
    path = tmp_path / "desk.png"
    path.write_bytes(picture(2560, 1440))
    whole = look_closely(path)
    assert whole.names == ["整张"] and "4 右下" in whole.more
    assert seen(whole.views[0])[0] == (1280, 720)
    corner = look_closely(path, 4)
    size, start, end = seen(corner.views[0])
    assert corner.names == ["放大的右下角"] and size == (1280, 720)
    assert 110 < start[0] < 128 and start[1] > 90 and min(end) > 230

    path.write_bytes(picture(800, 600))
    small = look_closely(path, 2)
    assert small.names == ["整张"] and not small.more
    assert seen(small.views[0])[0] == (800, 600)


def test_a_closer_look_never_shows_less_than_the_first(tmp_path):
    files, data = PictureFiles(tmp_path), picture(500, 1800)
    _, count = files.for_models("k", files.keep("k", data, None))
    look = look_closely(files.original("k"))
    assert len(look.views) == count == 3
    assert min(seen(look.views[0])[0]) == 500


def test_a_closer_look_at_something_that_moves_shows_a_few_moments(tmp_path):
    path = tmp_path / "wave.gif"
    path.write_bytes(gif(frames=30, size=(500, 400)))
    look = look_closely(path)
    assert "动图" in look.names[0] and seen(look.views[0])[0] == (1000, 800)


def test_models_get_long_pictures_in_readable_pieces(tmp_path):
    files = PictureFiles(tmp_path)
    shrunk = files.keep("short", picture(3000, 2000), None)
    assert files.for_models("short", shrunk) == ([shrunk], 1)
    with Image.open(shrunk) as image:
        assert image.size == (1280, 853)

    shrunk = files.keep("long", picture(1440, 16004), None)
    shown, count = files.for_models("long", shrunk)
    assert len(shown) == 3 and count == 8
    size, top, _ = seen(shown[0].read_bytes())
    assert max(size) == SIDE and min(size) > 850 and top[0] < 3
    # As readable once the original had to go.
    files.original("long").unlink()
    for path in shown:
        path.unlink()
    again, count = files.for_models("long", shrunk, most=1)
    assert seen(again[0].read_bytes())[0] == size and (len(again), count) == (1, 8)
    # A strip of frames is wide as well, but not meant to be cut.
    moving = files.keep("moving", gif(), None)
    assert files.for_models("moving", moving) == ([moving], 1)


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
    Image.new("RGBA", (200, 200), (255, 200, 0, 0)).save(drawn, "PNG")
    with zipfile.ZipFile(archive, "w") as files:
        # Some archives hold a second picture for lists.
        files.writestr("5/png/5_0.png", b"not this one")
        files.writestr("5/png/5.png", drawn.getvalue())
    face = unpack_face("5_base_1712825561", archive.getvalue())
    with Image.open(io.BytesIO(face)) as image:
        assert image.format == "WEBP" and image.size == (128, 128)
        assert image.convert("RGBA").getpixel((40, 40))[3] == 0
