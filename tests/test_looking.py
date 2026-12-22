import io

from astrbot_plugin_read_the_room.core.context import known_people
from astrbot_plugin_read_the_room.core.looking import find_face, look_at
from astrbot_plugin_read_the_room.core.models import Seen
from astrbot_plugin_read_the_room.core.pictures import PictureFiles
from PIL import Image

from .helpers import CHAT, HUA, LI, WANG, chat_with, message


def png(width=300, height=200, shade=0):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (shade, 90, 40)).save(buffer, "PNG")
    return buffer.getvalue()


def shared(folder, *pictures, **fields):
    """A chat whose only message has some pictures, and their files."""
    files = PictureFiles(folder)
    parts = [{"t": "image", "key": f"k{n}"} for n in range(1, len(pictures) + 1)]
    store = chat_with(message(WANG, parts=parts, **fields))
    for part, data in zip(parts, pictures, strict=True):
        key = part["key"]
        path = files.keep(key, data, None)
        store.see_image(key, sticker=False, path=str(path), ts=0)
        store.set_caption(key, f"说明{key}")
    return store, files


def test_a_picture_is_found_by_the_number_of_its_message(tmp_path):
    store, files = shared(tmp_path, png())
    answer = look_at(store, files, CHAT, 1)
    assert len(answer.views) == 1 and answer.seen == [Seen(1, 1, "k1")]
    # What was written about it before would only be read into it again.
    assert "说明k1" not in answer.text and "[改说明#" in answer.text


def test_with_many_pictures_the_model_has_to_choose(tmp_path):
    store, files = shared(tmp_path, *(png(shade=n * 40) for n in range(5)))
    choices = look_at(store, files, CHAT, 1)
    assert not choices.views and "5. 说明k5" in choices.text
    chosen = look_at(store, files, CHAT, 1, which=4)
    assert len(chosen.views) == 1 and chosen.seen == [Seen(1, 4, "k4")]
    assert "只有 5 张" in look_at(store, files, CHAT, 1, which=6).text


def test_what_cannot_be_shown_gets_a_reason(tmp_path):
    store, files = shared(tmp_path, png(), mid="gone")
    store.add(message(LI, "这图绝了", reply_to="gone"))
    store.add(message(HUA, parts=[{"t": "image", "key": "k1"}], hidden=True))
    assert "它引用的 #1 里有" in look_at(store, files, CHAT, 2).text
    assert "没有 #3" in look_at(store, files, CHAT, 3).text
    assert "没有 #99" in look_at(store, files, CHAT, 99).text
    store.recall(CHAT, "gone")
    assert "撤回了" in look_at(store, files, CHAT, 1).text
    # Nor through the message that quotes it.
    store.db.execute("DELETE FROM images")
    assert not look_at(store, files, CHAT, 1).views


def test_a_picture_whose_file_is_gone_leaves_its_description(tmp_path):
    store, files = shared(tmp_path, png())
    for path in tmp_path.rglob("k1*"):
        path.unlink()
    answer = look_at(store, files, CHAT, 1)
    assert not answer.views and not answer.seen and "说明k1" in answer.text


def test_an_avatar_belongs_to_exactly_one_person():
    store = chat_with(message(WANG, "在"), message(LI, "在"))
    store.update_member(CHAT, LI, call="阿屿")
    store.set_meta(f"me:{CHAT}", "10086")
    assert find_face(store, CHAT, "@阿屿", "云朵") == (LI, "阿屿")
    assert find_face(store, CHAT, WANG, "云朵") == (WANG, "青柠")
    assert find_face(store, CHAT, "你自己", "云朵")[0] == "10086"
    uid, why = find_face(store, CHAT, "没来过的人", "云朵")
    assert not uid and "没有找到" in why


def test_a_private_chat_knows_what_groups_remember_about_that_person_only():
    private = f"qq:FriendMessage:{WANG}"
    store = chat_with(message(WANG, "在"), message(LI, "在"))
    store.update_member(CHAT, WANG, call="阿柠", facts=[{"text": "会吹口琴"}])
    store.update_member(CHAT, LI, facts=[{"text": "怕高"}])
    store.add(message(WANG, "悄悄话", chat=private))
    store.update_member(private, WANG, facts=[{"text": "在准备惊喜"}])
    store.add(message(WANG, "在", chat="other:GroupMessage:1"))
    store.update_member("other:GroupMessage:1", WANG, facts=[{"text": "同号的别人"}])

    [member] = known_people(store, private)
    assert member["call"] == "阿柠"
    assert [fact["text"] for fact in member["facts"]] == ["在准备惊喜", "会吹口琴"]
    in_group = {f["text"] for m in known_people(store, CHAT) for f in m["facts"]}
    assert in_group == {"会吹口琴", "怕高"}
