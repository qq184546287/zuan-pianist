# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 乐谱文件格式（JSON）：映射 + 按键序列的导出与导入。"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from datetime import datetime

from . import keys
from .model import NOTES, NOTE_SET

FORMAT = "zuan-pianist-score"
VERSION = 1
APP_ID = "祖安钢琴师"
MAX_EVENTS = 200000
VK_RETURN = 0x0D


class ScoreError(ValueError):
    """乐谱文件格式错误（message 面向用户）。"""


# ============================================================ 按键序列 -> 文本显示
# 只保留字母（统一显示为小写）、数字、符号、空格与回车（换行为 \n）；
# 其余按键（方向键、F1–F12、修饰键、退格、Tab 等）不显示。
_VK_TO_TEXT: dict[int, str] = {
    VK_RETURN: "\n",
    0x20: " ",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "`",
    0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
    0x6A: "*", 0x6B: "+", 0x6D: "-", 0x6E: ".", 0x6F: "/",
}
for _i in range(10):
    _VK_TO_TEXT[0x30 + _i] = str(_i)     # 主键盘数字 0-9
    _VK_TO_TEXT[0x60 + _i] = str(_i)     # 小键盘数字 0-9
for _i in range(26):
    _VK_TO_TEXT[0x41 + _i] = chr(0x61 + _i)   # 字母 A-Z -> a-z

_TEXT_TO_VK: dict[str, int] = {
    "\n": VK_RETURN,
    " ": 0x20,
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
    "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
    "*": 0x6A, "+": 0x6B,
}
for _i in range(10):
    _TEXT_TO_VK[str(_i)] = 0x30 + _i
for _i in range(26):
    _TEXT_TO_VK[chr(0x61 + _i)] = 0x41 + _i


def vk_to_text_char(vk) -> str:
    """单个按键 -> 文本显示字符（不可显示的键返回空字符串）。"""
    try:
        vk = int(vk)
    except Exception:
        return ""
    return _VK_TO_TEXT.get(vk, "")


def text_from_events(events) -> str:
    """把按键序列转换为文本显示：只显示字母、数字、符号与回车（换行）。"""
    out = []
    for ev in events or ():
        if isinstance(ev, dict):
            vk = ev.get("vk")
        elif isinstance(ev, (list, tuple)) and len(ev) >= 2:
            vk = ev[1]
        else:
            continue
        ch = vk_to_text_char(vk)
        if ch:
            out.append(ch)
    return "".join(out)


def text_to_vks(text: str) -> list[int]:
    """文本 -> 按键序列 VK（仅支持 text_from_events 可还原的字符，其余忽略）。"""
    vks = []
    for ch in str(text or ""):
        if "A" <= ch <= "Z":
            ch = ch.lower()          # 大写字母按同一个物理键输入，显示时统一为小写
        vk = _TEXT_TO_VK.get(ch)
        if vk is not None:
            vks.append(vk)
    return vks


