# -*- coding: utf-8 -*-
"""一键打包：同时生成

  dist/祖安钢琴师/祖安钢琴师.exe      推荐：绿色文件夹版（启动最快、退出干净、自带 _internal）
  dist/祖安钢琴师-单文件版.exe        单文件便携版（方便发给别人，首次运行会解压到临时目录）

用法： .venv\\Scripts\\python.exe tools\\build.py

说明：每次构建先输出到 build/ 下的全新暂存目录，再搬到 dist/，这样重复构建不会被旧文件占用/权限问题卡住。
"""
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

EXCLUDES = [
    "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtSql",
    "PySide6.QtTest", "PySide6.QtOpenGL", "PySide6.QtDBus", "PySide6.QtPrintSupport",
    "PySide6.QtSvg", "PySide6.QtXml",
]


def _run(mode, name, workdir, staging_dist):
    icon = os.path.join(ROOT, "assets", "icon.ico")
    ver = os.path.join(ROOT, "tools", "version_info.txt")
    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--" + mode, "--windowed",
        "--name", name,
        "--icon", icon,
        "--version-file", ver,
        "--distpath", staging_dist,
        "--workpath", os.path.join(ROOT, "build", workdir),
        "--specpath", os.path.join(ROOT, "build", workdir),
    ]
    for mod in EXCLUDES:
        args += ["--exclude-module", mod]
    args.append(os.path.join(ROOT, "main.py"))
    print("[build] mode=%s name=%s" % (mode, name))
    rc = subprocess.call(args)
    if rc != 0:
        raise SystemExit("BUILD FAILED (%s %s) rc=%d" % (mode, name, rc))


def _size_mb(path):
    if os.path.isfile(path):
        return os.path.getsize(path) / 1048576.0
    total = 0
    for dp, _dn, fn in os.walk(path):
        for f in fn:
            try:
                total += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return total / 1048576.0


def _move_into_place(src_dir, dst_dir):
    """把暂存目录搬到 dist 目标位置；旧目录先改名备份到 build/，避免批量删除被安全策略拦截。"""
    if os.path.exists(dst_dir):
        backup = os.path.join(ROOT, "build", "old_dist_%d" % int(time.time()))
        try:
            os.rename(dst_dir, backup)
            print("[build] 旧目录已备份到 %s" % backup)
        except Exception as exc:
            print("[build] WARN: 无法移除旧目录 %s（%s），请手动删除后重试" % (dst_dir, exc))
            shutil.rmtree(src_dir, ignore_errors=True)
            return False
    os.makedirs(os.path.dirname(dst_dir), exist_ok=True)
    shutil.move(src_dir, dst_dir)
    return True


def _copy_file_into_place(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        os.replace(src, dst)
    except Exception:
        shutil.copy2(src, dst)
        try:
            os.remove(src)
        except OSError:
            pass


def main():
    icon = os.path.join(ROOT, "assets", "icon.ico")
    if not os.path.exists(icon):
        subprocess.check_call([sys.executable, os.path.join(ROOT, "tools", "make_icon.py")])

    stamp = time.strftime("%Y%m%d_%H%M%S")
    staging_dist = os.path.join(ROOT, "build", "out_" + stamp)
    os.makedirs(staging_dist, exist_ok=True)

    _run("onedir", "祖安钢琴师", "work_%s_onedir" % stamp, staging_dist)
    _run("onefile", "祖安钢琴师-单文件版", "work_%s_onefile" % stamp, staging_dist)

    dist = os.path.join(ROOT, "dist")
    os.makedirs(dist, exist_ok=True)
    folder_target = os.path.join(dist, "祖安钢琴师")
    ok_folder = _move_into_place(os.path.join(staging_dist, "祖安钢琴师"), folder_target)
    single_target = os.path.join(dist, "祖安钢琴师-单文件版.exe")
    _copy_file_into_place(os.path.join(staging_dist, "祖安钢琴师-单文件版.exe"), single_target)

    folder_exe = os.path.join(folder_target, "祖安钢琴师.exe")
    print("[build] OK" if ok_folder and os.path.exists(folder_exe) and os.path.exists(single_target) else "[build] PARTIAL")
    if os.path.exists(folder_exe):
        print("  文件夹版: %s  (总计 %.1f MB)" % (folder_exe, _size_mb(folder_target)))
    if os.path.exists(single_target):
        print("  单文件版: %s  (%.1f MB)" % (single_target, _size_mb(single_target)))

    # 附带示例乐谱与说明（若源文件存在）
    sample = os.path.join(ROOT, "scores", "示例_小星星.json")
    readme = os.path.join(ROOT, "README.md")
    for base in (folder_target, dist):
        if os.path.isdir(base):
            sd = os.path.join(base, "scores")
            try:
                os.makedirs(sd, exist_ok=True)
                if os.path.exists(sample):
                    shutil.copyfile(sample, os.path.join(sd, "示例_小星星.json"))
                if os.path.exists(readme):
                    shutil.copyfile(readme, os.path.join(base, "README.md"))
            except Exception as exc:
                print("[build] WARN: 附带文件失败 %s: %s" % (base, exc))
    return 0 if ok_folder else 1


if __name__ == "__main__":
    sys.exit(main())
