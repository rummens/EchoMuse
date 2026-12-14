"""
Whether a spoken reply is asking the person something, for `listenAfterQuestion`.

Home Assistant sets `continue_conversation` (listen for an answer) only when
the reply ends in a question mark. An agent that asks "Was soll ich abspielen?
Nennen Sie mir einen Künstler." ends with a full stop and gets no answer. This
is the same test widened to a question mark anywhere in the last few sentences.
Pure: the controller test suite imports it without aiohttp.
"""

from __future__ import annotations

import re

# "?" and the full-width and Arabic forms HA's own check does not see.
_QUESTION_MARKS = "?？؟"
# A question raised more than this far from the end has been answered by what follows.
TAIL_CHARS = 240
_URL = re.compile(r"https?://\S+")


def asks_question(text: str) -> bool:
    """True when `text` poses a question in its last TAIL_CHARS characters.
    A "?" inside a URL does not count."""
    if not text:
        return False
    tail = _URL.sub("", text)[-TAIL_CHARS:]
    return any(mark in tail for mark in _QUESTION_MARKS)
