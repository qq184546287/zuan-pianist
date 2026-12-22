# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 练习模式核心：按乐谱自带的按键映射，跟着乐谱文本逐键弹奏。

练习模式不修改用户保存的按键映射：开始练习时由界面把乐谱的 ``mapping`` 临时绑定到引擎，
用户照着乐谱文本依次按下对应物理键。每按对一个键前进一格（引擎用乐谱映射发声），
按错只记一次错误、不前进；全部弹对即完成并给出正确率 / 用时 / 评级。
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from . import keys
from .model import NOTE_SET
from .score import vk_to_text_char

# 评级：S 零失误完成，A/B/C 按正确率划分
RATING_TITLES = {"S": "完美", "A": "优秀", "B": "良好", "C": "继续加油"}


def display_token(vk: int) -> str:
    """按键在练习文本里的显示符号：可见字符原样；空格 / 回车 / 其他键用可见占位符。"""
    ch = vk_to_text_char(vk)
    if ch == "\n":
        return "↵"
    if ch == " ":
        return "␣"
    if ch:
        return ch
    return "‹%s›" % keys.vk_name(int(vk))


def _map_sort_key(vk: int):
    name = keys.vk_name(vk)
    if len(name) == 1 and name.isalpha():
        return (0, name)
    if len(name) == 1 and name.isdigit():
        return (1, name)
    return (2, name)


def mapping_lines(mapping) -> list[str]:
    """把乐谱按键映射格式化为多行可读文本（按物理键排序）。"""
    lines = []
    for vk in sorted((int(k) for k in (mapping or {})), key=_map_sort_key):
        notes = [n for n in (mapping or {}).get(vk) or () if n in NOTE_SET]
        if not notes:
            continue
        lines.append("%s  →  %s" % (keys.vk_name(vk), " · ".join(notes)))
    return lines


@dataclass(frozen=True)
class PracticeStep:
    """练习的一步：对应乐谱里的一个按键事件。"""

    index: int
    vk: int
    key: str                 # 物理键名（G / 空格 / 回车…）
    char: str                # 在练习文本里显示的符号（↵ / ␣ / 可见字符 / ‹键名›）
    notes: tuple[str, ...]   # 按下该键会触发的音（来自乐谱映射或事件音快照）


def build_steps(score) -> list[PracticeStep]:
    """把乐谱的按键事件序列编译为练习步骤（与乐谱文本逐字符一一对应）。"""
    if score is None:
        return []
    mapping = getattr(score, "mapping", None) or {}
    steps: list[PracticeStep] = []
    for ev in getattr(score, "events", None) or ():
        try:
            if isinstance(ev, dict):
                vk = int(ev.get("vk", 0))
                ev_notes = ev.get("notes")
            else:
                vk = int(ev[1])
                ev_notes = None
        except Exception:
            continue
        if not (0 < vk < 256):
            continue
        raw_notes = ev_notes or mapping.get(vk) or ()
        notes = tuple(n for n in raw_notes if n in NOTE_SET)
        steps.append(PracticeStep(
            index=len(steps),
            vk=vk,
            key=keys.vk_name(vk),
            char=display_token(vk),
            notes=notes,
        ))
    return steps


class PracticeSession:
    """一次练习的状态机：记录进度、错误、用时，并给出正确率与评级。

    ``handle_key(vk)`` 的返回值：
      - ``"correct"``  按对，前进一格
      - ``"finished"`` 按对且这是最后一个字符，练习完成
      - ``"wrong"``    按错：错误 +1，不前进
      - ``"ignored"``  未开始 / 已结束 / 非法键
    """

    def __init__(self, score=None, clock=None):
        self.score = score
        self.steps: list[PracticeStep] = build_steps(score)
        self._clock = clock or time.perf_counter
        self.index = 0
        self.correct = 0
        self.errors = 0
        self.running = False
        self.finished = False
        self.started_at = 0.0
        self.finished_at = 0.0
        self.last_wrong_vk: int | None = None

    # ------------------------------------------------------------ 查询
    @property
    def total(self) -> int:
        return len(self.steps)

    @property
    def current(self) -> PracticeStep | None:
        if 0 <= self.index < len(self.steps):
            return self.steps[self.index]
        return None

    @property
    def attempts(self) -> int:
        return self.correct + self.errors

    @property
    def accuracy(self) -> float:
        """正确率（0–100）：按对次数 / 总按键次数；还没按过时记 100。"""
        if self.attempts <= 0:
            return 100.0
        return 100.0 * self.correct / self.attempts

    @property
    def percent(self) -> float:
        if self.total <= 0:
            return 0.0
        return 100.0 * self.index / self.total

    def elapsed(self) -> float:
        """已用秒数：练习中实时计算，结束后固定为完成时刻 - 开始时刻。"""
        if not self.started_at:
            return 0.0
        if self.finished and self.finished_at:
            return max(0.0, self.finished_at - self.started_at)
        if self.running:
            return max(0.0, self._clock() - self.started_at)
        return max(0.0, self.finished_at - self.started_at) if self.finished_at else 0.0

    def rating(self) -> str:
        """S：零失误完成；A：正确率 ≥ 90%；B：≥ 75%；C：其余。"""
        if not self.finished:
            return ""
        if self.errors == 0:
            return "S"
        acc = self.accuracy
        if acc >= 90.0:
            return "A"
        if acc >= 75.0:
            return "B"
        return "C"

    def summary(self) -> dict:
        return {
            "total": self.total,
            "done": self.index,
            "correct": self.correct,
            "errors": self.errors,
            "accuracy": self.accuracy,
            "elapsed": self.elapsed(),
            "finished": self.finished,
            "rating": self.rating(),
        }

    # ------------------------------------------------------------ 状态迁移
    def start(self) -> bool:
        """开始（或重新开始）练习；没有可弹奏事件时返回 False。"""
        self.index = 0
        self.correct = 0
        self.errors = 0
        self.finished = False
        self.finished_at = 0.0
        self.last_wrong_vk = None
        self.started_at = 0.0
        if not self.steps:
            self.running = False
            return False
        self.started_at = self._clock()
        self.running = True
        return True

    def stop(self):
        """手动结束练习（不记为完成）。"""
        if self.running:
            self.running = False
            self.finished_at = self._clock()

    def handle_key(self, vk) -> str:
        if not self.running or self.finished:
            return "ignored"
        try:
            vk = int(vk)
        except Exception:
            return "ignored"
        if not (0 < vk < 256):
            return "ignored"
        cur = self.current
        if cur is None:
            return "ignored"
        if vk == cur.vk:
            self.correct += 1
            self.index += 1
            self.last_wrong_vk = None
            if self.index >= len(self.steps):
                self.index = len(self.steps)
                self.finished = True
                self.running = False
                self.finished_at = self._clock()
                return "finished"
            return "correct"
        self.errors += 1
        self.last_wrong_vk = vk
        return "wrong"
