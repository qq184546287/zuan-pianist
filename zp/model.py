# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 音阶、默认布局与音名工具。"""
from __future__ import annotations

# 21 个钢琴音（3 个八度，白键），与游戏里常见的 21 键琴一致
NOTES = (
    "C3", "D3", "E3", "F3", "G3", "A3", "B3",
    "C4", "D4", "E4", "F4", "G4", "A4", "B4",
    "C5", "D5", "E5", "F5", "G5", "A5", "B5",
)
NOTE_SET = frozenset(NOTES)

# (八度显示名, 该八度的 7 个音)
OCTAVE_GROUPS = (
    ("低音", NOTES[0:7]),
    ("中音", NOTES[7:14]),
    ("高音", NOTES[14:21]),
)

# 默认 21 键布局：经典 21 键 ZXCVBNM / ASDFGHJ / QWERTYU 各触发对应的音
DEFAULT_KEY_NOTES = (
    ("Z", "C3"), ("X", "D3"), ("C", "E3"), ("V", "F3"), ("B", "G3"), ("N", "A3"), ("M", "B3"),
    ("A", "C4"), ("S", "D4"), ("D", "E4"), ("F", "F4"), ("G", "G4"), ("H", "A4"), ("J", "B4"),
    ("Q", "C5"), ("W", "D5"), ("E", "E5"), ("R", "F5"), ("T", "G5"), ("Y", "A5"), ("U", "B5"),
)

VK_SPACE = 0x20
VK_ESCAPE = 0x1B
VK_F8 = 0x77
VK_F9 = 0x78

# 物理键保留：用于全局控制，不允许映射
RESERVED_VKS = frozenset({VK_ESCAPE, VK_F8, VK_F9})

_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_to_midi(note: str) -> int:
    """音名 -> MIDI 音高（C4 = 60）。"""
    return (int(note[1:]) + 1) * 12 + _SEMITONE[note[0]]


def note_octave(note: str) -> int:
    return int(note[1:])


def default_mapping() -> dict[int, list[str]]:
    """物理键 VK -> 触发的音（默认 21 键布局，按哪个键就触发哪个音）。"""
    mapping = {ord(ch): [note] for ch, note in DEFAULT_KEY_NOTES}
    # 多音示例：空格 = C 大三和弦
    mapping[VK_SPACE] = ["C4", "E4", "G4"]
    return mapping


def notes_label(notes) -> str:
    """把音列表格式化成界面显示文本。"""
    notes = list(notes or [])
    if not notes:
        return "未选音"
    return " · ".join(notes)


# ---------------------------------------------------------------- 和弦预设（白键调式和弦）
# 按根音字母确定三和弦 / 七和弦名称；和弦音在 21 个白键音（C3–B5）内顺次取音。
_CHORD_SPECS = {
    "C": ("大三和弦", "大七和弦"),
    "D": ("小三和弦", "小七和弦"),
    "E": ("小三和弦", "小七和弦"),
    "F": ("大三和弦", "大七和弦"),
    "G": ("大三和弦", "属七和弦"),
    "A": ("小三和弦", "小七和弦"),
    "B": ("减三和弦", "半减七和弦"),
}


def _build_chord_presets():
    presets = []
    n = len(NOTES)
    for i, root in enumerate(NOTES):
        triad_name, seventh_name = _CHORD_SPECS[root[0]]
        if i + 4 < n:
            notes = (NOTES[i], NOTES[i + 2], NOTES[i + 4])
            label = "%s %s · %s" % (root, triad_name, " ".join(notes))
            presets.append((label, notes))
        if i + 6 < n:
            notes = (NOTES[i], NOTES[i + 2], NOTES[i + 4], NOTES[i + 6])
            label = "%s %s · %s" % (root, seventh_name, " ".join(notes))
            presets.append((label, notes))
    return tuple(presets)


CHORD_PRESETS: tuple[tuple[str, tuple[str, ...]], ...] = _build_chord_presets()
CHORD_BY_LABEL: dict[str, tuple[str, ...]] = {label: notes for label, notes in CHORD_PRESETS}


def match_chord(notes) -> str | None:
    """若 notes 恰好等于某个和弦预设，返回预设标签；否则返回 None（自定义）。"""
    key = tuple(notes or ())
    if not key:
        return None
    for label, chord in CHORD_PRESETS:
        if chord == key:
            return label
    return None
