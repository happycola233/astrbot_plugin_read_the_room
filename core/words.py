"""Which words a chat is about, taken from what its members type."""

from __future__ import annotations

import math
import re
import time
import warnings
from collections import Counter
from collections.abc import Iterable
from typing import Any

LINK = re.compile(r"(?:https?://|www\.)\S+")
WORD = re.compile(r"[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9+#.\-]*[A-Za-z0-9+#]")
# Laughter and other sounds, however long they are drawn out.
SOUND = re.compile(
    r"(?:[哈嘿呵嘻嗯啊哦噢呃唉哎喂呜哇呀吖草]+|[hw]{2,}|x?s?wl|lo+l|o+)", re.I
)
# Words that fit any topic and so tell nothing about this one.
EVERYDAY = frozenset(
    "一个 一下 一些 一点 一样 一直 一起 一定 一般 一次 一天 一会 一会儿 一种 一边 一句 一堆 "
    "什么 怎么 怎样 怎么样 为什么 为啥 干嘛 干啥 多少 几个 哪个 哪里 哪些 谁家 啥时候 什么样 "
    "这个 那个 这种 那种 这些 那些 这样 那样 这么 那么 这里 那里 这边 那边 这次 上次 下次 每次 每天 "
    "我们 你们 他们 她们 它们 咱们 大家 自己 别人 人家 有人 没人 所有 其他 另外 "
    "不是 不会 不能 不要 不用 不知 不行 不过 不了 不想 不好 不到 不可 不对 不敢 不够 不算 不如 不同 没有 没事 没啥 "
    "没什么 有点 有些 有的 有没有 是不是 能不能 要不要 会不会 可不可以 还有 还是 还要 还没 还在 只有 只是 只能 只要 "
    "就是 就行 就算 就要 都是 都有 也是 也有 也不 又是 才是 可是 但是 而且 所以 因为 如果 然后 或者 虽然 不然 其实 "
    "既然 只好 于是 以及 并且 甚至 即使 否则 比如 例如 包括 关于 对于 根据 按照 通过 由于 为了 除了 "
    "可以 可能 应该 需要 必须 能够 愿意 打算 觉得 感觉 知道 认为 以为 希望 喜欢 想要 看到 看见 听到 听说 看看 说说 "
    "说是 说的 想到 想想 试试 找到 收到 得到 做到 变成 成为 开始 结束 继续 进行 使用 直接 真的 真是 确实 好像 似乎 "
    "大概 也许 估计 反正 终于 已经 曾经 正在 刚刚 刚才 马上 立刻 突然 随便 经常 总是 有时 从来 永远 今天 明天 昨天 "
    "现在 以前 以后 之前 之后 后来 最近 当时 时候 时间 平时 早就 本来 原来 居然 竟然 果然 当然 绝对 特别 非常 比较 "
    "更加 最好 稍微 几乎 差不多 完全 到底 究竟 难道 东西 事情 地方 问题 意思 样子 办法 情况 部分 方面 结果 原因 "
    "看不懂 看着 看来 起来 出来 出去 下来 下去 上来 上去 过来 过去 回来 回去 进来 进去 里面 外面 上面 下面 前面 后面 "
    "旁边 中间 好吧 好的 好了 好多 很多 太多 许多 不少 不错 算了 行吧 是的 对的 对吧 对啊 好耶 哈哈哈 谢谢 不客气 "
    "ok okay the and you for are is it to of in on my me we he she but not with this that http https com www html "
    "jpg png gif 怎么办 解释 解释一下 换成 块钱 玩意 玩意儿 一颗 答案 加油 "
    "厉害 感谢 麻烦 帮忙 帮我 问题 名字 朋友 有趣 好玩 好看 好吃 无语 离谱".split()
)
# Pairs the splitter makes up from words that only happen to stand together.
MADE_UP = re.compile(
    r"[我你他她它您谁这那哪啥几每某太很好真不没有在就都也还又再才把被给让跟和与或可会能要想"
    r"去来到从向对该本其此是个了的吧吗呢啊么着过得地上下里中前后].|.[我你他她它的了吗吧呢啊是个着过得啦嘛]"
)
# How many of something: 五个, 两张, 十几块.
AMOUNT = re.compile(
    r"[零一二两三四五六七八九十百千万亿几半多]+[个次天年月日号点张条块只位句元岁分秒种]*"
)
# Without use for this long, the dictionary gives its 60 MB back.
IDLE_SECONDS = 600


class WordCounter:
    """Splits messages into words with jieba, which AstrBot brings along."""

    def __init__(self) -> None:
        self._cutter: Any = None
        self._used = 0.0

    def _load(self) -> Any:
        if self._cutter is None:
            with warnings.catch_warnings():
                # Old escapes in its source files, on the first import.
                warnings.simplefilter("ignore")
                import jieba
            jieba.setLogLevel(60)
            # Shared with AstrBot's knowledge base when that already uses it.
            cutter = jieba.dt if jieba.dt.initialized else jieba.Tokenizer()
            cutter.initialize()
            self._cutter = cutter
        self._used = time.monotonic()
        return self._cutter

    def rest(self) -> None:
        """Free the dictionary when nobody needed it lately."""
        if time.monotonic() - self._used > IDLE_SECONDS:
            self._cutter = None

    def count(self, texts: Iterable[str]) -> Counter[str]:
        """In how many messages each word occurs.

        Args:
            texts: What was typed, one message each.

        Returns:
            Counts by word, with the everyday ones left out.
        """
        cutter = self._load()
        found: Counter[str] = Counter()
        for text in texts:
            words = {
                word
                for run in WORD.findall(LINK.sub(" ", text))
                for word in ([run] if run.isascii() else cutter.cut(run))
                if len(word) > 1
            }
            found.update(
                word
                for word in words
                if word.lower() not in EVERYDAY
                and not SOUND.fullmatch(word)
                and not AMOUNT.fullmatch(word)
            )
        return found

    def telling(
        self, counts: Counter[str], limit: int, without: Iterable[str] = ()
    ) -> list[dict[str, Any]]:
        """The words that stand out against ordinary Chinese.

        Args:
            counts: Counts by word.
            limit: How many to return.
            without: Words to leave out, such as the bot's own name.

        Returns:
            Words with their count and weight, the most telling first.
        """
        cutter = self._load()
        merged: dict[str, Counter[str]] = {}
        for word, count in counts.items():
            merged.setdefault(word.lower(), Counter())[word] += count
        skip = {word.lower() for word in without}
        rows = []
        for key, forms in merged.items():
            count = forms.total()
            if count < 2 or key in skip:
                continue
            word = forms.most_common(1)[0][0]
            usual = cutter.FREQ.get(word) or 0
            if not usual and MADE_UP.fullmatch(word):
                continue
            weight = count * math.log(cutter.total / (usual + 5))
            rows.append({"text": word, "count": count, "weight": round(weight, 1)})
        return sorted(rows, key=lambda row: -row["weight"])[:limit]
