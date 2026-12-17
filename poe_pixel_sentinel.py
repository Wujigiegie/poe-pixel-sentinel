# -*- coding: utf-8 -*-
"""
POE PixelSentinel · 流放之路像素哨兵
--------------------------------------------------
用途：框选屏幕上一小块区域 -> 定时截图 -> 判定 -> 命中时按下可自定义的按键

两种判定模式：
  1) 样本比对（默认，推荐）：数字显示为目标值时点「采集样本」，之后按相似度触发。
     适合单个数字（1、2、3…），不受 OCR 对单字符识别差的限制。
  2) OCR 识别：区域内是多位数字（如 0:47、1:10）时使用，识别出的数字等于目标值就触发。

热键：开始键 / 停止键 均可自定义（默认 F7 / F10）
"""

import os
import sys
import json
import time
import shutil
import threading
import re
import unicodedata
import zipfile
import asyncio
import atexit
import ctypes
import logging
import logging.handlers
import queue
from datetime import datetime

import tkinter as tk
from tkinter import messagebox, filedialog

import numpy as np
import customtkinter as ctk
from PIL import Image, ImageGrab, ImageOps, ImageTk, ImageFilter

from pynput import keyboard


# ---------------------------------------------------------------- 基础路径

def draw_app_icon(size=256):
    """程序图标：深色圆角底 + 金色四角取景框 + 中心青色识别点。"""
    from PIL import ImageDraw
    S = int(size)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = int(S * 0.22)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=r, fill=(18, 16, 26, 255))
    d.rounded_rectangle([int(S * .03), int(S * .03), S - int(S * .03) - 1, S - int(S * .03) - 1],
                        radius=int(r * .9), outline=(60, 54, 74, 255),
                        width=max(1, int(S * .008)))
    m = int(S * 0.18)
    arm = int(S * 0.20)
    w = max(2, int(S * 0.055))
    gold = (212, 184, 120, 255)
    for pts in (
        [(m, m + arm), (m, m), (m + arm, m)],
        [(S - m - arm, m), (S - m, m), (S - m, m + arm)],
        [(m, S - m - arm), (m, S - m), (m + arm, S - m)],
        [(S - m - arm, S - m), (S - m, S - m), (S - m, S - m - arm)],
    ):
        d.line(pts, fill=gold, width=w, joint="curve")

    cx = cy = S // 2
    glow_r = int(S * 0.105)
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for i in range(10, 0, -1):
        rr = glow_r + i * max(1, S // 128)
        a = int(22 * (11 - i) / 10)
        gd.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=(95, 208, 200, a))
    img = Image.alpha_composite(img, glow)
    d = ImageDraw.Draw(img)
    dot = max(2, int(S * 0.085))
    d.ellipse([cx - dot, cy - dot, cx + dot, cy + dot], fill=(95, 208, 200, 255))
    hl = max(1, int(dot * 0.35))
    d.ellipse([cx - dot // 3 - hl // 2, cy - dot // 3 - hl // 2,
               cx - dot // 3 + hl // 2, cy - dot // 3 + hl // 2],
              fill=(230, 255, 252, 190))
    return img


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = app_dir()


def resource_path(name):
    """打包成 exe 后，随包资源解压在 sys._MEIPASS；源码运行时就在脚本目录。"""
    base = getattr(sys, "_MEIPASS", APP_DIR)
    return os.path.join(base, name)


LOG_DIR = os.path.join(APP_DIR, "logs")
SHOT_DIR = os.path.join(APP_DIR, "shots")
CONFIG_PATH = os.path.join(APP_DIR, "ocr_trigger_config.json")
SAMPLE_DIR = os.path.join(APP_DIR, "samples")
PROFILE_DIR = os.path.join(APP_DIR, "配置包")     # 手动导出/导入的往返目录
BACKUP_DIR = os.path.join(APP_DIR, "备份")        # 导入前自动备份
SAMPLE_PATH = os.path.join(APP_DIR, "sample_region.png")   # 旧版单样本，启动时迁移
SHOW_FLAG = os.path.join(APP_DIR, "show.flag")             # 外部请求显示界面的标记
# ---------------------------------------------------------------- 多语言
# 中文原文直接当词表 key：切英文时查表，查不到就原样显示，
# 所以漏翻只会留一行中文，不会让界面崩。
LANG = "zh"          # zh / en，由配置里的 lang 决定，界面右上角可切换

STRINGS_EN = {
    # —— 设置窗口
    "设置": "Settings",
    "配色主题": "Color theme",
    "界面语言": "Language",
    "快捷操作": "Actions",
    "打开配置目录": "Open config folder",
    "恢复默认窗口大小": "Reset window size",
    "关于": "About",
    "配色已切换为 %s": "Theme switched to %s",
    "监测中不能切换配色，先按停止": "Stop monitoring before switching theme",
    "当前": "current",
    "关闭": "Close",
    # —— 顶栏
    "流放之路 · 像素哨兵": "POE PixelSentinel",
    "  定时截图 · 判定命中 · 自动按键": "  Capture · Detect · Auto Key",
    "日志": "Log",
    "流放之路 · 像素哨兵（双击显示界面）": "POE PixelSentinel (double-click to show)",

    # —— 监控组
    "监控组": "Groups",
    "独立配置": "per-group",
    "启用本组（不勾选则保留配置，但不参与监测）":
        "Enable this group (config kept, skipped when off)",
    "·停": "·off",
    " · 停用": " · off",
    " · 未设": " · no area",
    " · %d次": " · %dx",

    # —— 快捷键条
    "开始": "Start",
    "停止": "Stop",
    "界面": "UI",
    "录制": "Rec",

    # —— 识别区域
    "① 识别区域": "① Capture Region",
    "框选屏幕区域": "Select Area",
    "清除": "Clear",
    "未选择区域": "No region",
    "当前画面": "Live View",
    "（框选后显示）": "(after selection)",
    "样本库": "Samples",
    "未采集": "none",
    "＋ 采集样本": "+ Sample",
    "测一次": "Test",
    "清空样本": "Clear",
    "保存截图": "Save Shot",
    "图像预处理": "Pre-processing",
    "降噪": "Denoise",
    "对比度": "Contrast",
    "锐化": "Sharpen",
    "纯黑白（Otsu）": "B/W (Otsu)",
    "启用精细预处理": "Advanced pre-processing",
    "识别：-": "OCR: -",
    "拖拽鼠标框选要判定的数字区域        Esc 取消":
        "Drag to select the area to watch        Esc to cancel",

    # —— 判定方式
    "② 判定方式": "② Detection",
    "样本比对": "Template",
    "OCR 识别": "OCR",
    "目标数字": "Target",
    "OCR 模式下识别到这个数就触发": "Triggers when OCR reads this",
    "相似度阈值": "Threshold",
    "样本模式：0.70~0.95，越小越易触发（默认 0.80）":
        "0.70-0.95, lower = easier (default 0.80)",
    "检测间隔": "Interval",
    "毫秒，建议 300~800": "ms, 300-800 suggested",
    "触发冷却": "Cooldown",
    "毫秒，两次按键的最小间隔，防连发": "ms, min gap between keypresses",
    "触发按键": "Trigger",
    "录制触发键": "Record Key",
    " 可组合，如 ctrl+1": " combos ok, e.g. ctrl+1",
    "仅变化时按一次": "Press on change",
    "运行时隐藏窗口": "Hide while running",
    "停止后保持隐藏": "Stay hidden",
    "窗口置顶": "Always on top",
    "命中存图": "Save hit shots",
    "记录命中明细": "Log every hit",
    "默认只记启动/停止/异常；日志按 512KB×4 滚动，不会无限增长":
        "Startup/stop/errors only; log rotates at 512KB x 4",

    # —— 主按钮
    "开 始 监 测": "S T A R T",
    "停 止": "S T O P",
    "监测中...": "RUNNING...",

    # —— 提示 / 状态
    "未设置": "none",
    "%s 开始 / %s 停止 / %s 显示隐藏界面   框选区域时: 拖拽鼠标 · Esc 取消":
        "%s start / %s stop / %s show-hide    Drag to select · Esc to cancel",
    "隐藏时按 %s 叫出界面": "Hidden: press %s to show",
    "就绪：框选区域 → 把数字调到目标值时「采集样本」→ 开始监测":
        "Ready: select area → capture a sample at target value → start",
    "区域已保存，还需在目标值出现时点一次「采集样本」":
        "Area saved; capture a sample when the target value shows",
    "就绪，可按 %s 开始监测": "Ready. Press %s to start",
    "命中任意一张样本即触发；不加载 OCR，最省资源":
        "Any sample match triggers; OCR stays unloaded",
    "出现目标触发": "Target present",
    "未出现目标触发": "Target absent",
    "匹配方式": "Match mode",
    "精确": "Exact",
    "包含": "Contains",
    "某段与目标完全相等才算出现（字母忽略大小写）": "A segment equals target exactly (letters ignore case)",
    "目标作为子串出现在某段内即算出现": "Target is a substring of a segment",
    "单数字+包含：64/16 也会算出现，慎用于未出现模式": "Single digit + contains: 64/16 count as present; caution in absent mode",
    "OCR 原文: %r  tokens: %s  档位: %s": "OCR raw: %r  tokens: %s  mode: %s",
    "OCR 读为空文本（区域可能没框对）": "OCR read empty text (region may be off)",
    "未出现模式下建议勾选「仅变化时按一次」，否则会按冷却连发":
        "Absent mode: enable 'press once on change' or it repeats on cooldown",
    "0.70~0.95，分数 ≥ 阈值触发": "0.70-0.95, score ≥ threshold triggers",
    "0.80~0.92，分数 < 阈值触发": "0.80-0.92, score < threshold triggers",
    "识别到这个数就触发": "Triggers when this number is read",
    "识别不到这个数就触发（如充能未满就补喝）": "Triggers when this number is NOT read (drink when not full)",
    "与所有样本都不像时触发": "Triggers when unlike every sample",
    "OCR 按识别结果判定，不看阈值": "OCR judges by result; threshold unused",
    "仅此模式才加载 OCR；适合 0:47 / 1:10 这类多位数字；识别不到目标就触发":
        "Loads OCR; for multi-digit values; triggers when target is NOT read",
    "未出现目标 %s ✓  触发": "Target %s absent ✓  trigger",
    "仍是目标 %s，不触发": "Still target %s, no trigger",
    "[%s] 未出现目标 %s ✓  已触发 %d 次": "[%s] Target %s absent ✓  pressed %d time(s)",
    "[%s] 仍是目标 %s，不触发": "[%s] Still target %s, no trigger",
    "与所有样本都不像时触发；建议只采 1 张「正常状态」样本":
        "Triggers when unlike every sample; keep 1 'normal' sample",
    "不相似模式下建议勾选「仅变化时按一次」，否则会按冷却连发":
        "No-match: enable 'press once on change' or it repeats on cooldown",
    "不相似模式的分数最低只有 0.70（亮度变化不影响主权重），阈值请填 0.70 以上":
        "No-match scores bottom out at 0.70; set threshold above 0.70",
    "%s(不相似模式阈值需 ≥ 0.70)": "%s (no-match needs threshold ≥ 0.70)",
    "不相似 ✓ 相似度 %.3f < 阈值 %.2f，已判定触发":
        "No-match ✓ score %.3f < threshold %.2f, triggered",
    "仍相似，相似度 %.3f ≥ 阈值 %.2f，不触发":
        "Still similar: score %.3f ≥ threshold %.2f, no trigger",
    "[%s] 不相似 ✓  已触发 %d 次 (< %.2f)": "[%s] No-match ✓  pressed %d time(s) (< %.2f)",
    "[%s] 仍相似 (≥ %.2f)": "[%s] Still similar (≥ %.2f)",
    "仅此模式才加载 OCR；适合 0:47 / 1:10 这类多位数字":
        "Loads OCR; for multi-digit values like 0:47 / 1:10",
    "已切换到 %s": "Switched to %s",
    "监测中不能切组，先按停止": "Stop monitoring before switching groups",
    "监测中不能加组，先按停止": "Stop monitoring before adding a group",
    "最多 %d 组": "Max %d groups",
    "%s 已%s": "%s %s",
    "启用": "enabled",
    "停用（配置保留）": "disabled (config kept)",
    "监测中不能删组，先按停止": "Stop monitoring before deleting a group",
    "至少保留 1 组": "Keep at least 1 group",
    "删除监控组": "Delete Group",
    "确定删除「%s」？\n\n该组的区域、样本和参数会一起删掉，其他组不受影响。":
        "Delete \"%s\"?\n\nIts area, samples and settings will be removed. Other groups are unaffected.",
    "已删除 %s，当前共 %d 组": "Deleted %s, %d group(s) left",
    "删除组失败: %s": "Delete failed: %s",
    "命中明细%s写入日志": "Hit details %s be logged",
    "会": "will",
    "不再": "will no longer",
    "出错，详情见日志（点右上角「日志」）": "Error. See the log (top-right \"Log\")",
    "打开日志失败: %s": "Cannot open log: %s",
    "已取消框选": "Selection cancelled",
    "框选失败: %s": "Selection failed: %s",
    "请先停止监测再框选": "Stop monitoring before selecting an area",
    "区域已设定，请把数字调到目标值后点「采集样本」":
        "Area set. Capture a sample while the target value is shown",
    "已采集 %d 张（命中任意一张即触发）": "%d sample(s) - any match triggers",
    "点击缩略图可删除": "Click a thumbnail to delete",
    "可采多张，命中任一张即触发": "Add several; any match triggers",
    "（暂无样本）": "(no samples)",
    "请先框选区域": "Select an area first",
    "最多 %d 张样本，先点缩略图删掉旧的": "Max %d samples; delete one first",
    "截图失败": "Capture failed",
    "样本已加入（第 %d 张），可继续采或开始监测":
        "Sample #%d added; add more or start",
    "样本 +1，当前 %d 张；命中任意一张都会触发":
        "Sample +1, %d total; any match triggers",
    "采集样本失败: %s": "Capture failed: %s",
    "已加载 %d 张样本": "Loaded %d sample(s)",
    "删除样本": "Delete Sample",
    "删除第 %d 张样本？": "Delete sample #%d?",
    "已删除，样本剩 %d 张": "Deleted, %d sample(s) left",
    "样本库已经是空的": "No samples to clear",
    "清空样本": "Clear Samples",
    "清空全部 %d 张样本？": "Clear all %d sample(s)?",
    "样本库已清空": "Samples cleared",
    "样本库是空的，请先点「采集样本」": "No samples yet - click \"+ Sample\"",
    "最佳匹配 第%d张  相似度 %.3f  (NCC %.2f / 重合 %.2f)":
        "Best #%d  score %.3f  (NCC %.2f / IoU %.2f)",
    "比对失败": "Comparison failed",
    "命中 ✓ 第%d张 达到阈值 %.2f": "HIT ✓ #%d reached %.2f",
    "未命中，最高分 %.3f（第%d张），阈值 %.2f":
        "No hit, best %.3f (#%d), threshold %.2f",
    "OCR 识别中…": "Running OCR…",
    "识别失败: %s": "OCR failed: %s",
    "OCR 失败（详情见日志）": "OCR failed (see log)",
    "OCR 原文: %r": "OCR text: %r",
    "命中 %s ✓": "HIT %s ✓",
    "未命中（识别到: %s）": "No hit (read: %s)",
    "无": "none",
    "OCR 完成": "OCR done",
    "还没有可保存的截图": "No screenshot to save",
    "已保存: %s": "Saved: %s",
    "请按下新的%s键（Esc 取消，可组合如 ctrl+f7）":
        "Press the new %s key (Esc to cancel, e.g. ctrl+f7)",
    "请按下触发键（Esc 取消，可组合如 ctrl+1）":
        "Press the trigger key (Esc to cancel, e.g. ctrl+1)",
    "另一个快捷键": "another hotkey",
    "某个组的触发键": "a group trigger key",
    "快捷键冲突": "Hotkey Conflict",
    "%s 与已设的%s相同，可能互相干扰。\n\n仍要使用这个键吗？":
        "%s is already used by %s and may conflict.\n\nUse it anyway?",
    "已取消": "Cancelled",
    "已设定%s键: %s，立即生效": "%s key set to %s (active now)",
    "%s 与开始/停止键相同，监测中会互相干扰。\n\n仍要使用这个键吗？":
        "%s equals a start/stop hotkey and may conflict.\n\nUse it anyway?",
    "触发键重复": "Duplicate Trigger Key",
    "%s 与 %s 的触发键相同，两组会按下同一个键。\n\n仍要使用吗？":
        "%s is the same trigger as %s - both would press it.\n\nUse it anyway?",
    "%s 的触发键已设为: %s": "%s trigger set to %s",
    "已取消录制": "Recording cancelled",
    "键盘监听启动失败: %s": "Keyboard listener failed: %s",
    "检测间隔请填 50~10000 毫秒": "Interval must be 50-10000 ms",
    "触发冷却请填 0~60000 毫秒": "Cooldown must be 0-60000 ms",
    "相似度阈值请填 0.3~1.0": "Threshold must be 0.3-1.0",
    "请填写目标数字": "Enter a target number",
    "%s(已停用)": "%s (disabled)",
    "%s(无触发键)": "%s (no trigger key)",
    "%s(无样本)": "%s (no samples)",
    "%s(参数错误)": "%s (bad settings)",
    "%s(参数超出范围)": "%s (settings out of range)",
    "没有可运行的组（%s）：先框选区域并采集样本":
        "No runnable group (%s): select an area and capture samples",
    "请先框选区域并采集样本": "Select an area and capture samples first",
    "OCR 组件不可用: %s": "OCR unavailable: %s",
    "监测中：%s 每 %dms 判定一次，命中就按 [%s]":
        "Running: %s every %dms, presses [%s] on hit",
    "监测中：%d 组并行，各自独立判定与按键":
        "Running: %d groups in parallel, each with its own trigger",
    "未参与运行的组: %s": "Not running: %s",
    "已停止": "Stopped",
    "已停止，仍在后台运行；按 %s 显示界面":
        "Stopped, still in background; press %s to show",
    "监测中不能切换语言，先按停止": "Stop monitoring before switching language",
    "界面语言已切换为英文": "Language switched to English",
    "界面语言已切换为中文": "界面语言已切换为中文",
    "[%s] 相似度: %s": "[%s] score: %s",
    "[%s] 命中 ✓  已触发 %d 次 (阈值 %.2f)":
        "[%s] HIT ✓  %d press(es) (threshold %.2f)",
    "[%s] 未命中 (阈值 %.2f)": "[%s] no hit (threshold %.2f)",
    "[%s] 命中 %s ✓  已触发 %d 次": "[%s] HIT %s ✓  %d press(es)",
    "[%s] 未命中": "[%s] no hit",

    # —— 配置包
    "导出配置包": "Export Profile",
    "导入配置包": "Import Profile",
    "配置包含全部组参数与样本图，换游戏一键还原":
        "One file holds all groups + sample images",
    "像素哨兵配置": "PoePixelSentinel_Profile",
    "选择要导出的配置包": "Save profile as",
    "选择要导入的配置包": "Open profile",
    "配置包": "Profile",
    "压缩包": "Zip archive",
    "所有文件": "All files",
    "打开备份": "Backups",
    "程序目录": "Program folder",
    "配置包含全部组与样本图": "All groups + sample images",
    "打开备份目录失败：%s": "Cannot open backup folder: %s",
    "打开程序目录失败：%s": "Cannot open program folder: %s",
    "配置包已导入：%d 组 / %d 张样本；旧配置已存为 %s":
        "Imported %d groups / %d samples; previous saved as %s",
    "配置包已导出：%s（%d 组 / %d 张样本）":
        "Profile exported: %s (%d groups / %d samples)",
    "配置包格式不正确，缺少 config.json": "Invalid profile: config.json missing",
    "配置包没有有效的组配置": "Invalid profile: no usable groups",
    "配置包已导入：%d 组 / %d 张样本，已还原":
        "Profile imported: %d groups / %d samples restored",
    "监测中不能导入配置，先按停止": "Stop monitoring before importing",
    "导出失败：%s": "Export failed: %s",
    "导入失败：%s": "Import failed: %s",

    # —— 血量下降模式
    "血量下降": "HP Level",
    "按红色占比判断血量；采 1 张满血样本，低于比例即触发":
        "Triggers by red pixel ratio; capture 1 full-HP sample",
    "低于满血 %.0f%% 触发（建议 85~95）": "HP < %.0f%% of full (85~95 suggested)",
    "当前红色占比 %.1f%%，满血基准 %.1f%%":
        "red %.1f%%, full-HP baseline %.1f%%",
    "掉血 ✓ 血量约 %.0f%%，低于 %.0f%% 触发线":
        "HP drop ✓  ~%.0f%% of full (< %.0f%% line)",
    "满血，血量约 %.0f%%，未到 %.0f%% 触发线":
        "Full HP ~%.0f%%, above %.0f%% line",
    "样本里几乎没有红色像素，请重新框选血球区域":
        "No red pixels in sample; reselect the orb area",
    "[%s] 血量: %s": "[%s] HP: %s",
    "[%s] 掉血 ✓  已按 %d 次": "[%s] HP drop ✓  %d press(es)",
    "[%s] 满血（触发线 %.0f%%）": "[%s] full HP (line %.0f%%)",

    # —— 托盘
    "显示界面": "Show Window",
    "开始监测": "Start Monitoring",
    "停止监测": "Stop Monitoring",
    "退出": "Exit",
}


def tr(s):
    """中文原文作 key 查英文表；没有译文就原样返回。"""
    if LANG == "zh":
        return s
    return STRINGS_EN.get(s, s)


def apply_lang(lang):
    """把配置里的语言落到全局，必须在建任何控件之前调用。"""
    global LANG
    LANG = "en" if str(lang).lower().startswith("en") else "zh"


def group_name(i):
    """组名跟随当前语言。"""
    return ("Group %d" % (i + 1)) if LANG == "en" else ("组 %d" % (i + 1))


def group_tab_text(i, g, narrow):
    """组标签文字：窄模式用缩写，宽模式显示停用 / 未设 / 命中计数。"""
    if narrow:
        base = ("G%d" % (i + 1)) if LANG == "en" else ("组%d" % (i + 1))
        if not g.get("enabled", True):
            base += tr("·停")
        elif g.get("hit_count"):
            base += "·%d" % g["hit_count"]
        return base
    base = g.get("name") or group_name(i)
    if not g.get("enabled", True):
        base += tr(" · 停用")
    if not g.get("region"):
        base += tr(" · 未设")
    elif g.get("hit_count"):
        base += tr(" · %d次") % g["hit_count"]
    return base


def list_sep():
    """列举分隔符：中文用顿号，英文用逗号。"""
    return "、" if LANG == "zh" else ", "


WIN_TITLE = "流放之路 · 像素哨兵"
APP_USER_MODEL_ID = "Wujigiegie.PoePixelSentinel"   # 任务栏身份，须与快捷方式里的 AppID 一致
MAX_SAMPLES = 6
MAX_GROUPS = 6
WIN_W = 660
WIN_H = 1090

os.makedirs(LOG_DIR, exist_ok=True)
os.makedirs(SHOT_DIR, exist_ok=True)
os.makedirs(SAMPLE_DIR, exist_ok=True)

# 日志：滚动写入，单文件 512 KB × 4 份，总量上限约 2 MB。
# 默认只记录启动、停止、异常这类关键事件；每次命中的明细要勾「记录命中明细」才写。
LOG_FILE = os.path.join(LOG_DIR, "ocr_trigger.log")
_log_handler = logging.handlers.RotatingFileHandler(
    LOG_FILE, maxBytes=512 * 1024, backupCount=3, encoding="utf-8")
_log_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
log = logging.getLogger("PoePixelSentinel")
log.setLevel(logging.INFO)
log.addHandler(_log_handler)
log.propagate = False

VERBOSE_LOG = False          # 是否记录每次命中/每轮判定，由界面开关控制


# ---------------------------------------------------------------- 外观

BG = "#141110"
CARD = "#1E1917"
CARD2 = "#2A2320"
RED = "#C0392B"
RED_HOVER = "#D0453A"
RED_DARK = "#7A231B"
GOLD = "#D9A441"
GOLD_DIM = "#A08F63"
CYAN = "#D9A441"
TEXT = "#EDE4D8"
TEXT_DIM = "#C6B9AA"
BORDER = "#4A3B34"
BORDER_HI = "#6B544A"
GREEN = "#93C08A"
ORANGE = "#E08A4A"

# ---- 可切换配色主题（键必须齐全，apply_theme 会整表覆盖模块变量）
HOVER = "#3A2E29"
BTN_TEXT = "#F5EDE0"
DANGER = "#E0736A"
DEL_BORDER = "#8A4740"
DEL_TEXT = "#E39B90"
BAR = "#1E1917"

CURRENT_THEME = "玄纁朱砂"

THEMES = {
    "墨玉青瓷": {
        "BG": "#0E1413", "CARD": "#16201E", "CARD2": "#1E2B28", "BAR": "#16201E",
        "RED": "#2F6F63", "RED_HOVER": "#3B8879", "RED_DARK": "#1F4A43",
        "GOLD": "#D9BE7E", "GOLD_DIM": "#A08F63", "CYAN": "#A8C3A0",
        "TEXT": "#E8E3D9", "TEXT_DIM": "#B7C2BA",
        "BORDER": "#3A544C", "BORDER_HI": "#547A6C",
        "GREEN": "#86C99A", "ORANGE": "#D9A441",
        "HOVER": "#2A3B36", "BTN_TEXT": "#F2F0E6", "DANGER": "#D97A6E",
        "DEL_BORDER": "#7A4A42", "DEL_TEXT": "#D99086",
    },
    "玄纁朱砂": {
        "BG": "#141110", "CARD": "#1E1917", "CARD2": "#2A2320", "BAR": "#1E1917",
        "RED": "#C0392B", "RED_HOVER": "#D0453A", "RED_DARK": "#7A231B",
        "GOLD": "#D9A441", "GOLD_DIM": "#A08F63", "CYAN": "#D9A441",
        "TEXT": "#EDE4D8", "TEXT_DIM": "#C6B9AA",
        "BORDER": "#4A3B34", "BORDER_HI": "#6B544A",
        "GREEN": "#93C08A", "ORANGE": "#E08A4A",
        "HOVER": "#3A2E29", "BTN_TEXT": "#F5EDE0", "DANGER": "#E0736A",
        "DEL_BORDER": "#8A4740", "DEL_TEXT": "#E39B90",
    },
    "曜石靛蓝": {
        "BG": "#0B0D12", "CARD": "#141821", "CARD2": "#1C222E", "BAR": "#141821",
        "RED": "#4C6FFF", "RED_HOVER": "#6480FF", "RED_DARK": "#2A3F8F",
        "GOLD": "#7FA6FF", "GOLD_DIM": "#6B86B8", "CYAN": "#39D0C8",
        "TEXT": "#E6E9F0", "TEXT_DIM": "#A8B4C8",
        "BORDER": "#2A3444", "BORDER_HI": "#3E4C63",
        "GREEN": "#3DD68C", "ORANGE": "#F5A524",
        "HOVER": "#1F2836", "BTN_TEXT": "#EEF1F7", "DANGER": "#F2555A",
        "DEL_BORDER": "#6E3540", "DEL_TEXT": "#FF8A92",
    },
    "炭褐铜金": {
        "BG": "#121011", "CARD": "#1B1718", "CARD2": "#262021", "BAR": "#1B1718",
        "RED": "#8E3B33", "RED_HOVER": "#A6483E", "RED_DARK": "#5C241E",
        "GOLD": "#D4B878", "GOLD_DIM": "#A08F63", "CYAN": "#C9A87C",
        "TEXT": "#E8E3D9", "TEXT_DIM": "#B8A99A",
        "BORDER": "#453732", "BORDER_HI": "#62504A",
        "GREEN": "#8FBF8A", "ORANGE": "#D99A55",
        "HOVER": "#3A2C28", "BTN_TEXT": "#F3EAD8", "DANGER": "#D06A5E",
        "DEL_BORDER": "#8A4740", "DEL_TEXT": "#E39B90",
    },
}

THEME_ORDER = ["墨玉青瓷", "玄纁朱砂", "曜石靛蓝", "炭褐铜金"]

THEME_LABEL = {
    "墨玉青瓷": ("墨玉青瓷", "Jade Celadon"),
    "玄纁朱砂": ("玄纁朱砂", "Cinnabar Gold"),
    "曜石靛蓝": ("曜石靛蓝", "Obsidian Indigo"),
    "炭褐铜金": ("炭褐铜金", "Charcoal Copper"),
}


def apply_theme(name):
    """整表覆盖模块级颜色变量；界面重建由调用方负责。"""
    global CURRENT_THEME
    t = THEMES.get(name)
    if not t:
        return False
    globals().update(t)
    CURRENT_THEME = name
    return True


FONT_TITLE = ("Microsoft YaHei UI", 22, "bold")
FONT_SUB = ("Microsoft YaHei UI", 12)
FONT_LABEL = ("Microsoft YaHei UI", 14)
FONT_SMALL = ("Microsoft YaHei UI", 12)
FONT_SECTION = ("Microsoft YaHei UI", 14, "bold")
FONT_MONO = ("Consolas", 14)
FONT_MONO_S = ("Consolas", 12)
FONT_BTN = ("Microsoft YaHei UI", 14, "bold")

DEFAULT_CONFIG = {
    "hotkey_start": "f7",
    "hotkey_stop": "f10",
    "hotkey_show": "f6",        # 显示/隐藏界面（隐藏状态下叫回窗口）
    "groups": [],               # 多监控组；空则由下面的旧字段迁移出一组
    "trigger_key": "1",
    "region": None,
    "target": "1",
    "interval": 500,
    "cooldown": 1000,
    "threshold": 0.80,
    "mode": "template",        # template / ocr
    "edge": False,             # False=识别到就按(带冷却)，True=仅变化时按一次
    "hide_on_run": True,
    "hide_after_stop": True,    # 停止后不弹回窗口，避免打断游戏
    "save_shots": False,        # 命中时是否存档截图（排查用，默认关）
    "verbose_log": False,       # 是否把每次命中写进日志（默认只记启动/停止/异常）
    "lang": "zh",               # 界面语言：zh / en
    "theme": "玄纁朱砂",         # 配色主题名，见 THEMES
    "topmost": True,
    "geometry": None,
    "ocr_prep": None,           # OCR 预处理参数（降噪/对比度/锐化/二值化），缺省回退 DEFAULT_OCR_PREP
}


# ---------------------------------------------------------------- DPI

def enable_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def set_app_user_model_id():
    """给本进程一个独立身份。

    源码方式跑时进程是 pythonw.exe，Windows 默认按可执行文件分组，
    任务栏按钮就会显示成“Python”和解释器图标；固定到任务栏固定的是
    python.exe，名字和图标都改不掉。设置显式 AppUserModelID 后，
    任务栏改用窗口标题 + 窗口图标（iconbitmap 设的 app.ico）来显示。
    必须赶在创建任何窗口之前调用。
    """
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        log.info("AppUserModelID = %s", APP_USER_MODEL_ID)
    except Exception as e:
        log.warning("设置 AppUserModelID 失败：%s", e)


# ---------------------------------------------------------------- OCR（仅多位数字模式）

OCR_OK = False          # 懒加载：只有切到 OCR 模式才导入 winrt 组件
OCR_ERR = ""
OCR_MOD = {}


def ensure_ocr():
    """按需加载 Windows OCR 组件（样本模式下完全不加载，省内存）。"""
    global OCR_OK, OCR_ERR
    if OCR_OK:
        return True
    try:
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.graphics.imaging import BitmapDecoder
        from winrt.windows.storage.streams import InMemoryRandomAccessStream, DataWriter
        OCR_MOD.update({
            "OcrEngine": OcrEngine,
            "BitmapDecoder": BitmapDecoder,
            "InMemoryRandomAccessStream": InMemoryRandomAccessStream,
            "DataWriter": DataWriter,
        })
        OCR_OK = True
        OCR_ERR = ""
        log.info("OCR 组件已按需加载")
    except Exception as e:      # pragma: no cover
        OCR_OK = False
        OCR_ERR = str(e)
        log.error("winrt OCR 导入失败: %s", e)
    return OCR_OK


def _pil_to_png_bytes(img):
    buf = __import__("io").BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def _ocr_png_bytes(data):
    OcrEngine = OCR_MOD["OcrEngine"]
    BitmapDecoder = OCR_MOD["BitmapDecoder"]
    InMemoryRandomAccessStream = OCR_MOD["InMemoryRandomAccessStream"]
    DataWriter = OCR_MOD["DataWriter"]
    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream.get_output_stream_at(0))
    writer.write_bytes(data)
    await writer.store_async()
    await writer.flush_async()
    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()
    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise RuntimeError("系统没有可用的 OCR 语言包")
    result = await engine.recognize_async(bitmap)
    return result.text


