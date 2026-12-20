# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 配置持久化。"""
from __future__ import annotations

import json
import os
import sys

from .model import default_mapping
from .score import mapping_to_list, parse_mapping

CONFIG_VERSION = 3


def base_dir() -> str:
    """程序所在目录（打包后为 exe 目录，源码运行时为项目根目录）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ensure_writable(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".write_probe")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except Exception:
        return False


def data_dir() -> str:
    """配置目录：优先程序目录/data，不可写时退回 %APPDATA%/ZuanPianist。

    可用环境变量 ZP_DATA_DIR 指定（便携 / 自动化测试用）。
    """
    override = os.environ.get("ZP_DATA_DIR")
    if override and _ensure_writable(override):
        return override
    preferred = os.path.join(base_dir(), "data")
    if _ensure_writable(preferred):
        return preferred
    fallback = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "ZuanPianist")
    try:
        os.makedirs(fallback, exist_ok=True)
    except Exception:
        pass
    return fallback


def scores_dir() -> str:
    """默认乐谱目录：优先程序目录/scores，不可写时退回“文档/祖安钢琴师乐谱”。"""
    override = os.environ.get("ZP_SCORES_DIR")
    if override and _ensure_writable(override):
        return override
    preferred = os.path.join(base_dir(), "scores")
    if _ensure_writable(preferred):
        return preferred
    fallback = os.path.join(os.path.expanduser("~"), "Documents", "祖安钢琴师乐谱")
    try:
        os.makedirs(fallback, exist_ok=True)
    except Exception:
        fallback = data_dir()
    return fallback


class Config:
    def __init__(self):
        self.mapping: dict[int, list[str]] = default_mapping()
        self.local_sound: bool = True
        self.speed: float = 1.0
        self.precount: int = 2
        self.last_export_dir: str = scores_dir()
        self.last_import_dir: str = scores_dir()
        # 保存的按键映射方案：[{"name": 方案名, "mapping": {vk: [音, ...]}}]
        self.schemes: list[dict] = []

    def config_path(self) -> str:
        return os.path.join(data_dir(), "config.json")

    def load(self) -> "Config":
        path = self.config_path()
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except FileNotFoundError:
            return self
        except Exception:
            return self  # 配置损坏：静默退回默认值
        if not isinstance(data, dict):
            return self
        try:
            if "mapping" in data:
                # 空列表（用户主动清空映射）也要保留，不被默认布局覆盖
                self.mapping = parse_mapping(data.get("mapping"))
            # 旧版配置里的 "outputs"（输出键布局）已废弃：忽略，不再支持替换输出
            if isinstance(data.get("local_sound"), bool):
                self.local_sound = data["local_sound"]
            try:
                self.speed = min(4.0, max(0.25, float(data.get("speed", 1.0))))
            except Exception:
                pass
            try:
                pc = int(data.get("precount", 2))
                if pc in (0, 1, 2, 3, 5):
                    self.precount = pc
            except Exception:
                pass
            for attr in ("last_export_dir", "last_import_dir"):
                val = data.get(attr)
                if isinstance(val, str) and os.path.isdir(val):
                    setattr(self, attr, val)
            schemes = []
            raw_schemes = data.get("schemes")
            if isinstance(raw_schemes, list):
                for item in raw_schemes:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or "").strip()[:40]
                    if not name:
                        continue
                    try:
                        mp = parse_mapping(item.get("mapping"))
                    except Exception:
                        continue
                    schemes.append({"name": name, "mapping": mp})
            self.schemes = schemes
        except Exception:
            pass
        return self

    def save(self):
        data = {
            "version": CONFIG_VERSION,
            "mapping": mapping_to_list(self.mapping),
            "local_sound": bool(self.local_sound),
            "speed": float(self.speed),
            "precount": int(self.precount),
            "last_export_dir": self.last_export_dir,
            "last_import_dir": self.last_import_dir,
            "schemes": [
                {"name": str(s.get("name") or "")[:40], "mapping": mapping_to_list(s.get("mapping"))}
                for s in (self.schemes or []) if isinstance(s, dict) and str(s.get("name") or "").strip()
            ],
        }
        try:
            directory = data_dir()
            os.makedirs(directory, exist_ok=True)
            path = os.path.join(directory, "config.json")
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except Exception:
            pass
