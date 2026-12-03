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
import asyncio
import ctypes
import logging
import logging.handlers
from datetime import datetime

import tkinter as tk
from tkinter import messagebox

import numpy as np
import customtkinter as ctk
from PIL import Image, ImageGrab, ImageOps, ImageTk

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
SAMPLE_PATH = os.path.join(APP_DIR, "sample_region.png")   # 旧版单样本，启动时迁移
SHOW_FLAG = os.path.join(APP_DIR, "show.flag")             # 外部请求显示界面的标记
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

BG = "#12101A"
CARD = "#1B1824"
CARD2 = "#24212D"
RED = "#8E2F3C"
RED_HOVER = "#A63A49"
RED_DARK = "#5E1E28"
GOLD = "#D4B878"
GOLD_DIM = "#8A7444"
CYAN = "#5FD0C8"
TEXT = "#E8E3D9"
TEXT_DIM = "#8A8296"
GREEN = "#7FD08A"
ORANGE = "#E0A050"

FONT_TITLE = ("Microsoft YaHei UI", 22, "bold")
FONT_SUB = ("Microsoft YaHei UI", 12)
FONT_LABEL = ("Microsoft YaHei UI", 14)
FONT_SMALL = ("Microsoft YaHei UI", 12)
FONT_SECTION = ("Microsoft YaHei UI", 13, "bold")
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
    "topmost": True,
    "geometry": None,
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


def ocr_preprocess(img):
    """放大 3 倍 + 灰度 + 对比度增强"""
    w, h = img.size
    scale = 3 if w < 300 else 2
    big = img.resize((max(1, w * scale), max(1, h * scale)), Image.LANCZOS)
    g = ImageOps.autocontrast(ImageOps.grayscale(big), cutoff=1)
    return g


def ocr_pil_image(img, loop, invert=False):
    proc = ocr_preprocess(img)
    if invert:
        proc = ImageOps.invert(proc)
    text = loop.run_until_complete(_ocr_png_bytes(_pil_to_png_bytes(proc)))
    return text or ""


def normalize_text(text):
    t = unicodedata.normalize("NFKC", text or "")
    t = t.replace("\n", "").replace("\r", "").replace(" ", "")
    t = t.replace("O", "0").replace("o", "0")
    t = t.replace("l", "1").replace("I", "1").replace("|", "1")
    t = t.replace("，", ",").replace("。", ".")
    return t


def extract_numbers(text):
    t = normalize_text(text)
    return re.findall(r"\d+(?:\.\d+)?", t), t


def value_matches(nums, norm_text, target):
    """严格匹配：整段就是目标值，或整段只含一个数字且等于目标值。
       避免 1:10 被误判成 1。"""
    t = normalize_text(target)
    if not t:
        return False
    compact = re.sub(r"[^\d.]", "", norm_text)
    if compact == t:
        return True
    if len(nums) == 1:
        try:
            return abs(float(nums[0]) - float(t)) < 1e-9
        except Exception:
            return nums[0] == t
    return False


# ---------------------------------------------------------------- 样本比对