# OCR 预处理默认参数（可在界面调整并持久化到配置 ocr_prep）
DEFAULT_OCR_PREP = {
    "enabled": False,   # 总开关：关=轻量旧版（放大→灰度→对比度），开=增强链路（降噪/锐化/二值化可调）
    "denoise": 0.8,      # 高斯降噪半径（像素），0 = 关闭
    "contrast": 1.0,    # autocontrast 两端截断百分比
    "sharpen": 100,     # UnsharpMask 锐化强度%，0 = 关闭
    "binarize": False,  # Otsu 纯黑白，默认关（硬二值化有吃掉细笔画/末位的风险）
}


def _merge_prep(params):
    p = dict(DEFAULT_OCR_PREP)
    if isinstance(params, dict):
        for k, v in params.items():
            if k in p:
                p[k] = v
    return p


def _otsu_threshold(gray):
    """Otsu 全局阈值：最大化类间方差，返回二值化后的 L 图（numpy 手写，无 OpenCV 依赖）。"""
    a = np.asarray(gray)
    hist = np.bincount(a.ravel(), minlength=256)
    total = a.size
    sumg = np.dot(np.arange(256), hist)
    wB = 0
    sumB = 0.0
    best = 0.0
    th = 127
    for t in range(256):
        wB += hist[t]
        if wB == 0:
            continue
        wF = total - wB
        if wF == 0:
            break
        sumB += t * hist[t]
        mB = sumB / wB
        mF = (sumg - sumB) / wF
        v = wB * wF * (mB - mF) ** 2
        if v > best:
            best = v
            th = t
    return Image.fromarray(((a > th).astype(np.uint8) * 255))


def ocr_preprocess(img, params=None):
    """OCR 前预处理。
    enabled=False（默认）：轻量旧版——放大 → 灰度 → 对比度拉伸，不降噪/不锐化/不二值化。
    enabled=True：增强链路——放大 → 灰度 → 降噪 → 对比度 → 锐化 →（可选）Otsu 二值化。
    """
    p = _merge_prep(params)
    w, h = img.size
    scale = 3 if w < 300 else 2
    big = img.resize((max(1, w * scale), max(1, h * scale)), Image.LANCZOS)
    g = ImageOps.grayscale(big)
    if not p.get("enabled", False):
        # 轻量旧版：仅对比度拉伸，开销最小（阶段 0 已验证可用）
        return ImageOps.autocontrast(g, cutoff=1.0)
    if p["denoise"] and float(p["denoise"]) > 0:
        g = g.filter(ImageFilter.GaussianBlur(float(p["denoise"])))
    g = ImageOps.autocontrast(g, cutoff=float(p["contrast"]))
    if p["sharpen"] and float(p["sharpen"]) > 0:
        g = g.filter(ImageFilter.UnsharpMask(radius=1.0, percent=int(round(float(p["sharpen"]))), threshold=0))
    if p["binarize"]:
        g = _otsu_threshold(g)
    return g


def ocr_pil_image(img, loop, invert=False, params=None):
    proc = ocr_preprocess(img, params)
    if invert:
        proc = ImageOps.invert(proc)
    text = loop.run_until_complete(_ocr_png_bytes(_pil_to_png_bytes(proc)))
    return text or ""


TOKEN_RE = re.compile(r"\d+(?:\.\d+)?|[A-Za-z]+|[\u4e00-\u9fff]+")


def normalize_text(text, digit_mode=True):
    t = unicodedata.normalize("NFKC", text or "")
    t = t.replace("\n", "").replace("\r", "").replace(" ", "")
    if digit_mode:
        # 纯数字模式才做形近纠错；字母/汉字模式跳过，避免 OMG→0MG、ill→111
        t = t.replace("O", "0").replace("o", "0")
        t = t.replace("l", "1").replace("I", "1").replace("|", "1")
    t = t.replace("，", ",").replace("。", ".")
    return t


def _target_kind(target):
    """目标是纯数字（含小数）→ 'digit'；字母/汉字/混合 → 'text'。"""
    t = unicodedata.normalize("NFKC", target or "").strip()
    return "digit" if re.fullmatch(r"\d+(?:\.\d+)?", t) else "text"


def extract_tokens(text, digit_mode=True):
    """切出 token 列表：数字 / 字母 / 汉字连续段。返回 (tokens, 归一化全文)。"""
    t = normalize_text(text, digit_mode=digit_mode)
    return TOKEN_RE.findall(t), t


def value_matches(tokens, target, match_mode="exact"):
    """token 级匹配，返回 (是否命中, tokens)。
    exact：某个 token 与目标完全相等（字母忽略大小写）。
    contains：目标作为子串出现在某个 token 内（字母忽略大小写）。
    不再做整段数字串相等比较——既避免 1:10 被误判成 1，也避免多识别出一个数字
    就把目标整体排除。
    """
    if not target or not tokens:
        return False, tokens
    kind = _target_kind(target)
    tgt = unicodedata.normalize("NFKC", target or "").strip()
    if kind == "digit":
        tgt = tgt.replace("O", "0").replace("o", "0") \
                 .replace("l", "1").replace("I", "1").replace("|", "1")
    if not tgt:
        return False, tokens
    if kind == "text":
        tgt_cmp = tgt.lower()
        for tok in tokens:
            tok_cmp = tok.lower()
            if match_mode == "exact" and tok_cmp == tgt_cmp:
                return True, tokens
            if match_mode == "contains" and tgt_cmp in tok_cmp:
                return True, tokens
    else:
        for tok in tokens:
            if match_mode == "exact" and tok == tgt:
                return True, tokens
            if match_mode == "contains" and tgt in tok:
                return True, tokens
    return False, tokens


# ---------------------------------------------------------------- 样本比对

def to_gray_array(img, target_size=None):
    im = img.convert("L")
    if target_size and im.size != target_size:
        im = im.resize(target_size, Image.BILINEAR)
    return np.asarray(im, dtype=np.float32)


def red_ratio(img):
    """红色像素占比（0~1）。血球液面高度判据：对液体流动纹理不敏感，远稳于相似度。"""
    a = np.asarray(img.convert("RGB"), dtype=np.float32)
    R, G, B = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    m = (R > 90) & (R > G * 1.6) & (R > B * 1.6)
    return float(m.mean())


def compare_images(ref_arr, cur_arr, max_shift=2):
    """返回 (score, ncc, iou)。含小幅位移搜索，抗轻微抖动。"""
    h, w = ref_arr.shape
    cur = cur_arr
    if cur.shape != ref_arr.shape:
        cur = np.asarray(
            Image.fromarray(cur.astype(np.uint8)).resize((w, h), Image.BILINEAR),
            dtype=np.float32)

    a = ref_arr - ref_arr.mean()
    a_norm = float(np.sqrt((a * a).sum()))

    pad = max_shift
    padded = np.pad(cur, pad, mode="edge")
    best_ncc = -1.0
    best_iou = 0.0

    ref_mask = ref_arr > 150
    ref_sum = int(ref_mask.sum())

    for dy in range(0, 2 * pad + 1):
        for dx in range(0, 2 * pad + 1):
            win = padded[dy:dy + h, dx:dx + w]
            b = win - win.mean()
            b_norm = float(np.sqrt((b * b).sum()))
            denom = a_norm * b_norm
            ncc = float((a * b).sum() / denom) if denom > 1e-6 else -1.0
            if ncc > best_ncc:
                best_ncc = ncc

            mask = win > 150
            union = int((ref_mask | mask).sum())
            if union > 0:
                iou = float((ref_mask & mask).sum()) / union
                if iou > best_iou:
                    best_iou = iou

    if ref_sum == 0:
        return 0.0, 0.0, 0.0
    score = 0.7 * max(0.0, best_ncc) + 0.3 * best_iou
    return score, best_ncc, best_iou


# ---------------------------------------------------------------- 键盘辅助

def key_to_str(key):
    if isinstance(key, keyboard.KeyCode):
        if key.char and key.char.isprintable():
            return key.char.lower()
        return str(key.vk)
    name = str(key).replace("Key.", "")
    pretty = {
        "ctrl_l": "ctrl", "ctrl_r": "ctrl",
        "shift_l": "shift", "shift_r": "shift",
        "alt_l": "alt", "alt_r": "alt",
        "cmd": "win", "space": "space", "enter": "enter",
        "esc": "esc", "tab": "tab", "backspace": "backspace",
    }
    return pretty.get(name, name)


# ---------------------------------------------------------------- 按键按下登记表
# 记录"程序自己按下、还没抬起"的键。任何异常路径、进程退出，都靠这张表兜底抬起，
# 避免按键残留在按下状态（系统会自动重复，程序退出后游戏里还在不停按）。
_INFLIGHT = {}
_INFLIGHT_LOCK = threading.Lock()


def _inflight_add(k):
    try:
        with _INFLIGHT_LOCK:
            _INFLIGHT[str(k)] = time.time()
    except Exception:
        pass


def _inflight_discard(k):
    try:
        with _INFLIGHT_LOCK:
            _INFLIGHT.pop(str(k), None)
    except Exception:
        pass


