"""Draws the pictures about a chat, in six looks.

Runs in a process of its own: the renderer keeps the interpreter to itself for
a second or two, and meanwhile the bot could not even receive a message.
"""

# Every look and the module that draws it. The first one is the default.
STYLES = {
    "泡泡": "bubbles",
    "大字": "letters",
    "抽卡": "cards",
    "结算": "match",
    "漫画": "manga",
    "格子": "tiles",
}
# Stands for the chat itself among the people with an avatar; the bot is "".
CHAT = "chat"