def to_gray_array(img, target_size=None):
    im = img.convert("L")
    if target_size and im.size != target_size:
        im = im.resize(target_size, Image.BILINEAR)
    return np.asarray(im, dtype=np.float32)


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

        self.canvas.create_rectangle(0, 0, self.sw, 46, fill="#1B1824", outline="")
        self.canvas.create_text(
            self.sw // 2, 23,
            text="拖拽鼠标框选要判定的数字区域        Esc 取消",
            fill="#D4B878", font=("Microsoft YaHei UI", 14, "bold"))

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
            x1, y1, x2, y2, outline="#5FD0C8", width=2, dash=(4, 2))
        if self.size_id:
            self.canvas.delete(self.size_id)
        ty = y1 - 14 if y1 > 70 else y2 + 14
        self.size_id = self.canvas.create_text(
            x1 + 6, ty, anchor="w", text="%d × %d" % (x2 - x1, y2 - y1),
            fill="#5FD0C8", font=("Consolas", 12, "bold"))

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
        self.hotkey_start = self.cfg.get("hotkey_start") or "f7"
        self.hotkey_stop = self.cfg.get("hotkey_stop") or "f10"
        self.hotkey_show = self.cfg.get("hotkey_show") or "f6"

        # 多监控组：每组独立区域 / 样本 / 参数 / 触发键
        self.groups = self._load_groups()
        self.current_group = 0
        self.region = self.groups[0].get("region")
        self.trigger_key = self.groups[0].get("trigger_key") or "1"

        self.running = False
        self.stop_flag = False
        self.worker = None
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
                pystray.MenuItem("显示界面", lambda i, it: self.after(0, self._show_from_tray),
                                 default=True),
                pystray.MenuItem("开始监测", lambda i, it: self.after(0, self._start)),
                pystray.MenuItem("停止监测", lambda i, it: self.after(0, self._stop)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出", lambda i, it: self.after(0, self._on_close)),
            )
            self._tray = pystray.Icon("poe_ocr_trigger", self._tray_image(),
                                      "流放之路 · 像素哨兵（双击显示界面）", menu)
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
            "name": "组 %d" % (i + 1),
            "region": None,
            "target": "1",
            "interval": 500,
            "cooldown": 1000,
            "threshold": 0.80,
            "mode": "template",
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

    # ------------------------------------------------ UI
    def _build_ui(self):
        self.title(WIN_TITLE)
        self.geometry("%dx%d+40+30" % (WIN_W, WIN_H))
        self.minsize(WIN_W - 20, WIN_H - 60)
        self.configure(fg_color=BG)

        root = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        root.pack(fill="both", expand=True, padx=14, pady=10)

        head = ctk.CTkFrame(root, fg_color="transparent")
        head.pack(fill="x")
        ctk.CTkLabel(head, text="流放之路 · 像素哨兵", font=FONT_TITLE,
                     text_color=GOLD).pack(side="left")
        ctk.CTkLabel(head, text="  定时截图 · 判定命中 · 自动按键",
                     font=FONT_SUB, text_color=TEXT_DIM).pack(side="left", pady=(8, 0))
        ctk.CTkButton(head, text="日志", width=58, height=28, font=FONT_SMALL,
                      fg_color=CARD2, hover_color="#3A3040", border_width=1,
                      border_color=GOLD_DIM, text_color=GOLD_DIM,
                      command=self._open_log).pack(side="right", pady=(6, 0))

        # 监控组切换（可同时跑多组，各自独立判定、各自按自己的键）
        gt = ctk.CTkFrame(root, fg_color=CARD, corner_radius=10)
        gt.pack(fill="x", pady=(8, 0))
        gti = ctk.CTkFrame(gt, fg_color="transparent")
        gti.pack(fill="x", padx=12, pady=8)
        ctk.CTkLabel(gti, text="监控组", font=FONT_LABEL, text_color=TEXT_DIM,
                     width=56, anchor="w").pack(side="left")
        self.group_tabs = ctk.CTkFrame(gti, fg_color="transparent")
        self.group_tabs.pack(side="left")
        self.group_tip = ctk.CTkLabel(gti, text="独立配置", font=FONT_SMALL,
                                      text_color=GOLD_DIM, anchor="w")
        self.group_tip.pack(side="left", padx=(8, 0))

        # 本组启用开关：不勾选就保留配置、但不参与监测
        gti2 = ctk.CTkFrame(gt, fg_color="transparent")
        gti2.pack(fill="x", padx=12, pady=(0, 8))
        self.var_group_enabled = tk.BooleanVar(value=True)
        self.chk_group_enabled = ctk.CTkCheckBox(
            gti2, text="启用本组（不勾选则保留配置，但不参与监测）",
            variable=self.var_group_enabled, font=FONT_SMALL, text_color=TEXT_DIM,
            fg_color=RED, hover_color=RED_HOVER, border_color=GOLD_DIM,
            checkbox_width=18, checkbox_height=18,
            command=self._on_group_enabled_toggle)
        self.chk_group_enabled.pack(side="left")

        # 快捷键条
        hk = ctk.CTkFrame(root, fg_color=CARD, corner_radius=10)
        hk.pack(fill="x", pady=(10, 0))
        inner = ctk.CTkFrame(hk, fg_color="transparent")
        inner.pack(fill="x", padx=14, pady=10)

        ctk.CTkLabel(inner, text="开始", font=FONT_LABEL, text_color=TEXT_DIM,
                     width=42, anchor="w").pack(side="left")
        self.lbl_hk_start = ctk.CTkLabel(inner, text="f7", font=FONT_MONO,
                                         text_color=GOLD, width=60, anchor="w")
        self.lbl_hk_start.pack(side="left")
        ctk.CTkButton(inner, text="录制", width=58, height=30, font=FONT_SMALL,
                      fg_color=CARD2, hover_color="#3A3040", border_width=1,
                      border_color=GOLD_DIM, text_color=GOLD,
                      command=lambda: self._start_record_global("start")).pack(side="left", padx=(0, 16))

        ctk.CTkLabel(inner, text="停止", font=FONT_LABEL, text_color=TEXT_DIM,
                     width=42, anchor="w").pack(side="left")
        self.lbl_hk_stop = ctk.CTkLabel(inner, text="f10", font=FONT_MONO,
                                        text_color=GOLD, width=60, anchor="w")
        self.lbl_hk_stop.pack(side="left")
        ctk.CTkButton(inner, text="录制", width=58, height=30, font=FONT_SMALL,
                      fg_color=CARD2, hover_color="#3A3040", border_width=1,
                      border_color=GOLD_DIM, text_color=GOLD,
                      command=lambda: self._start_record_global("stop")).pack(side="left")

        ctk.CTkLabel(inner, text="界面", font=FONT_LABEL, text_color=TEXT_DIM,
                     width=42, anchor="w").pack(side="left", padx=(16, 0))
        self.lbl_hk_show = ctk.CTkLabel(inner, text="f6", font=FONT_MONO,
                                        text_color=GOLD, width=52, anchor="w")
        self.lbl_hk_show.pack(side="left")
        ctk.CTkButton(inner, text="录制", width=58, height=30, font=FONT_SMALL,
                      fg_color=CARD2, hover_color="#3A3040", border_width=1,
                      border_color=GOLD_DIM, text_color=GOLD,
                      command=lambda: self._start_record_global("show")).pack(side="left")

        # 区域卡片
        area = ctk.CTkFrame(root, fg_color=CARD, corner_radius=10)
        area.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(area, text="① 识别区域", font=FONT_SECTION, text_color=TEXT,
                     anchor="w").pack(fill="x", padx=14, pady=(10, 4))

        row1 = ctk.CTkFrame(area, fg_color="transparent")
        row1.pack(fill="x", padx=14)
        self.btn_pick = ctk.CTkButton(row1, text="框选屏幕区域", width=146, height=36,
                                      font=FONT_BTN, fg_color=CARD2, hover_color="#3A3040",
                                      border_width=1, border_color=GOLD, text_color=GOLD,
                                      command=self._pick_region)
        self.btn_pick.pack(side="left")
        self.btn_clear = ctk.CTkButton(row1, text="清除", width=64, height=36, font=FONT_SMALL,
                                       fg_color="transparent", hover_color=CARD2,
                                       border_width=1, border_color=GOLD_DIM,
                                       text_color=TEXT_DIM, command=self._clear_region)
        self.btn_clear.pack(side="left", padx=(8, 0))
        self.lbl_region = ctk.CTkLabel(row1, text="未选择区域", font=FONT_MONO_S,
                                       text_color=TEXT_DIM)
        self.lbl_region.pack(side="left", padx=(12, 0))

        # 预览（区域 / 样本）
        prev = ctk.CTkFrame(area, fg_color=CARD2, corner_radius=8)
        prev.pack(fill="x", padx=14, pady=(10, 0))
        grid = ctk.CTkFrame(prev, fg_color="transparent")
        grid.pack(fill="x", padx=10, pady=8)
        left = ctk.CTkFrame(grid, fg_color="transparent")
        left.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(left, text="当前画面", font=FONT_SMALL, text_color=TEXT_DIM,
                     anchor="w").pack(fill="x")
        self.lbl_preview = ctk.CTkLabel(left, text="（框选后显示）", font=FONT_SMALL,
                                        text_color=TEXT_DIM, height=64)
        self.lbl_preview.pack(fill="x")
        right = ctk.CTkFrame(grid, fg_color="transparent")
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        ctk.CTkLabel(right, text="样本库", font=FONT_SMALL,
                     text_color=TEXT_DIM, anchor="w").pack(fill="x")
        self.lbl_sample_count = ctk.CTkLabel(right, text="未采集", font=FONT_SMALL,
                                             text_color=TEXT_DIM, anchor="w")
        self.lbl_sample_count.pack(fill="x", pady=(22, 0))
        self.lbl_sample_hint = ctk.CTkLabel(right, text="", font=FONT_SMALL,
                                            text_color=GOLD_DIM, anchor="w")
        self.lbl_sample_hint.pack(fill="x")

        row2 = ctk.CTkFrame(area, fg_color="transparent")
        row2.pack(fill="x", padx=14, pady=(6, 4))
        self.btn_sample = ctk.CTkButton(row2, text="＋ 采集样本", width=110, height=32,
                                        font=FONT_BTN, fg_color=CARD2, hover_color="#3A3040",
                                        border_width=1, border_color=CYAN, text_color=CYAN,
                                        command=self._capture_sample)
        self.btn_sample.pack(side="left")
        self.btn_test = ctk.CTkButton(row2, text="测一次", width=84, height=32, font=FONT_SMALL,
                                      fg_color=CARD2, hover_color="#3A3040",
                                      border_width=1, border_color=GOLD_DIM, text_color=GOLD,
                                      command=self._test_once)
        self.btn_test.pack(side="left", padx=(8, 0))
        self.btn_clear_samples = ctk.CTkButton(row2, text="清空样本", width=84, height=32,
                                               font=FONT_SMALL, fg_color="transparent",
                                               hover_color=CARD2, border_width=1,
                                               border_color=GOLD_DIM, text_color=TEXT_DIM,
                                               command=self._clear_samples)
        self.btn_clear_samples.pack(side="left", padx=(8, 0))
        self.btn_save_shot = ctk.CTkButton(row2, text="保存截图", width=90, height=32,
                                           font=FONT_SMALL, fg_color="transparent",
                                           hover_color=CARD2, border_width=1,
                                           border_color=GOLD_DIM, text_color=TEXT_DIM,
                                           command=self._save_shot_manual)
        self.btn_save_shot.pack(side="left", padx=(8, 0))

        self.sample_strip = ctk.CTkFrame(area, fg_color="transparent", height=64)
        self.sample_strip.pack(fill="x", padx=14, pady=(0, 4))
        self._rebuild_sample_strip()

        self.lbl_ocr_text = ctk.CTkLabel(area, text="识别：-", font=FONT_MONO_S,
                                        text_color=TEXT_DIM, anchor="w")
        self.lbl_ocr_text.pack(fill="x", padx=14, pady=(0, 2))
        self.lbl_result = ctk.CTkLabel(area, text="", font=("Microsoft YaHei UI", 13, "bold"),
                                       text_color=TEXT_DIM, anchor="w")
        self.lbl_result.pack(fill="x", padx=14, pady=(0, 10))

        # 判定卡片
        param = ctk.CTkFrame(root, fg_color=CARD, corner_radius=10)
        param.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(param, text="② 判定方式", font=FONT_SECTION, text_color=TEXT,
                     anchor="w").pack(fill="x", padx=14, pady=(10, 6))

        row_mode = ctk.CTkFrame(param, fg_color="transparent")
        row_mode.pack(fill="x", padx=14)
        self.var_mode = tk.StringVar(value="template")
        self.seg_mode = ctk.CTkSegmentedButton(
            row_mode, values=["样本比对", "OCR 识别"], command=self._on_mode_change,
            font=FONT_LABEL, height=34, selected_color=RED, selected_hover_color=RED_HOVER,
            unselected_color=CARD2, unselected_hover_color="#3A3040", text_color=TEXT)
        self.seg_mode.pack(side="left")
        self.lbl_mode_hint = ctk.CTkLabel(row_mode, text="", font=FONT_SMALL,
                                          text_color=TEXT_DIM)
        self.lbl_mode_hint.pack(side="left", padx=(10, 0))

        g = ctk.CTkFrame(param, fg_color="transparent")
        g.pack(fill="x", padx=14, pady=(8, 0))

        ctk.CTkLabel(g, text="目标数字", font=FONT_LABEL, text_color=TEXT_DIM,
                     width=72, anchor="w").grid(row=0, column=0, sticky="w", pady=4)
        self.e_target = ctk.CTkEntry(g, width=64, height=32, font=FONT_MONO,
                                     fg_color=CARD2, border_color=GOLD_DIM,
                                     text_color=CYAN, justify="center")
        self.e_target.grid(row=0, column=1, sticky="w", pady=4)
        ctk.CTkLabel(g, text="OCR 模式下识别到这个数就触发", font=FONT_SMALL,
                     text_color=TEXT_DIM).grid(row=0, column=2, sticky="w", padx=(8, 0))

        ctk.CTkLabel(g, text="相似度阈值", font=FONT_LABEL, text_color=TEXT_DIM,
                     width=72, anchor="w").grid(row=1, column=0, sticky="w", pady=4)
        self.e_threshold = ctk.CTkEntry(g, width=64, height=32, font=FONT_MONO,
                                        fg_color=CARD2, border_color=GOLD_DIM,
                                        text_color=CYAN, justify="center")
        self.e_threshold.grid(row=1, column=1, sticky="w", pady=4)
        ctk.CTkLabel(g, text="样本模式：0.70~0.95，越小越易触发（默认 0.80）", font=FONT_SMALL,
                     text_color=TEXT_DIM).grid(row=1, column=2, sticky="w", padx=(8, 0))

        ctk.CTkLabel(g, text="检测间隔", font=FONT_LABEL, text_color=TEXT_DIM,
                     width=72, anchor="w").grid(row=2, column=0, sticky="w", pady=4)
        self.e_interval = ctk.CTkEntry(g, width=64, height=32, font=FONT_MONO,
                                       fg_color=CARD2, border_color=GOLD_DIM,
                                       text_color=TEXT, justify="center")
        self.e_interval.grid(row=2, column=1, sticky="w", pady=4)
        ctk.CTkLabel(g, text="毫秒，建议 300~800", font=FONT_SMALL,
                     text_color=TEXT_DIM).grid(row=2, column=2, sticky="w", padx=(8, 0))

        ctk.CTkLabel(g, text="触发冷却", font=FONT_LABEL, text_color=TEXT_DIM,
                     width=72, anchor="w").grid(row=3, column=0, sticky="w", pady=4)
        self.e_cooldown = ctk.CTkEntry(g, width=64, height=32, font=FONT_MONO,
                                       fg_color=CARD2, border_color=GOLD_DIM,
                                       text_color=TEXT, justify="center")
        self.e_cooldown.grid(row=3, column=1, sticky="w", pady=4)
        ctk.CTkLabel(g, text="毫秒，两次按键的最小间隔，防连发", font=FONT_SMALL,
                     text_color=TEXT_DIM).grid(row=3, column=2, sticky="w", padx=(8, 0))

        # 触发键
        row_key = ctk.CTkFrame(param, fg_color="transparent")
        row_key.pack(fill="x", padx=14, pady=(6, 0))
        ctk.CTkLabel(row_key, text="触发按键", font=FONT_LABEL, text_color=TEXT_DIM,
                     width=72, anchor="w").pack(side="left")
        self.lbl_trigger = ctk.CTkLabel(row_key, text="1", font=FONT_MONO,
                                        text_color=GOLD, width=92, anchor="w")
        self.lbl_trigger.pack(side="left")
        ctk.CTkButton(row_key, text="录制触发键", width=104, height=32, font=FONT_SMALL,
                      fg_color=CARD2, hover_color="#3A3040", border_width=1,
                      border_color=GOLD_DIM, text_color=GOLD,
                      command=self._start_record_trigger).pack(side="left")
        ctk.CTkLabel(row_key, text=" 可组合，如 ctrl+1", font=FONT_SMALL,
                     text_color=TEXT_DIM).pack(side="left", padx=(8, 0))

        # 开关（两行，避免挤在一起）
        row_sw = ctk.CTkFrame(param, fg_color="transparent")
        row_sw.pack(fill="x", padx=14, pady=(8, 0))
        self.var_edge = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(row_sw, text="仅变化时按一次", variable=self.var_edge,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=GOLD_DIM,
                        checkbox_width=18, checkbox_height=18,
                        command=self._save_config).pack(side="left")
        self.var_hide = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(row_sw, text="运行时隐藏窗口", variable=self.var_hide,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=GOLD_DIM,
                        checkbox_width=18, checkbox_height=18,
                        command=self._save_config).pack(side="left", padx=(16, 0))
        self.var_hide_after_stop = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(row_sw, text="停止后保持隐藏", variable=self.var_hide_after_stop,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=GOLD_DIM,
                        checkbox_width=18, checkbox_height=18,
                        command=self._save_config).pack(side="left", padx=(16, 0))

        row_sw2 = ctk.CTkFrame(param, fg_color="transparent")
        row_sw2.pack(fill="x", padx=14, pady=(6, 10))
        self.var_top = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(row_sw2, text="窗口置顶", variable=self.var_top,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=GOLD_DIM,
                        checkbox_width=18, checkbox_height=18,
                        command=self._toggle_topmost).pack(side="left")
        self.var_save_shots = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(row_sw2, text="命中存图", variable=self.var_save_shots,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=GOLD_DIM,
                        checkbox_width=18, checkbox_height=18,
                        command=self._save_config).pack(side="left", padx=(16, 0))
        self.lbl_hide_hint = ctk.CTkLabel(row_sw2, text="", font=FONT_SMALL,
                                          text_color=GOLD_DIM, anchor="w")
        self.lbl_hide_hint.pack(side="left", padx=(14, 0))

        # 日志：默认只记启动/停止/异常，勾上才把每次命中写进日志
        row_sw3 = ctk.CTkFrame(param, fg_color="transparent")
        row_sw3.pack(fill="x", padx=14, pady=(0, 10))
        self.var_verbose = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(row_sw3, text="记录命中明细", variable=self.var_verbose,
                        font=FONT_SMALL, text_color=TEXT_DIM, fg_color=RED,
                        hover_color=RED_HOVER, border_color=GOLD_DIM,
                        checkbox_width=18, checkbox_height=18,
                        command=self._on_verbose_toggle).pack(side="left")
        ctk.CTkLabel(row_sw3, text="默认只记启动/停止/异常；日志按 512KB×4 滚动，不会无限增长",
                     font=FONT_SMALL, text_color=GOLD_DIM, anchor="w").pack(side="left", padx=(10, 0))

        # 开始 / 停止
        btns = ctk.CTkFrame(root, fg_color="transparent")
        btns.pack(fill="x", pady=(12, 0))
        self.btn_start = ctk.CTkButton(btns, text="开 始 监 测", height=48,
                                       font=("Microsoft YaHei UI", 18, "bold"),
                                       fg_color=RED, hover_color=RED_HOVER,
                                       text_color="#F5EFE3", corner_radius=8,
                                       command=self._start)
        self.btn_start.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.btn_stop = ctk.CTkButton(btns, text="停 止", height=48,
                                      font=("Microsoft YaHei UI", 18, "bold"),
                                      fg_color=CARD2, hover_color="#3A3040",
                                      border_width=1, border_color=GOLD_DIM,
                                      text_color=TEXT, corner_radius=8,
                                      command=self._stop)
        self.btn_stop.pack(side="left", fill="x", expand=True, padx=(6, 0))

        # 状态
        self.lbl_status = ctk.CTkLabel(root, text="", font=FONT_SMALL,
                                       text_color=TEXT_DIM, anchor="w")
        self.lbl_status.pack(fill="x", pady=(6, 0))
        self.lbl_hint = ctk.CTkLabel(root, text="", font=FONT_MONO_S,
                                     text_color=GOLD_DIM, anchor="w")
        self.lbl_hint.pack(fill="x", pady=(0, 2))
        self._refresh_group_tabs()
        self._refresh_hint()

    def _tk_exception(self, exc_type, exc, tb):
        log.error("界面回调异常", exc_info=(exc_type, exc, tb))
        try:
            self.set_status("出错，详情见日志（点右上角「日志」）", "#E06060")
        except Exception:
            pass

    def _open_log(self):
        try:
            if not os.path.exists(LOG_FILE):
                with open(LOG_FILE, "a", encoding="utf-8"):
                    pass
            os.startfile(LOG_FILE)
        except Exception as e:
            log.exception("打开日志失败: %s", e)
            self.set_status("打开日志失败: %s" % e, "#E06060")

    # ------------------------------------------------ 组切换
    def _refresh_group_tabs(self):
        sig = tuple([self.running] + [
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
            text = g.get("name") or ("组 %d" % (i + 1))
            if narrow:
                if not g.get("enabled", True):
                    text += "·停"
                elif g.get("hit_count"):
                    text += "·%d" % g["hit_count"]
            else:
                if not g.get("enabled", True):
                    text += " · 停用"
                if not g.get("region"):
                    text += " · 未设"
                elif g.get("hit_count"):
                    text += " · %d次" % g["hit_count"]
            ctk.CTkButton(
                self.group_tabs, text=text, width=66 if narrow else 108, height=30,
                font=FONT_SMALL,
                fg_color=RED if active else CARD2,
                hover_color=RED_HOVER if active else "#3A3040",
                border_width=1, border_color=GOLD if active else GOLD_DIM,
                text_color="#F5EFE3" if active else TEXT_DIM,
                state="disabled" if self.running else "normal",
                command=lambda k=i: self._switch_group(k)).pack(side="left", padx=(0, 4))
        if len(self.groups) < MAX_GROUPS:
            ctk.CTkButton(
                self.group_tabs, text="＋", width=40, height=30, font=FONT_BTN,
                fg_color="transparent", hover_color=CARD2, border_width=1,
                border_color=GOLD_DIM, text_color=GOLD,
                state="disabled" if self.running else "normal",
                command=self._add_group).pack(side="left")
        if len(self.groups) > 1:
            ctk.CTkButton(
                self.group_tabs, text="－", width=40, height=30, font=FONT_BTN,
                fg_color="transparent", hover_color=CARD2, border_width=1,
                border_color="#7A3A44", text_color="#E08080",
                state="disabled" if self.running else "normal",
                command=self._delete_group).pack(side="left", padx=(6, 0))

    def _switch_group(self, idx):
        if idx < 0 or idx >= len(self.groups) or idx == self.current_group:
            return
        if self.running:
            self.set_status("监测中不能切组，先按停止", ORANGE)
            return
        self._collect_current_group()
        self.current_group = idx
        self._apply_group_ui(idx)
        self._refresh_group_tabs()
        self.set_status("已切换到 %s" % self.groups[idx]["name"], TEXT_DIM)

    def _add_group(self):
        if self.running:
            self.set_status("监测中不能加组，先按停止", ORANGE)
            return
        if len(self.groups) >= MAX_GROUPS:
            self.set_status("最多 %d 组" % MAX_GROUPS, ORANGE)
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
            self.set_status("%s 已%s" % (g.get("name"), "启用" if g["enabled"] else "停用（配置保留）"),
                            TEXT_DIM)
        except Exception:
            log.exception("切换组启用状态失败")

    def _delete_group(self):
        """删除当前组：连同它的样本目录一起删，后面的组号与目录依次前移。"""
        if self.running:
            self.set_status("监测中不能删组，先按停止", ORANGE)
            return
        if len(self.groups) <= 1:
            self.set_status("至少保留 1 组", ORANGE)
            return
        i = self.current_group
        name = self.groups[i].get("name") or ("组 %d" % (i + 1))
        if not messagebox.askyesno(
                "删除监控组",
                "确定删除「%s」？\n\n该组的区域、样本和参数会一起删掉，其他组不受影响。"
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
                gg["name"] = "组 %d" % (k + 1)
            self.current_group = min(i, len(self.groups) - 1)
            self._samples = []
            self._tabs_sig = None
            self._apply_group_ui(self.current_group)
            self._save_config()
            self._refresh_group_tabs()
            self.set_status("已删除 %s，当前共 %d 组" % (name, len(self.groups)), TEXT_DIM)
            log.info("删除监控组 %s，剩余 %d 组", name, len(self.groups))
        except Exception as e:
            log.exception("删除组失败: %s", e)
            self.set_status("删除组失败: %s" % e, "#E06060")

    def _on_verbose_toggle(self):
        self.verbose_on = bool(self.var_verbose.get())
        self._save_config()
        self.set_status("命中明细%s写入日志" % ("会" if self.verbose_on else "不再"), TEXT_DIM)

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
        self.seg_mode.set("样本比对" if mode == "template" else "OCR 识别")
        self._update_mode_hint(mode)
        self.var_edge.set(bool(g.get("edge", False)))
        try:
            self.var_group_enabled.set(bool(g.get("enabled", True)))
        except Exception:
            pass
        self.lbl_trigger.configure(text=self.trigger_key or "未设置")
        self._refresh_region_label()
        self._load_samples(quiet=True)
        if self.region:
            self.after(120, self._preview_region)
        else:
            try:
                self.lbl_preview.configure(image="", text="（框选后显示）")
            except Exception:
                pass
            self._last_img = None

    def _refresh_hint(self):
        self.lbl_hint.configure(
            text="%s 开始 / %s 停止 / %s 显示隐藏界面   框选区域时: 拖拽鼠标 · Esc 取消" %
                 (self.hotkey_start.upper(), self.hotkey_stop.upper(),
                  self.hotkey_show.upper()))
        try:
            if bool(self.var_hide_after_stop.get()):
                self.lbl_hide_hint.configure(
                    text="隐藏时按 %s 叫出界面" % self.hotkey_show.upper())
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
        try:
            self.verbose_on = bool(self.cfg.get("verbose_log", False))
            self.var_verbose.set(self.verbose_on)
        except Exception:
            self.verbose_on = False

        self._apply_group_ui(self.current_group)
        self._load_all_groups_samples()
        self._refresh_group_tabs()

        if not self.region:
            self.set_status("就绪：框选区域 → 把数字调到目标值时「采集样本」→ 开始监测", TEXT_DIM)
        elif not self._samples:
            self.set_status("区域已保存，还需在目标值出现时点一次「采集样本」", ORANGE)
        else:
            self.set_status("就绪，可按 %s 开始监测" % self.hotkey_start.upper(), TEXT_DIM)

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
            self.lbl_mode_hint.configure(
                text="命中任意一张样本即触发；不加载 OCR，最省资源", text_color=TEXT_DIM)
        else:
            self.lbl_mode_hint.configure(
                text="仅此模式才加载 OCR；适合 0:47 / 1:10 这类多位数字", text_color=TEXT_DIM)

    def _on_mode_change(self, value):
        mode = "template" if value == "样本比对" else "ocr"
        self.var_mode.set(mode)
        self._update_mode_hint(mode)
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
            self.lbl_region.configure(text="未选择区域", text_color=TEXT_DIM)
            return
        x, y, w, h = self.region
        self.lbl_region.configure(text="%d × %d  @ (%d, %d)" % (w, h, x, y),
                                  text_color=CYAN)

    def _pick_region(self):
        if self.running:
            self.set_status("请先停止监测再框选", ORANGE)
            return
        self.withdraw()
        self.after(260, self._show_picker)

    def _show_picker(self):
        try:
            RegionPicker(self, self._on_region_picked, self._on_pick_cancel)
        except Exception as e:
            log.exception("框选失败")
            self.deiconify()
            self.set_status("框选失败: %s" % e, "#E06060")

    def _on_pick_cancel(self):
        self.set_status("已取消框选", TEXT_DIM)

    def _on_region_picked(self, region):
        self.region = list(region)
        # 区域变了，旧样本尺寸/位置都对不上，整库失效
        self._discard_all_samples()
        self._refresh_region_label()
        self._save_config()
        self.set_status("区域已设定，请把数字调到目标值后点「采集样本」", GREEN)
        self._preview_region()

    def _clear_region(self):
        self.region = None
        self._discard_all_samples()
        self._refresh_region_label()
        self.lbl_preview.configure(image="", text="（框选后显示）")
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

    def _preview_region(self, img=None):
        if img is None:
            img = self._grab()
        if img is None:
            return
        self._last_img = img.copy()
        try:
            self._preview_photo = self._fit_image(img, 250, 70)
            self.lbl_preview.configure(image=self._preview_photo, text="")
        except Exception as e:
            log.exception("预览失败: %s", e)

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
                text="已采集 %d 张（命中任意一张即触发）" % n, text_color=TEXT)
            self.lbl_sample_hint.configure(text="点击缩略图可删除")
        else:
            self.lbl_sample_count.configure(text="未采集", text_color=TEXT_DIM)
            self.lbl_sample_hint.configure(text="可采多张，命中任一张即触发")
            ctk.CTkLabel(self.sample_strip, text="（暂无样本）", font=FONT_SMALL,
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
                               text_color=GOLD_DIM)
            idx.place(x=4, y=1)
            for w in (cell, lbl, idx):
                w.bind("<Button-1>", lambda e, k=i: self._remove_sample(k))

    def _capture_sample(self):
        if not self.region:
            self.set_status("请先框选区域", "#E06060")
            return
        if len(self._samples) >= MAX_SAMPLES:
            self.set_status("最多 %d 张样本，先点缩略图删掉旧的" % MAX_SAMPLES, ORANGE)
            return
        img = self._grab()
        if img is None:
            self.set_status("截图失败", "#E06060")
            return
        try:
            name = "sample_%s_%03d.png" % (
                datetime.now().strftime("%Y%m%d_%H%M%S.%f")[:-3], len(self._samples) + 1)
            path = os.path.join(self._group_sample_dir(), name)
            img.save(path)
            self._add_sample_entry(path, img)
            self.lbl_result.configure(
                text="样本已加入（第 %d 张），可继续采或开始监测" % len(self._samples),
                text_color=GREEN)
            self.set_status("样本 +1，当前 %d 张；命中任意一张都会触发" % len(self._samples),
                            GREEN)
            log.info("采集样本 #%d region=%s size=%s path=%s",
                     len(self._samples), self.region, img.size, path)
        except Exception as e:
            log.exception("采集样本失败")
            self.set_status("采集样本失败: %s" % e, "#E06060")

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
                            "h": img.height, "arr": to_gray_array(img), "photo": None})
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
                self.set_status("已加载 %d 张样本" % len(self._samples), GREEN)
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
        if not messagebox.askyesno("删除样本", "删除第 %d 张样本？" % (idx + 1)):
            return
        try:
            if os.path.exists(s["path"]):
                os.remove(s["path"])
        except Exception:
            log.exception("删除样本文件失败")
        self._load_samples(quiet=True)
        self.set_status("已删除，样本剩 %d 张" % len(self._samples), TEXT_DIM)

    def _clear_samples(self):
        if self.running:
            return
        if not self._samples:
            self.set_status("样本库已经是空的", TEXT_DIM)
            return
        if not messagebox.askyesno("清空样本", "清空全部 %d 张样本？" % len(self._samples)):
            return
        try:
            for p in self._sample_files():
                os.remove(p)
        except Exception:
            log.exception("清空样本失败")
        self._samples = []
        self.groups[self.current_group]["samples"] = self._samples
        self._rebuild_sample_strip()
        self.set_status("样本库已清空", TEXT_DIM)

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
            self.set_status("请先框选区域", "#E06060")
            return
        img = self._grab()
        if img is None:
            self.set_status("截图失败", "#E06060")
            return
        self._preview_region(img)
        mode = self.var_mode.get()
        if mode == "template":
            if not self._samples:
                self.set_status("样本库是空的，请先点「采集样本」", ORANGE)
                return
            score, ncc, iou, idx = self._best_match(img)
            th = self._safe_float(self.e_threshold.get(), 0.8)
            hit = score >= th
            if idx >= 0:
                self.lbl_ocr_text.configure(
                    text="最佳匹配 第%d张  相似度 %.3f  (NCC %.2f / 重合 %.2f)" %
                         (idx + 1, score, ncc, iou))
            else:
                self.lbl_ocr_text.configure(text="比对失败")
            self.lbl_result.configure(
                text=("命中 ✓ 第%d张 达到阈值 %.2f" % (idx + 1, th)) if hit
                else ("未命中，最高分 %.3f（第%d张），阈值 %.2f" % (score, idx + 1, th)),
                text_color=GREEN if hit else ORANGE)
            log.info("测试[样本] best=%.3f ncc=%.2f iou=%.2f sample=%d hit=%s",
                     score, ncc, iou, idx + 1, hit)
        else:
            self._test_ocr(img)

    def _test_ocr(self, img=None):
        # OCR 绝不能在 Tk 主线程里跑：Windows 事件循环会阻塞消息泵，界面直接假死
        if img is None:
            img = self._last_img or self._grab()
        if img is None:
            self.set_status("截图失败", "#E06060")
            return
        self.btn_test.configure(state="disabled")
        self.set_status("OCR 识别中…", ORANGE)
        target = self.e_target.get().strip()

        def work():
            loop = None
            try:
                if not ensure_ocr():
                    self.after(0, lambda: self._ocr_done(None, "OCR 组件不可用: %s" % OCR_ERR))
                    return
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                text = ocr_pil_image(img, loop)
                if not text.strip():
                    text = ocr_pil_image(img, loop, invert=True)
                self.after(0, lambda t=text: self._ocr_done(t, None, target))
            except Exception as e:
                log.exception("OCR 失败")
                self.after(0, lambda err=str(e): self._ocr_done(None, err))
            finally:
                if loop:
                    loop.close()

        threading.Thread(target=work, daemon=True).start()

    def _ocr_done(self, text, err=None, target=""):
        try:
            self.btn_test.configure(state="normal")
        except Exception:
            pass
        if err:
            self.set_status("识别失败: %s" % err, "#E06060")
            self.lbl_result.configure(text="OCR 失败（详情见日志）", text_color="#E06060")
            return
        try:
            nums, norm = extract_numbers(text or "")
            hit = value_matches(nums, norm, target)
            self.lbl_ocr_text.configure(text="OCR 原文: %r" % (text or ""))
            self.lbl_result.configure(
                text=("命中 %s ✓" % target) if hit else
                     ("未命中（识别到: %s）" % (",".join(nums) if nums else "无")),
                text_color=GREEN if hit else ORANGE)
            self.set_status("OCR 完成", GREEN if hit else TEXT_DIM)
            log.info("测试[OCR] text=%r nums=%r hit=%s", text, nums, hit)
        except Exception as e:
            log.exception("OCR 结果处理失败")

    def _save_shot_manual(self):
        img = self._last_img or self._grab()
        if img is None:
            self.set_status("还没有可保存的截图", ORANGE)
            return
        path = self._write_shot(img, "manual")
        if path:
            self.set_status("已保存: %s" % path, GREEN)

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
        self.set_status("请按下新的%s键（Esc 取消，可组合如 ctrl+f7）" %
                        ("开始" if which == "start" else "停止"), ORANGE)

    def _start_record_trigger(self):
        self._recording_trigger = True
        self._mods.clear()
        self.set_status("请按下触发键（Esc 取消，可组合如 ctrl+1）", ORANGE)

    def _commit_global(self, which, combo):
        others = {"start": [self.hotkey_stop, self.hotkey_show],
                  "stop": [self.hotkey_start, self.hotkey_show],
                  "show": [self.hotkey_start, self.hotkey_stop]}[which]
        conflicts = []
        if combo in others:
            conflicts.append("另一个快捷键")
        if combo in [g.get("trigger_key") for g in self.groups]:
            conflicts.append("某个组的触发键")
        if conflicts:
            ok = messagebox.askyesno(
                "快捷键冲突",
                "%s 与已设的%s相同，可能互相干扰。\n\n仍要使用这个键吗？" %
                (combo, "、".join(conflicts)))
            if not ok:
                self.set_status("已取消", TEXT_DIM)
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
        self.set_status("已设定%s键: %s，立即生效" %
                        ({"start": "开始", "stop": "停止", "show": "界面"}[which], combo), GREEN)

    def _commit_trigger(self, combo):
        if combo in (self.hotkey_start, self.hotkey_stop, self.hotkey_show):
            ok = messagebox.askyesno(
                "快捷键冲突",
                "%s 与开始/停止键相同，监测中会互相干扰。\n\n仍要使用这个键吗？" % combo)
            if not ok:
                self.set_status("已取消", TEXT_DIM)
                return
        other = [g.get("name") for i, g in enumerate(self.groups)
                 if i != self.current_group and g.get("trigger_key") == combo]
        if other:
            ok = messagebox.askyesno(
                "触发键重复",
                "%s 与 %s 的触发键相同，两组会按下同一个键。\n\n仍要使用吗？" %
                (combo, "、".join(other)))
            if not ok:
                self.set_status("已取消", TEXT_DIM)
                return
        self.trigger_key = combo
        self.groups[self.current_group]["trigger_key"] = combo
        self.lbl_trigger.configure(text=combo)
        self._save_config()
        self.set_status("%s 的触发键已设为: %s" %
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
                        self.after(0, lambda: self.set_status("已取消录制", TEXT_DIM))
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
                        self.after(0, lambda: self.set_status("已取消录制", TEXT_DIM))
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

                if ks == self.hotkey_stop:
                    if self.running:
                        self.after(0, self._stop)
                    return
                if ks == self.hotkey_show:
                    self.after(0, self._toggle_window)
                    return
                if ks == self.hotkey_start:
                    if not self.running:
                        self.after(0, self._start)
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
            self.set_status("键盘监听启动失败: %s" % e, "#E06060")

    # ------------------------------------------------ 运行
    def _parse_params(self):
        interval = self._safe_int(self.e_interval.get(), -1)
        cooldown = self._safe_int(self.e_cooldown.get(), -1)
        target = self.e_target.get().strip()
        threshold = self._safe_float(self.e_threshold.get(), -1)
        if interval < 50 or interval > 10000:
            return None, "检测间隔请填 50~10000 毫秒"
        if cooldown < 0 or cooldown > 60000:
            return None, "触发冷却请填 0~60000 毫秒"
        if not (0.3 <= threshold <= 1.0):
            return None, "相似度阈值请填 0.3~1.0"
        if not target:
            return None, "请填写目标数字"
        return (interval, cooldown, target, threshold), None

    def _start(self):
        if self.running:
            return
        self._collect_current_group()

        active = []
        skipped = []
        for i, g in enumerate(self.groups):
            name = g.get("name") or ("组 %d" % (i + 1))
            if not g.get("enabled", True):
                skipped.append("%s(已停用)" % name)
                continue
            if not g.get("region"):
                skipped.append(name)
                continue
            if not g.get("trigger_key"):
                skipped.append("%s(无触发键)" % name)
                continue
            if g.get("mode") == "template" and not g.get("samples"):
                skipped.append("%s(无样本)" % name)
                continue
            try:
                interval = int(g.get("interval"))
                cooldown = int(g.get("cooldown"))
                threshold = float(g.get("threshold"))
            except Exception:
                skipped.append("%s(参数错误)" % name)
                continue
            if interval < 50 or interval > 10000 or cooldown < 0 or cooldown > 60000 \
                    or not (0.3 <= threshold <= 1.0):
                skipped.append("%s(参数超出范围)" % name)
                continue
            active.append({
                "idx": i,
                "name": name,
                "region": list(g["region"]),
                "samples": list(g.get("samples") or []),
                "mode": g.get("mode") or "template",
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
                self.set_status("没有可运行的组（%s）：先框选区域并采集样本" % "、".join(skipped),
                                "#E06060")
            else:
                self.set_status("请先框选区域并采集样本", "#E06060")
            return

        if any(g["mode"] == "ocr" for g in active) and not ensure_ocr():
            self.set_status("OCR 组件不可用: %s" % OCR_ERR, "#E06060")
            return

        self._save_config()
        self.running = True
        self.stop_flag = False
        self._last_hit = False
        self._last_press_ts = 0.0
        for g in self.groups:
            g["hit_count"] = 0
            g["last_hit"] = False
            g["last_press_ts"] = 0.0
        self.btn_start.configure(state="disabled", fg_color=RED_DARK, text="监测中...")
        self.btn_pick.configure(state="disabled")
        self.btn_sample.configure(state="disabled")
        self.btn_clear_samples.configure(state="disabled")
        self.btn_test.configure(state="disabled")
        self._refresh_group_tabs()

        if len(active) == 1:
            a = active[0]
            self.set_status("监测中：%s 每 %dms 判定一次，命中就按 [%s]" %
                            (a["name"], a["interval"], a["trigger_key"]), GREEN)
        else:
            self.set_status("监测中：%d 组并行，各自独立判定与按键" % len(active), GREEN)
        if skipped:
            log.info("跳过的组: %s", skipped)
            self.lbl_result.configure(text="未参与运行的组: %s" % "、".join(skipped),
                                      text_color=ORANGE)
        log.info("启动 active=%s skipped=%s",
                 [(a["name"], a["region"], a["trigger_key"], a["mode"]) for a in active],
                 skipped)

        self.worker = threading.Thread(
            target=self._worker,
            args=(active, bool(self.var_save_shots.get())),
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
        if not self.running:
            return
        self.stop_flag = True
        self.running = False
        self.set_status("已停止", TEXT_DIM)
        log.info("停止监测")
        self.btn_start.configure(state="normal", fg_color=RED, text="开 始 监 测")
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
                msg = "已停止，仍在后台运行；按 %s 显示界面" % self.hotkey_show.upper()
            else:
                # 窗口本来就在你眼前：不藏、也不置前，一根手指都不碰
                log.info("停止监测（窗口保持原样，不置前）")
                msg = "已停止"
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

    def _press_trigger(self, key=None):
        key = key or self.trigger_key
        try:
            self._injecting = True
            keys = str_to_keys(key)
            if not keys:
                return
            kb = keyboard.Controller()
            mods, main = keys[:-1], keys[-1]
            for k in mods:
                kb.press(k)
            time.sleep(0.02)
            kb.press(main)
            time.sleep(0.03)
            kb.release(main)
            for k in reversed(mods):
                kb.release(k)
            log.info("已触发按键 %s", key)
        except Exception as e:
            log.exception("模拟按键失败: %s", e)
        finally:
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

    def _worker(self, groups, save_shots):
        """多个监控组并行：共用一条线程，各组按自己的间隔到点就判定一次。"""
        try:
            need_ocr = any(g["mode"] == "ocr" for g in groups)
            loop = asyncio.new_event_loop() if need_ocr else None
            if loop:
                asyncio.set_event_loop(loop)

            next_due = {g["idx"]: 0.0 for g in groups}
            rounds = {g["idx"]: 0 for g in groups}

            while not self.stop_flag:
                now = time.time()
                due = min(next_due.values())
                if due > now:
                    # 睡到最近的组到期，期间每 40ms 检查一次停止标志
                    time.sleep(min(0.04, due - now))
                    continue

                for g in groups:
                    if self.stop_flag:
                        break
                    if next_due[g["idx"]] > time.time():
                        continue

                    t0 = time.time()
                    next_due[g["idx"]] = t0 + g["interval"] / 1000.0
                    rounds[g["idx"]] += 1
                    gi = g["idx"]

                    img = self._grab_region(g["region"])
                    if img is None:
                        continue

                    hit = False
                    detail = ""
                    if g["mode"] == "template":
                        if not g["samples"]:
                            continue
                        score, ncc, iou, sidx = self._best_match(img, g["samples"])
                        hit = score >= g["threshold"]
                        detail = "sim %.2f (#%d)" % (score, sidx + 1)
                    else:
                        try:
                            text = ocr_pil_image(img, loop)
                            if not text.strip():
                                text = ocr_pil_image(img, loop, invert=True)
                            nums, norm = extract_numbers(text)
                            hit = value_matches(nums, norm, g["target"])
                            detail = repr(text)[:40]
                        except Exception as e:
                            log.exception("[%s] OCR 失败: %s", g["name"], e)

                    if hit:
                        now2 = time.time()
                        if g["edge"]:
                            should = not g["last_hit"]
                        else:
                            should = (now2 - g["last_press_ts"]) * 1000 >= g["cooldown"]
                        if should:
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
            self.after(0, self._after_worker_exit)

    def _update_ui_async(self, gi, img, g, hit, detail):
        """只有「当前显示的组」才刷新预览与结果，其余组只更新标签计数。"""
        def upd():
            try:
                self.groups[gi]["hit_count"] = g["hit_count"]
                if gi != self.current_group:
                    self._refresh_group_tabs()
                    return
                self._preview_region(img)
                if g["mode"] == "template":
                    self.lbl_ocr_text.configure(text="[%s] 相似度: %s" % (g["name"], detail.replace("sim ", "")))
                    if hit:
                        self.lbl_result.configure(
                            text="[%s] 命中 ✓  已触发 %d 次 (阈值 %.2f)" %
                                 (g["name"], g["hit_count"], g["threshold"]),
                            text_color=GREEN)
                    else:
                        self.lbl_result.configure(
                            text="[%s] 未命中 (阈值 %.2f)" % (g["name"], g["threshold"]),
                            text_color=TEXT_DIM)
                else:
                    self.lbl_ocr_text.configure(text="[%s] OCR: %s" % (g["name"], detail))
                    if hit:
                        self.lbl_result.configure(
                            text="[%s] 命中 %s ✓  已触发 %d 次" %
                                 (g["name"], g["target"], g["hit_count"]),
                            text_color=GREEN)
                    else:
                        self.lbl_result.configure(text="[%s] 未命中" % g["name"],
                                                  text_color=TEXT_DIM)
                self._refresh_group_tabs()
            except Exception:
                pass
        try:
            self.after(0, upd)
        except Exception:
            pass

    def _after_worker_exit(self):
        if self.running:
            log.warning("worker 已退出，重置状态")
            self._stop()

    # ------------------------------------------------ 关闭
    def _on_close(self):
        try:
            log.info("窗口关闭，退出程序")
            self.stop_flag = True
            self.running = False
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
    set_app_user_model_id()

    # 已经有实例在跑？把它的窗口叫出来，本进程直接退出。
    # 这样“找不到界面”时，再双击一次启动图标就能找回来。
    try:
        h = ctypes.windll.user32.FindWindowW(None, WIN_TITLE)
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

    log.info("========== 启动 PoePixelSentinel ==========")
    app = PoeOcrApp()
    app.mainloop()
    log.info("主循环结束，程序正常退出")


if __name__ == "__main__":
    main()