def _inflight_drain(max_age=0.0):
    """取出并清空登记表；max_age>0 时只取超龄的（防误伤正在进行中的正常按键）。"""
    now = time.time()
    out = []
    try:
        with _INFLIGHT_LOCK:
            for k, t in list(_INFLIGHT.items()):
                if now - t >= max_age:
                    out.append(k)
                    _INFLIGHT.pop(k, None)
    except Exception:
        pass
    return out


def str_to_keys(s):
    parts = s.split("+")
    result = []
    mod_map = {
        "ctrl": keyboard.Key.ctrl_l, "ctrl_l": keyboard.Key.ctrl_l,
        "ctrl_r": keyboard.Key.ctrl_r,
        "shift": keyboard.Key.shift_l, "shift_l": keyboard.Key.shift_l,
        "shift_r": keyboard.Key.shift_r,
        "alt": keyboard.Key.alt_l, "alt_l": keyboard.Key.alt_l,
        "alt_r": keyboard.Key.alt_r,
        "win": keyboard.Key.cmd, "cmd": keyboard.Key.cmd, "meta": keyboard.Key.cmd,
        "space": keyboard.Key.space, "enter": keyboard.Key.enter,
        "esc": keyboard.Key.esc, "tab": keyboard.Key.tab,
        "backspace": keyboard.Key.backspace,
    }
    for p in parts:
        p = p.strip().lower()
        if not p:
            continue
        if p in mod_map:
            result.append(mod_map[p])
        elif len(p) == 1:
            result.append(keyboard.KeyCode.from_char(p))
        else:
            result.append(getattr(keyboard.Key, p, None))
    return [k for k in result if k is not None]


# ---------------------------------------------------------------- 区域框选

class RegionPicker:
    """全屏暗化遮罩 + 拖拽框选"""

    def __init__(self, master, on_done, on_cancel=None):
        self.master = master
        self.on_done = on_done
        self.on_cancel = on_cancel

        self.shot = ImageGrab.grab()
        self.shot_w, self.shot_h = self.shot.size

        self.top = tk.Toplevel(master)
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.sw = self.top.winfo_screenwidth()
        self.sh = self.top.winfo_screenheight()
        self.kx = self.sw / self.shot_w if self.shot_w else 1
        self.ky = self.sh / self.shot_h if self.shot_h else 1

        self.top.geometry("%dx%d+0+0" % (self.sw, self.sh))
        self.top.configure(bg="#000000")

        dark = Image.eval(self.shot.convert("RGB"), lambda p: int(p * 0.32))
        if abs(self.kx - 1) > 1e-6 or abs(self.ky - 1) > 1e-6:
            dark = dark.resize((self.sw, self.sh), Image.LANCZOS)
        self.dark_photo = ImageTk.PhotoImage(dark)

        self.canvas = tk.Canvas(self.top, width=self.sw, height=self.sh,
                                highlightthickness=0, bg="#000000", cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_image(0, 0, anchor="nw", image=self.dark_photo)

        self.canvas.create_rectangle(0, 0, self.sw, 46, fill=BAR, outline="")
        self.canvas.create_text(
            self.sw // 2, 23,
            text=tr("拖拽鼠标框选要判定的数字区域        Esc 取消"),
            fill="#D9A441", font=("Microsoft YaHei UI", 14, "bold"))

        self.x0 = self.y0 = None
        self.rect_id = self.size_id = None

        self.canvas.bind("<ButtonPress-1>", self._on_down)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_up)
        self.top.bind("<Escape>", self._cancel)
        self.top.focus_force()
        try:
            self.top.grab_set()
        except Exception:
            pass

    def _on_down(self, e):
        self.x0, self.y0 = e.x, e.y
        for item in (self.rect_id, self.size_id):
            if item:
                self.canvas.delete(item)

    def _on_drag(self, e):
        if self.x0 is None:
            return
        x1, x2 = sorted((self.x0, e.x))
        y1, y2 = sorted((self.y0, e.y))
        if self.rect_id:
            self.canvas.delete(self.rect_id)
        self.rect_id = self.canvas.create_rectangle(
            x1, y1, x2, y2, outline="#D9A441", width=2, dash=(4, 2))
        if self.size_id:
            self.canvas.delete(self.size_id)
        ty = y1 - 14 if y1 > 70 else y2 + 14
        self.size_id = self.canvas.create_text(
            x1 + 6, ty, anchor="w", text="%d × %d" % (x2 - x1, y2 - y1),
            fill="#D9A441", font=("Consolas", 12, "bold"))

    def _on_up(self, e):
        if self.x0 is None:
            return
        x1, x2 = sorted((self.x0, e.x))
        y1, y2 = sorted((self.y0, e.y))
        w, h = x2 - x1, y2 - y1
        if w < 6 or h < 6:
            self._cancel()
            return
        rx = int(x1 / self.kx) if self.kx else x1
        ry = int(y1 / self.ky) if self.ky else y1
        rw = int(w / self.kx) if self.kx else w
        rh = int(h / self.ky) if self.ky else h
        self._close()
        self.on_done((rx, ry, rw, rh))

    def _cancel(self, event=None):
        self._close()
        if self.on_cancel:
            self.on_cancel()

    def _close(self):
        try:
            self.top.grab_release()
            self.top.destroy()
        except Exception:
            pass
        try:
            self.master.deiconify()
            self.master.lift()
        except Exception:
            pass


# ---------------------------------------------------------------- 主程序

class PoeOcrApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")

        self.cfg = self._load_config()
        apply_lang(self.cfg.get("lang") or "zh")
        apply_theme(self.cfg.get("theme") or "玄纁朱砂")
        self.hotkey_start = self.cfg.get("hotkey_start") or "f7"
        self.hotkey_stop = self.cfg.get("hotkey_stop") or "f10"
        self.hotkey_show = self.cfg.get("hotkey_show") or "f6"

        # 多监控组：每组独立区域 / 样本 / 参数 / 触发键
        self.groups = self._load_groups()
        # 组名没有自定义功能，每次启动按当前语言重写，避免中文名留在英文界面
        for _i, _g in enumerate(self.groups):
            _g["name"] = group_name(_i)
        self.current_group = 0
        self.region = self.groups[0].get("region")
        self.trigger_key = self.groups[0].get("trigger_key") or "1"

        self.running = False
        self.stop_flag = False
        self.worker = None
        self._run_id = 0          # 每次启动自增，旧线程看到 id 变了就自行退出
        self._worker_alive = False  # worker 是否还没收尾（关闭窗口时要等它一下）
        self._hk_queue = queue.Queue()   # 热键事件队列：监听线程只投递，主线程消费
        self._hide_job = None      # 延迟隐藏任务的 id，可取消
        self._injecting = False
        self._mods = set()
        self._recording_global = None
        self._recording_trigger = False

        self._last_hit = False
        self._last_press_ts = 0.0
        self._shot_seq = 0
        self._last_img = None
        self._preview_photo = None
        # 抓屏互斥：ImageGrab 并发申请桌面 DC 会抢 GDI，容易拿到全黑图。
        # 多组是顺序抓的，这把锁只防界面预览/测一次与后台线程撞车。
        self._grab_lock = threading.Lock()
        # 样本库：每项 = {path, arr, img, w, h, photo}
        self._samples = []

        self._build_ui()
        self._apply_config()
        self._start_listener()
        self._poll_hotkeys()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        # 界面回调里的异常也写日志（否则 pythonw 下无声无息）
        self.report_callback_exception = self._tk_exception

        if bool(self.var_top.get()):
            try:
                self.attributes("-topmost", True)
            except Exception:
                pass

        self._tray = None
        self._icon_photos = []
        self._apply_icon()
        self._init_tray()
        self._poll_show_flag()
        # 启动时先把窗口顶到前面 2.5 秒，让人看见程序起来了；
        # 之后按“窗口置顶”设置恢复，不长期压住游戏。
        self.after(120, self._startup_flash)

    def _apply_icon(self):
        """标题栏 / 任务栏 / alt-tab 里的程序图标。

        必须用 iconbitmap(.ico)：CustomTkinter 会 after(200) 检查
        `_iconbitmap_method_called`，没标记就强行换成它自带的蓝色图标。
        iconphoto 不会置这个标记，所以会被覆盖。
        """
        ico = resource_path("app.ico")
        if os.path.exists(ico):
            try:
                self.iconbitmap(ico)
            except Exception as e:
                log.warning("iconbitmap 失败，退回 iconphoto: %s", e)
            else:
                self._set_native_icon(ico)
                return
        try:
            photos = [ImageTk.PhotoImage(draw_app_icon(s)) for s in (16, 32, 48, 64, 128, 256)]
            self._icon_photos = photos
            self.iconphoto(True, *photos)
        except Exception as e:
            log.warning("设置窗口图标失败: %s", e)

    def _set_native_icon(self, ico):
        """把 app.ico 直接塞进窗口的 ICON_BIG / ICON_SMALL。

        Tk 的 iconbitmap 设的是窗口类图标；Win10/11 任务栏按钮读的是
        ICON_BIG，源码方式运行时还可能退回 pythonw.exe 的图标，于是
        任务栏显示成默认的 Python 图标。这里用 WM_SETICON 显式覆盖。
        """
        try:
            u = ctypes.windll.user32
            u.LoadImageW.restype = ctypes.c_void_p
            u.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
                                     ctypes.c_int, ctypes.c_int, ctypes.c_uint]
            u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                       ctypes.c_size_t, ctypes.c_void_p]
            IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x10, 0x40
            hwnd = u.GetParent(self.winfo_id())
            hicon = u.LoadImageW(0, ico, IMAGE_ICON, 0, 0,
                                 LR_LOADFROMFILE | LR_DEFAULTSIZE)
            if not hicon:
                log.warning("LoadImageW 返回空，任务栏图标未能覆盖")
                return
            self._hicon = hicon                       # 保住句柄，防止被回收
            WM_SETICON = 0x0080
            u.SendMessageW(hwnd, WM_SETICON, 1, hicon)   # ICON_BIG
            u.SendMessageW(hwnd, WM_SETICON, 0, hicon)   # ICON_SMALL
            log.info("任务栏大/小图标已设为 app.ico")
        except Exception as e:
            log.warning("设置任务栏图标失败: %s", e)

    def _startup_flash(self):
        try:
            self.attributes("-topmost", True)
            self.lift()
            self.focus_force()
        except Exception:
            pass
        self.after(2500, self._restore_top_setting)

    def _restore_top_setting(self):
        try:
            if not bool(self.var_top.get()):
                self.attributes("-topmost", False)
        except Exception:
            pass

    # ------------------------------------------------ 托盘 / 找回入口
    def _tray_image(self):
        return draw_app_icon(64)

    def _init_tray(self):
        try:
            import pystray
        except Exception as e:
            log.warning("托盘图标不可用（不影响主功能）: %s", e)
            return
        try:
            menu = pystray.Menu(
                pystray.MenuItem(tr("显示界面"), lambda i, it: self.after(0, self._show_from_tray),
                                 default=True),
                pystray.MenuItem(tr("开始监测"), lambda i, it: self.after(0, self._start)),
                pystray.MenuItem(tr("停止监测"), lambda i, it: self.after(0, self._stop)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(tr("退出"), lambda i, it: self.after(0, self._on_close)),
            )
            self._tray = pystray.Icon("poe_ocr_trigger", self._tray_image(),
                                      tr("流放之路 · 像素哨兵（双击显示界面）"), menu)
            threading.Thread(target=self._tray.run, daemon=True).start()
            log.info("托盘图标已启动")
        except Exception as e:
            log.exception("托盘初始化失败: %s", e)
            self._tray = None

    def _show_from_tray(self):
        try:
            self.deiconify()
            # 强制置顶：用户配置里没勾“窗口置顶”时，普通 lift 会被全屏窗口压住，
            # 看起来就像界面没出来。收起/隐藏时会恢复成不置顶。
            self.attributes("-topmost", True)
            self.lift()
            self.focus_force()
            log.info("界面已显示（托盘/外部请求）")
        except Exception as e:
            log.exception("显示界面失败: %s", e)

    def _poll_show_flag(self):
        """别的进程（再次双击启动）会写 show.flag，这里轮询把它叫出来。"""
        try:
            if os.path.exists(SHOW_FLAG):
                try:
                    os.remove(SHOW_FLAG)
                except Exception:
                    pass
                log.info("收到外部显示请求")
                self._show_from_tray()
        except Exception:
            pass
        try:
            self.after(700, self._poll_show_flag)
        except Exception:
            pass

    # ------------------------------------------------ 配置
    def _load_config(self):
        try:
            if os.path.exists(CONFIG_PATH):
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                cfg = dict(DEFAULT_CONFIG)
                cfg.update(data or {})
                return cfg
        except Exception as e:
            log.exception("读取配置失败: %s", e)
        return dict(DEFAULT_CONFIG)

    # ------------------------------------------------ 监控组
    @staticmethod
    def _blank_group(i):
        return {
            "name": group_name(i),
            "region": None,
            "target": "1",
            "interval": 500,
            "cooldown": 1000,
            "threshold": 0.80,
            "mode": "template",
            "match_dir": "same",
            "match_mode": "exact",
            "edge": False,
            "trigger_key": "1",
            "enabled": True,
            "samples": [],
            "last_hit": False,
            "last_press_ts": 0.0,
            "hit_count": 0,
        }

    def _load_groups(self):
        """读多组配置；没有 groups 字段就从旧版单组字段迁移成组 1。"""
        raw = self.cfg.get("groups")
        if not isinstance(raw, list) or not raw:
            raw = [{
                "region": self.cfg.get("region"),
                "target": self.cfg.get("target") or "1",
                "interval": self.cfg.get("interval") or 500,
                "cooldown": self.cfg.get("cooldown") or 1000,
                "threshold": self.cfg.get("threshold") or 0.80,
                "mode": self.cfg.get("mode") or "template",
                "edge": bool(self.cfg.get("edge", False)),
                "trigger_key": self.cfg.get("trigger_key") or "1",
            }]
        groups = []
        for i, g in enumerate(raw[:MAX_GROUPS]):
            base = self._blank_group(i)
            if isinstance(g, dict):
                for k, v in g.items():
                    if k in base:
                        base[k] = v
                base["name"] = g.get("name") or base["name"]
            try:
                base["threshold"] = float(base["threshold"])
            except Exception:
                base["threshold"] = 0.80
            for k, dv in (("interval", 500), ("cooldown", 1000)):
                try:
                    base[k] = int(base[k])
                except Exception:
                    base[k] = dv
            base["target"] = str(base["target"] or "1")
            base["trigger_key"] = str(base["trigger_key"] or "1")
            base["samples"] = []
            groups.append(base)
        while len(groups) < 2:
            groups.append(self._blank_group(len(groups)))
        return groups

    def _collect_current_group(self):
        """把界面上的值写回当前组：切组、保存配置、开始监测前都要调。"""
        if not hasattr(self, "e_target"):
            return
        try:
            g = self.groups[self.current_group]
            g["region"] = self.region
            g["samples"] = self._samples
            g["trigger_key"] = self.trigger_key
            g["target"] = self.e_target.get().strip() or "1"
            g["interval"] = self._safe_int(self.e_interval.get(), 500)
            g["cooldown"] = self._safe_int(self.e_cooldown.get(), 1000)
            g["threshold"] = self._safe_float(self.e_threshold.get(), 0.80)
            g["mode"] = self.var_mode.get()
            if hasattr(self, "var_match_dir"):
                g["match_dir"] = self.var_match_dir.get()
            if hasattr(self, "var_match_mode"):
                g["match_mode"] = self.var_match_mode.get()
            g["edge"] = bool(self.var_edge.get())
            g["enabled"] = bool(self.var_group_enabled.get())
        except Exception:
            log.exception("同步当前组参数失败")

    @staticmethod
    def _group_to_json(g):
        return {k: v for k, v in g.items()
                if k not in ("samples", "last_hit", "last_press_ts", "hit_count")}

    def _save_config(self):
        try:
            self._collect_current_group()
            data = dict(self.cfg)
            g0 = self.groups[0]
            data.update({
                "hotkey_start": self.hotkey_start,
                "hotkey_stop": self.hotkey_stop,
                "hotkey_show": self.hotkey_show,
                "groups": [self._group_to_json(g) for g in self.groups],
                # 旧字段仍指向组 1，保持向后兼容
                "trigger_key": g0["trigger_key"],
                "region": g0["region"],
                "target": g0["target"],
                "interval": g0["interval"],
                "cooldown": g0["cooldown"],
                "threshold": g0["threshold"],
                "mode": g0["mode"],
                "edge": g0["edge"],
                "save_shots": bool(self.var_save_shots.get())
                if hasattr(self, "var_save_shots") else bool(self.cfg.get("save_shots")),
                "hide_on_run": bool(self.var_hide.get())
                if hasattr(self, "var_hide") else bool(self.cfg.get("hide_on_run", True)),
                "hide_after_stop": bool(self.var_hide_after_stop.get())
                if hasattr(self, "var_hide_after_stop")
                else bool(self.cfg.get("hide_after_stop", True)),
                "topmost": bool(self.var_top.get())
                if hasattr(self, "var_top") else bool(self.cfg.get("topmost", True)),
                "verbose_log": bool(self.var_verbose.get())
                if hasattr(self, "var_verbose") else bool(self.cfg.get("verbose_log", False)),
                "geometry": self.geometry(),
                "ocr_prep": self._current_prep() if hasattr(self, "var_denoise") else self.cfg.get("ocr_prep"),
            })
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            self.cfg = data
        except Exception as e:
            log.exception("保存配置失败: %s", e)

    @staticmethod
    def _safe_int(v, default):
        try:
            return int(str(v).strip())
        except Exception:
            return default

    @staticmethod
    def _safe_float(v, default):
        try:
            return float(str(v).strip())
        except Exception:
            return default

    def _dark_titlebar(self):
        """让 Windows 系统标题栏跟随深色主题，避免白色条割裂界面。"""
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            if not hwnd:
                hwnd = ctypes.windll.user32.FindWindowW(None, self.title())
            if not hwnd:
                return
            val = ctypes.c_int(1)
            for attr in (20, 19):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            pass


    # ------------------------------------------------ 设置窗口
    def _close_settings(self):
        win = getattr(self, "_settings_win", None)
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        self._settings_win = None

    def _open_settings(self):
        win = getattr(self, "_settings_win", None)
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus()
            return
        win = ctk.CTkToplevel(self)
        self._settings_win = win
        win.title(tr("设置"))
        win.configure(fg_color=BG)
        win.resizable(False, False)
        win.transient(self)
        win.protocol("WM_DELETE_WINDOW", self._close_settings)
        self._fill_settings(win)
        win.update_idletasks()
        w, h = 580, 712
        x = self.winfo_x() + (self.winfo_width() - w) // 2
        y = self.winfo_y() + 40
        win.geometry("%dx%d+%d+%d" % (w, h, x, y))
        win.after(150, lambda: win.lift())

    def _fill_settings(self, win):
        for w in list(win.winfo_children()):
            try:
                w.destroy()
            except Exception:
                pass

        body = ctk.CTkFrame(win, fg_color=BG, corner_radius=0)
        body.pack(fill="both", expand=True, padx=16, pady=16)

        # ---- 配色
        ctk.CTkLabel(body, text=tr("配色主题"), font=FONT_SECTION,
                     text_color=TEXT_DIM, anchor="w").pack(fill="x")
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.pack(fill="x", pady=(10, 6))
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_columnconfigure(1, weight=1)

        for i, name in enumerate(THEME_ORDER):
            t = THEMES[name]
            cur = (name == CURRENT_THEME)
            card = ctk.CTkFrame(
                grid, fg_color=t["CARD"], corner_radius=12, border_width=2,
                border_color=t["RED"] if cur else t["BORDER"])
            card.grid(row=i // 2, column=i % 2, padx=(0, 12), pady=(0, 12), sticky="nsew")

            zh, en = THEME_LABEL[name]
            top = ctk.CTkFrame(card, fg_color="transparent")
            top.pack(fill="x", padx=14, pady=(10, 8))
            ctk.CTkLabel(top, text=zh, font=FONT_LABEL,
                         text_color=t["TEXT"]).pack(side="left")
            if cur:
                ctk.CTkLabel(top, text="●", font=FONT_SMALL,
                             text_color=t["RED"]).pack(side="right")
            ctk.CTkLabel(top, text=" " + en, font=FONT_SMALL,
                         text_color=t["TEXT_DIM"]).pack(side="left")

            sw = ctk.CTkFrame(card, fg_color="transparent")
            sw.pack(fill="x", padx=14, pady=(0, 10))
            for key in ("BG", "CARD", "RED", "GOLD", "TEXT"):
                ctk.CTkFrame(sw, fg_color=t[key], width=40, height=28,
                             corner_radius=6).pack(side="left", padx=(0, 6))

            cb = lambda e, n=name: self._switch_theme(n)
            card.bind("<Button-1>", cb)
            for ch in card.winfo_children():
                ch.bind("<Button-1>", cb)
                for g in ch.winfo_children():
                    g.bind("<Button-1>", cb)

        # ---- 语言
        ctk.CTkLabel(body, text=tr("界面语言"), font=FONT_SECTION,
                     text_color=TEXT_DIM, anchor="w").pack(fill="x", pady=(10, 0))
        lang_row = ctk.CTkFrame(body, fg_color="transparent")
        lang_row.pack(fill="x", pady=(8, 0))
        for code, label in (("zh", "中文"), ("en", "English")):
            active = (LANG == code)
            ctk.CTkButton(
                lang_row, text=label, width=110, height=32, font=FONT_SMALL,
                fg_color=CARD2 if active else "transparent",
                hover_color=HOVER,
                border_width=1, border_color=GOLD if active else BORDER,
                text_color=GOLD if active else TEXT_DIM,
                command=lambda c=code: self._set_lang(c)).pack(side="left", padx=(0, 10))

        # ---- 快捷操作
        ctk.CTkLabel(body, text=tr("快捷操作"), font=FONT_SECTION,
                     text_color=TEXT_DIM, anchor="w").pack(fill="x", pady=(16, 0))
        act = ctk.CTkFrame(body, fg_color="transparent")
        act.pack(fill="x", pady=(8, 0))
        ctk.CTkButton(act, text=tr("导出配置包"), width=120, height=32,
                      font=FONT_SMALL, fg_color=CARD2, hover_color=HOVER,
                      border_width=1, border_color=GOLD, text_color=GOLD,
                      command=self._export_bundle).pack(side="left", padx=(0, 10))
        ctk.CTkButton(act, text=tr("导入配置包"), width=120, height=32,
                      font=FONT_SMALL, fg_color=CARD2, hover_color=HOVER,
                      border_width=1, border_color=GOLD, text_color=GOLD,
                      command=self._import_bundle).pack(side="left", padx=(0, 10))
        ctk.CTkButton(act, text=tr("打开备份"), width=100, height=32,
                      font=FONT_SMALL, fg_color=CARD2, hover_color=HOVER,
                      border_width=1, border_color=BORDER, text_color=TEXT,
                      command=self._open_backup_dir).pack(side="left", padx=(0, 10))
        ctk.CTkButton(act, text=tr("程序目录"), width=100, height=32,
                      font=FONT_SMALL, fg_color=CARD2, hover_color=HOVER,
                      border_width=1, border_color=BORDER, text_color=TEXT,
                      command=self._open_config_dir).pack(side="left")

        act2 = ctk.CTkFrame(body, fg_color="transparent")
        act2.pack(fill="x", pady=(8, 0))
        ctk.CTkButton(act2, text=tr("日志"), width=90, height=32,
                      font=FONT_SMALL, fg_color=CARD2, hover_color=HOVER,
                      border_width=1, border_color=BORDER, text_color=TEXT,
                      command=self._open_log).pack(side="left", padx=(0, 10))
        ctk.CTkButton(act2, text=tr("恢复默认窗口大小"), width=150, height=32,
                      font=FONT_SMALL, fg_color=CARD2, hover_color=HOVER,
                      border_width=1, border_color=BORDER, text_color=TEXT,
                      command=self._reset_geometry).pack(side="left")
        ctk.CTkLabel(act2, text=tr("配置包含全部组与样本图"),
                     font=FONT_SMALL, text_color=TEXT_DIM).pack(side="left", padx=(12, 0))

        # ---- 关于
        ctk.CTkLabel(body, text=tr("关于"), font=FONT_SECTION,
                     text_color=TEXT_DIM, anchor="w").pack(fill="x", pady=(16, 0))
        ctk.CTkLabel(
            body, text="POE PixelSentinel   ·   流放之路 · 像素哨兵\n"
                       "定时截图 → 样本比对 / OCR → 命中自动按键",
            font=FONT_SMALL, text_color=TEXT_DIM, justify="left",
            anchor="w").pack(fill="x", pady=(6, 0))

        ctk.CTkButton(body, text=tr("关闭"), width=108, height=36,
                      font=FONT_BTN, fg_color=CARD2, hover_color=HOVER,
                      border_width=1, border_color=BORDER, text_color=TEXT,
                      command=self._close_settings).pack(side="bottom", pady=(12, 0))

    def _open_config_dir(self):
        """打开程序目录：配置、样本、配置包、备份都在这里，便于统一管理。"""
        try:
            os.startfile(APP_DIR)
        except Exception as e:
            self.set_status(tr("打开程序目录失败：%s") % e, DANGER)

    # ------------------------------------------------ 配置包（单文件）
    def _bundle_name(self):
        return "%s_%s.pss" % (tr("像素哨兵配置"), datetime.now().strftime("%Y%m%d_%H%M"))

    def _write_bundle(self, path, note=""):
        """把磁盘上的 config.json 与全部组样本打成单个 .pss。返回 (组数, 样本数)。"""
        total = 0
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(CONFIG_PATH, "config.json")
            for gi in range(MAX_GROUPS):
                d = os.path.join(SAMPLE_DIR, "g%d" % (gi + 1))
                if not os.path.isdir(d):
                    continue
                for f in sorted(os.listdir(d)):
                    if f.lower().endswith(".png"):
                        z.write(os.path.join(d, f), "samples/g%d/%s" % (gi + 1, f))
                        total += 1
            z.writestr("meta.json", json.dumps({
                "app": "PoePixelSentinel",
                "note": note,
                "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "samples": total,
            }, ensure_ascii=False, indent=2))
        return MAX_GROUPS, total

    @staticmethod
    def _prune_backups(d, keep=20):
        try:
            files = sorted((f for f in os.listdir(d)
                            if f.startswith("导入前_") and f.lower().endswith(".pss")),
                           reverse=True)
            for f in files[keep:]:
                os.remove(os.path.join(d, f))
        except Exception:
            log.exception("清理旧备份失败")

    def _open_backup_dir(self):
        """打开导入前备份目录；备份本身就是 .pss，可直接用「导入配置包」还原。"""
        try:
            d = BACKUP_DIR
            os.makedirs(d, exist_ok=True)
            readme = os.path.join(d, "说明.txt")
            if not os.path.exists(readme):
                with open(readme, "w", encoding="utf-8") as f:
                    f.write("这里的 .pss 是每次「导入配置包」之前自动生成的备份。\n"
                            "回退方法：设置 → 导入配置包 → 选中这里的文件即可。\n"
                            "只保留最近 20 份，更早的会自动删除。\n")
            os.startfile(d)
        except Exception as e:
            self.set_status(tr("打开备份目录失败：%s") % e, DANGER)

    def _export_bundle(self):
        """把配置和所有组样本图打成一个 .pss（zip）单文件。"""
        try:
            self._collect_current_group()
            self._save_config()
            os.makedirs(PROFILE_DIR, exist_ok=True)
            path = filedialog.asksaveasfilename(
                parent=getattr(self, "_settings_win", None) or self,
                title=tr("选择要导出的配置包"), initialdir=PROFILE_DIR,
                initialfile=self._bundle_name(), defaultextension=".pss",
                filetypes=[(tr("配置包"), "*.pss"), (tr("压缩包"), "*.zip"),
                           (tr("所有文件"), "*.*")])
            if not path:
                return
            groups, total = self._write_bundle(path, note="手动导出")
            self.set_status(tr("配置包已导出：%s（%d 组 / %d 张样本）") %
                            (os.path.basename(path), groups, total), GREEN)
            log.info("导出配置包 %s，组=%d 样本=%d", path, groups, total)
        except Exception as e:
            log.exception("导出配置包失败")
            self.set_status(tr("导出失败：%s") % e, DANGER)

    def _import_bundle(self):
        """从 .pss 还原：备份现有 → 清样本 → 解压 → 覆盖配置 → 重建界面。"""
        if self.running:
            self.set_status(tr("监测中不能导入配置，先按停止"), ORANGE)
            return
        try:
            os.makedirs(PROFILE_DIR, exist_ok=True)
            path = filedialog.askopenfilename(
                parent=getattr(self, "_settings_win", None) or self,
                title=tr("选择要导入的配置包"), initialdir=PROFILE_DIR,
                filetypes=[(tr("配置包"), "*.pss"), (tr("压缩包"), "*.zip"),
                           (tr("所有文件"), "*.*")])
            if not path:
                return
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                if "config.json" not in names:
                    self.set_status(tr("配置包格式不正确，缺少 config.json"), DANGER)
                    return
                data = json.loads(z.read("config.json").decode("utf-8"))
                if not isinstance(data.get("groups"), list) or not data["groups"]:
                    self.set_status(tr("配置包没有有效的组配置"), DANGER)
                    return
                picks = []
                for nm in names:
                    m = re.match(r"^samples/g(\d+)/([^/\\]+\.png)$", nm, re.I)
                    if not m:
                        continue
                    gi = int(m.group(1))
                    if 1 <= gi <= MAX_GROUPS:
                        picks.append((gi, os.path.basename(m.group(2)), nm))

            # 备份当前状态：直接打包磁盘现状（不先写盘，避免覆盖即将被替换的那一份）
            bk_dir = BACKUP_DIR
            os.makedirs(bk_dir, exist_ok=True)
            bk = os.path.join(bk_dir, "导入前_%s.pss" %
                              datetime.now().strftime("%Y%m%d_%H%M%S"))
            self._write_bundle(bk, note="导入前自动备份")
            self._prune_backups(bk_dir)

            # 清空旧样本，按包内内容重建
            for gi in range(MAX_GROUPS):
                d = os.path.join(SAMPLE_DIR, "g%d" % (gi + 1))
                if os.path.isdir(d):
                    shutil.rmtree(d, ignore_errors=True)

            written, per_group = 0, {}
            with zipfile.ZipFile(path) as z:
                for gi, fname, nm in picks:
                    cnt = per_group.get(gi, 0)
                    if cnt >= MAX_SAMPLES:
                        continue
                    d = os.path.join(SAMPLE_DIR, "g%d" % gi)
                    os.makedirs(d, exist_ok=True)
                    with z.open(nm) as src, open(os.path.join(d, fname), "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    per_group[gi] = cnt + 1
                    written += 1

            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            self._reload_after_import()
            self.set_status(
                tr("配置包已导入：%d 组 / %d 张样本；旧配置已存为 %s") %
                (len(data["groups"]), written, os.path.basename(bk)), GREEN)
            log.info("导入配置包 %s，组=%d 样本=%d，备份=%s",
                     path, len(data["groups"]), written, bk)
        except Exception as e:
            log.exception("导入配置包失败")
            self.set_status(tr("导入失败：%s") % e, DANGER)

    def _reload_after_import(self):
        """重读磁盘配置与样本并重建界面；不经过 _collect_current_group，避免旧界面值污染。"""
        global LANG
        with open(CONFIG_PATH, encoding="utf-8") as f:
            self.cfg = json.load(f)
        new_lang = "en" if self.cfg.get("lang") == "en" else "zh"
        LANG = new_lang
        try:
            apply_theme(self.cfg.get("theme") or CURRENT_THEME)
        except Exception:
            log.exception("应用导入的主题失败")
        self.groups = self._load_groups()
        self.current_group = 0
        self._samples = []
        self.region = self.groups[0].get("region")
        self.trigger_key = self.groups[0].get("trigger_key") or "1"

        keep = getattr(self, "_settings_win", None)
        for w in list(self.winfo_children()):
            if keep is not None and w is keep:
                continue
            try:
                w.destroy()
            except Exception:
                pass
        self._tabs_sig = None
        if getattr(self, "_tray", None):
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None
        self.title(tr(WIN_TITLE))
        self._build_ui()
        self._apply_config()
        self._init_tray()
        if keep is not None and keep.winfo_exists():
            try:
                self._fill_settings(keep)
            except Exception:
                log.exception("刷新设置窗口失败")

    def _reset_geometry(self):
        try:
            self.geometry("%dx%d+40+30" % (WIN_W, WIN_H))
        except Exception:
            pass

    def _switch_theme(self, name):
        if self.running:
            self.set_status(tr("监测中不能切换配色，先按停止"), ORANGE)
            return
        if name == CURRENT_THEME:
            return
        if not apply_theme(name):
            return
        self.cfg["theme"] = name
        self._rebuild_ui()
        win = getattr(self, "_settings_win", None)
        if win is not None and win.winfo_exists():
            self._fill_settings(win)
        self.set_status(tr("配色已切换为 %s") % name, GREEN)
        log.info("配色切换为 %s", name)

    def _rebuild_ui(self):
        """按当前主题/语言重建界面，保留配置、区域、样本、组状态。"""
        self._collect_current_group()
        self._save_config()
        if getattr(self, "_tray", None):
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None
        keep = getattr(self, "_settings_win", None)
        for w in list(self.winfo_children()):
            if keep is not None and w is keep:
                continue
            try:
                w.destroy()
            except Exception:
                pass
        self._tabs_sig = None
        self._samples = []
        self.title(tr(WIN_TITLE))
        self._build_ui()
        self._apply_config()
        self._init_tray()

    # ------------------------------------------------ UI
    def _build_ui(self):
        self.title(tr(WIN_TITLE))
        self.after(80, self._dark_titlebar)
        self.geometry("%dx%d+40+30" % (WIN_W, WIN_H))
        self.minsize(WIN_W - 20, WIN_H - 60)
        self.configure(fg_color=BG)

        root = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        root.pack(fill="both", expand=True, padx=16, pady=10)

        head = ctk.CTkFrame(root, fg_color="transparent")
        head.pack(fill="x")
        ctk.CTkLabel(head, text=tr("流放之路 · 像素哨兵"), font=FONT_TITLE,
                     text_color=GOLD).pack(side="left")
        ctk.CTkLabel(head, text=tr("  定时截图 · 判定命中 · 自动按键"),
                     font=FONT_SUB, text_color=TEXT_DIM).pack(side="left", pady=(8, 0))
        ctk.CTkButton(head, text=tr("设置"), width=56, height=32, font=FONT_SMALL,
                      fg_color=CARD2, hover_color=HOVER, border_width=1,
                      border_color=BORDER, text_color=TEXT_DIM,
                      command=self._open_settings).pack(side="right", pady=(6, 0))
        ctk.CTkButton(head, text=tr("日志"), width=56, height=32, font=FONT_SMALL,
                      fg_color=CARD2, hover_color=HOVER, border_width=1,
                      border_color=BORDER, text_color=TEXT_DIM,
                      command=self._open_log).pack(side="right", pady=(6, 0))
        # 语言切换：当前语言用红底金边标出来
        ctk.CTkButton(
            head, text="EN", width=40, height=32, font=FONT_SMALL,
            fg_color=CARD2 if LANG == "en" else "transparent",
            hover_color=HOVER if LANG == "en" else CARD2,
            border_width=1, border_color=GOLD if LANG == "en" else BORDER,
            text_color=GOLD if LANG == "en" else TEXT_DIM,
            command=lambda: self._set_lang("en")).pack(side="right", pady=(6, 0))
        ctk.CTkButton(
            head, text="中", width=32, height=32, font=FONT_SMALL,
            fg_color=CARD2 if LANG == "zh" else "transparent",
            hover_color=HOVER if LANG == "zh" else CARD2,
            border_width=1, border_color=GOLD if LANG == "zh" else BORDER,
            text_color=GOLD if LANG == "zh" else TEXT_DIM,
            command=lambda: self._set_lang("zh")).pack(side="right", padx=(0, 6), pady=(6, 0))

        # 监控组切换（可同时跑多组，各自独立判定、各自按自己的键）
        gt = ctk.CTkFrame(root, fg_color=CARD, corner_radius=12)
        gt.pack(fill="x", pady=(8, 0))
        gti = ctk.CTkFrame(gt, fg_color="transparent")
        gti.pack(fill="x", padx=16, pady=8)
        ctk.CTkLabel(gti, text=tr("监控组"), font=FONT_LABEL, text_color=TEXT_DIM,
                     width=56, anchor="w").pack(side="left")
        self.group_tabs = ctk.CTkFrame(gti, fg_color="transparent")
        self.group_tabs.pack(side="left")
        self.group_tip = ctk.CTkLabel(gti, text=tr("独立配置"), font=FONT_SMALL,
                                      text_color=TEXT_DIM, anchor="w")
        self.group_tip.pack(side="left", padx=(8, 0))

        # 本组启用开关：不勾选就保留配置、但不参与监测
        gti2 = ctk.CTkFrame(gt, fg_color="transparent")
        gti2.pack(fill="x", padx=16, pady=(0, 8))
        self.var_group_enabled = tk.BooleanVar(value=True)
        self.chk_group_enabled = ctk.CTkCheckBox(
            gti2, text=tr("启用本组（不勾选则保留配置，但不参与监测）"),
            variable=self.var_group_enabled, font=FONT_SMALL, text_color=TEXT_DIM,
            fg_color=RED, hover_color=RED_HOVER, border_color=BORDER,
            checkbox_width=18, checkbox_height=18,
            command=self._on_group_enabled_toggle)
        self.chk_group_enabled.pack(side="left")

        # 快捷键条
        hk = ctk.CTkFrame(root, fg_color=CARD, corner_radius=12)
        hk.pack(fill="x", pady=(10, 0))
        inner = ctk.CTkFrame(hk, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=10)

        ctk.CTkLabel(inner, text=tr("开始"), font=FONT_LABEL, text_color=TEXT_DIM,
                     width=42, anchor="w").pack(side="left")
        self.lbl_hk_start = ctk.CTkLabel(inner, text="f7", font=FONT_MONO,
                                         text_color=GOLD, width=60, anchor="w")
        self.lbl_hk_start.pack(side="left")
        ctk.CTkButton(inner, text=tr("录制"), width=58, height=30, font=FONT_SMALL,
                      fg_color=CARD2, hover_color=HOVER, border_width=1,
                      border_color=BORDER, text_color=TEXT,
                      command=lambda: self._start_record_global("start")).pack(side="left", padx=(0, 16))

        ctk.CTkLabel(inner, text=tr("停止"), font=FONT_LABEL, text_color=TEXT_DIM,
                     width=42, anchor="w").pack(side="left")
        self.lbl_hk_stop = ctk.CTkLabel(inner, text="f10", font=FONT_MONO,
                                        text_color=GOLD, width=60, anchor="w")
        self.lbl_hk_stop.pack(side="left")
        ctk.CTkButton(inner, text=tr("录制"), width=58, height=30, font=FONT_SMALL,
                      fg_color=CARD2, hover_color=HOVER, border_width=1,
                      border_color=BORDER, text_color=TEXT,
                      command=lambda: self._start_record_global("stop")).pack(side="left")

        ctk.CTkLabel(inner, text=tr("界面"), font=FONT_LABEL, text_color=TEXT_DIM,
                     width=42, anchor="w").pack(side="left", padx=(16, 0))
        self.lbl_hk_show = ctk.CTkLabel(inner, text="f6", font=FONT_MONO,
                                        text_color=GOLD, width=52, anchor="w")
        self.lbl_hk_show.pack(side="left")
        ctk.CTkButton(inner, text=tr("录制"), width=58, height=30, font=FONT_SMALL,
                      fg_color=CARD2, hover_color=HOVER, border_width=1,
                      border_color=BORDER, text_color=TEXT,
                      command=lambda: self._start_record_global("show")).pack(side="left")

        # 区域卡片
        area = ctk.CTkFrame(root, fg_color=CARD, corner_radius=12)
        area.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(area, text=tr("① 识别区域"), font=FONT_SECTION, text_color=TEXT,
                     anchor="w").pack(fill="x", padx=16, pady=(10, 4))

        row1 = ctk.CTkFrame(area, fg_color="transparent")
        row1.pack(fill="x", padx=16)
        self.btn_pick = ctk.CTkButton(row1, text=tr("框选屏幕区域"), width=146, height=36,
                                      font=FONT_BTN, fg_color=CARD2, hover_color=HOVER,
                                      border_width=1, border_color=BORDER_HI, text_color=TEXT,
                                      command=self._pick_region)
        self.btn_pick.pack(side="left")
        self.btn_clear = ctk.CTkButton(row1, text=tr("清除"), width=64, height=36, font=FONT_SMALL,
                                       fg_color="transparent", hover_color=CARD2,
                                       border_width=1, border_color=BORDER,
                                       text_color=TEXT_DIM, command=self._clear_region)
        self.btn_clear.pack(side="left", padx=(8, 0))
        self.lbl_region = ctk.CTkLabel(row1, text=tr("未选择区域"), font=FONT_MONO_S,
                                       text_color=TEXT_DIM)
        self.lbl_region.pack(side="left", padx=(12, 0))

        # 预览（区域 / 样本）
        prev = ctk.CTkFrame(area, fg_color=CARD2, corner_radius=10)
        prev.pack(fill="x", padx=16, pady=(10, 0))
        grid = ctk.CTkFrame(prev, fg_color="transparent")
        grid.pack(fill="x", padx=12, pady=8)
        left = ctk.CTkFrame(grid, fg_color="transparent")
        left.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(left, text=tr("当前画面"), font=FONT_SMALL, text_color=TEXT_DIM,
                     anchor="w").pack(fill="x")
        self.lbl_preview = ctk.CTkLabel(left, text=tr("（框选后显示）"), font=FONT_SMALL,
                                        text_color=TEXT_DIM, height=64)
        self.lbl_preview.pack(fill="x")
        right = ctk.CTkFrame(grid, fg_color="transparent")
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        # 样本库盒（template / hp 显示；OCR 让位给预处理盒）
        self.sample_box = ctk.CTkFrame(right, fg_color="transparent")
        self.sample_box.pack(fill="x")
        ctk.CTkLabel(self.sample_box, text=tr("样本库"), font=FONT_SMALL,
                     text_color=TEXT_DIM, anchor="w").pack(fill="x")
        self.lbl_sample_count = ctk.CTkLabel(self.sample_box, text=tr("未采集"), font=FONT_SMALL,
                                             text_color=TEXT_DIM, anchor="w")
        self.lbl_sample_count.pack(fill="x", pady=(22, 0))
        self.lbl_sample_hint = ctk.CTkLabel(self.sample_box, text="", font=FONT_SMALL,
                                            text_color=TEXT_DIM, anchor="w")
        self.lbl_sample_hint.pack(fill="x")
        # 预处理盒（仅 OCR 显示，构建见 _build_prep_box）
        self.prep_box = ctk.CTkFrame(right, fg_color="transparent")
        self._build_prep_box(self.prep_box)

        row2 = ctk.CTkFrame(area, fg_color="transparent")
        row2.pack(fill="x", padx=16, pady=(6, 4))
        self.btn_sample = ctk.CTkButton(row2, text=tr("＋ 采集样本"), width=110, height=32,
                                        font=FONT_BTN, fg_color=CARD2, hover_color=HOVER,
                                        border_width=1, border_color=CYAN, text_color=CYAN,
                                        command=self._capture_sample)
        self.btn_sample.pack(side="left")
        self.btn_test = ctk.CTkButton(row2, text=tr("测一次"), width=84, height=32, font=FONT_SMALL,
                                      fg_color=CARD2, hover_color=HOVER,
                                      border_width=1, border_color=BORDER, text_color=TEXT,
                                      command=self._test_once)
        self.btn_test.pack(side="left", padx=(8, 0))
        self.btn_clear_samples = ctk.CTkButton(row2, text=tr("清空样本"), width=84, height=32,
                                               font=FONT_SMALL, fg_color="transparent",
                                               hover_color=CARD2, border_width=1,
                                               border_color=BORDER, text_color=TEXT_DIM,
                                               command=self._clear_samples)
        self.btn_clear_samples.pack(side="left", padx=(8, 0))
        self.btn_save_shot = ctk.CTkButton(row2, text=tr("保存截图"), width=90, height=32,
                                           font=FONT_SMALL, fg_color="transparent",
                                           hover_color=CARD2, border_width=1,
                                           border_color=BORDER, text_color=TEXT_DIM,
                                           command=self._save_shot_manual)
        self.btn_save_shot.pack(side="left", padx=(8, 0))

        self.sample_strip = ctk.CTkFrame(area, fg_color="transparent", height=64)
        self.sample_strip.pack(fill="x", padx=16, pady=(0, 4))
        self._rebuild_sample_strip()

        self.lbl_ocr_text = ctk.CTkLabel(area, text=tr("识别：-"), font=FONT_MONO_S,
                                        text_color=TEXT_DIM, anchor="w")
        self.lbl_ocr_text.pack(fill="x", padx=16, pady=(0, 2))
        self.lbl_result = ctk.CTkLabel(area, text="", font=("Microsoft YaHei UI", 13, "bold"),
                                       text_color=TEXT_DIM, anchor="w")
        self.lbl_result.pack(fill="x", padx=16, pady=(0, 10))

        # 判定卡片
        param = ctk.CTkFrame(root, fg_color=CARD, corner_radius=12)
        param.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(param, text=tr("② 判定方式"), font=FONT_SECTION, text_color=TEXT,
                     anchor="w").pack(fill="x", padx=16, pady=(10, 6))

        row_mode = ctk.CTkFrame(param, fg_color="transparent")
        row_mode.pack(fill="x", padx=16)
        self.var_mode = tk.StringVar(value="template")
        self.seg_mode = ctk.CTkSegmentedButton(
            row_mode, values=[tr("样本比对"), tr("OCR 识别"), tr("血量下降")],
            command=self._on_mode_change,
            font=FONT_LABEL, height=34, selected_color=RED, selected_hover_color=RED_HOVER,
            unselected_color=CARD2, unselected_hover_color=HOVER, text_color=TEXT)
        self.seg_mode.pack(side="left")
        self.lbl_mode_hint = ctk.CTkLabel(row_mode, text="", font=FONT_SMALL,
                                          text_color=TEXT_DIM)
        self.lbl_mode_hint.pack(side="left", padx=(10, 0))

        g = ctk.CTkFrame(param, fg_color="transparent")
        g.pack(fill="x", padx=16, pady=(8, 0))

        ctk.CTkLabel(g, text=tr("目标数字"), font=FONT_LABEL, text_color=TEXT_DIM,
                     width=72, anchor="w").grid(row=0, column=0, sticky="w", pady=4)
        self.e_target = ctk.CTkEntry(g, width=64, height=32, font=FONT_MONO,
                                     fg_color=CARD2, border_color=BORDER,
                                     text_color=CYAN, justify="center")
        self.e_target.grid(row=0, column=1, sticky="w", pady=4)
        self.e_target.bind(
            "<KeyRelease>",
            lambda _e: (self._refresh_target_hint(), self._refresh_mode2_hint()))
        self.lbl_target_hint = ctk.CTkLabel(g, text=tr("OCR 模式下识别到这个数就触发"), font=FONT_SMALL,
                     text_color=TEXT_DIM)
        self.lbl_target_hint.grid(row=0, column=2, sticky="w", padx=(8, 0))

        self.lbl_th_label = ctk.CTkLabel(g, text=tr("相似度阈值"), font=FONT_LABEL, text_color=TEXT_DIM,
                     width=72, anchor="w")
        self.lbl_th_label.grid(row=1, column=0, sticky="w", pady=4)
        self.e_threshold = ctk.CTkEntry(g, width=64, height=32, font=FONT_MONO,
                                        fg_color=CARD2, border_color=BORDER,
                                        text_color=CYAN, justify="center")
        self.e_threshold.grid(row=1, column=1, sticky="w", pady=4)
        self.lbl_th_hint = ctk.CTkLabel(g, text=tr("0.70~0.95，分数 ≥ 阈值触发"),
                                        font=FONT_SMALL, text_color=TEXT_DIM)
        self.lbl_th_hint.grid(row=1, column=2, sticky="w", padx=(8, 0))

        # 触发方向：出现目标 / 未出现目标（与匹配方式正交）
        self.var_match_dir = tk.StringVar(value="same")
        self.seg_dir = ctk.CTkSegmentedButton(
            g, values=[tr("出现目标触发"), tr("未出现目标触发")],
            font=FONT_SMALL, height=30, width=172,
            selected_color=RED, selected_hover_color=RED_HOVER,
            unselected_color=CARD2, unselected_hover_color=HOVER,
            text_color=TEXT, command=self._on_match_dir_change)
        self.seg_dir.grid(row=1, column=3, sticky="w", padx=(12, 0), pady=4)
        self.seg_dir.set(tr("出现目标触发"))

        # 匹配方式：精确（某个 token 完全相等）/ 包含（目标是某个 token 的子串）
        self.var_match_mode = tk.StringVar(value="exact")
        self.lbl_mode2_label = ctk.CTkLabel(g, text=tr("匹配方式"), font=FONT_LABEL,
                                            text_color=TEXT_DIM, width=72, anchor="w")
        self.lbl_mode2_label.grid(row=4, column=0, sticky="w", pady=4)
        self.seg_mode2 = ctk.CTkSegmentedButton(
            g, values=[tr("精确"), tr("包含")],
            font=FONT_SMALL, height=30, width=120,
            selected_color=GOLD, selected_hover_color=GOLD,
            unselected_color=CARD2, unselected_hover_color=HOVER,
            text_color=TEXT, command=self._on_match_mode_change)
        self.seg_mode2.grid(row=4, column=1, sticky="w", pady=4)
        self.lbl_mode2_hint = ctk.CTkLabel(g, text="", font=FONT_SMALL, text_color=TEXT_DIM)
        self.lbl_mode2_hint.grid(row=4, column=2, sticky="w", padx=(8, 0))

        ctk.CTkLabel(g, text=tr("检测间隔"), font=FONT_LABEL, text_color=TEXT_DIM,
                     width=72, anchor="w").grid(row=2, column=0, sticky="w", pady=4)
        self.e_interval = ctk.CTkEntry(g, width=64, height=32, font=FONT_MONO,
                                       fg_color=CARD2, border_color=BORDER,
                                       text_color=TEXT, justify="center")
        self.e_interval.grid(row=2, column=1, sticky="w", pady=4)
        ctk.CTkLabel(g, text=tr("毫秒，建议 300~800"), font=FONT_SMALL,
                     text_color=TEXT_DIM).grid(row=2, column=2, sticky="w", padx=(8, 0))

        ctk.CTkLabel(g, text=tr("触发冷却"), font=FONT_LABEL, text_color=TEXT_DIM,
                     width=72, anchor="w").grid(row=3, column=0, sticky="w", pady=4)
        self.e_cooldown = ctk.CTkEntry(g, width=64, height=32, font=FONT_MONO,
                                       fg_color=CARD2, border_color=BORDER,
                                       text_color=TEXT, justify="center")
        self.e_cooldown.grid(row=3, column=1, sticky="w", pady=4)
        ctk.CTkLabel(g, text=tr("毫秒，两次按键的最小间隔，防连发"), font=FONT_SMALL,
                     text_color=TEXT_DIM).grid(row=3, column=2, sticky="w", padx=(8, 0))

        # 触发键
        row_key = ctk.CTkFrame(param, fg_color="transparent")
        row_key.pack(fill="x", padx=16, pady=(6, 0))
        ctk.CTkLabel(row_key, text=tr("触发按键"), font=FONT_LABEL, text_color=TEXT_DIM,
                     width=72, anchor="w").pack(side="left")
        self.lbl_trigger = ctk.CTkLabel(row_key, text="1", font=FONT_MONO,
                                        text_color=GOLD, width=92, anchor="w")
        self.lbl_trigger.pack(side="left")
        ctk.CTkButton(row_key, text=tr("录制触发键"), width=104, height=32, font=FONT_SMALL,
                      fg_color=CARD2, hover_color=HOVER, border_width=1,
                      border_color=BORDER, text_color=TEXT,
                      command=self._start_record_trigger).pack(side="left")
        ctk.CTkLabel(row_key, text=tr(" 可组合，如 ctrl+1"), font=FONT_SMALL,
                     text_color=TEXT_DIM).pack(side="left", padx=(8, 0))

        # 开关（两行，避免挤在一起）
        row_sw = ctk.CTkFrame(param, fg_color="transparent")
        row_sw.pack(fill="x", padx=16, pady=(8, 0))
        self.var_edge = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(row_sw, text=tr("仅变化时按一次"), variable=self.var_edge,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=BORDER,
                        checkbox_width=18, checkbox_height=18,
                        command=self._save_config).pack(side="left")
        self.var_hide = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(row_sw, text=tr("运行时隐藏窗口"), variable=self.var_hide,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=BORDER,
                        checkbox_width=18, checkbox_height=18,
                        command=self._save_config).pack(side="left", padx=(16, 0))
        self.var_hide_after_stop = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(row_sw, text=tr("停止后保持隐藏"), variable=self.var_hide_after_stop,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=BORDER,
                        checkbox_width=18, checkbox_height=18,
                        command=self._save_config).pack(side="left", padx=(16, 0))

        row_sw2 = ctk.CTkFrame(param, fg_color="transparent")
        row_sw2.pack(fill="x", padx=16, pady=(6, 10))
        self.var_top = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(row_sw2, text=tr("窗口置顶"), variable=self.var_top,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=BORDER,
                        checkbox_width=18, checkbox_height=18,
                        command=self._toggle_topmost).pack(side="left")
        self.var_save_shots = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(row_sw2, text=tr("命中存图"), variable=self.var_save_shots,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=BORDER,
                        checkbox_width=18, checkbox_height=18,
                        command=self._save_config).pack(side="left", padx=(16, 0))
        self.lbl_hide_hint = ctk.CTkLabel(row_sw2, text="", font=FONT_SMALL,
                                          text_color=TEXT_DIM, anchor="w")
        self.lbl_hide_hint.pack(side="left", padx=(14, 0))

        # 日志：默认只记启动/停止/异常，勾上才把每次命中写进日志
        row_sw3 = ctk.CTkFrame(param, fg_color="transparent")
        row_sw3.pack(fill="x", padx=16, pady=(0, 10))
        self.var_verbose = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(row_sw3, text=tr("记录命中明细"), variable=self.var_verbose,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=BORDER,
                        checkbox_width=18, checkbox_height=18,
                        command=self._on_verbose_toggle).pack(side="left")
        ctk.CTkLabel(row_sw3, text=tr("默认只记启动/停止/异常；日志按 512KB×4 滚动，不会无限增长"),
                     font=FONT_SMALL, text_color=TEXT_DIM, anchor="w").pack(side="left", padx=(10, 0))

        # 开始 / 停止
        btns = ctk.CTkFrame(root, fg_color="transparent")
        btns.pack(fill="x", pady=(12, 0))
        self.btn_start = ctk.CTkButton(btns, text=tr("开 始 监 测"), height=48,
                                       font=("Microsoft YaHei UI", 18, "bold"),
                                       fg_color=RED, hover_color=RED_HOVER,
                                       text_color=BTN_TEXT, corner_radius=8,
                                       command=self._start)
        self.btn_start.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.btn_stop = ctk.CTkButton(btns, text=tr("停 止"), height=48,
                                      font=("Microsoft YaHei UI", 18, "bold"),
                                      fg_color=CARD2, hover_color=HOVER,
                                      border_width=1, border_color=BORDER,
                                      text_color=TEXT, corner_radius=8,
                                      command=self._stop)
        self.btn_stop.pack(side="left", fill="x", expand=True, padx=(6, 0))

        # 状态
        self.lbl_status = ctk.CTkLabel(root, text="", font=FONT_SMALL,
                                       text_color=TEXT_DIM, anchor="w")
        self.lbl_status.pack(fill="x", pady=(6, 0))
        self.lbl_hint = ctk.CTkLabel(root, text="", font=FONT_MONO_S,
                                     text_color=TEXT_DIM, anchor="w")
        self.lbl_hint.pack(fill="x", pady=(0, 2))
        self._refresh_group_tabs()
        self._refresh_threshold_hint()
        self._refresh_hint()

    def _tk_exception(self, exc_type, exc, tb):
        log.error("界面回调异常", exc_info=(exc_type, exc, tb))
        try:
            self.set_status(tr("出错，详情见日志（点右上角「日志」）"), DANGER)
        except Exception:
            pass

    def _set_lang(self, lang):
        """中英切换：整块重建界面，配置、区域、样本、组状态都保留。"""
        global LANG
        lang = "en" if lang == "en" else "zh"
        if lang == LANG:
            return
        if self.running:
            self.set_status(tr("监测中不能切换语言，先按停止"), ORANGE)
            return
        try:
            LANG = lang
            self.cfg["lang"] = lang
            for k, gg in enumerate(self.groups):
                gg["name"] = group_name(k)
            self._rebuild_ui()
            win = getattr(self, "_settings_win", None)
            if win is not None and win.winfo_exists():
                self._fill_settings(win)
            self.set_status(tr("界面语言已切换为英文") if lang == "en"
                            else tr("界面语言已切换为中文"), GREEN)
            log.info("界面语言切换为 %s", lang)
        except Exception:
            log.exception("切换语言失败")

    def _open_log(self):
        try:
            if not os.path.exists(LOG_FILE):
                with open(LOG_FILE, "a", encoding="utf-8"):
                    pass
            os.startfile(LOG_FILE)
        except Exception as e:
            log.exception("打开日志失败: %s", e)
            self.set_status(tr("打开日志失败: %s") % e, DANGER)

    # ------------------------------------------------ 组切换
    def _refresh_group_tabs(self):
        # sig 必须带上 current_group，否则切组时签名不变，
        # 去重逻辑会直接 return，红色高亮就不会跟着跳
        sig = tuple([self.running, self.current_group] + [
            (i, g.get("name"), bool(g.get("region")), g.get("hit_count"),
             bool(g.get("enabled", True)))
            for i, g in enumerate(self.groups)])
        if sig == getattr(self, "_tabs_sig", None):
            return
        self._tabs_sig = sig
        try:
            for w in self.group_tabs.winfo_children():
                w.destroy()
        except Exception:
            pass
        n = len(self.groups)
        narrow = n > 3          # 组多时收窄，保证＋－始终留在可视区
        try:
            self.group_tip.configure(text="%d/%d" % (n, MAX_GROUPS))
        except Exception:
            pass
        for i, g in enumerate(self.groups):
            active = (i == self.current_group)
            text = group_tab_text(i, g, narrow)
            ctk.CTkButton(
                self.group_tabs, text=text, width=66 if narrow else 108, height=30,
                font=FONT_SMALL,
                fg_color=RED if active else CARD2,
                hover_color=RED_HOVER if active else HOVER,
                border_width=1, border_color=GOLD if active else BORDER,
                text_color=BTN_TEXT if active else TEXT_DIM,
                state="disabled" if self.running else "normal",
                command=lambda k=i: self._switch_group(k)).pack(side="left", padx=(0, 4))
        if len(self.groups) < MAX_GROUPS:
            ctk.CTkButton(
                self.group_tabs, text="＋", width=40, height=30, font=FONT_BTN,
                fg_color="transparent", hover_color=CARD2, border_width=1,
                border_color=BORDER, text_color=TEXT,
                state="disabled" if self.running else "normal",
                command=self._add_group).pack(side="left")
        if len(self.groups) > 1:
            ctk.CTkButton(
                self.group_tabs, text="－", width=40, height=30, font=FONT_BTN,
                fg_color="transparent", hover_color=CARD2, border_width=1,
                border_color=DEL_BORDER, text_color=DEL_TEXT,
                state="disabled" if self.running else "normal",
                command=self._delete_group).pack(side="left", padx=(6, 0))

    def _switch_group(self, idx):
        if idx < 0 or idx >= len(self.groups) or idx == self.current_group:
            return
        if self.running:
            self.set_status(tr("监测中不能切组，先按停止"), ORANGE)
            return
        self._collect_current_group()
        self.current_group = idx
        self._apply_group_ui(idx)
        self._refresh_group_tabs()
        self.set_status(tr("已切换到 %s") % self.groups[idx]["name"], TEXT_DIM)
        log.info("切换到 %s（idx=%d）", self.groups[idx]["name"], idx)

    def _add_group(self):
        if self.running:
            self.set_status(tr("监测中不能加组，先按停止"), ORANGE)
            return
        if len(self.groups) >= MAX_GROUPS:
            self.set_status(tr("最多 %d 组") % MAX_GROUPS, ORANGE)
            return
        self._collect_current_group()
        self.groups.append(self._blank_group(len(self.groups)))
        self._save_config()
        self._switch_group(len(self.groups) - 1)
        self._refresh_group_tabs()

    def _on_group_enabled_toggle(self):
        """勾选/取消「启用本组」：只影响是否参与监测，配置与样本都保留。"""
        try:
            g = self.groups[self.current_group]
            g["enabled"] = bool(self.var_group_enabled.get())
            self._save_config()
            self._tabs_sig = None
            self._refresh_group_tabs()
            self.set_status(tr("%s 已%s") % (g.get("name"),
                                              tr("启用") if g["enabled"] else tr("停用（配置保留）")),
                            TEXT_DIM)
        except Exception:
            log.exception("切换组启用状态失败")

    def _delete_group(self):
        """删除当前组：连同它的样本目录一起删，后面的组号与目录依次前移。"""
        if self.running:
            self.set_status(tr("监测中不能删组，先按停止"), ORANGE)
            return
        if len(self.groups) <= 1:
            self.set_status(tr("至少保留 1 组"), ORANGE)
            return
        i = self.current_group
        name = self.groups[i].get("name") or group_name(i)
        if not messagebox.askyesno(
                tr("删除监控组"),
                tr("确定删除「%s」？\n\n该组的区域、样本和参数会一起删掉，其他组不受影响。")
                % name, parent=self):
            return
        try:
            shutil.rmtree(self._group_sample_dir(i), ignore_errors=True)
            for j in range(i + 1, len(self.groups)):
                src = self._group_sample_dir(j)
                dst = self._group_sample_dir(j - 1)
                if os.path.isdir(src):
                    if os.path.isdir(dst):
                        shutil.rmtree(dst, ignore_errors=True)
                    shutil.move(src, dst)
            self.groups.pop(i)
            for k, gg in enumerate(self.groups):
                gg["name"] = group_name(k)
            self.current_group = min(i, len(self.groups) - 1)
            self._samples = []
            self._tabs_sig = None
            self._apply_group_ui(self.current_group)
            self._save_config()
            self._refresh_group_tabs()
            self.set_status(tr("已删除 %s，当前共 %d 组") % (name, len(self.groups)), TEXT_DIM)
            log.info("删除监控组 %s，剩余 %d 组", name, len(self.groups))
        except Exception as e:
            log.exception("删除组失败: %s", e)
            self.set_status(tr("删除组失败: %s") % e, DANGER)

    def _on_verbose_toggle(self):
        self.verbose_on = bool(self.var_verbose.get())
        self._save_config()
        self.set_status(tr("命中明细%s写入日志") % (tr("会") if self.verbose_on else tr("不再")), TEXT_DIM)

    def _apply_group_ui(self, idx):
        g = self.groups[idx]
        self.region = g.get("region")
        self.trigger_key = g.get("trigger_key") or "1"

        for entry, val in ((self.e_target, g.get("target") or "1"),
                           (self.e_interval, str(g.get("interval") or 500)),
                           (self.e_cooldown, str(g.get("cooldown") or 1000)),
                           (self.e_threshold, "%.2f" % float(g.get("threshold") or 0.80))):
            entry.delete(0, "end")
            entry.insert(0, val)

        mode = g.get("mode") or "template"
        self.var_mode.set(mode)
        self.seg_mode.set({"template": tr("样本比对"), "hp": tr("血量下降")}
                          .get(mode, tr("OCR 识别")))
        mdir = g.get("match_dir") or "same"
        self.var_match_dir.set(mdir)
        try:
            self.seg_dir.set(tr("未出现目标触发") if mdir == "diff" else tr("出现目标触发"))
        except Exception:
            pass
        mmode = g.get("match_mode") or "exact"
        self.var_match_mode.set(mmode)
        try:
            self.seg_mode2.set(tr("包含") if mmode == "contains" else tr("精确"))
        except Exception:
            pass
        self._update_mode_hint(mode)
        self._refresh_threshold_hint()
        self.var_edge.set(bool(g.get("edge", False)))
        try:
            self.var_group_enabled.set(bool(g.get("enabled", True)))
        except Exception:
            pass
        self.lbl_trigger.configure(text=self.trigger_key or tr("未设置"))
        self._refresh_region_label()
        self._load_samples(quiet=True)
        if self.region:
            self.after(120, self._preview_region)
        else:
            try:
                self.lbl_preview.configure(image="", text=tr("（框选后显示）"))
            except Exception:
                pass
            self._last_img = None

    def _refresh_hint(self):
        self.lbl_hint.configure(
            text=tr("%s 开始 / %s 停止 / %s 显示隐藏界面   框选区域时: 拖拽鼠标 · Esc 取消") %
                 (self.hotkey_start.upper(), self.hotkey_stop.upper(),
                  self.hotkey_show.upper()))
        try:
            if bool(self.var_hide_after_stop.get()):
                self.lbl_hide_hint.configure(
                    text=tr("隐藏时按 %s 叫出界面") % self.hotkey_show.upper())
            else:
                self.lbl_hide_hint.configure(text="")
        except Exception:
            pass

    def set_status(self, text, color=TEXT_DIM):
        try:
            self.lbl_status.configure(text=text, text_color=color)
        except Exception:
            pass

    def _apply_config(self):
        self.lbl_hk_start.configure(text=self.hotkey_start)
        self.lbl_hk_stop.configure(text=self.hotkey_stop)
        self.lbl_hk_show.configure(text=self.hotkey_show)
        self.var_hide.set(bool(self.cfg.get("hide_on_run", True)))
        self.var_top.set(bool(self.cfg.get("topmost", True)))
        self.var_save_shots.set(bool(self.cfg.get("save_shots", False)))
        self.var_hide_after_stop.set(bool(self.cfg.get("hide_after_stop", True)))
        if hasattr(self, "var_denoise"):
            pd = _merge_prep(self.cfg.get("ocr_prep"))
            self.var_enabled.set(bool(pd.get("enabled", False)))
            self.var_denoise.set(pd["denoise"])
            self.var_contrast.set(pd["contrast"])
            self.var_sharpen.set(pd["sharpen"])
            self.var_binarize.set(pd["binarize"])
            self._sync_prep_enabled_state()
        try:
            self.verbose_on = bool(self.cfg.get("verbose_log", False))
            self.var_verbose.set(self.verbose_on)
        except Exception:
            self.verbose_on = False

        self._apply_group_ui(self.current_group)
        self._load_all_groups_samples()
        self._refresh_group_tabs()

        if not self.region:
            self.set_status(tr("就绪：框选区域 → 把数字调到目标值时「采集样本」→ 开始监测"), TEXT_DIM)
        elif not self._samples:
            self.set_status(tr("区域已保存，还需在目标值出现时点一次「采集样本」"), ORANGE)
        else:
            self.set_status(tr("就绪，可按 %s 开始监测") % self.hotkey_start.upper(), TEXT_DIM)

        geo = self.cfg.get("geometry") or ""
        m = re.search(r"\+(\d+)\+(\d+)", geo)
        if m:
            x, y = int(m.group(1)), int(m.group(2))
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            if -80 < x < sw - 200 and -20 <= y < sh - 200:
                self.geometry("%dx%d+%d+%d" % (WIN_W, WIN_H, x, y))
        self._refresh_hint()

    def _update_mode_hint(self, mode):
        if mode == "template":
            diff = hasattr(self, "var_match_dir") and self.var_match_dir.get() == "diff"
            self.lbl_mode_hint.configure(
                text=tr("与所有样本都不像时触发；建议只采 1 张「正常状态」样本") if diff
                else tr("命中任意一张样本即触发；不加载 OCR，最省资源"),
                text_color=TEXT_DIM)
        elif mode == "hp":
            self.lbl_mode_hint.configure(
                text=tr("按红色占比判断血量；采 1 张满血样本，低于比例即触发"),
                text_color=TEXT_DIM)
        else:
            diff = hasattr(self, "var_match_dir") and self.var_match_dir.get() == "diff"
            self.lbl_mode_hint.configure(
                text=tr("仅此模式才加载 OCR；适合 0:47 / 1:10 这类多位数字；识别不到目标就触发") if diff
                else tr("仅此模式才加载 OCR；适合 0:47 / 1:10 这类多位数字"),
                text_color=TEXT_DIM)

    def _refresh_target_hint(self):
        """目标数字旁的说明随模式与方向变化。"""
        try:
            mode = self.var_mode.get()
            diff = self.var_match_dir.get() == "diff"
            if mode == "ocr":
                self.lbl_target_hint.configure(
                    text=tr("识别不到这个数就触发（如充能未满就补喝）") if diff
                    else tr("识别到这个数就触发"), text_color=TEXT_DIM)
            elif mode == "template":
                self.lbl_target_hint.configure(
                    text=tr("与所有样本都不像时触发") if diff
                    else tr("命中任意一张样本即触发；不加载 OCR，最省资源"),
                    text_color=TEXT_DIM)
            else:
                self.lbl_target_hint.configure(text="", text_color=TEXT_DIM)
        except Exception:
            pass

    def _refresh_threshold_hint(self):
        try:
            mode = self.var_mode.get()
            diff = self.var_match_dir.get() == "diff"
            # 阈值行：只在 template / hp 显示；OCR 隐藏
            if mode in ("template", "hp"):
                for w in (self.lbl_th_label, self.e_threshold, self.lbl_th_hint):
                    w.grid()
                if mode == "hp":
                    th = self._safe_float(self.e_threshold.get(), 0.8)
                    self.lbl_th_hint.configure(
                        text=tr("低于满血 %.0f%% 触发（建议 85~95）") % (th * 100))
                    self.e_threshold.configure(state="normal")
                elif diff:
                    self.lbl_th_hint.configure(text=tr("0.80~0.92，分数 < 阈值触发"))
                    self.e_threshold.configure(state="normal")
                else:
                    self.lbl_th_hint.configure(text=tr("0.70~0.95，分数 ≥ 阈值触发"))
                    self.e_threshold.configure(state="normal")
            else:
                for w in (self.lbl_th_label, self.e_threshold, self.lbl_th_hint):
                    w.grid_remove()
            # 方向按钮：template / ocr 可用；hp 禁用并抹掉高亮，避免看起来还能点
            if mode in ("template", "ocr"):
                self.seg_dir.configure(
                    state="normal", selected_color=RED,
                    selected_hover_color=RED_HOVER, unselected_color=CARD2,
                    unselected_hover_color=HOVER, text_color=TEXT)
            else:
                self.seg_dir.configure(
                    state="disabled", selected_color=CARD2,
                    selected_hover_color=CARD2, unselected_color=CARD2,
                    unselected_hover_color=CARD2, text_color=BORDER_HI)
            # 布局分流：OCR 下方向按钮独占一行居左（避免右侧超界）；
            # 样本比对 / 血量下降保持原布局，仍放在阈值行最右侧。
            if mode == "ocr":
                self.seg_dir.grid(row=1, column=0, columnspan=3, sticky="w", pady=4)
            else:
                self.seg_dir.grid(row=1, column=3, sticky="w", padx=(12, 0), pady=4)
            # 匹配方式按钮：仅 OCR 显示
            if mode == "ocr":
                for w in (self.lbl_mode2_label, self.seg_mode2, self.lbl_mode2_hint):
                    w.grid()
                self._refresh_mode2_hint()
            else:
                for w in (self.lbl_mode2_label, self.seg_mode2, self.lbl_mode2_hint):
                    w.grid_remove()
            # 预处理盒仅 OCR 显示；样本库控件在 template / hp 显示
            if mode == "ocr":
                self.prep_box.pack(fill="x")
                self.sample_box.pack_forget()
                self.btn_sample.pack_forget()
                self.btn_clear_samples.pack_forget()
                self.sample_strip.pack_forget()
            else:
                self.prep_box.pack_forget()
                self.sample_box.pack(fill="x")
                self.btn_sample.pack(side="left")
                self.btn_clear_samples.pack(side="left", padx=(8, 0))
                self.sample_strip.pack(fill="x", padx=16, pady=(0, 4))
            self._refresh_target_hint()
        except Exception:
            pass

    def _refresh_mode2_hint(self):
        """匹配方式提示；单数字 + 包含匹配给风险红字。"""
        try:
            target = self.e_target.get().strip()
            mm = self.var_match_mode.get()
            if mm == "contains":
                if _target_kind(target) == "digit" and re.fullmatch(r"\d", target):
                    self.lbl_mode2_hint.configure(
                        text=tr("单数字+包含：64/16 也会算出现，慎用于未出现模式"),
                        text_color=DANGER)
                else:
                    self.lbl_mode2_hint.configure(
                        text=tr("目标作为子串出现在某段内即算出现"), text_color=TEXT_DIM)
            else:
                self.lbl_mode2_hint.configure(
                    text=tr("某段与目标完全相等才算出现（字母忽略大小写）"),
                    text_color=TEXT_DIM)
        except Exception:
            pass

    def _on_match_dir_change(self, value):
        self.var_match_dir.set("diff" if value == tr("未出现目标触发") else "same")
        self._refresh_threshold_hint()
        self._update_mode_hint(self.var_mode.get())
        self._save_config()
        if self.var_match_dir.get() == "diff" and not self.var_edge.get():
            self.set_status(tr("未出现模式下建议勾选「仅变化时按一次」，否则会按冷却连发"), ORANGE)

    def _on_match_mode_change(self, value):
        self.var_match_mode.set("contains" if value == tr("包含") else "exact")
        self._refresh_threshold_hint()
        self._save_config()

    def _on_mode_change(self, value):
        mode = ("template" if value == tr("样本比对")
                else ("hp" if value == tr("血量下降") else "ocr"))
        self.var_mode.set(mode)
        self._update_mode_hint(mode)
        self._refresh_threshold_hint()
        self._save_config()

    def _toggle_topmost(self):
        try:
            self.attributes("-topmost", bool(self.var_top.get()))
        except Exception:
            pass
        self._save_config()

    # ------------------------------------------------ 区域
    def _refresh_region_label(self):
        if not self.region:
            self.lbl_region.configure(text=tr("未选择区域"), text_color=TEXT_DIM)
            return
        x, y, w, h = self.region
        self.lbl_region.configure(text="%d × %d  @ (%d, %d)" % (w, h, x, y),
                                  text_color=CYAN)

    def _pick_region(self):
        if self.running:
            self.set_status(tr("请先停止监测再框选"), ORANGE)
            return
        self.withdraw()
        self.after(260, self._show_picker)

    def _show_picker(self):
        try:
            RegionPicker(self, self._on_region_picked, self._on_pick_cancel)
        except Exception as e:
            log.exception("框选失败")
            self.deiconify()
            self.set_status(tr("框选失败: %s") % e, DANGER)

    def _on_pick_cancel(self):
        self.set_status(tr("已取消框选"), TEXT_DIM)

    def _on_region_picked(self, region):
        self.region = list(region)
        # 区域变了，旧样本尺寸/位置都对不上，整库失效
        self._discard_all_samples()
        self._refresh_region_label()
        self._save_config()
        self.set_status(tr("区域已设定，请把数字调到目标值后点「采集样本」"), GREEN)
        self._preview_region()

    def _clear_region(self):
        self.region = None
        self._discard_all_samples()
        self._refresh_region_label()
        self.lbl_preview.configure(image="", text=tr("（框选后显示）"))
        self._last_img = None
        self._save_config()

    def _discard_all_samples(self):
        try:
            for p in self._sample_files():
                os.remove(p)
        except Exception:
            log.exception("清理旧样本失败")
        self._samples = []
        self.groups[self.current_group]["samples"] = self._samples
        self._rebuild_sample_strip()

    def _grab(self):
        """抓当前组的区域（界面预览 / 采集样本 / 测一次用）。"""
        return self._grab_region(self.region)

    def _fit_image(self, img, max_w, max_h):
        ratio = min(max_w / max(1, img.width), max_h / max(1, img.height), 4.0)
        nw, nh = max(1, int(img.width * ratio)), max(1, int(img.height * ratio))
        disp = img.resize((nw, nh), Image.LANCZOS)
        return ctk.CTkImage(light_image=disp, dark_image=disp, size=(nw, nh))

    def _build_prep_box(self, parent):
        """预处理参数盒（仅 OCR 显示）：总开关 + 降噪/对比度/锐化滑块 + Otsu 开关。
        总开关关 = 轻量旧版链路，子控件置灰不可点；开 = 增强链路，参数可调。"""
        d = _merge_prep(self.cfg.get("ocr_prep") if hasattr(self, "cfg") else None)
        self.var_enabled = tk.BooleanVar(value=bool(d.get("enabled", False)))
        self.var_denoise = tk.DoubleVar(value=d["denoise"])
        self.var_contrast = tk.DoubleVar(value=d["contrast"])
        self.var_sharpen = tk.DoubleVar(value=d["sharpen"])
        self.var_binarize = tk.BooleanVar(value=d["binarize"])

        ctk.CTkLabel(parent, text=tr("图像预处理"), font=FONT_SMALL,
                     text_color=TEXT_DIM, anchor="w").pack(fill="x")

        self.chk_enabled = ctk.CTkCheckBox(
            parent, text=tr("启用精细预处理"), variable=self.var_enabled,
            font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
            hover_color=RED_HOVER, border_color=BORDER,
            checkbox_width=18, checkbox_height=18,
            command=self._on_prep_change)
        self.chk_enabled.pack(anchor="w", pady=(4, 0))

        def _row(label, var, sl_from, sl_to, sl_step, val_fmt, on_change):
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x", pady=(6, 0))
            ctk.CTkLabel(row, text=tr(label), font=FONT_SMALL, text_color=TEXT_DIM,
                         width=44, anchor="w").pack(side="left")
            sl = ctk.CTkSlider(row, from_=sl_from, to=sl_to, number_of_steps=int((sl_to - sl_from) / sl_step),
                                variable=var, width=150, height=16, command=lambda _v: on_change())
            sl.pack(side="left", padx=(6, 4))
            val = ctk.CTkLabel(row, text=val_fmt(var.get()), font=FONT_MONO_S,
                               text_color=CYAN, width=40, anchor="w")
            val.pack(side="left")
            return sl, val

        self.sl_denoise, self.lbl_denoise_val = _row(
            "降噪", self.var_denoise, 0, 2.0, 0.1, lambda v: "%.1f" % v, self._on_prep_change)
        self.sl_contrast, self.lbl_contrast_val = _row(
            "对比度", self.var_contrast, 0, 5.0, 0.5, lambda v: "%.1f" % v, self._on_prep_change)
        self.sl_sharpen, self.lbl_sharpen_val = _row(
            "锐化", self.var_sharpen, 0, 200, 10, lambda v: "%d%%" % v, self._on_prep_change)

        self.chk_binarize = ctk.CTkCheckBox(parent, text=tr("纯黑白（Otsu）"), variable=self.var_binarize,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=BORDER,
                        checkbox_width=18, checkbox_height=18,
                        command=self._on_prep_change)
        self.chk_binarize.pack(anchor="w", pady=(6, 0))

        self._sync_prep_enabled_state()

    def _sync_prep_enabled_state(self):
        """总开关关闭时，滑块与 Otsu 置灰不可点；打开时恢复可用。"""
        try:
            on = bool(self.var_enabled.get())
            state = "normal" if on else "disabled"
            for w in (self.sl_denoise, self.sl_contrast, self.sl_sharpen, self.chk_binarize):
                w.configure(state=state)
        except Exception:
            pass

    def _current_prep(self):
        return {
            "enabled": bool(self.var_enabled.get()),
            "denoise": round(float(self.var_denoise.get()), 1),
            "contrast": round(float(self.var_contrast.get()), 1),
            "sharpen": int(float(self.var_sharpen.get())),
            "binarize": bool(self.var_binarize.get()),
        }

    def _on_prep_change(self):
        try:
            self._sync_prep_enabled_state()
            self.lbl_denoise_val.configure(text="%.1f" % self.var_denoise.get())
            self.lbl_contrast_val.configure(text="%.1f" % self.var_contrast.get())
            self.lbl_sharpen_val.configure(text="%d%%" % self.var_sharpen.get())
        except Exception:
            pass
        self._refresh_preview_image()
        self._save_config()

    def _refresh_preview_image(self):
        """按当前参数重算预览图；template/hp 显示原图，OCR 显示预处理后的图。"""
        if not self._last_img:
            return
        try:
            mode = self.var_mode.get() if hasattr(self, "var_mode") else "ocr"
            if mode == "ocr":
                disp = ocr_preprocess(self._last_img, self._current_prep())
                max_w = 180
            else:
                disp = self._last_img
                max_w = 250
            self._preview_photo = self._fit_image(disp, max_w, 70)
            self.lbl_preview.configure(image=self._preview_photo, text="")
        except Exception as e:
            log.exception("预览刷新失败: %s", e)

    def _preview_region(self, img=None):
        if img is None:
            img = self._grab()
        if img is None:
            return
        self._last_img = img.copy()
        self._refresh_preview_image()

    # ------------------------------------------------ 样本库（每组独立，可多张）
    def _group_sample_dir(self, gi=None):
        gi = self.current_group if gi is None else gi
        d = os.path.join(SAMPLE_DIR, "g%d" % (gi + 1))
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            log.exception("创建样本目录失败: %s", d)
        return d

    def _sample_files(self, gi=None):
        d = self._group_sample_dir(gi)
        try:
            files = sorted(f for f in os.listdir(d) if f.lower().endswith(".png"))
            return [os.path.join(d, f) for f in files]
        except Exception:
            return []

    def _add_sample_entry(self, path, img):
        entry = {
            "path": path,
            "img": img.copy(),
            "w": img.width,
            "h": img.height,
            "arr": to_gray_array(img),
            "photo": self._fit_image(img, 88, 58),
            "red": red_ratio(img),
        }
        self._samples.append(entry)
        self._rebuild_sample_strip()

    def _rebuild_sample_strip(self):
        try:
            for w in self.sample_strip.winfo_children():
                w.destroy()
        except Exception:
            pass
        n = len(self._samples)
        if n:
            self.lbl_sample_count.configure(
                text=tr("已采集 %d 张（命中任意一张即触发）") % n, text_color=TEXT)
            self.lbl_sample_hint.configure(text=tr("点击缩略图可删除"))
        else:
            self.lbl_sample_count.configure(text=tr("未采集"), text_color=TEXT_DIM)
            self.lbl_sample_hint.configure(text=tr("可采多张，命中任一张即触发"))
            ctk.CTkLabel(self.sample_strip, text=tr("（暂无样本）"), font=FONT_SMALL,
                         text_color=TEXT_DIM).pack(side="left", pady=20)
            return
        for i, s in enumerate(self._samples):
            cell = ctk.CTkFrame(self.sample_strip, fg_color=CARD2, corner_radius=6,
                                width=92, height=66)
            cell.pack(side="left", padx=(0, 6))
            cell.pack_propagate(False)
            lbl = ctk.CTkLabel(cell, image=s["photo"], text="")
            lbl.pack(expand=True)
            idx = ctk.CTkLabel(cell, text=str(i + 1), font=("Consolas", 9),
                               text_color=TEXT_DIM)
            idx.place(x=4, y=1)
            for w in (cell, lbl, idx):
                w.bind("<Button-1>", lambda e, k=i: self._remove_sample(k))

    def _capture_sample(self):
        if not self.region:
            self.set_status(tr("请先框选区域"), DANGER)
            return
        if len(self._samples) >= MAX_SAMPLES:
            self.set_status(tr("最多 %d 张样本，先点缩略图删掉旧的") % MAX_SAMPLES, ORANGE)
            return
        img = self._grab()
        if img is None:
            self.set_status(tr("截图失败"), DANGER)
            return
        try:
            name = "sample_%s_%03d.png" % (
                datetime.now().strftime("%Y%m%d_%H%M%S.%f")[:-3], len(self._samples) + 1)
            path = os.path.join(self._group_sample_dir(), name)
            img.save(path)
            self._add_sample_entry(path, img)
            self.lbl_result.configure(
                text=tr("样本已加入（第 %d 张），可继续采或开始监测") % len(self._samples),
                text_color=GREEN)
            self.set_status(tr("样本 +1，当前 %d 张；命中任意一张都会触发") % len(self._samples),
                            GREEN)
            log.info("采集样本 #%d region=%s size=%s path=%s",
                     len(self._samples), self.region, img.size, path)
        except Exception as e:
            log.exception("采集样本失败")
            self.set_status(tr("采集样本失败: %s") % e, DANGER)

    def _migrate_legacy_samples(self):
        """旧版样本：samples 根目录 png / 单样本文件 → 组 1 目录。只做一次。"""
        if self.current_group != 0:
            return
        try:
            legacy = [os.path.join(SAMPLE_DIR, f) for f in os.listdir(SAMPLE_DIR)
                      if f.lower().endswith(".png")]
        except Exception:
            legacy = []
        for p in legacy:
            try:
                shutil.move(p, os.path.join(self._group_sample_dir(0),
                                            "sample_legacy_%s" % os.path.basename(p)))
                log.info("旧样本已迁移到组 1: %s", p)
            except Exception:
                log.exception("迁移旧样本失败: %s", p)
        try:
            if not self._sample_files(0) and os.path.exists(SAMPLE_PATH):
                img = Image.open(SAMPLE_PATH).convert("RGB")
                path = os.path.join(self._group_sample_dir(0), "sample_legacy_001.png")
                img.save(path)
                os.remove(SAMPLE_PATH)
                log.info("旧单样本已迁移: %s", path)
        except Exception:
            log.exception("迁移旧单样本失败")

    @staticmethod
    def _read_samples(gi):
        """从磁盘读某一组的样本（不含缩略图，给后台组用）。"""
        out = []
        d = os.path.join(SAMPLE_DIR, "g%d" % (gi + 1))
        try:
            files = sorted(f for f in os.listdir(d) if f.lower().endswith(".png"))
        except Exception:
            return out
        for f in files[:MAX_SAMPLES]:
            path = os.path.join(d, f)
            try:
                img = Image.open(path).convert("RGB")
                out.append({"path": path, "img": img.copy(), "w": img.width,
                            "h": img.height, "arr": to_gray_array(img),
                            "red": red_ratio(img), "photo": None})
            except Exception:
                log.exception("读取样本失败: %s", path)
        return out

    def _load_samples(self, quiet=False):
        try:
            self._migrate_legacy_samples()
            entries = self._read_samples(self.current_group)
            self._samples = []
            for s in entries:
                s["photo"] = self._fit_image(s["img"], 88, 58)
                self._samples.append(s)
            self.groups[self.current_group]["samples"] = self._samples
            self._rebuild_sample_strip()
            if self._samples and not quiet:
                self.set_status(tr("已加载 %d 张样本") % len(self._samples), GREEN)
            return len(self._samples) > 0
        except Exception as e:
            log.exception("加载样本失败: %s", e)
            return False

    def _load_all_groups_samples(self):
        """启动时把所有组的样本都读进来，否则后台组会因“无样本”被跳过。"""
        for i, g in enumerate(self.groups):
            if i == self.current_group:
                g["samples"] = self._samples
                continue
            try:
                g["samples"] = self._read_samples(i)
            except Exception:
                log.exception("加载 %s 的样本失败", g.get("name"))
                g["samples"] = []

    def _remove_sample(self, idx):
        if self.running:
            return
        try:
            s = self._samples[idx]
        except Exception:
            return
        if not messagebox.askyesno(tr("删除样本"), tr("删除第 %d 张样本？") % (idx + 1)):
            return
        try:
            if os.path.exists(s["path"]):
                os.remove(s["path"])
        except Exception:
            log.exception("删除样本文件失败")
        self._load_samples(quiet=True)
        self.set_status(tr("已删除，样本剩 %d 张") % len(self._samples), TEXT_DIM)

    def _clear_samples(self):
        if self.running:
            return
        if not self._samples:
            self.set_status(tr("样本库已经是空的"), TEXT_DIM)
            return
        if not messagebox.askyesno(tr("清空样本"), tr("清空全部 %d 张样本？") % len(self._samples)):
            return
        try:
            for p in self._sample_files():
                os.remove(p)
        except Exception:
            log.exception("清空样本失败")
        self._samples = []
        self.groups[self.current_group]["samples"] = self._samples
        self._rebuild_sample_strip()
        self.set_status(tr("样本库已清空"), TEXT_DIM)

    def _best_match(self, img, samples=None):
        """当前画面与指定组的样本逐张比对，取最高分。"""
        samples = self._samples if samples is None else samples
        best = (-1.0, 0.0, 0.0, -1)
        for i, s in enumerate(list(samples)):
            try:
                cur = to_gray_array(img, (s["w"], s["h"]))
                score, ncc, iou = compare_images(s["arr"], cur)
                if score > best[0]:
                    best = (score, ncc, iou, i)
            except Exception:
                continue
        return best

    # ------------------------------------------------ 测试 / 截图
    def _test_once(self):
        if not self.region:
            self.set_status(tr("请先框选区域"), DANGER)
            return
        img = self._grab()
        if img is None:
            self.set_status(tr("截图失败"), DANGER)
            return
        self._preview_region(img)
        mode = self.var_mode.get()
        if mode == "template":
            if not self._samples:
                self.set_status(tr("样本库是空的，请先点「采集样本」"), ORANGE)
                return
            score, ncc, iou, idx = self._best_match(img)
            th = self._safe_float(self.e_threshold.get(), 0.8)
            diff = self.var_match_dir.get() == "diff"
            if diff and th < 0.70:
                self.set_status(tr("不相似模式的分数最低只有 0.70（亮度变化不影响主权重），阈值请填 0.70 以上"), ORANGE)
                return
            hit = (score < th) if diff else (score >= th)
            if idx >= 0:
                self.lbl_ocr_text.configure(
                    text=tr("最佳匹配 第%d张  相似度 %.3f  (NCC %.2f / 重合 %.2f)") %
                         (idx + 1, score, ncc, iou))
            else:
                self.lbl_ocr_text.configure(text=tr("比对失败"))
            if diff:
                self.lbl_result.configure(
                    text=(tr("不相似 ✓ 相似度 %.3f < 阈值 %.2f，已判定触发") % (score, th)) if hit
                    else (tr("仍相似，相似度 %.3f ≥ 阈值 %.2f，不触发") % (score, th)),
                    text_color=GREEN if hit else ORANGE)
            else:
                self.lbl_result.configure(
                    text=(tr("命中 ✓ 第%d张 达到阈值 %.2f") % (idx + 1, th)) if hit
                    else (tr("未命中，最高分 %.3f（第%d张），阈值 %.2f") % (score, idx + 1, th)),
                    text_color=GREEN if hit else ORANGE)
            log.info("测试[样本] best=%.3f ncc=%.2f iou=%.2f sample=%d hit=%s",
                     score, ncc, iou, idx + 1, hit)
        elif mode == "hp":
            if not self._samples:
                self.set_status(tr("样本库是空的，请先点「采集样本」"), ORANGE)
                return
            ref = max([float(s.get("red") or 0.0) for s in self._samples] or [0.0])
            cur = red_ratio(img)
            th = self._safe_float(self.e_threshold.get(), 0.8)
            if ref <= 0.02:
                self.set_status(tr("样本里几乎没有红色像素，请重新框选血球区域"), DANGER)
                return
            hit = cur < ref * th
            self.lbl_ocr_text.configure(
                text=tr("当前红色占比 %.1f%%，满血基准 %.1f%%") % (cur * 100, ref * 100))
            self.lbl_result.configure(
                text=(tr("掉血 ✓ 血量约 %.0f%%，低于 %.0f%% 触发线") %
                      (cur / ref * 100, th * 100)) if hit
                else (tr("满血，血量约 %.0f%%，未到 %.0f%% 触发线") %
                      (cur / ref * 100, th * 100)),
                text_color=GREEN if hit else ORANGE)
            log.info("测试[血量] cur=%.3f ref=%.3f th=%.0f%% hit=%s",
                     cur, ref, th * 100, hit)
        else:
            self._test_ocr(img)

    def _test_ocr(self, img=None):
        # OCR 绝不能在 Tk 主线程里跑：Windows 事件循环会阻塞消息泵，界面直接假死
        if img is None:
            img = self._last_img or self._grab()
        if img is None:
            self.set_status(tr("截图失败"), DANGER)
            return
        self.btn_test.configure(state="disabled")
        self.set_status(tr("OCR 识别中…"), ORANGE)
        target = self.e_target.get().strip()
        prep = self._current_prep()

        def work():
            loop = None
            try:
                if not ensure_ocr():
                    self.after(0, lambda: self._ocr_done(None, "OCR 组件不可用: %s" % OCR_ERR))
                    return
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                kind = _target_kind(target)
                match_mode = self.var_match_mode.get()
                text = ocr_pil_image(img, loop, params=prep)
                tokens, _ = extract_tokens(text, digit_mode=(kind == "digit"))
                if not tokens:
                    # 正相读不出 token：反相重试，只在反相确实读出 token 时才采用
                    text_inv = ocr_pil_image(img, loop, invert=True, params=prep)
                    tokens_inv, _ = extract_tokens(text_inv, digit_mode=(kind == "digit"))
                    if tokens_inv:
                        text, tokens = text_inv, tokens_inv
                self.after(0, lambda t=text, mm=match_mode: self._ocr_done(t, None, target, mm))
            except Exception as e:
                log.exception("OCR 失败")
                self.after(0, lambda err=str(e): self._ocr_done(None, err))
            finally:
                if loop:
                    loop.close()

        threading.Thread(target=work, daemon=True).start()

    def _ocr_done(self, text, err=None, target="", match_mode="exact"):
        try:
            self.btn_test.configure(state="normal")
        except Exception:
            pass
        if err:
            self.set_status(tr("识别失败: %s") % err, DANGER)
            self.lbl_result.configure(text=tr("OCR 失败（详情见日志）"), text_color=DANGER)
            return
        try:
            kind = _target_kind(target)
            tokens, _ = extract_tokens(text or "", digit_mode=(kind == "digit"))
            if not (text or "").strip():
                log.warning("OCR 读为空文本（区域可能没框对）")
                self.set_status(tr("OCR 读为空文本（区域可能没框对）"), DANGER)
            matched, tokens = value_matches(tokens, target, match_mode)
            diff = self.var_match_dir.get() == "diff"
            hit = (not matched) if diff else matched
            mode_label = tr("精确") if match_mode == "exact" else tr("包含")
            self.lbl_ocr_text.configure(
                text=tr("OCR 原文: %r  tokens: %s  档位: %s") % (text or "", tokens, mode_label))
            if diff:
                self.lbl_result.configure(
                    text=(tr("未出现目标 %s ✓  触发") % target) if hit else
                         (tr("仍是目标 %s，不触发") % target),
                    text_color=GREEN if hit else ORANGE)
            else:
                self.lbl_result.configure(
                    text=(tr("命中 %s ✓") % target) if hit else
                         (tr("未命中（识别到: %s）") % (",".join(tokens) if tokens else tr("无"))),
                    text_color=GREEN if hit else ORANGE)
            self.set_status(tr("OCR 完成"), GREEN if hit else TEXT_DIM)
            log.info("测试[OCR] text=%r tokens=%r dir=%s mode=%s hit=%s", text, tokens,
                     "diff" if diff else "same", match_mode, hit)
        except Exception as e:
            log.exception("OCR 结果处理失败")

    def _save_shot_manual(self):
        img = self._last_img or self._grab()
        if img is None:
            self.set_status(tr("还没有可保存的截图"), ORANGE)
            return
        path = self._write_shot(img, "manual")
        if path:
            self.set_status(tr("已保存: %s") % path, GREEN)

    def _write_shot(self, img, tag="hit"):
        try:
            self._shot_seq += 1
            name = "%s_%03d.png" % (datetime.now().strftime("%Y%m%d_%H%M%S"), self._shot_seq)
            path = os.path.join(SHOT_DIR, name)
            img.save(path)
            log.info("截图已保存: %s (%s)", path, tag)
            self._trim_shots()
            return path
        except Exception as e:
            log.exception("保存截图失败: %s", e)
            return None

    def _trim_shots(self, keep=40):
        try:
            files = sorted(
                [os.path.join(SHOT_DIR, f) for f in os.listdir(SHOT_DIR) if f.endswith(".png")],
                key=lambda p: os.path.getmtime(p))
            for p in files[:-keep]:
                os.remove(p)
        except Exception:
            pass

    # ------------------------------------------------ 录制
    def _start_record_global(self, which):
        self._recording_global = which
        self._mods.clear()
        self.set_status(tr("请按下新的%s键（Esc 取消，可组合如 ctrl+f7）") %
                        (tr("开始") if which == "start" else tr("停止")), ORANGE)

    def _start_record_trigger(self):
        self._recording_trigger = True
        self._mods.clear()
        self.set_status(tr("请按下触发键（Esc 取消，可组合如 ctrl+1）"), ORANGE)

    def _commit_global(self, which, combo):
        others = {"start": [self.hotkey_stop, self.hotkey_show],
                  "stop": [self.hotkey_start, self.hotkey_show],
                  "show": [self.hotkey_start, self.hotkey_stop]}[which]
        conflicts = []
        if combo in others:
            conflicts.append(tr("另一个快捷键"))
        if combo in [g.get("trigger_key") for g in self.groups]:
            conflicts.append(tr("某个组的触发键"))
        if conflicts:
            ok = messagebox.askyesno(
                tr("快捷键冲突"),
                tr("%s 与已设的%s相同，可能互相干扰。\n\n仍要使用这个键吗？") %
                (combo, list_sep().join(conflicts)))
            if not ok:
                self.set_status(tr("已取消"), TEXT_DIM)
                return
        if which == "start":
            self.hotkey_start = combo
            self.lbl_hk_start.configure(text=combo)
        elif which == "stop":
            self.hotkey_stop = combo
            self.lbl_hk_stop.configure(text=combo)
        else:
            self.hotkey_show = combo
            self.lbl_hk_show.configure(text=combo)
        self._refresh_hint()
        self._save_config()
        self.set_status(tr("已设定%s键: %s，立即生效") %
                        ({"start": tr("开始"), "stop": tr("停止"),
                          "show": tr("界面")}[which], combo), GREEN)

    def _commit_trigger(self, combo):
        if combo in (self.hotkey_start, self.hotkey_stop, self.hotkey_show):
            ok = messagebox.askyesno(
                tr("快捷键冲突"),
                tr("%s 与开始/停止键相同，监测中会互相干扰。\n\n仍要使用这个键吗？") % combo)
            if not ok:
                self.set_status(tr("已取消"), TEXT_DIM)
                return
        other = [g.get("name") for i, g in enumerate(self.groups)
                 if i != self.current_group and g.get("trigger_key") == combo]
        if other:
            ok = messagebox.askyesno(
                tr("触发键重复"),
                tr("%s 与 %s 的触发键相同，两组会按下同一个键。\n\n仍要使用吗？") %
                (combo, list_sep().join(other)))
            if not ok:
                self.set_status(tr("已取消"), TEXT_DIM)
                return
        self.trigger_key = combo
        self.groups[self.current_group]["trigger_key"] = combo
        self.lbl_trigger.configure(text=combo)
        self._save_config()
        self.set_status(tr("%s 的触发键已设为: %s") %
                        (self.groups[self.current_group]["name"], combo), GREEN)

    # ------------------------------------------------ 监听
    def _start_listener(self):
        mod_keys = {
            keyboard.Key.ctrl_l, keyboard.Key.ctrl_r,
            keyboard.Key.shift_l, keyboard.Key.shift_r,
            keyboard.Key.alt_l, keyboard.Key.alt_r,
            keyboard.Key.cmd,
        }

        def on_press(key):
            try:
                if self._injecting:
                    return
                ks = key_to_str(key)

                if self._recording_trigger:
                    if key == keyboard.Key.esc:
                        self._recording_trigger = False
                        self._mods.clear()
                        self.after(0, lambda: self.set_status(tr("已取消录制"), TEXT_DIM))
                        return
                    if key in mod_keys:
                        self._mods.add(ks)
                        return
                    combo = "+".join(list(self._mods) + [ks])
                    self._recording_trigger = False
                    self._mods.clear()
                    self.after(0, lambda c=combo: self._commit_trigger(c))
                    return

                if self._recording_global:
                    if key == keyboard.Key.esc:
                        self._recording_global = None
                        self._mods.clear()
                        self.after(0, lambda: self.set_status(tr("已取消录制"), TEXT_DIM))
                        return
                    if key in mod_keys:
                        self._mods.add(ks)
                        return
                    combo = "+".join(list(self._mods) + [ks])
                    which = self._recording_global
                    self._recording_global = None
                    self._mods.clear()
                    self.after(0, lambda w=which, c=combo: self._commit_global(w, c))
                    return

                # 热键只投递到队列，由主线程轮询执行。
                # 跨线程直接调 after() 在 Tk 高负载时会排队，导致按了没反应。
                if ks in (self.hotkey_stop, self.hotkey_show, self.hotkey_start):
                    log.info("[热键] 收到 %s", ks)
                    self._hk_queue.put(ks)
                    return
            except Exception:
                log.exception("on_press 异常")

        try:
            self.kb_listener = keyboard.Listener(on_press=on_press)
            self.kb_listener.daemon = True
            self.kb_listener.start()
            log.info("键盘监听已启动")
        except Exception as e:
            log.exception("键盘监听启动失败")
            self.set_status(tr("键盘监听启动失败: %s") % e, DANGER)

    def _poll_hotkeys(self):
        """主线程每 50ms 消费一次热键队列。监听线程不再直接碰 Tk。"""
        try:
            while True:
                ks = self._hk_queue.get_nowait()
                try:
                    if ks == self.hotkey_stop:
                        if self.running:
                            self._stop()
                        else:
                            # 界面显示已停，但后台线程可能还在收尾，补一刀
                            self.stop_flag = True
                            self._release_all_trigger_keys()
                            log.info("[热键] %s 收到（界面已是停止态），已补发停止指令", ks)
                    elif ks == self.hotkey_start:
                        if not self.running:
                            self._start()
                    elif ks == self.hotkey_show:
                        self._toggle_window()
                except Exception:
                    log.exception("[热键] 处理 %s 失败", ks)
        except queue.Empty:
            pass
        # 按键残留看门狗：正常一次按键不足 100ms，若登记表里超过 1.5 秒仍未抬起，
        # 说明有异常路径漏了 release，必须强制抬起——否则系统会一直自动重复。
        try:
            stale = _inflight_drain(1.5)
            if stale:
                kb = keyboard.Controller()
                for kk in stale:
                    for k in str_to_keys(kk):
                        try:
                            kb.release(k)
                        except Exception:
                            pass
                log.warning("发现残留按下的键 %s，已强制抬起", stale)
        except Exception:
            pass
        try:
            self.after(50, self._poll_hotkeys)
        except Exception:
            pass

    # ------------------------------------------------ 运行
    def _parse_params(self):
        interval = self._safe_int(self.e_interval.get(), -1)
        cooldown = self._safe_int(self.e_cooldown.get(), -1)
        target = self.e_target.get().strip()
        threshold = self._safe_float(self.e_threshold.get(), -1)
        if interval < 50 or interval > 10000:
            return None, tr("检测间隔请填 50~10000 毫秒")
        if cooldown < 0 or cooldown > 60000:
            return None, tr("触发冷却请填 0~60000 毫秒")
        # OCR 不看阈值，跳过范围校验；样本比对 / 血量下降才校验
        if self.var_mode.get() != "ocr" and not (0.3 <= threshold <= 1.0):
            return None, tr("相似度阈值请填 0.3~1.0")
        if not target:
            return None, tr("请填写目标数字")
        return (interval, cooldown, target, threshold), None

    def _start(self):
        if self.running:
            return
        self._collect_current_group()

        active = []
        skipped = []
        for i, g in enumerate(self.groups):
            name = g.get("name") or group_name(i)
            if not g.get("enabled", True):
                skipped.append(tr("%s(已停用)") % name)
                continue
            if not g.get("region"):
                skipped.append(name)
                continue
            if not g.get("trigger_key"):
                skipped.append(tr("%s(无触发键)") % name)
                continue
            if g.get("mode") in ("template", "hp") and not g.get("samples"):
                skipped.append(tr("%s(无样本)") % name)
                continue
            try:
                interval = int(g.get("interval"))
                cooldown = int(g.get("cooldown"))
                threshold = float(g.get("threshold"))
            except Exception:
                skipped.append(tr("%s(参数错误)") % name)
                continue
            if interval < 50 or interval > 10000 or cooldown < 0 or cooldown > 60000:
                skipped.append(tr("%s(参数超出范围)") % name)
                continue
            if g.get("mode") in ("template", "hp") and not (0.3 <= threshold <= 1.0):
                skipped.append(tr("%s(参数超出范围)") % name)
                continue
            if g.get("mode") == "template" and g.get("match_dir") == "diff" \
                    and threshold < 0.70:
                skipped.append(tr("%s(不相似模式阈值需 ≥ 0.70)") % name)
                continue
            active.append({
                "idx": i,
                "name": name,
                "region": list(g["region"]),
                "samples": list(g.get("samples") or []),
                "ref_red": max([float(s.get("red") or 0.0)
                                for s in (g.get("samples") or [])] or [0.0]),
                "mode": g.get("mode") or "template",
                "match_dir": g.get("match_dir") or "same",
                "match_mode": g.get("match_mode") or "exact",
                "interval": interval,
                "cooldown": cooldown,
                "threshold": threshold,
                "target": str(g.get("target") or "1"),
                "trigger_key": g.get("trigger_key"),
                "edge": bool(g.get("edge", False)),
                "last_hit": False,
                "last_press_ts": 0.0,
                "hit_count": 0,
            })

        if not active:
            if skipped:
                self.set_status(tr("没有可运行的组（%s）：先框选区域并采集样本") % list_sep().join(skipped),
                                DANGER)
            else:
                self.set_status(tr("请先框选区域并采集样本"), DANGER)
            return

        if any(g["mode"] == "ocr" for g in active) and not ensure_ocr():
            self.set_status(tr("OCR 组件不可用: %s") % OCR_ERR, DANGER)
            return

        self._save_config()
        self._run_id += 1
        my_run = self._run_id
        self.running = True
        self.stop_flag = False
        self._last_hit = False
        self._last_press_ts = 0.0
        for g in self.groups:
            g["hit_count"] = 0
            g["last_hit"] = False
            g["last_press_ts"] = 0.0
        self.btn_start.configure(state="disabled", fg_color=RED_DARK, text=tr("监测中..."))
        self.btn_pick.configure(state="disabled")
        self.btn_sample.configure(state="disabled")
        self.btn_clear_samples.configure(state="disabled")
        self.btn_test.configure(state="disabled")
        self._refresh_group_tabs()

        if len(active) == 1:
            a = active[0]
            self.set_status(tr("监测中：%s 每 %dms 判定一次，命中就按 [%s]") %
                            (a["name"], a["interval"], a["trigger_key"]), GREEN)
        else:
            self.set_status(tr("监测中：%d 组并行，各自独立判定与按键") % len(active), GREEN)
        if skipped:
            log.info("跳过的组: %s", skipped)
            self.lbl_result.configure(text=tr("未参与运行的组: %s") % list_sep().join(skipped),
                                      text_color=ORANGE)
        log.info("启动 active=%s skipped=%s",
                 [(a["name"], a["region"], a["trigger_key"], a["mode"]) for a in active],
                 skipped)

        self.worker = threading.Thread(
            target=self._worker,
            args=(active, bool(self.var_save_shots.get()), my_run),
            daemon=True)
        self.worker.start()

        if bool(self.var_hide.get()):
            self._hide_job = self.after(320, self._hide_self)
        else:
            self._hide_job = None

    def _hide_self(self):
        self._hide_job = None
        try:
            self.attributes("-topmost", False)
            self.withdraw()
        except Exception:
            log.exception("隐藏窗口失败")

    def _restore_self(self):
        try:
            self.deiconify()
            self.attributes("-topmost", True)
            self.lift()
            self.focus_force()
        except Exception:
            pass

    def _stop(self):
        # 先落停止标志、再抬键：即使界面状态已经是停止，也保证后台线程被叫停，
        # 并防止某次 press 没配对 release 导致角色一直按着触发键。
        self.stop_flag = True
        self._release_all_trigger_keys()
        if not self.running:
            log.info("停止指令（已在停止态，补发 stop_flag）")
            return
        self.running = False
        self.set_status(tr("已停止"), TEXT_DIM)
        log.info("停止监测")
        self.btn_start.configure(state="normal", fg_color=RED, text=tr("开 始 监 测"))
        self.btn_pick.configure(state="normal")
        self.btn_sample.configure(state="normal")
        self.btn_clear_samples.configure(state="normal")
        self.btn_test.configure(state="normal")
        self._refresh_group_tabs()
        was_hidden = (not self._window_visible()) or (self._hide_job is not None)
        if self._hide_job is not None:
            try:
                self.after_cancel(self._hide_job)
            except Exception:
                pass
            self._hide_job = None

        if bool(self.var_hide_after_stop.get()):
            if was_hidden:
                self._hide_self()
                log.info("停止后保持隐藏（按 %s 可叫出界面）", self.hotkey_show)
                msg = tr("已停止，仍在后台运行；按 %s 显示界面") % self.hotkey_show.upper()
            else:
                # 窗口本来就在你眼前：不藏、也不置前，一根手指都不碰
                log.info("停止监测（窗口保持原样，不置前）")
                msg = tr("已停止")
            try:
                self.lbl_status.configure(text=msg)
            except Exception:
                pass
        else:
            log.info("停止后恢复窗口")
            self.after(120, self._restore_self)

    def _window_visible(self):
        try:
            return self.state() != "withdrawn" and bool(self.winfo_viewable())
        except Exception:
            return True

    def _toggle_window(self):
        """界面热键：隐藏时叫出来，可见时收起来。"""
        try:
            if self._window_visible():
                self.attributes("-topmost", False)
                self.withdraw()
                log.info("界面已隐藏")
            else:
                self.deiconify()
                # 必须强制置顶，否则被最大化的游戏/聊天窗口压住，看着像没出来
                self.attributes("-topmost", True)
                self.lift()
                self.focus_force()
                log.info("界面已显示")
        except Exception as e:
            log.exception("切换界面失败: %s", e)

    def _release_all_trigger_keys(self):
        """兜底：把可能卡在按下状态的触发键全部抬起。
        注入线程若在 press 与 release 之间被打断（异常/退出），游戏会一直认为键被按住。"""
        try:
            kb = keyboard.Controller()
        except Exception:
            return
        keys = set()
        for g in self.groups:
            k = g.get("trigger_key")
            if k:
                keys.add(k)
        if self.trigger_key:
            keys.add(self.trigger_key)
        released = []
        for k in keys:
            try:
                for kk in str_to_keys(k):
                    try:
                        kb.release(kk)
                        released.append(k)
                    except Exception:
                        pass
            except Exception:
                pass
        # 登记表里残留的一并抬起（可能是已改键、已删组的旧键）
        for kk in _inflight_drain(0.0):
            try:
                for k in str_to_keys(kk):
                    kb.release(k)
            except Exception:
                pass
        if released:
            log.info("停止时抬起触发键: %s", sorted(set(released)))

    def _press_trigger(self, key=None):
        key = key or self.trigger_key
        kb = keyboard.Controller()
        pressed = []
        try:
            self._injecting = True
            keys = str_to_keys(key)
            if not keys:
                return
            mods, main = keys[:-1], keys[-1]
            for k in mods:
                kb.press(k)
                pressed.append(k)
                _inflight_add(k)
            time.sleep(0.02)
            kb.press(main)
            pressed.append(main)
            _inflight_add(main)
            time.sleep(0.03)
            log.info("已触发按键 %s", key)
        except Exception as e:
            log.exception("模拟按键失败: %s", e)
        finally:
            # 必须无条件抬起：若在 press 与 release 之间抛异常、被中断或进程退出，
            # 按键会永久卡在按下状态，Windows 持续自动重复，程序退出后仍按个不停。
            for k in reversed(pressed):
                try:
                    kb.release(k)
                except Exception:
                    pass
                _inflight_discard(k)
            time.sleep(0.02)
            self._injecting = False

    def _grab_region(self, region):
        if not region:
            return None
        x, y, w, h = region
        try:
            with self._grab_lock:
                return ImageGrab.grab(bbox=(int(x), int(y), int(x + w), int(y + h)))
        except Exception as e:
            log.exception("截图失败 %s: %s", region, e)
            return None

    def _worker(self, groups, save_shots, my_run):
        """多个监控组并行：共用一条线程，各组按自己的间隔到点就判定一次。"""
        self._worker_alive = True
        try:
            need_ocr = any(g["mode"] == "ocr" for g in groups)
            loop = asyncio.new_event_loop() if need_ocr else None
            if loop:
                asyncio.set_event_loop(loop)

            next_due = {g["idx"]: 0.0 for g in groups}
            rounds = {g["idx"]: 0 for g in groups}

            while not self.stop_flag and self._run_id == my_run:
                now = time.time()
                due = min(next_due.values())
                if due > now:
                    # 睡到最近的组到期，期间每 40ms 检查一次停止标志
                    time.sleep(min(0.04, due - now))
                    continue

                for g in groups:
                    if self.stop_flag or self._run_id != my_run:
                        break
                    if next_due[g["idx"]] > time.time():
                        continue

                    t0 = time.time()
                    next_due[g["idx"]] = t0 + g["interval"] / 1000.0
                    rounds[g["idx"]] += 1
                    gi = g["idx"]

                    tg0 = time.perf_counter()
                    img = self._grab_region(g["region"])
                    grab_ms = (time.perf_counter() - tg0) * 1000.0
                    if img is None:
                        continue

                    hit = False
                    detail = ""
                    if g["mode"] == "template":
                        if not g["samples"]:
                            continue
                        score, ncc, iou, sidx = self._best_match(img, g["samples"])
                        if g.get("match_dir") == "diff":
                            hit = score < g["threshold"]
                            detail = "%.2f < %.2f (#%d)" % (score, g["threshold"], sidx + 1)
                        else:
                            hit = score >= g["threshold"]
                            detail = "sim %.2f (#%d)" % (score, sidx + 1)
                    elif g["mode"] == "hp":
                        cur = red_ratio(img)
                        ref = g.get("ref_red") or 0.0
                        hit = ref > 0.02 and cur < ref * g["threshold"]
                        detail = "hp %.0f%%/%.0f%%" % (cur * 100, ref * 100)
                    else:
                        prep_ms = eng_ms = inv_ms = 0.0
                        try:
                            kind = _target_kind(g["target"])
                            match_mode = g.get("match_mode") or "exact"
                            prep = _merge_prep(self.cfg.get("ocr_prep"))
                            # 分段计时：预处理（放大/灰度/降噪/对比度/锐化/二值化）→ 引擎识别
                            tp0 = time.perf_counter()
                            proc = ocr_preprocess(img, prep)
                            tp1 = time.perf_counter()
                            data = _pil_to_png_bytes(proc)
                            text = loop.run_until_complete(_ocr_png_bytes(data))
                            tp2 = time.perf_counter()
                            prep_ms = (tp1 - tp0) * 1000.0
                            eng_ms = (tp2 - tp1) * 1000.0
                            tokens, _ = extract_tokens(text, digit_mode=(kind == "digit"))
                            if not tokens:
                                # 正相读不出 token：反相重试，且只在反相确实读出 token 时才采用
                                ti0 = time.perf_counter()
                                proc_inv = ImageOps.invert(proc)
                                data_inv = _pil_to_png_bytes(proc_inv)
                                text_inv = loop.run_until_complete(_ocr_png_bytes(data_inv))
                                inv_ms = (time.perf_counter() - ti0) * 1000.0
                                tokens_inv, _ = extract_tokens(text_inv, digit_mode=(kind == "digit"))
                                if tokens_inv:
                                    text, tokens = text_inv, tokens_inv
                            if not text.strip():
                                log.warning("[%s] OCR 读为空文本（区域可能没框对）", g["name"])
                            matched, tokens = value_matches(tokens, g["target"], match_mode)
                            hit = (not matched) if g.get("match_dir") == "diff" else matched
                            detail = "%r %s" % (text[:24], tokens)
                            if getattr(self, "verbose_on", False) and rounds[gi] % 30 == 0:
                                inv_part = " / 反相 %.1f" % inv_ms if inv_ms > 0 else ""
                                log.info("[%s] 计时 截图 %.1f / 预处理 %.1f / 识别 %.1f%s ms",
                                         g["name"], grab_ms, prep_ms, eng_ms, inv_part)
                        except Exception as e:
                            log.exception("[%s] OCR 失败: %s", g["name"], e)

                    if hit:
                        now2 = time.time()
                        if g["edge"]:
                            should = not g["last_hit"]
                        else:
                            should = (now2 - g["last_press_ts"]) * 1000 >= g["cooldown"]
                        if should:
                            # 按下之前再看一眼停止标志：截图可能耗时，
                            # 期间用户已经按了停止，这一步不能再补按一次。
                            if self.stop_flag or self._run_id != my_run:
                                break
                            self._press_trigger(g["trigger_key"])
                            g["last_press_ts"] = time.time()
                            g["hit_count"] += 1
                            if save_shots:
                                self._write_shot(img, "hit_%s" % g["name"])
                            if getattr(self, "verbose_on", False):
                                log.info("[%s] 命中 → 按 %s（第 %d 次）",
                                         g["name"], g["trigger_key"], g["hit_count"])
                        self._update_ui_async(gi, img, g, True, detail)
                    elif rounds[gi] == 1 or rounds[gi] % 6 == 0 or g["last_hit"]:
                        self._update_ui_async(gi, img, g, False, detail)

                    g["last_hit"] = hit
                    if getattr(self, "verbose_on", False) and rounds[gi] % 30 == 0:
                        log.info("[%s] 轮次 %d hit=%s %s",
                                 g["name"], rounds[gi], hit, detail)

                    elapsed = (time.time() - t0) * 1000
                    if elapsed < 30:
                        time.sleep(0.01)

            if loop:
                loop.close()
        except Exception:
            log.exception("worker 线程异常退出")
        finally:
            if my_run == self._run_id:
                self._worker_alive = False
            self.after(0, lambda r=my_run: self._after_worker_exit(r))

    def _update_ui_async(self, gi, img, g, hit, detail):
        """只有「当前显示的组」才刷新预览与结果，其余组只更新标签计数。"""
        def upd():
            try:
                self.groups[gi]["hit_count"] = g["hit_count"]
                if gi != self.current_group:
                    self._refresh_group_tabs()
                    return
                # 窗口处于隐藏状态时不渲染预览与结果文本：
                # 运行中窗口通常是藏起来的，白白占用主线程只会让热键和按钮发钝。
                if not self._window_visible():
                    return
                self._preview_region(img)
                if g["mode"] == "hp":
                    self.lbl_ocr_text.configure(text=tr("[%s] 血量: %s") % (g["name"], detail))
                    if hit:
                        self.lbl_result.configure(
                            text=tr("[%s] 掉血 ✓  已按 %d 次") % (g["name"], g["hit_count"]),
                            text_color=GREEN)
                    else:
                        self.lbl_result.configure(
                            text=tr("[%s] 满血（触发线 %.0f%%）") %
                                 (g["name"], g["threshold"] * 100),
                            text_color=TEXT_DIM)
                elif g["mode"] == "template":
                    self.lbl_ocr_text.configure(text=tr("[%s] 相似度: %s") % (g["name"], detail))
                    if hit:
                        self.lbl_result.configure(
                            text=((tr("[%s] 不相似 ✓  已触发 %d 次 (< %.2f)")
                                   if g.get("match_dir") == "diff"
                                   else tr("[%s] 命中 ✓  已触发 %d 次 (阈值 %.2f)")) %
                                 (g["name"], g["hit_count"], g["threshold"])),
                            text_color=GREEN)
                    else:
                        self.lbl_result.configure(
                            text=((tr("[%s] 仍相似 (≥ %.2f)")
                                   if g.get("match_dir") == "diff"
                                   else tr("[%s] 未命中 (阈值 %.2f)")) %
                                 (g["name"], g["threshold"])),
                            text_color=TEXT_DIM)
                else:
                    self.lbl_ocr_text.configure(text="[%s] OCR: %s" % (g["name"], detail))
                    if hit:
                        if g.get("match_dir") == "diff":
                            self.lbl_result.configure(
                                text=tr("[%s] 未出现目标 %s ✓  已触发 %d 次") %
                                     (g["name"], g["target"], g["hit_count"]),
                                text_color=GREEN)
                        else:
                            self.lbl_result.configure(
                                text=tr("[%s] 命中 %s ✓  已触发 %d 次") %
                                     (g["name"], g["target"], g["hit_count"]),
                                text_color=GREEN)
                    else:
                        if g.get("match_dir") == "diff":
                            self.lbl_result.configure(
                                text=tr("[%s] 仍是目标 %s，不触发") %
                                     (g["name"], g["target"]),
                                text_color=TEXT_DIM)
                        else:
                            self.lbl_result.configure(text=tr("[%s] 未命中") % g["name"],
                                                      text_color=TEXT_DIM)
                self._refresh_group_tabs()
            except Exception:
                pass
        try:
            self.after(0, upd)
        except Exception:
            pass

    def _after_worker_exit(self, my_run=None):
        # 只有"当前这一代"的 worker 退出才需要重置状态。
        # 旧代际是主动退役的，此时若新一代已经起来了，不能把它一起停掉。
        if my_run is not None and my_run != self._run_id:
            log.info("旧 worker（代号 %s）已退出，当前代号 %s，忽略", my_run, self._run_id)
            return
        if self.running:
            log.warning("worker 已退出，重置状态")
            self._stop()

    # ------------------------------------------------ 关闭
    def _on_close(self):
        try:
            log.info("窗口关闭，退出程序")
            self.stop_flag = True
            self.running = False
            # 先把可能按下的触发键全部抬起，再等 worker 收尾。
            # 否则若此刻 worker 正卡在 press 与 release 之间，进程一退出，
            # 物理按键状态会留在"按下"，系统持续自动重复，关掉程序也停不下来。
            self._release_all_trigger_keys()
            deadline = time.time() + 0.6
            while time.time() < deadline and getattr(self, "_worker_alive", False):
                time.sleep(0.02)
            self._release_all_trigger_keys()
            self._save_config()
            if getattr(self, "kb_listener", None):
                self.kb_listener.stop()
        except Exception:
            pass
        if getattr(self, "_tray", None):
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None
        try:
            self.destroy()
        except Exception:
            pass


def main():
    enable_dpi_awareness()
    # 已改用独立启动器 PoePixelSentinel.exe（自带中文名称与 app.ico 图标），
    # 不再设置 AppUserModelID：否则任务栏会把窗口归到旧的 "Python" 分组，
    # 按钮名沿用历史缓存，无论快捷方式怎么改都显示 Python。
    # set_app_user_model_id()

    # 已经有实例在跑？把它的窗口叫出来，本进程直接退出。
    # 这样“找不到界面”时，再双击一次启动图标就能找回来。
    try:
        h = None
        for _t in (WIN_TITLE, "POE PixelSentinel"):
            h = ctypes.windll.user32.FindWindowW(None, _t)
            if h:
                break
        if h:
            with open(SHOW_FLAG, "w", encoding="utf-8") as f:
                f.write("1")
            log.info("已有实例在运行，发出显示请求后退出")
            return
    except Exception:
        pass

    def excepthook(exc_type, exc, tb):
        log.error("未捕获异常", exc_info=(exc_type, exc, tb))
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = excepthook

    def th_excepthook(args):
        log.error("线程未捕获异常: %s", args.exc_value,
                  exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    threading.excepthook = th_excepthook

    # 进程无论怎么退出（正常关闭 / 崩溃 / 被强制结束前），都把登记的按键抬起，
    # 杜绝"程序没了，键还按着"。
    def _emergency_release():
        try:
            keys = _inflight_drain(0.0)
            if not keys:
                return
            kb = keyboard.Controller()
            for kk in keys:
                try:
                    for k in str_to_keys(kk):
                        kb.release(k)
                except Exception:
                    pass
        except Exception:
            pass

    atexit.register(_emergency_release)

    log.info("========== 启动 PoePixelSentinel ==========")
    app = PoeOcrApp()
    app.mainloop()
    log.info("主循环结束，程序正常退出")


if __name__ == "__main__":
    main()
