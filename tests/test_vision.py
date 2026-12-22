import asyncio
import io

from astrbot_plugin_read_the_room.core.models import Attached, Seen
from astrbot_plugin_read_the_room.core.store import MAX_TRIES, Store
from astrbot_plugin_read_the_room.core.vision import Captioner, clean_caption
from PIL import Image


def png(shade, size=(60, 40)):
    buffer = io.BytesIO()
    Image.new("RGB", size, (shade, 0, 0)).save(buffer, "PNG")
    return buffer.getvalue()


class Model:
    """A vision model that can be out of order."""

    def __init__(self):
        self.broken = False
        self.asked = []

    async def __call__(self, key, path, sticker):
        self.asked.append(key)
        if self.broken:
            raise RuntimeError("out of order")
        return "图片\n一片晚霞"


async def settle(captioner):
    """Wait for the running descriptions and for what they make it catch up on."""
    await asyncio.gather(*captioner.running.values())
    if captioner.catching_up is not None:
        await captioner.catching_up


def test_missed_pictures_are_looked_at_once_it_works_again(tmp_path):
    async def run():
        store, model = Store(":memory:"), Model()
        captioner = Captioner(store, tmp_path, model)
        model.broken = True
        missed = [
            await captioner.add(png(shade), sticker=False, ts=shade)
            for shade in (10, 20, 30)
        ]
        unwanted = await captioner.add(png(99), sticker=False, ts=40, look=False)
        await settle(captioner)
        assert [store.image(key)["status"] for key in missed] == ["failed"] * 3
        model.broken, model.asked = False, []
        captioner.failed_at.clear()
        new = await captioner.add(png(200), sticker=False, ts=50)
        await settle(captioner)
        # The newest first; what nobody wanted described is left alone.
        assert model.asked == [new, *reversed(missed)]
        assert store.image(unwanted)["status"] == "kept"
        assert not store.undescribed()

    asyncio.run(run())


def test_catching_up_stops_when_it_breaks_again_and_gives_up_on_hopeless_ones(tmp_path):
    async def run():
        store, model = Store(":memory:"), Model()
        captioner = Captioner(store, tmp_path, model)
        model.broken = True
        for shade in range(6):
            await captioner.add(png(shade * 20), sticker=False, ts=shade)
        await settle(captioner)
        captioner.failed_at.clear()
        model.asked = []
        await captioner._catch_up()
        assert len(model.asked) == 2
        for _ in range(MAX_TRIES):
            for key in store.undescribed():
                store.caption_failed(key, "still broken")
        assert not store.undescribed()

    asyncio.run(run())


def test_a_failed_second_look_keeps_the_first_description(tmp_path):
    async def run():
        store, model = Store(":memory:"), Model()
        captioner = Captioner(store, tmp_path, model)
        key = await captioner.add(png(10), sticker=False, ts=1)
        await settle(captioner)
        model.broken = True
        await captioner.request(key, force=True)
        row = store.image(key)
        assert row["caption"] == "一片晚霞" and row["status"] == "done"
        assert row["error"] == "out of order"

    asyncio.run(run())


def test_only_one_long_picture_comes_in_several_pieces(tmp_path):
    async def run():
        store = Store(":memory:")
        captioner = Captioner(store, tmp_path, Model())
        keys = [
            await captioner.add(png(shade, (400, 4000)), sticker=False, ts=shade)
            for shade in (10, 20)
        ]
        await settle(captioner)
        long, other = (Attached(Seen(1, 1, key)) for key in keys)
        [alone] = captioner.attach([long])
        assert len(alone.files) == 3 and alone.pieces > 3
        assert [len(one.files) for one in captioner.attach([long, other])] == [1, 1]
        store.db.execute("UPDATE images SET path='gone.jpg' WHERE key=?", (keys[1],))
        assert captioner.attach([other]) == []

    asyncio.run(run())


def test_a_description_copied_with_its_marker_is_unwrapped():
    assert clean_caption("[图片：写着「好」]") == "写着「好」"
    assert clean_caption("【表情包：无语（猫翻白眼）】") == "无语（猫翻白眼）"
    assert clean_caption("「整句都被引着」") == "整句都被引着"
    assert clean_caption("「甲」和「乙」") == "「甲」和「乙」"
