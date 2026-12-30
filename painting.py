"""Opt-in link to 聊天生图. The chat plugin owns targeting and QQ delivery."""

from __future__ import annotations

import asyncio
import time

from astrbot.api.event import MessageChain
from astrbot.api.message_components import Face, Image, Plain, Reply
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
    AiocqhttpMessageEvent,
)

from .core import portraits
from .core.models import Attached, Seen
from .core.people import clean_name
from .core.pictures import image_key
from .core.reply import QUOTE_PATTERN, SPLIT, take_apart, with_pictures
from .qq import inline_faces

PLUGIN = "astrbot_plugin_chat_painter"


class Paintings:
    def __init__(self, room, current_run):
        self.room = room
        self.current = current_run

    def prepare(self, run, attached):
        """Offer selected messages, never the ambient pictures from another user."""
        studio = self.room._star(PLUGIN)
        if not studio or not hasattr(studio, "related") or run.woken:
            return attached
        candidates = []
        targets = [
            t
            for t in run.targets
            if not t.recalled and t.mid and not t.hidden and not t.is_self
        ]
        for t in targets:
            if not studio.permitted(run.chat, t.uid):
                continue
            row = self.room.store.by_no(run.chat, t.no)
            if not row or row.recalled:
                continue
            refs, warning = [], ""
            quoted = (
                self.room.store.by_mid(run.chat, t.reply_to) if t.reply_to else None
            )
            if quoted and (
                quoted.recalled
                or quoted.hidden
                or quoted.id <= self.room.start_of(run.chat)
            ):
                warning = "不能使用撤回、隐藏或已清空的图片。"
            elif not row.images() and (not t.reply_to or (quoted and quoted.is_self)):
                refs, warning = studio.related(
                    run.chat, row.uid, row.text(), row.reply_to
                )
                if refs:
                    source = self.room.store.by_mid(run.chat, refs[0]["mid"])
                    if (
                        not source
                        or source.recalled
                        or source.id <= self.room.start_of(run.chat)
                    ):
                        refs, warning = [], "先前图片不可用，请重新发图。"
                    elif (
                        len(targets) == 1
                        and self.room.settings.photos >= len(refs)
                        and self.room._can_see(run.chat)
                    ):
                        originals = source.images()
                        attached = []
                        for ref in refs:
                            i = ref["slot"]
                            key = (
                                originals[i - 1].get("key", "")
                                if i <= len(originals)
                                else ""
                            )
                            attached.append(
                                Attached(
                                    Seen(source.no, i, key), files=[str(ref["visual"])]
                                )
                            )
                    else:
                        refs, warning = (
                            [],
                            "没有独立的图片上下文，请单独引用一张图再操作。",
                        )
            if not refs and not warning:
                source = row if row.images() else quoted
                if source and source.uid == row.uid and not source.has("forward"):
                    for i, part in enumerate(source.images(), 1):
                        key = part.get("key")
                        if (
                            key
                            and not part.get("sticker")
                            and any(
                                a.picture.number == source.no
                                and a.picture.key == key
                                and not a.aside
                                for a in attached
                            )
                        ):
                            path = self.room.captioner.files.original(key)
                            if path:
                                refs.append(
                                    {
                                        "slot": i,
                                        "source": "qq-" + key,
                                        "mid": source.mid,
                                        "original": path,
                                    }
                                )
            # A newly attached photo can accompany a reply to an earlier work.
            # Keep both originals bound to this author and this exact QQ quote.
            if (
                not warning
                and refs
                and row.images()
                and quoted
                and quoted.is_self
                and len(targets) == 1
                and getattr(studio, "mixed_originals", False)
            ):
                previous, warning = studio.related(
                    run.chat, row.uid, row.text(), row.reply_to
                )
                if previous and not warning:
                    current = [
                        a
                        for a in attached
                        if a.picture.number == row.no and not a.aside
                    ]
                    if len(current) + len(previous) > self.room.settings.photos:
                        warning = "本轮看不全这些图片，请先明确要用哪张作品。"
                    else:
                        attached = []
                        originals = quoted.images()
                        for old in previous:
                            i = old["slot"]
                            key = (
                                originals[i - 1].get("key", "")
                                if i <= len(originals)
                                else ""
                            )
                            attached.append(
                                Attached(
                                    Seen(quoted.no, i, key), files=[str(old["visual"])]
                                )
                            )
                        attached.extend(current)
                        refs = [
                            dict(ref, slot=n, label=f"{kind}第{ref['slot']}张")
                            for n, (kind, ref) in enumerate(
                                [("引用作品", old) for old in previous]
                                + [("新照片", photo) for photo in refs],
                                1,
                            )
                        ]
            if warning and len(targets) == 1:
                attached = [one for one in attached if not one.aside]
            candidates.append(
                {
                    "chat": run.chat,
                    "uid": row.uid,
                    "mid": row.mid,
                    "number": row.no,
                    "request": row.text(),
                    "decision": run.decision.log,
                    "linked": True,
                    "refs": refs,
                    "warning": warning,
                }
            )
        if candidates:
            run.data["painting_candidates"] = candidates
        return attached

    def avatar_hint(self, target):
        row = self.room.store.by_mid(target["chat"], target["mid"])
        if not row or row.uid != target["uid"]:
            return ""
        me = self.room.store.get_meta(f"me:{row.chat}")
        ats = portraits.mentions(row, me)
        if not ats:
            return ""
        return "、".join(
            f"@{i}={clean_name(label)[:24] if label else '第' + str(i) + '位'}"
            for i, (_, label) in enumerate(ats[:12], 1)
        )

    def avatar_allowed(self, uid):
        return not self.room.closing and uid not in self.room.settings.ignore

    async def avatar_references(self, target, people):
        """Resolve only one selected request. No look tool, history dump or arbitrary URL."""
        if not self.valid(target) or not 1 <= len(people) <= 3:
            raise ValueError("原消息或头像选择已失效。")
        chat = target["chat"]
        row = self.room.store.by_mid(chat, target["mid"])
        me = self.room.store.get_meta(f"me:{chat}")
        chosen = portraits.resolve(
            self.room.store,
            row,
            people,
            self.room.settings_of(chat).bot,
            self.room.settings.ignore,
        )

        async def fetch(uid, name):
            if uid not in (row.uid, me):
                platform, kind, group = chat.split(":", 2)
                if kind != "GroupMessage":
                    raise ValueError("群友头像只在本群可用。")
                bot = self.room.context.get_platform_inst(platform).get_client()
                info = await asyncio.wait_for(
                    bot.call_action(
                        "get_group_member_info",
                        group_id=int(group),
                        user_id=int(uid),
                    ),
                    5,
                )
                if (
                    not info
                    or str(info.get("user_id", "")) != uid
                    or str(info.get("group_id", group)) != group
                ):
                    raise ValueError("无法确认群成员。")
                name = (
                    clean_name(str(info.get("card") or info.get("nickname") or ""))
                    or name
                )
            data = await self.room.qq_pictures.portrait(uid)
            return {"avatar": name[:60], "avatar_uid": uid, "data": data}

        try:
            return await asyncio.gather(*(fetch(uid, name) for uid, name in chosen))
        except Exception as exc:
            raise ValueError(
                "没能确认群成员或取到全部头像，请让对方直接发图。"
            ) from exc

    def valid(self, job):
        chat = job["chat"]
        if (
            self.room.closing
            or not self.room.in_scope(chat)
            or self.room.muted_until(chat) > time.time()
        ):
            return False
        row = self.room.store.by_mid(chat, job["mid"])
        if (
            not row
            or row.recalled
            or row.hidden
            or row.uid != job["uid"]
            or row.no != job["number"]
            or row.uid in self.room.settings.ignore
            or row.id <= self.room.start_of(chat)
        ):
            return False
        for parent in job.get("parents", []):
            row = self.room.store.by_mid(chat, parent["mid"])
            if (
                not row
                or row.recalled
                or row.hidden
                or row.id <= self.room.start_of(chat)
            ):
                return False
        return True

    def progress(self, job, label):
        if not job["decision"] or self.room.closing:
            return
        info = {
            "id": job["id"],
            "number": job["number"],
            "mode": job["mode"],
            "state": label,
            "count": len(job["files"]),
            "order": job["order"],
            "seen": job["seen"],
            "error": job["error"],
            "text": job["text"],
            "parents": [
                f"{p['avatar']}的头像" if p.get("avatar") else p.get("label", p["slot"])
                for p in job["parents"]
            ],
        }
        status = {
            "sent": "sent",
            "partial": "sent",
            "failed": "error",
            "uncertain": "uncertain",
            "cancelled": "stopped",
            "review_failed": "review_failed",
            "undelivered": "undelivered",
        }
        result = {}
        if job["receipt"]:
            msg = self.room.store.by_mid(job["chat"], job["receipt"])
            if msg:
                result = {
                    "output": self.room._view(job["chat"]).log.body(msg),
                    "stats": {
                        "sent": [msg.no],
                        "wait": round(time.time() - job["created"], 1),
                    },
                }
        self.room.store.update_decision(
            job["decision"],
            state=status.get(job["state"], "painting"),
            detail={"painting": info},
            **result,
        )

    async def deliver(self, job, images, allowed, notice=""):
        """Use a fresh send context so that a delayed image never inherits a later reply."""
        chat = job["chat"]
        platform, kind, dest = chat.split(":", 2)
        bot = self.room.context.get_platform_inst(platform).get_client()
        run = self.room._errand(chat)
        run.targets = [self.room.store.by_mid(chat, job["mid"])]
        text = notice or self.room._parse(run, job["text"]).text
        text = QUOTE_PATTERN.sub("", text).replace(SPLIT, "\n")
        text = with_pictures(text, range(1, len(images) + 1))
        group = kind == "GroupMessage"
        parts = [Reply(id=job["mid"])] if group else []
        order = []
        captions = {}
        for what, value in take_apart(text):
            if what == "picture":
                ix = int(value) - 1
                entry = job["files"][ix]
                parts.append(Image.fromBytes(images[ix]))
                order.append(entry["index"])
                note = entry.get("caption") or "可引用这条消息查看原图"
                captions[image_key(images[ix])] = f"我画的第{len(order)}张，{note}"
            elif what == "face":
                parts.append(Face(id=int(value)))
            elif what == "text":
                parts.append(Plain(value))
        if len(order) != len(images):
            raise ValueError("Missing image in reply")
        payload = await AiocqhttpMessageEvent._parse_onebot_json(
            MessageChain(inline_faces(parts))
        )
        if not self.valid(job) or not allowed():
            return None
        run.data["painting_captions"] = captions
        token = self.current.set(run)
        try:
            args = {"group_id" if group else "user_id": int(dest)}
            ack = await bot.call_action(
                "send_group_msg" if group else "send_private_msg",
                message=payload,
                **args,
            )
            return str((ack or {}).get("message_id") or ""), order
        finally:
            self.current.reset(token)
