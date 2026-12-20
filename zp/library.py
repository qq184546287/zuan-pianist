# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 乐谱库：记住导入 / 导出的乐谱，并提供 2 份内置预设乐谱。

存储结构（位于配置目录 data_dir() 下）：
  library.json          乐谱库索引（导入 / 导出的乐谱记录；预设乐谱不写入，始终内置）
  score_library/*.json  导入 / 导出乐谱的副本（原文件被移动或删除也不影响）
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime

from . import config as config_mod
from .model import NOTES, default_mapping
from .score import Score, ScoreError, VERSION as SCORE_VERSION, load_score, text_to_vks

LIBRARY_VERSION = 1
PRESET_POEM_ID = "preset_poem"
PRESET_CODE_ID = "preset_code"
PRESET_POEM_NAME = "小星星（诗歌）"
PRESET_CODE_NAME = "SQL 查询（代码）"
PRESET_SONGS = {PRESET_POEM_ID: "小星星", PRESET_CODE_ID: "欢乐颂"}

# 预设 1：六行小诗（42 个字符 = 42 个旋律音；每个字符始终对应同一个和弦）
PRESET_POEM_TEXT = (
    "golden\n"
    "mystic\n"
    "warmth\n"
    "warmth\n"
    "golden\n"
    "mystic."
)
# 预设 2：单行赋值代码（30 个字符 = 30 个旋律音；每个字符始终对应同一个和弦）
PRESET_CODE_TEXT = "result=ignored+replace+wyoming"

KIND_LABELS = {"preset": "内置预设", "imported": "导入", "exported": "导出"}


def score_from_text(name: str, text: str, created_at: str = "",
                    interval: float = 0.12, space_pause: float = 0.05,
                    newline_pause: float = 0.28) -> Score:
    """把一段文本转换成乐谱（每个字符对应一次按键事件，逐字符映射为一个音）。

    说明：这是通用文本 -> 乐谱构造器（测试 / 导入口诀用）；内置预设乐谱使用
    ``_arrange_preset`` 按歌曲旋律与和弦编配，回放时是一首歌。
    """
    events = []
    used_vks: list[int] = []
    seen = set()
    t = 0.0
    for ch in text:
        vks = text_to_vks(ch)
        if not vks:
            continue
        vk = vks[0]
        events.append({"t": round(t, 4), "vk": vk})
        if vk not in seen:
            seen.add(vk)
            used_vks.append(vk)
        if ch == "\n":
            t += newline_pause
        elif ch == " ":
            t += space_pause
        else:
            t += interval

    base = default_mapping()
    mapping: dict[int, list[str]] = {}
    for idx, vk in enumerate(used_vks):
        if vk == 0x20:
            mapping[vk] = ["C4", "E4", "G4"]
        elif vk in base:
            mapping[vk] = list(base[vk])
        else:
            mapping[vk] = [NOTES[(idx * 2 + 1) % len(NOTES)]]
    # 时间零点对齐
    if events:
        t0 = events[0]["t"]
        for ev in events:
            ev["t"] = round(ev["t"] - t0, 4)
    return Score(
        name=name,
        mapping=mapping,
        events=events,
        created_at=created_at,
        path="",
    )


# ============================================================ 预设歌曲编配
# 核心约束：**同一个物理键永远只触发同一组音**（按键映射一致），用户照着文本
# 按同样的键就能还原同一首曲子；同时每个时刻只按 1 个键（不需要多键同时按下）。
# 做法：预设文本按旋律逐字编写，保证同一个字符出现的所有位置都落在同一个和弦类
# （旋律音）上；mapping 把该字符的键固定绑定到该旋律音对应的完整和弦。若某个
# 分隔字符（如换行）出现在不同和弦类的位置上，则不把它加入映射（视作休止）。
# 事件不再携带逐事件 notes 快照，回放 / 查看都只查 mapping，保证完全一致。

_PRESET_BEAT_SEC = 0.36

# 每个旋律音对应的和弦音（最后一个音是旋律音，前面是伴奏音）
_SONG_VOICINGS = {
    "C4": ("C3", "E3", "G3", "C4"),   # C 大三和弦
    "D4": ("G3", "B3", "D4"),         # G 大三和弦
    "E4": ("C3", "G3", "C4", "E4"),   # C 大三和弦
    "F4": ("F3", "A3", "C4", "F4"),   # F 大三和弦
    "G4": ("G3", "B3", "D4", "G4"),   # G 大三和弦
    "A4": ("F3", "C4", "F4", "A4"),   # F 大三和弦
}

# 歌曲 1：《小星星》（Twinkle Twinkle Little Star），6 句 42 个旋律音，共 48 拍
_TWINKLE_MELODY = (
    "C4", "C4", "G4", "G4", "A4", "A4", "G4",
    "F4", "F4", "E4", "E4", "D4", "D4", "C4",
    "G4", "G4", "F4", "F4", "E4", "E4", "D4",
    "G4", "G4", "F4", "F4", "E4", "E4", "D4",
    "C4", "C4", "G4", "G4", "A4", "A4", "G4",
    "F4", "F4", "E4", "E4", "D4", "D4", "C4",
)
_TWINKLE_BEATS = (1, 1, 1, 1, 1, 1, 2) * 6

# 歌曲 2：《欢乐颂》（Ode to Joy），8 小节 30 个旋律音，共 32 拍
_ODE_MELODY = (
    "E4", "E4", "F4", "G4",
    "G4", "F4", "E4", "D4",
    "C4", "C4", "D4", "E4",
    "E4", "D4", "D4",
    "E4", "E4", "F4", "G4",
    "G4", "F4", "E4", "D4",
    "C4", "C4", "D4", "E4",
    "D4", "C4", "C4",
)
_ODE_BEATS = (
    1, 1, 1, 1,
    1, 1, 1, 1,
    1, 1, 1, 1,
    1.5, 0.5, 2,
    1, 1, 1, 1,
    1, 1, 1, 1,
    1, 1, 1, 1,
    1.5, 0.5, 2,
)


def _preset_mapping(text: str, melody) -> dict[int, list[str]]:
    """按文本与旋律生成一致的按键映射：同字符（vk）只对应一个固定和弦。

    字符在文本中出现的位置若跨了不同和弦类（例如换行分隔符），则不入映射（休止）。
    """
    classes: dict[str, set[str]] = defaultdict(set)
    for ch, note in zip(text, melody):
        classes[ch].add(note)
    mapping: dict[int, list[str]] = {}
    for ch, note_set in classes.items():
        if len(note_set) != 1:
            continue
        note = next(iter(note_set))
        chord = _SONG_VOICINGS.get(note)
        if not chord:
            raise ValueError("旋律音 %s 缺少可用和弦" % note)
        for vk in text_to_vks(ch):
            mapping[vk] = list(chord)
    return mapping


def _arrange_preset(name: str, song: str, text: str, melody, beats,
                    beat_sec: float = _PRESET_BEAT_SEC) -> Score:
    """把歌曲编配成「同键同音、单键和弦、任意时刻只按 1 个键」的预设乐谱。

    - 文本长度等于旋律音数：每个字符对应一个旋律音 / 一次按键事件；
    - 每个事件只含一个物理键 vk，且**不再存逐事件 notes**：回放 / 查看只查 mapping；
    - mapping 中同一个 vk 永远只绑定一个固定和弦（同字符出现在不同和弦类时该字符不入映射，
      视为休止），因此照着文本按同样的键就能还原同一首曲子；
    - 事件 t 严格递增、互不相同。
    """
    if len(text) != len(melody) or len(beats) != len(melody):
        raise ValueError("文本长度 %d 与旋律音数 %d / 拍数 %d 不匹配" % (len(text), len(melody), len(beats)))

    mapping = _preset_mapping(text, melody)
    events: list[dict] = []
    t = 0.0
    for idx, (ch, beat) in enumerate(zip(text, beats)):
        vks = text_to_vks(ch)
        if not vks:
            raise ValueError("文本第 %d 个字符无法映射为按键" % idx)
        events.append({"t": round(t, 4), "vk": vks[0]})
        t += float(beat) * beat_sec

    if events:
        t0 = events[0]["t"]
        for ev in events:
            ev["t"] = round(ev["t"] - t0, 4)
    return Score(
        name=name,
        mapping=mapping,
        events=events,
        created_at="",
        path="",
        song=song,
    )


def preset_scores() -> list[tuple[str, Score]]:
    """返回 2 份内置预设乐谱：[(entry_id, Score), ...]。

    - 小星星（诗歌）：文本为六行小诗（每个字符固定映射到一个和弦，回放为《小星星》）；
    - SQL 查询（代码）：文本为一行赋值代码（每个字符固定映射到一个和弦，回放为《欢乐颂》）。
    """
    return [
        (PRESET_POEM_ID, _arrange_preset(
            PRESET_POEM_NAME, PRESET_SONGS[PRESET_POEM_ID], PRESET_POEM_TEXT,
            _TWINKLE_MELODY, _TWINKLE_BEATS)),
        (PRESET_CODE_ID, _arrange_preset(
            PRESET_CODE_NAME, PRESET_SONGS[PRESET_CODE_ID], PRESET_CODE_TEXT,
            _ODE_MELODY, _ODE_BEATS)),
    ]


@dataclass
class LibraryEntry:
    id: str
    name: str
    kind: str = "imported"        # preset | imported | exported
    source: str = ""              # 原始文件路径（预设为空）
    stored: str = ""              # 乐谱库目录下的副本文件名
    imported_at: str = ""         # ISO 时间（本地时区）
    events: int = 0
    duration: float = 0.0

    @property
    def is_preset(self) -> bool:
        return self.kind == "preset"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data) -> "LibraryEntry | None":
        if not isinstance(data, dict):
            return None
        eid = data.get("id")
        name = data.get("name")
        if not isinstance(eid, str) or not eid or not isinstance(name, str) or not name:
            return None
        kind = data.get("kind")
        if kind not in ("imported", "exported"):
            kind = "imported"
        stored = data.get("stored") if isinstance(data.get("stored"), str) else ""
        source = data.get("source") if isinstance(data.get("source"), str) else ""
        imported_at = data.get("imported_at") if isinstance(data.get("imported_at"), str) else ""
        try:
            events = int(data.get("events", 0))
        except Exception:
            events = 0
        try:
            duration = float(data.get("duration", 0.0))
        except Exception:
            duration = 0.0
        return cls(id=eid, name=name[:80], kind=kind, source=source, stored=stored,
                   imported_at=imported_at, events=max(0, events), duration=max(0.0, duration))


class ScoreLibrary:
    """乐谱库：内置预设 + 持久化的导入 / 导出记录。"""

    def __init__(self, data_dir: str | None = None):
        self._data_dir = data_dir
        self._imported: list[LibraryEntry] = []
        self._preset_scores: dict[str, Score] | None = None
        self._load()

    # ------------------------------------------------------------ 路径
    def data_dir(self) -> str:
        if self._data_dir:
            return self._data_dir
        return config_mod.data_dir()

    def library_dir(self) -> str:
        return os.path.join(self.data_dir(), "score_library")

    def index_path(self) -> str:
        return os.path.join(self.data_dir(), "library.json")

    def stored_path(self, entry: LibraryEntry) -> str:
        if not entry.stored:
            return ""
        return os.path.join(self.library_dir(), entry.stored)

    # ------------------------------------------------------------ 预设
    def _presets(self) -> dict[str, Score]:
        if self._preset_scores is None:
            self._preset_scores = dict(preset_scores())
        return self._preset_scores

    def _preset_entries(self) -> list[LibraryEntry]:
        out = []
        for pid, sc in self._presets().items():
            out.append(LibraryEntry(
                id=pid, name=sc.name, kind="preset", source="", stored="", imported_at="",
                events=len(sc.events), duration=round(sc.duration, 4),
            ))
        return out

    def is_preset(self, entry_id: str) -> bool:
        return entry_id in self._presets()

    # ------------------------------------------------------------ 查询
    def entries(self) -> list[LibraryEntry]:
        """全部乐谱：内置预设在前，导入 / 导出记录按时间倒序在后。"""
        return self._preset_entries() + list(self._imported)

    def get_entry(self, entry_id: str) -> LibraryEntry | None:
        for e in self.entries():
            if e.id == entry_id:
                return e
        return None

    def load(self, entry_id: str) -> Score:
        """按记录 id 读取乐谱（预设返回内置对象；导入 / 导出读取乐谱库副本）。"""
        if self.is_preset(entry_id):
            sc = self._presets().get(entry_id)
            if sc is None:
                raise ScoreError("预设乐谱不存在")
            return sc
        entry = self.get_entry(entry_id)
        if entry is None:
            raise ScoreError("乐谱库中没有这份乐谱")
        path = self.stored_path(entry)
        if not path or not os.path.isfile(path):
            raise ScoreError("乐谱库副本已丢失（原文件：%s）" % (entry.source or "未知"))
        sc = load_score(path)
        # 界面上显示原始来源，而不是乐谱库里的副本文件名
        if entry.source:
            sc.path = entry.source
        return sc

    # ------------------------------------------------------------ 写入
    def add_file(self, path: str, kind: str = "imported", score: Score | None = None):
        """把一份乐谱文件记入乐谱库（复制一份副本）并返回 (entry, Score)。

        同一路径重复导入 / 导出会更新原有记录并移到最前，不会产生重复条目。
        """
        path = os.path.abspath(path)
        sc = score if score is not None else load_score(path)
        if kind not in ("imported", "exported"):
            kind = "imported"
        entry_id = "s_" + hashlib.sha1(os.path.normcase(path).encode("utf-8")).hexdigest()[:12]
        directory = self.library_dir()
        os.makedirs(directory, exist_ok=True)
        stored = entry_id + ".json"
        dest = os.path.join(directory, stored)
        tmp = dest + ".tmp"
        shutil.copyfile(path, tmp)
        os.replace(tmp, dest)
        entry = LibraryEntry(
            id=entry_id,
            name=sc.name,
            kind=kind,
            source=path,
            stored=stored,
            imported_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            events=len(sc.events),
            duration=round(sc.duration, 4),
        )
        self._imported = [e for e in self._imported if e.id != entry_id]
        self._imported.insert(0, entry)
        self._save()
        return entry, sc

    def remove(self, entry_id: str) -> bool:
        """删除一条导入 / 导出记录及其乐谱库副本（预设不可删除）。"""
        entry = self.get_entry(entry_id)
        if entry is None or entry.is_preset:
            return False
        self._imported = [e for e in self._imported if e.id != entry_id]
        path = self.stored_path(entry)
        if path:
            try:
                os.remove(path)
            except OSError:
                pass
        self._save()
        return True

    # ------------------------------------------------------------ 持久化
    def _load(self):
        try:
            with open(self.index_path(), "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except FileNotFoundError:
            return
        except Exception:
            return
        if not isinstance(data, dict):
            return
        raw = data.get("entries")
        if not isinstance(raw, list):
            return
        seen = set()
        entries = []
        for item in raw:
            entry = LibraryEntry.from_dict(item)
            if entry is None or entry.id in seen or entry.is_preset:
                continue
            seen.add(entry.id)
            entries.append(entry)
        self._imported = entries

    def _save(self):
        data = {
            "version": LIBRARY_VERSION,
            "score_format_version": SCORE_VERSION,
            "entries": [e.to_dict() for e in self._imported],
        }
        try:
            directory = self.data_dir()
            os.makedirs(directory, exist_ok=True)
            path = self.index_path()
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except Exception:
            pass