# ============================================================ 映射 序列化
def parse_vk(value):
    """把 vk(数字) / 键名(字符串) 解析为虚拟键码；失败返回 None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        if s in keys.NAME_TO_VK:
            return keys.NAME_TO_VK[s]
        if s.upper() in keys.NAME_TO_VK:
            return keys.NAME_TO_VK[s.upper()]
        try:
            return int(s, 0)
        except Exception:
            return None
    return None


def _parse_notes(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    result = []
    if isinstance(value, (list, tuple)):
        for n in value:
            if isinstance(n, str) and n in NOTE_SET and n not in result:
                result.append(n)
    return result


def mapping_to_list(mapping) -> list[dict]:
    """{vk: [音,...]} -> 乐谱/配置里的可读列表。"""
    out = []
    for vk in sorted(int(k) for k in (mapping or {})):
        if not (0 < vk < 256):
            continue
        notes = _parse_notes((mapping or {}).get(vk))
        if not notes:
            continue
        out.append({"vk": vk, "key": keys.vk_name(vk), "notes": notes})
    return out


def parse_mapping(obj) -> dict[int, list[str]]:
    """解析乐谱/配置里的映射（支持列表格式与 {vk: [音]} 字典格式）。"""
    items = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            vk = parse_vk(k)
            items.append((vk, _parse_notes(v)))
    elif isinstance(obj, list):
        for entry in obj:
            if not isinstance(entry, dict):
                continue
            vk = parse_vk(entry.get("vk"))
            if vk is None:
                vk = parse_vk(entry.get("key"))
            items.append((vk, _parse_notes(entry.get("notes"))))
    elif obj is not None:
        raise ScoreError("按键映射格式无法识别")
    mapping: dict[int, list[str]] = {}
    for vk, notes in items:
        if vk is None or not (0 < vk < 256):
            continue
        if not keys.is_valid_mapping_key(vk):
            continue
        if notes:
            mapping[vk] = notes
    return mapping


# ============================================================ 乐谱对象
@dataclass
class Score:
    name: str
    mapping: dict[int, list[str]] = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)   # [{"t": 相对秒, "vk": 物理键, "notes": 可选音快照}]
    created_at: str = ""
    path: str = ""
    song: str = ""                                     # 预设乐谱的回放曲目名（普通乐谱为空）

    @property
    def duration(self) -> float:
        return self.events[-1]["t"] if self.events else 0.0

    @property
    def text(self) -> str:
        """文本显示：输入序列中可显示的字母、数字、符号与回车（换行）。"""
        return text_from_events(self.events)

    def schedule(self):
        """编译回放计划：按乐谱自带的映射（或事件音快照）解析音高，回放时发送原始物理键。"""
        from .engine import build_schedule
        return build_schedule(self.events, self.mapping)


def _normalize_events(events, keep_notes: bool = False) -> list[dict]:
    clean = []
    for idx, ev in enumerate(events or ()):
        try:
            t = float(ev.get("t", 0.0))
            vk = int(ev.get("vk", 0))
        except Exception:
            continue
        if not math.isfinite(t) or t < 0 or not (0 < vk < 256):
            continue
        item = {"t": t, "_i": idx, "vk": vk}
        if keep_notes and ev.get("notes"):
            item["notes"] = tuple(ev["notes"])
        clean.append(item)
    if not clean:
        return []
    clean.sort(key=lambda e: (e["t"], e["_i"]))
    t0 = clean[0]["t"]
    result = []
    for e in clean:
        item = {"t": round(e["t"] - t0, 4), "vk": e["vk"]}
        if "notes" in e:
            item["notes"] = e["notes"]
        result.append(item)
    return result


def save_score(path: str, name: str, mapping, events, speed: float = 1.0) -> int:
    """导出乐谱文件。events 为录制事件（含 t、vk，可带 notes 快照——导出时只保留按键序列）。

    返回导出的按键事件数量。
    """
    seq = _normalize_events(events, keep_notes=False)
    data = {
        "format": FORMAT,
        "version": VERSION,
        "app": APP_ID,
        "name": (name or os.path.splitext(os.path.basename(path))[0])[:80],
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "text": text_from_events(seq),
        "instrument": "21-key piano (C3-B5)",
        "notes": list(NOTES),
        "mapping": mapping_to_list(mapping),
        "events": [{"t": e["t"], "vk": e["vk"], "key": keys.vk_name(e["vk"])} for e in seq],
    }
    folder = os.path.dirname(os.path.abspath(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return len(seq)


def load_score(path: str) -> Score:
    """读取并校验乐谱文件；失败抛出 ScoreError（消息可直接展示给用户）。"""
    try:
        if os.path.getsize(path) > 30 * 1024 * 1024:
            raise ScoreError("乐谱文件过大（超过 30MB）")
    except OSError as exc:
        raise ScoreError("无法读取文件：%s" % exc)
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except UnicodeDecodeError:
        raise ScoreError("文件编码不是 UTF-8，无法读取")
    except json.JSONDecodeError as exc:
        raise ScoreError("文件不是有效的 JSON（第 %d 行）" % exc.lineno)
    except OSError as exc:
        raise ScoreError("无法读取文件：%s" % exc)
    if not isinstance(data, dict):
        raise ScoreError("乐谱内容格式不正确")
    if data.get("format") != FORMAT:
        raise ScoreError("这不是「祖安钢琴师」乐谱文件（format 不匹配）")
    version = data.get("version")
    if not isinstance(version, int) or version < 1:
        raise ScoreError("乐谱版本号无效")
    if version > VERSION:
        raise ScoreError("乐谱版本过高（v%d），请升级程序" % version)

    raw_mapping = data.get("mapping")
    if raw_mapping is None:
        raise ScoreError("乐谱缺少按键映射（mapping）")
    mapping = parse_mapping(raw_mapping)
    if not mapping:
        raise ScoreError("乐谱中没有有效的按键映射")
    # 旧版乐谱里的 "outputs"（输出键布局）已废弃：读取时直接忽略，回放一律发送原始按键本身

    raw_events = data.get("events")
    if raw_events is None:
        raw_events = []
    if not isinstance(raw_events, list):
        raise ScoreError("乐谱的按键序列（events）格式不正确")
    if len(raw_events) > MAX_EVENTS:
        raise ScoreError("乐谱事件数过多（超过 %d）" % MAX_EVENTS)
    events = []
    for entry in raw_events:
        t = None
        vk = None
        if isinstance(entry, dict):
            t = entry.get("t", entry.get("time", 0.0))
            vk = parse_vk(entry.get("vk"))
            if vk is None:
                vk = parse_vk(entry.get("key"))
        elif isinstance(entry, (list, tuple)) and len(entry) >= 2:
            t, vk = entry[0], parse_vk(entry[1])
        try:
            t = float(t)
        except Exception:
            continue
        if vk is None or not (0 < vk < 256) or not math.isfinite(t) or t < 0:
            continue
        events.append({"t": t, "vk": int(vk)})
    events.sort(key=lambda e: e["t"])
    if events:
        t0 = events[0]["t"]
        for e in events:
            e["t"] = round(e["t"] - t0, 4)

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        name = os.path.splitext(os.path.basename(path))[0]
    created = data.get("created_at")
    return Score(
        name=name.strip()[:80],
        mapping=mapping,
        events=events,
        created_at=created if isinstance(created, str) else "",
        path=os.path.abspath(path),
    )
