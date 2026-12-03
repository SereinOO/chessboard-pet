# -*- coding: utf-8 -*-
"""
桌宠五子棋 · 摸鱼版 —— 局域网双人对弈 + 桌宠待机

用法:
    双击 start_gomoku.bat       # 推荐: 自动找 Python, 无黑窗启动
    python gomoku.py            # 默认监听 27183 端口
    python gomoku.py 27184      # 自定义监听端口(同一台电脑开两个测试时用)

分发:
    python make_dist.py --roles kimi   # 生成 dist/ 绿色文件夹, 拷给同事即用

玩法:
    - 平时是桌宠待机形态, 右键点击桌宠弹菜单: 五子棋 / 中国象棋 / 设置 / 隐藏 / 退出
    - 菜单/空闲棋盘 5 秒无操作自动回到桌宠待机
    - 设置在浏览器里打开(本地页面): 改昵称、切换动漫桌宠形象、管理好友IP、查看战绩
    - 对局中输入对方 IP(或点选好友)发起对局; 系统随机黑白, 黑先
    - 对局状态栏显示轮到谁出手; 有 [认输] 和 [邀新一局](对局中邀请需对方接受)
    - Ctrl+Q  全局隐藏/呼出;  Esc 快速隐藏;  滚轮调透明度 0%~100%(0=完全隐形仍可落子)
"""
import ctypes
import hashlib
import json
import math
import os
import queue
import random
import re
import shutil
import socket
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
import zipfile
from types import SimpleNamespace as _NS

try:
    import xiangqi as xq           # 中国象棋规则引擎(独立模块; 缺失时象棋入口自动隐藏)
except ImportError:
    xq = None
try:
    import tank as tnk             # 坦克大战规则引擎(实时)
    import bomber as bmb           # 炸弹人规则引擎(实时)
except ImportError:
    tnk = bmb = None
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

try:
    from PIL import Image, ImageTk, ImageFilter
except ImportError:          # 无 PIL 时退化为旧版浮动动画
    Image = ImageTk = ImageFilter = None

# ---------------- 常量 ----------------
N = 15                    # 15 路棋盘
CELL = 20                 # 交叉点间距(px)
MARGIN = 22               # 棋盘边距
TOPBAR = 22               # 顶栏高度(状态/拖动/隐藏)
DEFAULT_PORT = 27183
BOARD_W = MARGIN * 2 + CELL * (N - 1)      # 324

# 各模式窗口尺寸 (宽, 高)
SIZE_PET = (180, 215)
SIZE_BOARD = (BOARD_W, TOPBAR + BOARD_W + 86)   # 底栏3行

# 象棋棋盘度量(9 路 x 10 行), 缩放共用 cfg["board_scale"]
XQ_COLS, XQ_ROWS = 9, 10
XQ_CELL_BASE, XQ_MARGIN_BASE = 32, 24

MAGIC = "#010204"          # 抠透明色: 该颜色像素完全透明(点击穿透)
INPUT_ALPHA = 1 / 255       # 输入层透明度: 字节级最小值(实测仍保留命中;
                            # 旧值 0.01 的黑底会在白色背景上留下 RGB252 灰背板)
INPUT_TINT = "#ffffff"      # 输入层底色用白: 白背景下合成结果恰为 255(全隐形),
                            # 其它底色上残留 ≤1/255 色差, 人眼不可辨
ALPHA_DEFAULT = 0.80
ALPHA_MIN, ALPHA_MAX = 0.00, 1.00

# 配色: 文字一律中灰底板+亮字(任意桌面背景可读)
PLATE = "#5a5a5a"
PLATE_DARK = "#404040"
FG = "#f2f2f2"
FG_DIM = "#c8c8c8"
GREEN_BG, GREEN_FG = "#4a6a42", "#e8f2e0"
BLUE_BG, BLUE_FG = "#42556a", "#e0e8f2"
RED_BG, RED_FG = "#6a4242", "#f2e0e0"

LINE_COLOR = "#8f8f8f"

# 棋子: 0空 1黑 2白
BLACK, WHITE = 1, 2

# 全局热键
WM_HOTKEY = 0x0312
MOD_CONTROL = 0x0002
VK_Q = 0x51
HOTKEY_ID = 37219

MSG_LIMIT = 512
IDLE_SECONDS = 5           # 无操作自动回待机

# 桌宠待机动画参数: 呼吸(缩放) + 摇摆(旋转) + 浮动(位移) 逐帧预烘焙
ANIM_FRAMES = 90           # 一个完整循环的帧数
ANIM_MS = 30               # 每帧间隔 -> 循环周期约 2.7 秒
ANIM_CACHE_MAX = 8         # 动画帧缓存上限(动作数), 防随机换动作内存膨胀
ANIM_BOB = 4.0             # 浮动幅度(px)
ANIM_ROT = 2.5             # 摇摆幅度(度)
ANIM_SQUASH = 0.03         # 呼吸缩放幅度(宽高反向, 3%)

# 对局结果 -> 情绪动作的关键词匹配表(动作名因角色而异, 用关键词模糊命中)
MOOD_WIN_KW = ("舞", "庆祝", "欢呼", "撒花", "开心", "跃动", "挥手", "胜利",
               "击掌", "生花", "蹦跳", "骄傲", "掌声", "微笑")
MOOD_LOSE_KW = ("哭", "泪", "伤心", "难过", "委屈", "生气", "气急败坏", "沮丧",
                "叹气", "沉眠", "小憩", "分文不剩", "袋空如洗", "吓一跳", "躺")

PETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pets")
ANIMS_DIR = os.path.join(PETS_DIR, "anims")   # 视频桌宠包根目录

# 图片桌宠已按用户要求全部移除(2026-11-23); pets/*.png 文件保留, 想恢复往列表加回即可
IMAGE_PETS = []

# 视频桌宠包默认显示名(无 pack.json 时按目录名兜底)
PACK_NAMES = {"claude": "大肥鱼"}

# 角色包在线下载(GitHub Release, 国内走 ghfast.top 加速):
# 用 make_pet_release.py 发布后, 把 catalog.json 的地址填到这里再重新打包。
# 留空 = 设置页"角色包"里显示"下载源未配置", 其余功能不受影响。
# 末尾 ?v2 是 cache-buster: 避免代理/CDN 缓存住旧版 catalog(曾因缓存旧 ghfast 地址导致全挂)
PET_CATALOG_URL = "https://gh-proxy.com/https://github.com/SereinOO/chessboard-pet/releases/download/pets-v2/catalog.json?v=2"
# 全新安装(无角色包)或装完角色包后, 默认选中的形象目录名
DEFAULT_PET_ROLE = "claude"


def default_config():
    return {"name": "桌宠", "skin": 0, "friends": [], "records": [],
            "pet_pos": None,          # 桌宠被拖动后的位置 [x, y], 重启恢复
            "pet_scale": 1.0,         # 桌宠显示比例 0.5~2.5, 设置页滑条可调
            "board_scale": 0.8,       # 棋盘大小比例 0.6~2.5(棋盘设置页); 默认80% 摸鱼更不显眼
            "board_bg": "",           # 棋盘底色 hex; 空=默认米白
            "board_line": "",         # 网格线颜色 hex; 空=默认灰
            "board_frame": "",        # 棋盘窗口背景色 hex; 空=透明
            # 坦克大战/炸弹人共用的操作键(设置页「🎮 游戏按键」可改)
            "arena_keys": {"up": "w", "down": "s", "left": "a",
                           "right": "d", "fire": "space"}}


# 实时对战按键: 规范化 / 读取, 纯函数便于测试
ARENA_KEY_DEFAULT = {"up": "w", "down": "s", "left": "a",
                     "right": "d", "fire": "space"}
_ARENA_KEY_ALLOW = {"Up", "Down", "Left", "Right", "space", "Return",
                    "Tab", "Shift_L", "Shift_R", "Control_L", "Control_R",
                    "minus", "equal", "bracketleft", "bracketright",
                    "semicolon", "apostrophe", "comma", "period", "slash",
                    "backslash"}


def norm_arena_key(v):
    """把浏览器传来的键名收敛成 Tk keysym; 非法返回空串。"""
    s = str(v or "").strip()
    if s in (" ", "Spacebar"):
        return "space"
    if len(s) == 1 and s.isalpha():
        return s.lower()
    if len(s) == 1 and s.isdigit():
        return s
    return s if s in _ARENA_KEY_ALLOW else ""


def arena_keys(cfg=None):
    base = dict(ARENA_KEY_DEFAULT)
    d = (cfg or {}).get("arena_keys")
    if isinstance(d, dict):
        used = set()
        for name in base:
            k = norm_arena_key(d.get(name))
            if k and k not in used:
                base[name] = k
                used.add(k)
    return base


def arena_key_label(k):
    k = norm_arena_key(k)
    if k == "space":
        return "空格"
    return {"Up": "↑", "Down": "↓", "Left": "←", "Right": "→",
            "Return": "回车", "Tab": "Tab"}.get(k, k.upper() if len(k) == 1 else k)


def config_path_default():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


def app_version():
    """读取程序目录 version.txt 的版本号(如 v1.0.5), 由 make_installer 打包时写入。
    开发目录没有 version.txt 时显示「开发版」, 不影响运行。"""
    try:
        fp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "version.txt")
        with open(fp, encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith("版本:"):
                    return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return "开发版"


# ---------------- 纯逻辑(可独立测试) ----------------
def check_win(board, x, y):
    """刚在 (x,y) 落子后, 返回连成五子的坐标列表(含该子), 没有则返回 None"""
    c = board[y][x]
    if not c:
        return None
    for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
        cells = [(x, y)]
        for s in (1, -1):
            nx, ny = x + dx * s, y + dy * s
            while 0 <= nx < N and 0 <= ny < N and board[ny][nx] == c:
                cells.append((nx, ny))
                nx += dx * s
                ny += dy * s
        if len(cells) >= 5:
            return cells
    return None


def board_full(board):
    return all(v for row in board for v in row)


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def parse_target(text, default_port=DEFAULT_PORT):
    """解析 '192.168.1.5' 或 '192.168.1.5:27184' -> (ip, port) 或 None"""
    text = (text or "").strip()
    if not text:
        return None
    if ":" in text:
        host, _, port = text.rpartition(":")
        try:
            return (host, int(port))
        except ValueError:
            return None
    return (text, default_port)


def valid_addr(text):
    """地址校验: 要求含点分的IP/主机名, 或显式带端口"""
    t = parse_target(text)
    if not t:
        return False
    host, port = t
    if not host or not (0 < port < 65536):
        return False
    return "." in host or ":" in (text or "")


# ---------------- 桌宠形象(纯 canvas 绘制, 无外部图片依赖) ----------------
def _pet_base(cv, cx, cy, R, body, outline):
    cv.create_oval(cx - R, cy - R, cx + R, cy + R, fill=body, outline=outline)


def _pet_face(cv, cx, cy, R, eye="#2a2a2a", blush="#f2a0a8"):
    for sx in (-1, 1):
        ex = cx + sx * R * 0.38
        cv.create_oval(ex - R * 0.09, cy - R * 0.18 - R * 0.09,
                       ex + R * 0.09, cy - R * 0.18 + R * 0.09,
                       fill=eye, outline="")
        cv.create_oval(cx + sx * R * 0.62 - R * 0.14, cy + R * 0.12 - R * 0.07,
                       cx + sx * R * 0.62 + R * 0.14, cy + R * 0.12 + R * 0.07,
                       fill=blush, outline="")


def _pet_smile(cv, cx, cy, R, color="#2a2a2a"):
    cv.create_arc(cx - R * 0.22, cy + R * 0.08,
                  cx + R * 0.22, cy + R * 0.42,
                  start=200, extent=140, style="arc",
                  outline=color, width=2)


def pet_cat(cv, cx, cy, s=1.0):
    R = 40 * s
    for sx in (-1, 1):  # 耳朵
        ax = cx + sx * R * 0.55
        cv.create_polygon(ax - R * 0.28, cy - R * 0.62,
                          ax, cy - R * 1.22,
                          ax + R * 0.28, cy - R * 0.6,
                          fill="#9aa0b5", outline="#6a6f80")
    _pet_base(cv, cx, cy, R, "#c5c9d8", "#6a6f80")
    _pet_face(cv, cx, cy, R)
    cv.create_oval(cx - R * 0.08, cy + R * 0.1 - R * 0.06,
                   cx + R * 0.08, cy + R * 0.1 + R * 0.06,
                   fill="#e08080", outline="")  # 鼻子
    _pet_smile(cv, cx, cy, R)
    for sy in (0.28, 0.42):  # 胡须
        for sx in (-1, 1):
            cv.create_line(cx + sx * R * 0.55, cy + R * sy,
                           cx + sx * R * 0.95, cy + R * (sy - 0.08),
                           fill="#6a6f80")


def pet_panda(cv, cx, cy, s=1.0):
    R = 40 * s
    for sx in (-1, 1):
        cv.create_oval(cx + sx * R * 0.72 - R * 0.26, cy - R * 0.78 - R * 0.26,
                       cx + sx * R * 0.72 + R * 0.26, cy - R * 0.78 + R * 0.26,
                       fill="#333333", outline="#111111")
    _pet_base(cv, cx, cy, R, "#f5f5f0", "#555555")
    for sx in (-1, 1):  # 眼斑
        ex = cx + sx * R * 0.38
        cv.create_oval(ex - R * 0.2, cy - R * 0.18 - R * 0.26,
                       ex + R * 0.2, cy - R * 0.18 + R * 0.26,
                       fill="#333333", outline="")
        cv.create_oval(ex - R * 0.07, cy - R * 0.22 - R * 0.07,
                       ex + R * 0.07, cy - R * 0.22 + R * 0.07,
                       fill="#ffffff", outline="")
    cv.create_oval(cx - R * 0.09, cy + R * 0.12 - R * 0.07,
                   cx + R * 0.09, cy + R * 0.12 + R * 0.07,
                   fill="#333333", outline="")
    _pet_smile(cv, cx, cy, R)


def pet_chick(cv, cx, cy, s=1.0):
    R = 40 * s
    _pet_base(cv, cx, cy, R, "#ffd94a", "#d8a800")
    for ang in (-14, 0, 14):  # 头顶呆毛
        cv.create_line(cx, cy - R, cx + ang * R * 0.02, cy - R * 1.28,
                       fill="#d8a800", width=2)
    _pet_face(cv, cx, cy, R)
    cv.create_polygon(cx - R * 0.14, cy + R * 0.16,
                      cx + R * 0.14, cy + R * 0.16,
                      cx, cy + R * 0.34, fill="#ff9d2e", outline="")  # 嘴
    _pet_smile(cv, cx, cy, R, "#b07800")


def pet_bunny(cv, cx, cy, s=1.0):
    R = 40 * s
    for sx in (-1, 1):  # 长耳朵
        ex = cx + sx * R * 0.42
        cv.create_oval(ex - R * 0.16, cy - R * 1.9,
                       ex + R * 0.16, cy - R * 0.55,
                       fill="#f7f7f2", outline="#aaaaaa")
        cv.create_oval(ex - R * 0.07, cy - R * 1.75,
                       ex + R * 0.07, cy - R * 0.7,
                       fill="#f6b8c0", outline="")
    _pet_base(cv, cx, cy, R, "#f7f7f2", "#aaaaaa")
    _pet_face(cv, cx, cy, R)
    cv.create_oval(cx - R * 0.07, cy + R * 0.14 - R * 0.06,
                   cx + R * 0.07, cy + R * 0.14 + R * 0.06,
                   fill="#f6a0b0", outline="")
    _pet_smile(cv, cx, cy, R)


def pet_frog(cv, cx, cy, s=1.0):
    R = 40 * s
    for sx in (-1, 1):  # 眼睛凸起
        ex = cx + sx * R * 0.42
        ey = cy - R * 0.78
        cv.create_oval(ex - R * 0.26, ey - R * 0.26,
                       ex + R * 0.26, ey + R * 0.26,
                       fill="#7ac96a", outline="#3e7a34")
        cv.create_oval(ex - R * 0.12, ey - R * 0.12,
                       ex + R * 0.12, ey + R * 0.12,
                       fill="#ffffff", outline="")
        cv.create_oval(ex - R * 0.05, ey - R * 0.05,
                       ex + R * 0.05, ey + R * 0.05,
                       fill="#2a2a2a", outline="")
    _pet_base(cv, cx, cy, R, "#7ac96a", "#3e7a34")
    cv.create_arc(cx - R * 0.4, cy - R * 0.05,
                  cx + R * 0.4, cy + R * 0.45,
                  start=15, extent=150, style="arc",
                  outline="#2a2a2a", width=2)  # 宽笑
    for sx in (-1, 1):
        cv.create_oval(cx + sx * R * 0.6 - R * 0.14, cy + R * 0.12 - R * 0.07,
                       cx + sx * R * 0.6 + R * 0.14, cy + R * 0.12 + R * 0.07,
                       fill="#f2a0a8", outline="")


# 备用 canvas 桌宠(图片缺失时兜底)
CANVAS_PETS = [("猫咪", pet_cat), ("熊猫", pet_panda)]


def _anim_frame_size(pdir, anim):
    """读动作包首帧尺寸, 用于让桌宠窗口比例匹配视频帧(横版 176x99)"""
    try:
        with Image.open(os.path.join(pdir, anim, "f000.png")) as im:
            return im.size
    except Exception:
        return None


def _load_pack_anim(adir, target_w, target_h, pad=4):
    """加载动作帧: 裁掉人物周边空白 -> 等比放大铺满目标区域 -> alpha 二值化。

    视频包原始帧是 176x99 横版画面, 人物只占中间约 45%x85%,
    直接塞进竖版窗口会显得'窗口很大人物占一半'。按整个动作所有帧的
    联合 alpha bbox 裁剪(动作位移不露馅), 单次插值缩放保证清晰度,
    放大超过 1.05 倍时叠加 UnsharpMask 缓解放大发虚。
    """
    if Image is None:
        return []
    imgs, boxes = [], []
    for fn in sorted(os.listdir(adir)):
        if not fn.endswith(".png") or fn == "preview.png":
            continue
        im = Image.open(os.path.join(adir, fn)).convert("RGBA")
        imgs.append(im)
        boxes.append(im.getchannel("A").getbbox())
    if not imgs:
        return []
    solid = [b for b in boxes if b]
    out = []
    if solid:
        ux1 = max(0, min(b[0] for b in solid) - pad)
        uy1 = max(0, min(b[1] for b in solid) - pad)
        ux2 = min(imgs[0].width, max(b[2] for b in solid) + pad)
        uy2 = min(imgs[0].height, max(b[3] for b in solid) + pad)
    else:                                   # 全透明帧兜底: 不裁剪
        ux1, uy1, ux2, uy2 = 0, 0, imgs[0].width, imgs[0].height
    cw, ch = max(1, ux2 - ux1), max(1, uy2 - uy1)
    fit = min(target_w / cw, target_h / ch)
    for im in imgs:
        fr = im.crop((ux1, uy1, ux2, uy2))
        if abs(fit - 1.0) > 0.02:
            fr = fr.resize((max(1, round(cw * fit)),
                            max(1, round(ch * fit))), Image.LANCZOS)
            if fit > 1.05 and ImageFilter is not None:
                fr = fr.filter(ImageFilter.UnsharpMask(
                    radius=1.5, percent=90, threshold=2))
        # alpha 二值化, 与 process_pets.py 一致, 防止透明抠图黑边
        a = fr.getchannel("A").point(lambda v: 255 if v >= 128 else 0)
        fr.putalpha(a)
        out.append(fr)
    return out


def load_skin_list():
    """视频桌宠包优先; 图片桌宠(已移除)与 canvas 兜底按需出现"""
    skins = []

    # 视频桌宠包(pets/anims/<角色>/<动作>/f000.png ..., 由 import_anims.py 抽帧生成)
    if os.path.isdir(ANIMS_DIR):
        for pd in sorted(os.listdir(ANIMS_DIR)):
            pdir = os.path.join(ANIMS_DIR, pd)
            if not os.path.isdir(pdir):
                continue
            anims = sorted(d for d in os.listdir(pdir)
                           if os.path.exists(os.path.join(pdir, d, "f000.png")))
            if not anims:
                continue
            meta = {}
            try:
                with open(os.path.join(pdir, "pack.json"), encoding="utf-8") as f:
                    meta = json.load(f)
            except Exception:
                pass
            skins.append({"name": str(meta.get("name") or PACK_NAMES.get(pd, pd)),
                          "img": None, "file": None, "draw": None,
                          "pack": pdir, "anims": anims,
                          "animbase": "anims/%s" % pd,
                          "fps": int(meta.get("fps") or 12),
                          "fsize": _anim_frame_size(pdir, anims[0]),
                          "thumb": "anims/%s/%s/preview.png" % (pd, anims[0])})

    # 图片桌宠(可选恢复: IMAGE_PETS 里加回条目即出现)
    for nm, img_file in IMAGE_PETS:
        p = os.path.join(PETS_DIR, img_file)
        if os.path.exists(p):
            skins.append({"name": nm, "img": p, "file": img_file, "draw": None})

    # 兜底: 什么形象都没有时用 canvas 画一个, 避免空列表崩溃
    if not skins:
        for nm, fn in CANVAS_PETS[:1]:
            skins.append({"name": nm, "img": None, "file": None, "draw": fn})
    return skins


# ---------------- 全局热键线程 ----------------
def hotkey_thread(eq):
    user32 = ctypes.windll.user32
    if not user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL, VK_Q):
        eq.put(("hotkey_fail",))
        return
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_HOTKEY:
            eq.put(("toggle",))


# ---------------- 单实例保护 ----------------
def _acquire_instance_lock(port):
    """同一监听端口只允许一个桌宠进程 (Windows 命名互斥体, 按会话隔离)。
    返回句柄/True=拿到锁, None=已有同端口实例。不同端口可并存(双机测试用)。
    """
    if os.name != "nt":
        return True
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool,
                                     ctypes.c_wchar_p]
        k32.CreateMutexW.restype = ctypes.c_void_p
        h = k32.CreateMutexW(None, True, f"Local\\GomokuPet_{port}")
        if not h:
            return True                      # 系统异常时不阻断启动
        if ctypes.get_last_error() == 183:   # ERROR_ALREADY_EXISTS
            k32.CloseHandle(ctypes.c_void_p(h))
            return None
        return h                             # 必须持有到进程退出, 否则锁失效
    except Exception:
        return True


# ---------------- 主应用 ----------------
class App:
    def __init__(self, port, start_pos=None, config_path=None, start_alpha=None):
        self._instance_lock = _acquire_instance_lock(port)
        if self._instance_lock is None:
            try:
                import tkinter.messagebox as mb
                mb.showwarning("桌宠已在运行",
                               f"同一个端口 ({port}) 的桌宠已经在运行了，\n"
                               "请勿重复启动；直接右键现有桌宠操作即可。")
            except Exception:
                pass
            raise SystemExit(0)
        self.port = port
        self.version = app_version()
        self.eq = queue.Queue()
        self.cfg_path = config_path or config_path_default()
        self.cfg = self._load_cfg()

        # 界面状态
        self.mode = "pet"            # pet / menu / board
        self.hotspots = []           # [(x0,y0,x1,y1,fn,widget)]
        self.toast = None
        self.toast_until = 0.0
        self.last_active = time.time()
        self._pos = start_pos or (0, 0)
        self.cfg_lock = threading.Lock()

        # 角色包在线下载状态(设置页后台下载用)
        self._pets_state = {"phase": "idle", "dir": None,
                            "got": 0, "total": 0, "msg": ""}
        self._pets_lock = threading.Lock()
        self._pets_cancel = threading.Event()   # 用户取消后台下载
        self._pets_catalog = None
        self._pets_catalog_at = 0.0

        # 桌宠形象 + 浏览器设置服务
        self.skins = load_skin_list()
        if not (0 <= self.cfg["skin"] < len(self.skins)):
            self.cfg["skin"] = 0        # 旧配置索引越界(如已移除的猫咪/熊猫)时归零
        self._anim_frames = {}       # path 或 (pack,anim,scale) -> [PhotoImage, ...]
        self._anim_lru = []          # LRU 顺序, 超过 ANIM_CACHE_MAX 淘汰防内存膨胀
        self._anim_t = 0             # 当前动画帧号
        self._anim_running = False
        self._pack_anim = None       # 视频桌宠当前动作名
        self._pack_loops = 0         # 当前动作已完整循环次数
        self._bp_anim_t = 0          # 棋盘胜负动画帧号
        self._bp_running = False     # 棋盘胜负动画链在跑
        self._srv = None
        self._srv_port = 0
        self.menu_win = None
        self.menu_canvas = None
        self.menu_expanded = False   # 右键菜单里「游戏中心」就地展开, 不再另弹独立窗口
        self.anim_win = None         # 动作选择窗
        self.solo = False            # 单机试玩模式(内置AI, 不联网)

        # 对局状态
        self.board = [[0] * N for _ in range(N)]
        self.my_stone = 0
        self.turn = BLACK
        self.game_over = False
        self.result = None           # win / lose / draw
        self.resigned = False
        self.peer_resigned = False
        self.awaiting_new = False
        self.win_cells = None
        self.last_move = None
        self.playing = False
        self.connecting = False
        self.new_req_pending = False
        self.new_req_until = 0.0
        self.awaiting_new = False
        self.awaiting_new_until = 0.0

        # ===== 象棋独立状态(只在新方法里用, 五子棋路径不读) =====
        self.game = "gomoku"         # gomoku / xiangqi
        self.xgame = None            # xiangqi.Xiangqi 实例
        self.xsel = None             # 选中的棋子 (x,y)
        self.xhints = []             # 选中子的合法落点
        self.x_last = None           # 上一步 ((fx,fy),(tx,ty))
        self.x_check = False         # 当前走子方被将军

        # ===== 实时对战独立状态(tank/bomber; 五子棋/象棋路径不读) =====
        self.arena = None            # tnk.TankGame / bmb.BomberGame 实例
        self.arena_kind = None       # "tank" / "bomber"
        self.my_idx = None           # 我是 0 还是 1
        self.keys = set()            # 当前按住的按键(WASD/方向/空格)
        self.arena_fx = []           # 待播特效 (kind, ...) 短队列
        self.arena_last_tick = 0.0
        self.arena_running = False   # arena 循环是否活着
        self.arena_sync_t = 0.0      # 上次广播状态的时间

        # ===== 游戏面板(右侧独立窗口, 4 款游戏收在一个 tab 容器里) =====
        self.panel_open = False
        self.panel = None            # 面板视觉层 Toplevel
        self.panel_iw = None         # 面板输入层 Toplevel
        self.panel_canvas = None
        self.panel_iw_canvas = None
        self.panel_tab = None        # 当前 tab 容器 Frame
        self.panel_page = "home"     # home=游戏选择页 / game=游戏页
        self._main_win = None        # (root, iw, canvas, iw_canvas) 打开面板前的原窗口
        self._main_pos = None

        # 网络状态
        self.sock = None
        self.conn = None
        self.send_lock = threading.Lock()
        self.listen_sock = None
        self.peer_name = ""
        self.peer_remark = ""
        self.peer_addr = ""

        self._build_ui(start_pos, start_alpha)
        self._start_listener()
        threading.Thread(target=hotkey_thread, args=(self.eq,), daemon=True).start()
        self.root.after(80, self._poll)
        self.set_mode("pet")

    # ---------- 配置 ----------
    def _load_cfg(self):
        try:
            with open(self.cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            base = default_config()
            base.update({k: v for k, v in cfg.items() if k in base})
            return base
        except Exception:
            return default_config()

    def save_cfg(self):
        try:
            with open(self.cfg_path, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    # ---------- UI 骨架 ----------
    def _build_ui(self, start_pos, start_alpha=None):
        # ===== 视觉层 root: 抠透明, 只显示线条/棋子/桌宠/文字 =====
        self.root = tk.Tk()
        self.root.title("gomoku")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        # start_alpha: AI/自动化测试专用——窗口创建的瞬间就全透明,
        # 任何时刻都不会在屏幕上闪现内容(上班防窥屏硬性约定)。
        # 同时打上 _test_mode 标记: 棋盘模式的"强制不透明"对测试实例
        # 不生效(否则棋盘会在桌面显示); 正常启动不传该参数。
        if start_alpha is not None:
            self._test_mode = True
        self.root.attributes(
            "-alpha", ALPHA_DEFAULT if start_alpha is None else float(start_alpha))
        self.root.attributes("-transparentcolor", MAGIC)
        self.alpha = (ALPHA_DEFAULT if start_alpha is None
                      else float(start_alpha))
        self.root.configure(bg=MAGIC)

        if start_pos:
            self._pos = tuple(start_pos)      # 测试/显式指定优先
        else:
            pp = self.cfg.get("pet_pos")      # 上次拖动保存的位置
            if (isinstance(pp, (list, tuple)) and len(pp) == 2
                    and all(isinstance(v, int) and -100 <= v < 8000 for v in pp)):
                self._pos = tuple(pp)
            else:
                sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
                self._pos = (sw - 200, sh - 300)
        self.canvas = tk.Canvas(self.root, bg=MAGIC, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        # ===== 输入层 iw: 近乎全透明但承接全部鼠标事件 =====
        self.iw = tk.Toplevel(self.root)
        self.iw.overrideredirect(True)
        self.iw.attributes("-topmost", True)
        self.iw.attributes("-alpha", INPUT_ALPHA)
        self.iw.configure(bg=INPUT_TINT)
        self.iw_canvas = tk.Canvas(self.iw, bg=INPUT_TINT, highlightthickness=0)
        self.iw_canvas.pack(fill="both", expand=True)
        self.iw_canvas.bind("<Button-1>", self._route_click)
        self.iw_canvas.bind("<B1-Motion>", self._drag_move)
        self.iw_canvas.bind("<ButtonRelease-1>", self._drag_end)
        self.iw_canvas.bind("<ButtonPress-3>", self._right_press)
        self.iw_canvas.bind("<B3-Motion>", self._drag_move)
        self.iw_canvas.bind("<ButtonRelease-3>", self._drag_end)
        self.iw.bind("<Escape>", lambda e: self.hide())
        self.iw.bind("<MouseWheel>", self._on_wheel)
        # 实时对战按键(默认 WASD/方向键/空格, 设置页可改): 只在 arena 模式消费
        for w in (self.iw, self.root):
            w.bind("<KeyPress>", self._key_down)
            w.bind("<KeyRelease>", self._key_up)
            # 切走窗口时清掉按住状态, 免得回来一直自动走
            w.bind("<FocusOut>", lambda e: self.keys.clear())
        self.root.bind("<Escape>", lambda e: self.hide())
        self.root.bind("<MouseWheel>", self._on_wheel)

        # 常驻输入框(按需嵌入画布)
        self.entry_ip = tk.Entry(self.canvas, font=("Microsoft YaHei", 9),
                                 bg=PLATE_DARK, fg=FG, insertbackground=FG,
                                 relief="flat", justify="center")
        self.entry_ip.insert(0, "对方IP:端口")
        self.entry_ip.bind("<FocusIn>", self._placeholder_clear)
        self.entry_ip.bind("<Return>", lambda e: self.invite())
        self.entry_ip.bind("<Key>", lambda e: self._touch())

    # ---------- UI 小部件助手 ----------
    def _placeholder_clear(self, e):
        if self.entry_ip.get() == "对方IP:端口":
            self.entry_ip.delete(0, "end")

    def _touch(self):
        self.last_active = time.time()

    def btn(self, x, y, w, h, text, cmd, fg=FG, bg=PLATE, fsize=9):
        x, y, w, h = int(x), int(y), int(w), int(h)
        self.canvas.create_rectangle(x, y, x + w, y + h, fill=bg, outline="", tags="ui")
        self.canvas.create_text(x + w / 2, y + h / 2, text=text, fill=fg,
                                font=("Microsoft YaHei", int(fsize)), tags="ui")
        self.hotspots.append((x, y, x + w, y + h, cmd, None))

    def label(self, x, y, text, fg=FG_DIM, fsize=8, plate=True, anchor="w"):
        tid = self.canvas.create_text(x, y, text=text, fill=fg,
                                      font=("Microsoft YaHei", int(fsize)),
                                      anchor=anchor, tags="ui")
        if plate:
            bb = self.canvas.bbox(tid)
            if bb:
                rid = self.canvas.create_rectangle(bb[0] - 4, bb[1] - 1,
                                                   bb[2] + 4, bb[3] + 1,
                                                   fill=PLATE, outline="", tags="ui")
                self.canvas.tag_lower(rid, tid)   # 底板压到文字下层
        return tid

    def _active_entry(self):
        """当前 canvas 所属的 IP 输入框: 面板用面板专用 entry, 主窗用原 entry。"""
        if self.panel_open:
            if getattr(self, "panel_entry", None) is None:
                e = tk.Entry(self.canvas, font=("Microsoft YaHei", 9),
                             bg=PLATE_DARK, fg=FG, insertbackground=FG,
                             relief="flat", justify="center")
                e.insert(0, "对方IP:端口")
                e.bind("<FocusIn>", self._placeholder_clear)
                e.bind("<Return>", lambda ev: self.invite())
                e.bind("<Key>", lambda ev: self._touch())
                self.panel_entry = e
            return self.panel_entry
        return self.entry_ip

    def place_entry(self, widget, x, y, w, h):
        x, y, w, h = int(x), int(y), int(w), int(h)
        widget.configure(width=max(4, w // 9))
        self.canvas.create_window(x, y, window=widget, width=w, height=h,
                                  anchor="nw", tags="ui")
        self.hotspots.append((x, y, x + w, y + h, None, widget))

    def set_toast(self, text):
        self.toast = text
        self.toast_until = time.time() + 2.0
        self.render()

    def topbar(self, status_text, w, h=TOPBAR):
        if status_text:
            self.label(10, h / 2, status_text, fg=FG, fsize=9)
        self.canvas.create_text(w - 16, h / 2, text="—", fill=FG,
                                font=("Microsoft YaHei", 10), tags="ui")
        self.hotspots.append((w - 30, 0, w, h, self.hide, None))

    # ---------- 游戏面板(右侧独立窗口, 4 款游戏收在一个 tab 容器里) ----------
    PANEL_TAB_H = 30
    PANEL_HOME_W, PANEL_HOME_H = 250, 228   # 选择页尺寸(紧凑: 名字与按钮同行)

    def _panel_defer(self, fn):
        """面板按钮回调一律延迟一帧: 在 canvas/tab 的点击事件里同步重绘
        (delete all / 销毁 tab 按钮)会让 Tk 事件派发死锁, 整个 App 卡住。"""
        self.root.after(0, fn)

    def _panel_pos(self, w, h):
        """面板定位在桌宠右侧, 双向 clamp 防超屏。"""
        if getattr(self, "_test_mode", False):
            # 防窥屏铁律: 测试实例任何面板都绝不落屏内
            return -32000, -32000
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        px = self._pos[0] + self._pet_size()[0] + 14
        py = self._pos[1]
        if px + w > sw - 8:
            px = max(0, self._pos[0] - w - 14)   # 右边放不下就放左边
        return int(max(0, min(px, sw - w - 8))), int(max(0, min(py, sh - h - 8)))

    def open_game_panel(self, tab="gomoku"):
        """弹出右侧游戏面板: 顶部 4 个 tab, 游戏画在面板 canvas 上。"""
        if self.panel_open:
            self.panel_tab_select(tab)
            self.panel.lift()
            return
        self.close_menu()
        if tnk is None or bmb is None or xq is None:
            self.set_toast("游戏模块缺失: tank/bomber/xiangqi.py")
            return
        if self.playing and self.mode != "pet":
            self.set_toast("先结束当前对局再开游戏面板")
            return
        if getattr(self, "_test_mode", False):
            # 测试实例: 面板也全透明屏外, 绝不上屏
            pass

        # 面板只用一个窗口! 之前照搬主窗的"视觉层+透明输入层"双 topmost 无边框窗,
        # 加上 _keep_order 每 80ms lift, 屏内会触发 Windows DWM 层级争抢死锁(整个App卡死)。
        # 面板是有实体白卡片的窗口, 卡片区域能直接收点击, 不需要第二层透明输入窗。
        pw, ph = self.PANEL_HOME_W, self.PANEL_HOME_H + self.PANEL_TAB_H
        px, py = self._panel_pos(pw, ph)
        p = tk.Toplevel(self.root)
        p.overrideredirect(True)
        p.attributes("-topmost", True)
        p.attributes("-transparentcolor", MAGIC)
        p.attributes("-alpha", 1.0 if not getattr(self, "_test_mode", False)
                     else 0.0)
        p.configure(bg=MAGIC)
        p.geometry(f"{pw}x{ph}+{px}+{py}")

        tabbar = tk.Frame(p, bg=PLATE_DARK, height=self.PANEL_TAB_H)
        tabbar.pack(fill="x", side="top")
        tabbar.pack_propagate(False)
        cv = tk.Canvas(p, bg=MAGIC, highlightthickness=0)
        cv.pack(fill="both", expand=True)
        # 事件直接绑面板 canvas(单窗口), 不再有 icv/piw
        for w in (cv, p):
            w.bind("<Button-1>", self._route_click)
            w.bind("<B1-Motion>", self._drag_move)
            w.bind("<ButtonRelease-1>", self._drag_end)
            w.bind("<ButtonPress-3>", self._right_press)
            w.bind("<B3-Motion>", self._drag_move)
            w.bind("<ButtonRelease-3>", self._drag_end)
            w.bind("<MouseWheel>", self._on_wheel)
            w.bind("<KeyPress>", self._key_down)
            w.bind("<KeyRelease>", self._key_up)
            w.bind("<FocusOut>", lambda e: self.keys.clear())
            w.bind("<Escape>", lambda e: self.close_game_panel())
        p.focus_set()

        # 保存主窗口引用, 临时切到面板(iw 也指向 p, 单窗口)
        self._main_win = (self.root, self.iw, self.canvas, self.iw_canvas)
        self._main_pos = self._pos
        self.root = p
        self.iw = p                      # 单窗口: 输入层就是面板自己
        self.canvas = cv
        self.iw_canvas = cv
        self.panel = p
        self.panel_iw = None
        self.panel_canvas = cv
        self.panel_iw_canvas = cv
        self.panel_open = True
        self.panel_tab = tabbar
        # 先进入游戏选择页(2级页面), 点游戏卡片后才进具体游戏
        self.game = "gomoku"
        self.set_mode("board")       # 让 _bm 尺寸生效, 随后渲染选择页
        self.panel_show_home()

    def panel_show_home(self):
        """游戏选择页: 4 款游戏, 每款有「联机对战」和「单机AI」入口。"""
        if not self.panel_open:
            return
        self.panel_page = "home"
        self.arena_running = False
        self.keys.clear()
        self._net_reset_quiet()
        for w in self.panel_tab.winfo_children():
            w.destroy()
        self.panel_tab.configure(bg=self.MENU_BG)
        tk.Label(self.panel_tab, text="🎲 游戏中心",
                 font=("Microsoft YaHei", 9), bg=self.MENU_BG,
                 fg="#333333").pack(side="left", padx=8)
        tk.Button(self.panel_tab, text="关闭", font=("Microsoft YaHei", 9),
                  bg=self.MENU_BLUE, fg="#ffffff", relief="flat",
                  command=lambda: self._panel_defer(self.close_game_panel)).pack(
            side="right", padx=6, pady=3)
        self.canvas.configure(width=self.PANEL_HOME_W, height=self.PANEL_HOME_H)
        self.iw_canvas.configure(width=self.PANEL_HOME_W, height=self.PANEL_HOME_H)
        self.render()

    def panel_tab_select(self, tab, solo=False):
        """进入具体游戏: 停掉旧模式循环, 重置状态, 切 tab 条+渲染。solo=起单机AI。"""
        if not self.panel_open:
            return
        self.panel_page = "game"
        self.keys.clear()
        if self.mode == "arena":
            self.arena_running = False
        for w in self.panel_tab.winfo_children():
            w.destroy()
        self.panel_tab.configure(bg=self.MENU_BG)
        tk.Button(self.panel_tab, text="← 选择", font=("Microsoft YaHei", 9),
                  bg=self.MENU_BLUE, fg="#ffffff", relief="flat", padx=5,
                  command=lambda: self._panel_defer(self.panel_show_home)).pack(
            side="left", padx=4, pady=3)
        tabs = (("gomoku", "五子棋"), ("xiangqi", "中国象棋"),
                ("tank", "坦克大战"), ("bomber", "炸弹人"))
        for key, label in tabs:
            active = key == tab
            b = tk.Button(self.panel_tab, text=label,
                          font=("Microsoft YaHei", 9),
                          bg=self.MENU_BLUE if active else self.MENU_ROW,
                          fg="#ffffff" if active else "#333333",
                          relief="flat", padx=4,
                          command=lambda k=key: self._panel_defer(
                              lambda: self.panel_tab_select(k)))
            b.pack(side="left", fill="both", expand=True, padx=2, pady=4)
        self._panel_cur = tab
        if tab == "gomoku":
            self.game = "gomoku"
            self._net_reset_quiet()
            self.set_mode("board")
        elif tab == "xiangqi":
            self.game = "xiangqi"
            self._net_reset_quiet()
            self.xgame = xq.Xiangqi() if xq else None
            self.xsel, self.xhints, self.x_last, self.x_check = None, [], None, False
            self.set_mode("xboard")
        else:
            self.game = self.arena_kind = tab
            self._net_reset_quiet()
            self._arena_new_game(0)
            self.set_mode("arena")
        # 单机 AI: 选完游戏直接起, 复用现有单机入口
        if solo:
            if tab == "gomoku":
                self.start_solo()
            elif tab == "xiangqi":
                self.start_solo_xq()
            else:
                self.start_solo_arena()

    def render_panel_home(self):
        """游戏选择页: 照右键卡片菜单白圆角风格, 紧凑布局, 4 游戏 x 2 入口。"""
        m = self.canvas
        w, h = self.PANEL_HOME_W, self.PANEL_HOME_H
        BG, ROW, HOVER = self.MENU_BG, self.MENU_ROW, self.MENU_ROW_HOVER
        BORDER, BLUE = self.MENU_BORDER, self.MENU_BLUE

        def rr(x1, y1, x2, y2, r, fill, tags="ui"):
            m.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline=fill, tags=tags)
            m.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill, outline=fill, tags=tags)
            for bx, by, st in ((x1, y1, 90), (x2 - 2 * r, y1, 0),
                               (x2 - 2 * r, y2 - 2 * r, 270), (x1, y2 - 2 * r, 180)):
                m.create_arc(bx, by, bx + 2 * r, by + 2 * r, start=st, extent=90,
                             style=tk.PIESLICE, fill=fill, outline=fill, tags=tags)

        def bind_click(tags, cmd):
            for tg in tags:
                m.tag_bind(tg, "<Button-1>",
                           lambda e, c=cmd: (self._touch(), self._panel_defer(c)))

        # 白色卡片底
        rr(1, 1, w - 2, h - 3, 14, BORDER, "card")
        rr(2, 2, w - 3, h - 4, 13, BG, "card")
        m.tag_lower("card")
        m.create_text(16, 20, text="🎲 选择游戏", anchor="w", fill="#333333",
                      font=("Microsoft YaHei", 12, "bold"), tags="ui")

        cards = (("♟️", "五子棋", "gomoku"), ("🀄", "中国象棋", "xiangqi"),
                 ("🎯", "坦克大战", "tank"), ("💣", "炸弹人", "bomber"))
        y = 34
        rh = 40
        bw, bh = 60, 22
        for icon, name, key in cards:
            stag = f"phs{y}"
            rr(10, y, w - 10, y + rh, 8, ROW, stag)
            # 名字与按钮同一行: 左 icon+名字, 右两个小胶囊
            m.create_text(18, y + rh / 2, text=f"{icon} {name}", anchor="w",
                          fill="#333333", font=("Microsoft YaHei", 10, "bold"),
                          tags=f"pht{y}")
            for bx, label, color, solo in (
                    (w - 20 - bw * 2 - 6, "联机", "#4a6a42", False),
                    (w - 20 - bw, "单机AI", BLUE, True)):
                by = y + (rh - bh) / 2
                rr(bx, by, bx + bw, by + bh, bh // 2, color, f"pb{y}_{bx}")
                m.create_text(bx + bw / 2, by + bh / 2, text=label, fill="#ffffff",
                              font=("Microsoft YaHei", 9), tags=f"pbt{y}_{bx}")
                cmd = (lambda k: (lambda: self.panel_tab_select(k, solo=solo)))(key)
                bind_click((f"pb{y}_{bx}", f"pbt{y}_{bx}"), cmd)
            m.tag_bind(stag, "<Enter>", lambda e, t=stag: m.itemconfig(t, fill=HOVER))
            m.tag_bind(stag, "<Leave>", lambda e, t=stag: m.itemconfig(t, fill=ROW))
            y += rh + 6

    def _net_reset_quiet(self):
        """切 tab 时清网络/对局状态但不 render(避免画到半初始化的面板)。"""
        for s in (self.sock, self.conn):
            if s:
                try:
                    s.close()
                except Exception:
                    pass
        self.sock = self.conn = None
        self.playing = self.connecting = False
        self.solo = False
        self.game_over = False
        self.result = None
        self.my_stone = 0
        self.peer_name = self.peer_remark = ""
        self.arena_fx = []
        self.keys.clear()

    def back_to_pet(self):
        """底栏[返回/返回桌宠]: 面板开着就关面板(主窗桌宠本来就在, 不能把面板画成第二个),
        否则正常回桌宠待机。"""
        if self.panel_open:
            self._panel_defer(self.close_game_panel)
        else:
            self.set_mode("pet")

    def close_game_panel(self):
        if not self.panel_open:
            return
        self.arena_running = False
        self.keys.clear()
        try:
            self.panel.destroy()          # 单窗口: 没有独立输入层要销毁
        except tk.TclError:
            pass
        if self._main_win:
            self.root, self.iw, self.canvas, self.iw_canvas = self._main_win
        if self._main_pos:
            self._pos = self._main_pos
        self.panel = self.panel_iw = None
        self.panel_canvas = self.panel_iw_canvas = self.panel_tab = None
        self.panel_entry = None     # 面板专用 entry 随面板销毁, 下次重建
        self._main_win = self._main_pos = None
        self.panel_open = False
        self._net_reset_quiet()
        self.game = "gomoku"
        self.set_mode("pet")

    # ---------- 模式切换 ----------
    def set_mode(self, m):
        self.mode = m
        self.close_menu()
        # 棋盘模式必须 alpha=1: Windows/Tk 在 alpha<1 时 transparentcolor
        # (MAGIC 抠色)会失效, 透明区域变成白色半透明背板(用户截图的白底)。
        # 棋盘要的就是"网格/棋子/按钮直接浮在桌面", 进棋盘强制全不透明,
        # 回桌宠再恢复滚轮调的透明度。
        # 测试实例(_test_mode)除外: 任何模式都锁死全透明, 绝不上屏。
        if not getattr(self, "_test_mode", False):
            try:
                self.root.attributes("-alpha", 1.0 if m in ("board", "xboard", "arena")
                                     else round(self.alpha, 2))
            except tk.TclError:
                pass
        # 离开 arena 时停掉实时循环(回桌宠/切别的游戏都要停)
        if m != "arena" and self.arena_running:
            self.arena_running = False
            self.keys.clear()
        if m == "pet" and self.solo:
            # 从单机试玩回到桌宠: 若局已结束(或被中断)就清空对局状态
            self.solo = False
            if self.game_over or not self.playing:
                self._net_reset()
        if m == "pet" and self.game == "xiangqi":
            # 回桌宠时保留棋盘, 再进象棋能续上; 要重开用底栏[重开]
            self.xsel = None
            self.xhints = []
        self.new_req_pending = False
        self._touch()
        self._apply_size()
        self.render()
        if m == "arena":
            # 实时循环必须在这里启动: 以前只有联机握手/测试脚本手动开,
            # 单机试玩根本没循环, 玩家按键永远走不动(用户反馈"炸弹人移动不了")。
            self._arena_start_loop()
            self.root.after(60, self._focus_input)

    def _pet_size(self):
        """桌宠窗口尺寸(随显示比例缩放); 视频包按帧比例适配, 避免大窗口小人"""
        s = max(0.5, min(2.5, float(self.cfg.get("pet_scale") or 1.0)))
        skins = getattr(self, "skins", None)
        if skins:
            skin = skins[self.cfg["skin"] % len(skins)]
            fs = skin.get("fsize") if skin.get("pack") else None
            if fs:
                # 视频帧是横版(如 176x99): 窗口取同比例, 宽度沿用 SIZE_PET[0]
                h = max(60, round(SIZE_PET[0] * fs[1] / fs[0]))
                return (int(SIZE_PET[0] * s), int(h * s))
        return (int(SIZE_PET[0] * s), int(SIZE_PET[1] * s))

    def _apply_size(self):
        if self.mode == "pet":
            w, h = self._pet_size()
        elif self.mode == "arena":
            w, h = self._abm().size
        elif self.game == "xiangqi":
            w, h = self._xbm().size
        else:
            w, h = self._bm().size
        if self.panel_open:
            # 面板模式: 窗口定位在桌宠右侧(每次切 tab 尺寸变化时重算)
            if self.panel_page == "home":
                w, h = self.PANEL_HOME_W, self.PANEL_HOME_H
            px, py = self._panel_pos(w, h + self.PANEL_TAB_H)
            self.root.geometry(f"{w}x{h + self.PANEL_TAB_H}+{px}+{py}")
            self.iw.geometry(f"{w}x{h + self.PANEL_TAB_H}+{px}+{py}")
        else:
            g = f"{w}x{h}+{self._pos[0]}+{self._pos[1]}"
            self.root.geometry(g)
            self.iw.geometry(g)
        self.canvas.configure(width=w, height=h)
        self.iw_canvas.configure(width=w, height=h)

    def _bm(self):
        """棋盘渲染度量(按 board_scale 缩放)。
        命名通用, 后续象棋棋盘复用同一组参数。"""
        s = max(0.6, min(2.5, float(self.cfg.get("board_scale") or 1.0)))
        cell = max(8, round(CELL * s))
        margin = round(MARGIN * s)
        topbar = round(TOPBAR * s)
        bw = margin * 2 + cell * (N - 1)
        bottom = round(86 * s)
        return _NS(s=s, margin=margin, cell=cell, topbar=topbar, bw=bw,
                   bottom=bottom, size=(bw, topbar + bw + bottom))

    def _board_colors(self):
        """棋盘配色(棋盘设置页可调)。
        返回 (棋盘底色或None=透明不画底板, 网格线颜色, 窗口背景色或None)。
        默认全部透明不显眼(与旧版一致), 用户在设置页选了颜色才生效。"""
        bg = str(self.cfg.get("board_bg") or "") or None
        line = str(self.cfg.get("board_line") or "") or LINE_COLOR
        frame = str(self.cfg.get("board_frame") or "") or None
        return bg, line, frame

    # ---------- 渲染 ----------
    def render(self):
        if self.panel_open and self.panel_page == "home":
            w, h = self.PANEL_HOME_W, self.PANEL_HOME_H
        elif self.mode == "pet":
            w, h = self._pet_size()
        elif self.mode == "arena":
            w, h = self._abm().size
        elif self.game == "xiangqi":
            w, h = self._xbm().size
        else:
            w, h = self._bm().size
        self.canvas.delete("all")
        self.hotspots = []
        if self.panel_open and self.panel_page == "home":
            self.render_panel_home()
        else:
            draw = {"pet": self.render_pet, "board": self.render_board,
                    "xboard": self.render_xboard, "arena": self.render_arena}
            draw[self.mode]()
        if self.toast and time.time() < self.toast_until:
            self.label(w / 2, h - 12, self.toast,
                       fg="#ffd0d0", fsize=8, anchor="center")

    def render_pet(self):
        # 无顶栏无名字(用户要求): 隐藏走右键菜单[隐藏], 拖动=左键按住桌宠
        self._anim_t = 0
        self._pack_loops = 0
        self._draw_pet_frame()
        self._start_anim()

    # ---------- 桌宠流畅待机动画 ----------
    def _draw_pet_frame(self, canvas=None):
        """按当前帧号重绘桌宠(只动 pet_anim 标签内的元素, 不重建热点)。
        canvas=None 用当前 cv; 面板打开时传主窗 canvas, 让桌宠继续动。"""
        cv = canvas if canvas is not None else self.canvas
        cv.delete("pet_anim")
        t = self._anim_t
        T = ANIM_FRAMES
        base = math.tau * t / T
        dy = ANIM_BOB * math.sin(base + math.pi)              # 浮动
        ang = ANIM_ROT * math.sin(base + math.pi / 2)         # 摇摆
        sq = ANIM_SQUASH * math.sin(base)                     # 呼吸(宽涨高缩)
        skin = self.skins[self.cfg["skin"] % len(self.skins)]
        w, h = self._pet_size()
        cx, cy = w / 2, h * 0.43
        scale = max(0.5, min(2.5, float(self.cfg.get("pet_scale") or 1.0)))
        if skin.get("pack"):
            # 视频桌宠: 动画自带动作, 不叠加呼吸/摇摆, 按 pet_scale 缩放逐帧播放
            frames = self._pack_frames(skin, self._pack_anim, scale)
            n = len(frames)
            if n:
                cv.create_image(w / 2, h / 2,
                                         image=frames[self._anim_t % n],
                                         tags="pet_anim")
        elif skin["img"]:
            frames = self._pet_frames(skin["img"], scale)
            if len(frames) == 1:                    # 无 PIL: 只有浮动
                cv.create_image(cx, cy + dy, image=frames[0],
                                         tags="pet_anim")
            else:
                cv.create_image(cx, cy + dy,
                                         image=frames[t % len(frames)],
                                         tags="pet_anim")
        else:
            before = set(cv.find_all())
            skin["draw"](cv, cx, cy - 4 + dy, (1.0 + sq) * scale)
            for item in set(cv.find_all()) - before:
                cv.addtag_withtag("pet_anim", item)

    def _pet_frames(self, path, scale=1.0):
        """懒加载预烘焙一整个循环的动画帧(呼吸缩放+旋转, LANCZOS 高质量)"""
        key = (path, round(scale, 2))
        frames = self._anim_cache_get(key)
        if frames is not None:
            return frames
        if Image is None:
            ph = tk.PhotoImage(file=path, master=self.root)
            self._anim_frames[key] = [ph]
            return self._anim_frames[key]
        img = Image.open(path).convert("RGBA")
        if scale != 1.0:
            img = img.resize((max(1, int(img.width * scale)),
                              max(1, int(img.height * scale))), Image.LANCZOS)
        # alpha 二值化, 与 process_pets.py 一致, 防止透明色抠图出现黑边
        alpha = img.getchannel("A").point(lambda v: 255 if v >= 128 else 0)
        img.putalpha(alpha)
        w0, h0 = img.size
        out = []
        for i in range(ANIM_FRAMES):
            base = math.tau * i / ANIM_FRAMES
            sw = max(1, int(round(w0 * (1 + ANIM_SQUASH * math.sin(base)))))
            sh = max(1, int(round(h0 * (1 - ANIM_SQUASH * math.sin(base)))))
            fr = img.resize((sw, sh), Image.LANCZOS)
            fr = fr.rotate(ANIM_ROT * math.sin(base + math.pi / 2),
                           resample=Image.BICUBIC, expand=False)
            out.append(ImageTk.PhotoImage(fr, master=self.root))
        self._anim_cache_put(key, out)
        return out

    def _anim_cache_get(self, key):
        frames = self._anim_frames.get(key)
        if frames is not None and key in self._anim_lru:
            self._anim_lru.remove(key)
            self._anim_lru.append(key)      # 触碰: 移到 MRU 端
        return frames

    def _anim_cache_put(self, key, frames):
        self._anim_frames[key] = frames
        if key in self._anim_lru:
            self._anim_lru.remove(key)
        self._anim_lru.append(key)
        # 每个动作 ~120 帧×200KB ≈ 25MB, 不设上限随机换动作会把内存吃爆
        while len(self._anim_lru) > ANIM_CACHE_MAX:
            old = self._anim_lru.pop(0)
            self._anim_frames.pop(old, None)

    def _pack_frames(self, skin, anim, scale=1.0):
        """懒加载视频桌宠动作帧: 裁空白+铺满窗口+按 scale 缩放(见 _load_pack_anim)"""
        anims = skin["anims"]
        if anim not in anims:
            anim = anims[0]
            self._pack_anim = anim
        key = (skin["pack"], anim, round(scale, 2))
        frames = self._anim_cache_get(key)
        if frames is None:
            adir = os.path.join(skin["pack"], anim)
            frames = []
            if Image is not None:
                w, h = self._pet_size()
                # 目标区域留 12px/10px 边距, 与 scale 相乘一次插值到位
                pil = _load_pack_anim(adir, max(1, w - 12), max(1, h - 10))
                frames = [ImageTk.PhotoImage(im, master=self.root) for im in pil]
            if not frames:              # 无 PIL: 至少给一张静态图防崩溃
                ph = tk.PhotoImage(file=os.path.join(adir, "preview.png"),
                                   master=self.root)
                frames = [ph]
            self._anim_cache_put(key, frames)
        return frames

    def _start_anim(self):
        if self._anim_running:
            return
        self._anim_running = True
        self._anim_loop()

    def _anim_loop(self):
        self._anim_running = False
        # 面板打开时: 桌宠动画要在主窗继续跑(不能跟着 self.root/canvas 指向面板停掉)
        if self.panel_open and self._main_win:
            aroot, aiw, acv, aicv = self._main_win
            try:
                if aroot.state() == "withdrawn":
                    return
            except tk.TclError:
                return
            self._anim_running = True
            self._pet_anim_step(aroot, acv)     # 在主窗画, 用主窗 after 续链
            return
        if self.mode != "pet":
            return
        try:
            if self.root.state() == "withdrawn":
                return
        except tk.TclError:
            return
        self._pet_anim_step(self.root, self.canvas)

    def _pet_anim_step(self, aroot, acv):
        """推进一步桌宠待机动画: 在指定 root/canvas 上(面板打开时=主窗)。"""
        skin = self.skins[self.cfg["skin"] % len(self.skins)]
        if skin.get("pack"):
            scale = max(0.5, min(2.5, float(self.cfg.get("pet_scale") or 1.0)))
            frames = self._pack_frames(skin, self._pack_anim, scale)
            self._anim_t += 1
            if self._anim_t >= max(1, len(frames)):     # 一个动作播完一轮
                self._anim_t = 0
                self._pack_loops += 1
                # 循环 1 圈后有机会换个动作, 让桌宠更活
                if (self._pack_loops >= 1 and len(skin["anims"]) > 1
                        and random.random() < 0.35):
                    others = [a for a in skin["anims"] if a != self._pack_anim]
                    self._pack_anim = random.choice(others)
                    self._pack_loops = 0
            ms = int(1000 / max(1, skin.get("fps") or 12))
        else:
            self._anim_t = (self._anim_t + 1) % ANIM_FRAMES
            ms = ANIM_MS
        try:
            self._draw_pet_frame(acv)
        except tk.TclError:
            return
        self._anim_running = True
        aroot.after(ms, self._anim_loop)

    # ---------- 棋盘胜负动画(缩小版桌宠播情绪动作) ----------
    def _board_pet_frames(self):
        """棋盘胜负动画帧: 用 _load_pack_anim 按「棋盘一半边长」为目标区域
        直接生成(裁空白铺满), 独立于桌宠窗口尺寸与 pet_scale。"""
        skin = self.skins[self.cfg["skin"] % len(self.skins)]
        if not skin.get("pack"):
            return None                 # 仅视频桌宠包支持; canvas/img 兜底不显示
        side = self._bm().bw // 2
        key = ("board_pet", skin["pack"], self._pack_anim)
        frames = self._anim_cache_get(key)
        if frames is None:
            adir = os.path.join(skin["pack"], self._pack_anim)
            pil = _load_pack_anim(adir, side, side)
            if not pil:
                return None
            frames = [ImageTk.PhotoImage(im, master=self.root) for im in pil]
            self._anim_cache_put(key, frames)
        return frames

    def _draw_board_pet(self):
        frames = self._board_pet_frames()
        if not frames:
            return
        img = frames[self._bp_anim_t % len(frames)]
        # 棋盘正中心(用户指定): 盖住棋盘区中央
        bm = self._bm()
        self.canvas.create_image(bm.size[0] / 2, bm.topbar + bm.bw / 2,
                                 image=img, anchor="center", tags="board_pet")

    def _start_board_anim(self):
        if self._bp_running:
            return
        self._bp_running = True
        self._board_anim_loop()

    def _board_anim_loop(self):
        self._bp_running = False
        if (self.mode != "board" or not self.game_over
                or self.result not in ("win", "lose")):
            return
        try:
            if self.root.state() == "withdrawn":
                return
        except tk.TclError:
            return
        skin = self.skins[self.cfg["skin"] % len(self.skins)]
        if not (skin.get("pack") or skin.get("img")):
            return
        self._bp_anim_t += 1
        try:
            self.canvas.delete("board_pet")
            self._draw_board_pet()
        except tk.TclError:
            return
        ms = int(1000 / max(1, skin.get("fps") or 12))
        self._bp_running = True
        self.root.after(ms, self._board_anim_loop)

    def render_board(self):
        bm = self._bm()
        margin, cell, topbar, bw = bm.margin, bm.cell, bm.topbar, bm.bw
        w, h = bm.size
        s = bm.s
        board_bg, line_c, frame_c = self._board_colors()
        # 窗口背景色(棋盘设置可调; 不设=透明抠色)
        if frame_c:
            self.canvas.create_rectangle(0, 0, w, h, fill=frame_c, outline="")
        # 棋盘底板(默认透明不画, 选了颜色才铺; MAGIC 抠色不受影响)
        if board_bg:
            self.canvas.create_rectangle(0, topbar, w, topbar + bw,
                                         fill=board_bg, outline="")
        # 状态栏: 轮到谁出手
        self.topbar(self.board_status_text(), w, topbar)
        # 网格
        oy = topbar
        for i in range(N):
            p = margin + i * cell
            self.canvas.create_line(margin, oy + p, w - margin, oy + p,
                                    fill=line_c)
            self.canvas.create_line(p, oy + margin, p, oy + bw - margin,
                                    fill=line_c)
        stone_r = max(6, round(8 * s))
        dot_r = max(1, round(2 * s))
        for sx, sy in ((3, 3), (11, 3), (7, 7), (3, 11), (11, 11)):
            px, py = margin + sx * cell, oy + margin + sy * cell
            self.canvas.create_oval(px - dot_r, py - dot_r,
                                    px + dot_r, py + dot_r, fill=line_c)
        # 棋子
        for y in range(N):
            for x in range(N):
                c = self.board[y][x]
                if not c:
                    continue
                px, py = margin + x * cell, oy + margin + y * cell
                if c == BLACK:
                    self.canvas.create_oval(px - stone_r, py - stone_r,
                                            px + stone_r, py + stone_r,
                                            fill="#111111", outline="#000000")
                else:
                    self.canvas.create_oval(px - stone_r, py - stone_r,
                                            px + stone_r, py + stone_r,
                                            fill="#f5f5f0", outline="#555555")
        if self.last_move:
            px = margin + self.last_move[0] * cell
            py = oy + margin + self.last_move[1] * cell
            self.canvas.create_oval(px - dot_r, py - dot_r,
                                    px + dot_r, py + dot_r,
                                    fill="#e04040", outline="")
        if self.win_cells:
            (x0, y0), (x1, y1) = self.win_cells[0], self.win_cells[-1]
            self.canvas.create_line(margin + x0 * cell, oy + margin + y0 * cell,
                                    margin + x1 * cell, oy + margin + y1 * cell,
                                    fill="#ff5050", width=max(2, round(2 * s)))
        # 胜负动画: 缩小版桌宠站在棋盘下半区播情绪动作(占棋盘一半, 用户要求)
        if self.game_over and self.result in ("win", "lose"):
            self._draw_board_pet()
            self._start_board_anim()

        # 底栏三行(布局随棋盘等比缩放)
        y0 = topbar + bw
        if not self.playing:
            # 行1: 好友快捷
            fx = 8
            friends = self.cfg["friends"][:4]
            if friends:
                for f in friends:
                    self.btn(fx, y0 + 4 * s, 76 * s, 24 * s, f["name"][:6],
                             (lambda fr: (lambda: self.pick_friend(fr)))(f),
                             fg=BLUE_FG, bg=BLUE_BG, fsize=max(7, round(8 * s)))
                    fx += 80 * s
            else:
                self.label(10, y0 + 16 * s, "提示: 在设置-好友里添加对手IP, 可一键选择",
                           fsize=max(7, round(8 * s)))
            # 行2: IP输入 + 发起
            self.place_entry(self._active_entry(), 8, y0 + 32 * s,
                             220 * s, 26 * s)
            self.btn(234 * s, y0 + 32 * s, 82 * s, 26 * s, "发起对局", self.invite,
                     fg=GREEN_FG, bg=GREEN_BG)
            # 行3: 返回 + 本机
            self.btn(8, y0 + 60 * s, 60 * s, 24 * s, "返回",
                     self.back_to_pet)
            self.label(w - 10, y0 + 72 * s, f"本机 {local_ip()}:{self.port}",
                       fg=FG_DIM, fsize=max(7, round(8 * s)), anchor="e")
        elif self.game_over:
            if self.result == "win":
                text = "你赢了! 🎉" + (" (对方认输)" if self.peer_resigned else "")
            elif self.result == "lose":
                text = "你认输了" if self.resigned else "你输了 :("
            else:
                text = "🤝 和棋"
            self.btn(8, y0 + 6 * s, 140 * s, 28 * s, "邀新一局", self.restart,
                     fg=GREEN_FG, bg=GREEN_BG)
            self.btn(156 * s, y0 + 6 * s, 90 * s, 28 * s, "返回桌宠",
                     self.back_to_pet)
            self.label(10, y0 + 56 * s, text, fg=FG, fsize=max(8, round(9 * s)))
            self.label(w - 10, y0 + 56 * s, f"vs {self.peer_display()}",
                       fg=FG_DIM, fsize=max(7, round(8 * s)), anchor="e")
        else:
            # 对局中: 认输 + 邀新一局
            self.btn(8, y0 + 6 * s, 100 * s, 28 * s, "认输", self.resign,
                     fg=RED_FG, bg=RED_BG)
            self.btn(116 * s, y0 + 6 * s, 110 * s, 28 * s, "邀新一局",
                     self.request_new, fg=BLUE_FG, bg=BLUE_BG)
            self.btn(234 * s, y0 + 6 * s, 82 * s, 28 * s,
                     "结束测试" if self.solo else "断开", self.disconnect,
                     fsize=max(7, round(9 * s)))
            me = self.cfg["name"]
            opp = self.peer_display()
            info = f"我 {me}·{'黑' if self.my_stone == BLACK else '白'} ｜ 对方 {opp}·{'白' if self.my_stone == BLACK else '黑'}"
            self.label(10, y0 + 50 * s, info, fsize=max(7, round(8 * s)))
            if self.new_req_pending:
                self.btn(8, y0 + 50 * s, 90 * s, 24 * s, "接受新局",
                         self.accept_new, fg=GREEN_FG, bg=GREEN_BG,
                         fsize=max(7, round(8 * s)))
                self.label(110 * s, y0 + 62 * s, "对方想开新局",
                           fsize=max(7, round(8 * s)))

    # ---------- 实时对战: 坦克大战 / 炸弹人(独立分支; 其他游戏路径不读) ----------
    def _abm(self):
        """arena 度量: 复用 board_scale, 地图铺进棋盘区(宽度锁 324 级), 默认透明。"""
        s = max(0.6, min(2.5, float(self.cfg.get("board_scale") or 1.0)))
        topbar = round(TOPBAR * s)
        margin = round(10 * s)
        bottom = round(86 * s)
        # 地图目标边长 = 五子棋棋盘宽度(324 级), 保证窗口跟五子棋/象棋同款小尺寸
        cols = tnk.COLS if self.arena_kind == "tank" else bmb.COLS
        rows = tnk.ROWS if self.arena_kind == "tank" else bmb.ROWS
        bw = round(308 * s)                    # 地图绘制区
        cell = bw / cols
        mh = round(cell * rows)
        w = bw + margin * 2
        return _NS(s=s, margin=margin, cell=cell, topbar=topbar,
                   bw=bw, bh=mh, bottom=bottom,
                   size=(w, topbar + mh + bottom))

    def _key_dir(self):
        """把按住的按键集合转成方向 (0上1右2下3左), None=没按方向。"""
        k = self.keys
        keys = arena_keys(self.cfg)
        for name, d in (("up", 0), ("right", 1), ("down", 2), ("left", 3)):
            if keys[name] in k:
                return d
        return None

    def _key_down(self, e):
        if self.mode != "arena" or self.arena is None:
            return
        key = e.keysym
        if key == "Return":
            # 回车=发起对局(与棋盘一致)
            if not self.playing and not self.connecting:
                self.invite()
            return
        nk = norm_arena_key(key)
        keys = arena_keys(self.cfg)
        if nk not in keys.values():
            return
        was_held = nk in self.keys
        self.keys.add(nk)
        self.keys.add(key)     # Shift+字母时 keysym 变大写, 松开能正确清掉
        self._touch()
        if not getattr(self, "_test_mode", False):
            try:
                self.iw.focus_set()
            except tk.TclError:
                pass
        # 按住不重复开炮/放弹, 必须松开再按
        if (not was_held and nk == keys["fire"] and self.playing
                and not self.game_over):
            if self.arena_kind == "tank":
                if self.arena.fire(self.my_idx) and (self.sock or self.conn):
                    self.send_msg({"t": "gfire", "i": self.my_idx})
            elif self.arena_kind == "bomber":
                if self.arena.place_bomb(self.my_idx) and (self.sock or self.conn):
                    self.send_msg({"t": "gbomb", "i": self.my_idx})

    def _key_up(self, e):
        self.keys.discard(e.keysym)
        nk = norm_arena_key(e.keysym)
        if nk:
            self.keys.discard(nk)

    def _key_hint(self):
        k = arena_keys(self.cfg)
        arrows = (k["up"], k["left"], k["down"], k["right"]) == \
                 ("Up", "Left", "Down", "Right")
        wasd = (k["up"], k["left"], k["down"], k["right"]) == \
               ("w", "a", "s", "d")
        if wasd:
            mv = "WASD"
        elif arrows:
            mv = "方向键"
        else:
            mv = "/".join(arena_key_label(k[n]) for n in ("up", "left", "down", "right"))
        return f"{mv}移动 {arena_key_label(k['fire'])}攻击"

    def _arena_status(self):
        if not self.playing:
            return f"输入对方IP或点好友 · {self._key_hint()}"
        if self.game_over:
            return {"win": "你赢了 🎉", "lose": "你输了"}.get(self.result, "结束")
        kind = "坦克大战" if self.arena_kind == "tank" else "炸弹人"
        hp = ""
        if self.arena_kind == "tank" and self.arena:
            t = self.arena.tanks[self.my_idx]
            hp = f" 血量{t.hp}"
        act = "开炮" if self.arena_kind == "tank" else "放弹"
        return f"{kind} · {self._key_hint().replace('攻击', act)}{hp}"

    def _focus_input(self):
        """从右键菜单进游戏后, 把键盘焦点交给游戏输入层(否则按键全丢)。

        测试实例(_test_mode)窗口在屏外且 alpha=0, 绝不能抢用户键盘焦点。
        """
        if getattr(self, "_test_mode", False):
            return
        try:
            self.iw.focus_force()
            self.iw.focus_set()
        except tk.TclError:
            pass

    def render_arena(self):
        ab = self._abm()
        ox, oy = ab.margin, ab.topbar
        cell, bw, bh = ab.cell, ab.bw, ab.bh
        w, h = ab.size
        board_bg, line_c, frame_c = self._board_colors()
        if frame_c:
            self.canvas.create_rectangle(0, 0, w, h, fill=frame_c, outline="")
        self.topbar(self._arena_status(), w, ab.topbar)
        if self.arena is None or tnk is None or bmb is None:
            self.label(w / 2, oy + bh / 2, "实时模块缺失: 请放回 tank.py / bomber.py",
                       fg="#ffd0d0", fsize=8, anchor="center")
            return
        g = self.arena
        # 地图
        if self.arena_kind == "tank":
            self._draw_tank_map(g, ox, oy, cell)
        else:
            self._draw_bomber_map(g, ox, oy, cell)
        # 特效(命中/爆炸闪光)
        for fx in self.arena_fx[-12:]:
            self._draw_arena_fx(fx, ox, oy, cell)
        # 底栏
        y0 = ab.topbar + bh
        s = ab.s
        if not self.playing:
            self.place_entry(self._active_entry(), 8, y0 + 4 * s, 220 * s, 26 * s)
            self.btn(234 * s, y0 + 4 * s, 82 * s, 26 * s, "发起对局", self.invite,
                     fg=GREEN_FG, bg=GREEN_BG)
            self.btn(8, y0 + 36 * s, 76 * s, 24 * s,
                     "坦克试玩" if self.arena_kind == "tank" else "炸弹试玩",
                     self.start_solo_arena, fg=BLUE_FG, bg=BLUE_BG,
                     fsize=max(7, round(8 * s)))
            self.btn(90 * s, y0 + 36 * s, 60 * s, 24 * s, "返回",
                     self.back_to_pet)
            self.label(w - 10, y0 + 62 * s, f"本机 {local_ip()}:{self.port}",
                       fg=FG_DIM, fsize=max(7, round(8 * s)), anchor="e")
        else:
            self.btn(8, y0 + 6 * s, 70 * s, 24 * s, "返回桌宠",
                     self.back_to_pet)
            self.btn(84 * s, y0 + 6 * s, 70 * s, 24 * s, "邀新一局",
                     self.request_new, fg=BLUE_FG, bg=BLUE_BG)
            self.btn(160 * s, y0 + 6 * s, 78 * s, 24 * s,
                     "结束测试" if self.solo else "断开", self.disconnect,
                     fsize=max(7, round(8 * s)))
            if self.game_over:
                txt = "你赢了!" if self.result == "win" else "你输了"
                self.label(w / 2, y0 + 48 * s, txt, fg=FG, fsize=10, anchor="center")

    def _draw_tank_map(self, g, ox, oy, cell):
        m = self.canvas
        for y in range(tnk.ROWS):
            row = g.grid[y]
            for x in range(tnk.COLS):
                v = row[x]
                if v == tnk.EMPTY:
                    continue
                px, py = ox + x * cell, oy + y * cell
                if v == tnk.BRICK:
                    m.create_rectangle(px + 1, py + 1, px + cell - 1, py + cell - 1,
                                       fill="#8a6b4a", outline="", tags="arena")
                elif v == tnk.STEEL:
                    m.create_rectangle(px + 1, py + 1, px + cell - 1, py + cell - 1,
                                       fill="#7a8088", outline="", tags="arena")
                else:
                    m.create_rectangle(px + 1, py + 1, px + cell - 1, py + cell - 1,
                                       fill="#d8b84a", outline="", tags="arena")
        # 基地标记
        for i, (bx, by) in enumerate(g.bases):
            cx, cy = ox + (bx + tnk.CELL / 2) / tnk.CELL * cell, \
                     oy + (by + tnk.CELL / 2) / tnk.CELL * cell
            m.create_text(cx, cy, text="旗", fill="#fff2b0",
                          font=("Microsoft YaHei", max(8, round(9 * self._abm().s))),
                          tags="arena")
        # 坦克
        sc = cell / tnk.CELL
        for t in g.tanks:
            x, y = ox + t.x * sc, oy + t.y * sc
            sz = tnk.TANK_SIZE * sc
            col = "#5aa0d8" if t.idx == self.my_idx else "#d86a5a"
            m.create_rectangle(x, y, x + sz, y + sz, fill=col, outline="", tags="arena")
            dx, dy = tnk.DIRS[t.dir]
            m.create_line(x + sz / 2, y + sz / 2,
                          x + sz / 2 + dx * sz * 0.9, y + sz / 2 + dy * sz * 0.9,
                          fill="#f0f0f0", width=2, tags="arena")
        # 炮弹
        for b in g.bullets:
            bx, by = ox + b.x * sc, oy + b.y * sc
            m.create_oval(bx, by, bx + tnk.BULLET_SIZE * sc,
                          by + tnk.BULLET_SIZE * sc, fill="#f5e050", tags="arena")

    def _draw_bomber_map(self, g, ox, oy, cell):
        m = self.canvas
        for y in range(bmb.ROWS):
            for x in range(bmb.COLS):
                v = g.grid[y][x]
                if v == bmb.EMPTY:
                    continue
                px, py = ox + x * cell, oy + y * cell
                fill = "#777d85" if v == bmb.HARD else "#9a7448"
                m.create_rectangle(px + 1, py + 1, px + cell - 1, py + cell - 1,
                                   fill=fill, outline="", tags="arena")
        sc = cell / bmb.CELL
        # 道具
        for it in g.items:
            cx, cy = ox + (it.x + 0.5) * cell, oy + (it.y + 0.5) * cell
            col = {"fire": "#f0a040", "bomb": "#d05050", "speed": "#50c0a0"}.get(it.kind, "#fff")
            m.create_text(cx, cy, text={"fire": "火", "bomb": "弹", "speed": "速"}.get(it.kind, "?"),
                          fill=col, font=("Microsoft YaHei", max(8, round(9 * sc))),
                          tags="arena")
        # 炸弹
        for b in g.bombs:
            cx, cy = ox + (b.x + 0.5) * cell, oy + (b.y + 0.5) * cell
            m.create_oval(cx - cell * 0.32, cy - cell * 0.32,
                          cx + cell * 0.32, cy + cell * 0.32,
                          fill="#303038", outline="#b0b0b0", tags="arena")
            if b.t < 0.6:
                m.create_oval(cx - cell * 0.18, cy - cell * 0.18,
                              cx + cell * 0.18, cy + cell * 0.18,
                              fill="#f05050", outline="", tags="arena")
        # 火焰
        for f in g.flames:
            px, py = ox + f.x * cell, oy + f.y * cell
            m.create_rectangle(px + 1, py + 1, px + cell - 1, py + cell - 1,
                               fill="#ffa030", outline="", tags="arena")
        # 玩家
        for p in g.players:
            if not p.alive:
                continue
            x, y = ox + p.x * sc, oy + p.y * sc
            sz = bmb.PLAYER_SIZE * sc
            col = "#5aa0d8" if p.idx == self.my_idx else "#d86a5a"
            m.create_rectangle(x, y, x + sz, y + sz, fill=col, outline="", tags="arena")
            m.create_oval(x + sz * 0.32, y + sz * 0.12, x + sz * 0.68, y + sz * 0.48,
                          fill="#f5e8d0", outline="", tags="arena")

    def _draw_arena_fx(self, fx, ox, oy, cell):
        kind = fx[0]
        m = self.canvas
        if self.arena_kind == "tank":
            sc = cell / tnk.CELL
            if kind == "boom":
                _, bx, by = fx
                cx, cy = ox + bx * sc, oy + by * sc
                m.create_oval(cx - 5, cy - 5, cx + 5, cy + 5,
                              fill="#ffd050", outline="", tags="arena")
        else:
            if kind == "boom":
                _, cx, cy, _ = fx
                px, py = ox + (cx + 0.5) * cell, oy + (cy + 0.5) * cell
                m.create_text(px, py, text="💥", font=("Microsoft YaHei", 12), tags="arena")

    def _arena_tick(self):
        """30ms 实时循环: 本地推进 + 按键驱动 + 状态广播。"""
        if not self.arena_running or self.mode != "arena":
            return
        try:
            if self.root.state() == "withdrawn":
                self.root.after(30, self._arena_tick)
                return
        except tk.TclError:
            return
        now = time.time()
        dt = min(0.1, max(0.0, now - self.arena_last_tick))
        self.arena_last_tick = now
        g = self.arena
        if g is not None and self.playing and not self.game_over and self.my_idx is not None:
            d = self._key_dir()
            if d is not None:
                g.move(self.my_idx, d, dt)
            ev = g.tick(dt)
            for e in ev:
                self.arena_fx.append(e)
                if e[0] == "hit" and (self.sock or self.conn):
                    self.send_msg({"t": "ghit", "i": e[1], "hp": e[2]})
                if e[0] == "dead" and (self.sock or self.conn):
                    self.send_msg({"t": "gdead", "i": e[1]})
            if g.result is not None:
                self._arena_finish(g.result)
            # 每 60ms 广播一次自己的位置/朝向
            if now - self.arena_sync_t >= 0.06 and (self.sock or self.conn):
                self.arena_sync_t = now
                self.send_msg({"t": "gstate", "s": g.state(self.my_idx)})
            self.render()
            if self.arena_fx:
                self.arena_fx = self.arena_fx[-12:]
        self.root.after(30, self._arena_tick)

    def _arena_start_loop(self):
        if self.arena_running:
            return
        self.arena_running = True
        self.arena_last_tick = time.time()
        self._arena_tick()

    def _arena_new_game(self, idx, seed=None):
        if self.arena_kind == "tank" and tnk is not None:
            self.arena = tnk.TankGame(seed)
        elif self.arena_kind == "bomber" and bmb is not None:
            self.arena = bmb.BomberGame(seed)
        else:
            return
        self.my_idx = idx
        self.game_over = False
        self.result = None
        self.resigned = self.peer_resigned = False
        self.awaiting_new = False
        self.arena_fx = []
        self.keys.clear()

    def _arena_finish(self, winner):
        if self.game_over:
            return
        self.game_over = True
        self.result = "win" if winner == self.my_idx else "lose"
        self.keys.clear()
        # 情绪动作: 沿用胜负关键词
        self._pick_mood_anim(self.result)
        self.render()

    def _menu_goto_arena(self, kind):
        if tnk is None or bmb is None:
            self.set_toast("实时模块缺失: tank.py / bomber.py")
            return
        if self.playing:
            self.set_toast("当前对局还没结束")
            return
        self.close_menu()
        self.game = kind
        self.arena_kind = kind
        self._arena_new_game(0)
        self.set_mode("arena")
        self.render()

    def start_solo_arena(self):
        if self.playing:
            self.set_toast("当前对局还没结束")
            return
        self.close_menu()
        self.game = self.arena_kind
        self.solo = True
        self.playing = True
        self.connecting = False
        self.peer_name = "单机AI"
        self.peer_remark = ""
        self.peer_addr = "本机"
        self._arena_new_game(0)
        self.set_mode("arena")
        self.set_toast("单机试玩: " + self._key_hint())
        self._arena_solo_after()

    def _arena_solo_after(self):
        if not (self.solo and self.mode == "arena" and self.playing
                and not self.game_over and self.arena):
            return
        # 节奏放慢: 之前 120~260ms 一步 + 每步额外 tick(0.15), AI 像疯子一样
        # 乱跑乱放弹, 炸弹人经常自己踩进火里。现在由 _arena_tick 统一推进时间。
        dly = (random.randint(420, 700) if self.arena_kind == "bomber"
               else random.randint(320, 520))
        self.root.after(dly, self._arena_solo_move)

    def _arena_solo_move(self):
        if not (self.solo and self.mode == "arena" and self.playing
                and not self.game_over and self.arena):
            return
        ai = 1
        g = self.arena
        try:
            d, act = g.ai_choose(ai)
        except (AttributeError, TypeError):
            d, act = random.randint(0, 3), random.random() < 0.1
        g.move(ai, d, 0.12 if self.arena_kind == "tank" else 0.15)
        if act:
            if self.arena_kind == "tank":
                g.fire(ai)
            else:
                g.place_bomb(ai)
        # 不在这里 tick: _arena_tick 每 30ms 已经在推进引信/炮弹/命中判定
        if g.result is not None:
            self._arena_finish(g.result)
        self._arena_solo_after()

    # ---------- 中国象棋(独立分支; 五子棋代码路径完全不读这些) ----------
    def _xbm(self):
        """象棋棋盘度量: 9 路 x 10 行, 缩放复用 cfg[board_scale]。"""
        s = max(0.6, min(2.5, float(self.cfg.get("board_scale") or 1.0)))
        cell = max(10, round(XQ_CELL_BASE * s))
        margin = round(XQ_MARGIN_BASE * s)
        topbar = round(TOPBAR * s)
        bw = margin * 2 + cell * (XQ_COLS - 1)
        bh = margin * 2 + cell * (XQ_ROWS - 1)
        bottom = round(86 * s)
        return _NS(s=s, margin=margin, cell=cell, topbar=topbar, bw=bw,
                   bh=bh, bottom=bottom, size=(bw, topbar + bh + bottom))

    def xq_status_text(self):
        if not self.playing:
            return "中国象棋 · 输入对方IP或点好友发起"
        if self.game_over:
            return {"win": "你赢了 🎉", "lose": "你输了", "draw": "和棋"}.get(
                self.result, "对局结束")
        if xq is None or self.xgame is None:
            return "中国象棋"
        side = self.xgame.turn
        sl = "红" if side == xq.RED else "黑"
        ml = "红" if self.my_stone == xq.RED else "黑"
        if side == self.my_stone:
            return f"轮到你({self.cfg['name']}·{ml})走子" + (" 将军!" if self.x_check else "")
        return f"等对方走子… ({sl})" + (" 将军!" if self.x_check else "")

    def render_xboard(self):
        if xq is None:
            self.canvas.create_text(self._xbm().size[0] / 2, 60,
                                    text="象棋引擎缺失: 请把 xiangqi.py 放回程序目录",
                                    fill="#ffd0d0", font=("Microsoft YaHei", 10))
            return
        if self.xgame is None:
            self.xgame = xq.Xiangqi()
        bm = self._xbm()
        margin, cell, topbar, bw, bh = bm.margin, bm.cell, bm.topbar, bm.bw, bm.bh
        w, h = bm.size
        oy = topbar
        board_bg, line_c, frame_c = self._board_colors()
        if frame_c:
            self.canvas.create_rectangle(0, 0, w, h, fill=frame_c, outline="")
        # 棋盘默认透明(摸鱼): 只画网格线/棋子, 桌面内容自然透上来。
        # 用户想要遮底时在设置页给「棋盘底色」选颜色即可。
        if board_bg:
            self.canvas.create_rectangle(0, oy, w, oy + bh,
                                         fill=board_bg, outline="")
        self.topbar(self.xq_status_text(), w, topbar)

        # 网格: 横线 10 条; 竖线两端贯通, 中间在楚河汉界处断开
        for y in range(XQ_ROWS):
            py = oy + margin + y * cell
            self.canvas.create_line(margin, py, w - margin, py, fill=line_c)
        for x in range(XQ_COLS):
            px = margin + x * cell
            if x in (0, XQ_COLS - 1):
                self.canvas.create_line(px, oy + margin, px,
                                        oy + margin + (XQ_ROWS - 1) * cell, fill=line_c)
            else:
                self.canvas.create_line(px, oy + margin, px,
                                        oy + margin + 4 * cell, fill=line_c)
                self.canvas.create_line(px, oy + margin + 5 * cell, px,
                                        oy + margin + (XQ_ROWS - 1) * cell, fill=line_c)
        # 九宫斜线
        for x0, y0, x1, y1 in ((3, 0, 5, 2), (5, 0, 3, 2),
                               (3, 7, 5, 9), (5, 7, 3, 9)):
            self.canvas.create_line(margin + x0 * cell, oy + margin + y0 * cell,
                                    margin + x1 * cell, oy + margin + y1 * cell,
                                    fill=line_c)
        # 楚河汉界: 楷体小字, 避免喧宾夺主
        fs = max(9, round(cell * 0.34))
        self.canvas.create_text(margin + 2 * cell, oy + margin + 4.5 * cell,
                                text="楚 河", fill=line_c,
                                font=("KaiTi", fs))
        self.canvas.create_text(margin + 6 * cell, oy + margin + 4.5 * cell,
                                text="汉 界", fill=line_c,
                                font=("KaiTi", fs))

        # 上一步的起止点标记
        if self.x_last:
            for (px0, py0) in self.x_last:
                px, py = margin + px0 * cell, oy + margin + py0 * cell
                d = max(2, round(3 * bm.s))
                self.canvas.create_oval(px - d, py - d, px + d, py + d,
                                        fill="#e04040", outline="")
        # 合法落点提示
        for tx, ty in self.xhints:
            px, py = margin + tx * cell, oy + margin + ty * cell
            d = max(3, round(cell * 0.12))
            self.canvas.create_oval(px - d, py - d, px + d, py + d,
                                    fill="#40a0e0", outline="")

        # 棋子: 楷体小字 + 象牙底 + 双线圆(像实体棋子, 字不撑满)
        r = max(8, round(cell * 0.44))
        fsz = max(9, round(cell * 0.42))
        inner = max(2, round(2.5 * bm.s))
        for y in range(XQ_ROWS):
            for x in range(XQ_COLS):
                p = self.xgame.piece_at(x, y)
                if not p:
                    continue
                px, py = margin + x * cell, oy + margin + y * cell
                red = p[0] == xq.RED
                edge = "#a83232" if red else "#333333"
                self.canvas.create_oval(px - r, py - r, px + r, py + r,
                                        fill="#f5ecd7", outline=edge,
                                        width=max(1, round(bm.s)))
                self.canvas.create_oval(px - r + inner, py - r + inner,
                                        px + r - inner, py + r - inner,
                                        outline=edge, width=1)
                self.canvas.create_text(
                    px, py, text=self.xgame.piece_label(x, y),
                    fill=("#b02020" if red else "#202020"),
                    font=("KaiTi", fsz))
        # 选中框
        if self.xsel:
            px, py = margin + self.xsel[0] * cell, oy + margin + self.xsel[1] * cell
            d = r + max(2, round(3 * bm.s))
            self.canvas.create_oval(px - d, py - d, px + d, py + d,
                                    outline="#e0a020", width=2)
        # 被将军: 将/帅 位置画红圈
        if self.x_check and not self.game_over:
            ks = xq.king_square(self.xgame.board, self.xgame.turn)
            if ks:
                px, py = margin + ks[0] * cell, oy + margin + ks[1] * cell
                d = r + max(3, round(4 * bm.s))
                self.canvas.create_oval(px - d, py - d, px + d, py + d,
                                        outline="#ff3030", width=2)

        # 底栏三行(与五子棋同一套缩放/按钮助手)
        y0 = oy + bh
        s = bm.s
        if not self.playing:
            fx = 8
            friends = self.cfg["friends"][:4]
            if friends:
                for f in friends:
                    self.btn(fx, y0 + 4 * s, 76 * s, 24 * s, f["name"][:6],
                             (lambda fr: (lambda: self.pick_friend(fr)))(f),
                             fg=BLUE_FG, bg=BLUE_BG, fsize=max(7, round(8 * s)))
                    fx += 80 * s
            else:
                self.label(10, y0 + 16 * s, "提示: 设置-好友里添加对手IP, 可一键约战",
                           fsize=max(7, round(8 * s)))
            self.place_entry(self._active_entry(), 8, y0 + 32 * s, 164 * s, 26 * s)
            self.btn(176 * s, y0 + 32 * s, 80 * s, 26 * s, "发起对局",
                     self.invite, fg=GREEN_FG, bg=GREEN_BG,
                     fsize=max(7, round(9 * s)))
            self.btn(260 * s, y0 + 32 * s, 72 * s, 26 * s, "单机试玩",
                     self.start_solo_xq, fg=BLUE_FG, bg=BLUE_BG,
                     fsize=max(7, round(8 * s)))
            self.btn(8, y0 + 60 * s, 60 * s, 24 * s, "返回",
                     self.back_to_pet, fsize=max(7, round(9 * s)))
            self.label(w - 8, y0 + 72 * s, f"本机 {local_ip()}:{self.port}",
                       fg=FG_DIM, fsize=max(7, round(8 * s)), anchor="e")
        elif self.game_over:
            txt = {"win": "你赢了! 🎉", "lose": "你输了 :(",
                   "draw": "和棋"}.get(self.result, "对局结束")
            if self.peer_resigned:
                txt = "你赢了! (对方认输)"
            elif self.resigned:
                txt = "你认输了"
            self.btn(8, y0 + 6 * s, 84 * s, 28 * s, "再来一局",
                     self.restart, fg=GREEN_FG, bg=GREEN_BG,
                     fsize=max(7, round(9 * s)))
            self.btn(96 * s, y0 + 6 * s, 78 * s, 28 * s, "返回桌宠",
                     self.back_to_pet, fsize=max(7, round(9 * s)))
            self.label(10, y0 + 50 * s, txt, fg=FG, fsize=max(8, round(9 * s)))
            self.label(w - 8, y0 + 50 * s, f"vs {self.peer_display()}",
                       fg=FG_DIM, fsize=max(7, round(8 * s)), anchor="e")
        else:
            self.btn(8, y0 + 6 * s, 66 * s, 28 * s, "认输",
                     self.resign, fg=RED_FG, bg=RED_BG,
                     fsize=max(7, round(9 * s)))
            self.btn(78 * s, y0 + 6 * s, 84 * s, 28 * s, "邀新一局",
                     self.request_new, fg=BLUE_FG, bg=BLUE_BG,
                     fsize=max(7, round(9 * s)))
            self.btn(166 * s, y0 + 6 * s, 78 * s, 28 * s,
                     "结束测试" if self.solo else "断开", self.disconnect,
                     fsize=max(7, round(9 * s)))
            me = self.cfg["name"]
            opp = self.peer_display()
            ml = "红" if self.my_stone == xq.RED else "黑"
            ol = "黑" if self.my_stone == xq.RED else "红"
            self.label(10, y0 + 48 * s,
                       f"我 {me}·{ml} ｜ 对方 {opp}·{ol}",
                       fsize=max(7, round(8 * s)))
            if self.new_req_pending:
                self.btn(8, y0 + 48 * s, 90 * s, 24 * s, "接受新局",
                         self.accept_new, fg=GREEN_FG, bg=GREEN_BG,
                         fsize=max(7, round(8 * s)))
                self.label(102 * s, y0 + 60 * s, "对方想开新局",
                           fsize=max(7, round(8 * s)))

    def on_click_xq(self, lx, ly):
        if not (self.playing and not self.game_over and xq and self.xgame):
            return
        if self.xgame.turn != self.my_stone:
            return
        bm = self._xbm()
        x = round((lx - bm.margin) / bm.cell)
        y = round((ly - bm.topbar - bm.margin) / bm.cell)
        if not (0 <= x < XQ_COLS and 0 <= y < XQ_ROWS):
            return
        if abs(lx - (bm.margin + x * bm.cell)) > bm.cell * 0.45:
            return
        if abs(ly - (bm.topbar + bm.margin + y * bm.cell)) > bm.cell * 0.45:
            return
        p = self.xgame.piece_at(x, y)
        if self.xsel is None:
            if p and p[0] == self.my_stone:
                self.xsel = (x, y)
                self.xhints = [to for a, to in
                               self.xgame.legal_moves(self.my_stone, (x, y))]
                self.render()
            return
        if (x, y) == self.xsel:
            self.xsel, self.xhints = None, []
            self.render()
            return
        if p and p[0] == self.my_stone:
            self.xsel = (x, y)
            self.xhints = [to for a, to in
                           self.xgame.legal_moves(self.my_stone, (x, y))]
            self.render()
            return
        if (x, y) not in self.xhints:      # xhints 存的是目标点列表, 不是着法
            self.xsel, self.xhints = None, []
            self.render()
            return
        move = (self.xsel, (x, y))
        self.send_msg({"t": "xmove", "f": list(move[0]), "to": list(move[1])})
        self._xq_apply(move)

    def _xq_apply(self, move):
        """走一步象棋(联机/单机共用); 返回是否成功。"""
        if not (xq and self.xgame and not self.xgame.game_over()):
            return False
        info = self.xgame.apply(move)
        if not info:
            return False
        self.x_last = move
        self.xsel, self.xhints = None, []
        self.x_check = self.xgame.in_check()
        result = None
        if info["winner"]:
            result = "win" if info["winner"] == self.my_stone else "lose"
        elif info["draw"]:
            result = "draw"
        if result:
            self._xq_finish(result)
        else:
            self.render()
        if self.solo and not self.game_over and self.xgame.turn != self.my_stone:
            self._xq_solo_after()
        return True

    def _xq_finish(self, result):
        self.game_over = True
        self.result = result
        self._pick_mood_anim(result)
        self._bp_anim_t = 0
        self._xq_record(result)
        self.render()

    def _xq_record(self, result):
        if self.solo:
            return
        rec = {"t": time.strftime("%m-%d %H:%M"), "g": "xiangqi",
               "opp": self.peer_display(), "addr": self.peer_addr or "-",
               "r": result}
        self.cfg["records"].append(rec)
        if len(self.cfg["records"]) > 200:
            self.cfg["records"] = self.cfg["records"][-200:]
        self.save_cfg()

    def _xq_reset_state(self):
        self.xsel, self.xhints = None, []
        self.x_last, self.x_check = None, False
        self.game_over = False
        self.result = None
        self.resigned = self.peer_resigned = False
        self.awaiting_new = self.new_req_pending = False
        self.win_cells = None

    def _xq_new_game(self):
        if xq is None:
            return
        self.xgame = xq.Xiangqi()
        self._xq_reset_state()

    def _xq_do_restart(self):
        if not self.playing:
            return
        if not self.solo:
            self.send_msg({"t": "xrestart"})
        self.my_stone = xq.other(self.my_stone)
        self._xq_new_game()
        self.render()
        if self.solo and self.xgame.turn != self.my_stone:
            self._xq_solo_after()

    def _xq_resign(self):
        if not (self.playing and not self.game_over):
            return
        if not self.solo:
            self.send_msg({"t": "xresign"})
        self.resigned = True
        self._xq_finish("lose")

    def _xq_request_new(self):
        if not (self.playing and not self.game_over):
            return
        if self.solo:
            self._xq_do_restart()
            return
        self.send_msg({"t": "xnew_req"})
        self.awaiting_new = True
        self.awaiting_new_until = time.time() + 10
        self.set_toast("已邀请开新局, 等对方接受…")

    def _xq_accept_new(self):
        if not self.new_req_pending:
            return
        self.new_req_pending = False
        self.send_msg({"t": "xnew_ok"})
        self._xq_do_restart()

    # ---------- 象棋单机试玩(内置 AI) ----------
    def _menu_goto_xq(self):
        if xq is None:
            self.set_toast("象棋引擎缺失: xiangqi.py")
            return
        self.close_menu()
        self.game = "xiangqi"
        if self.xgame is None:
            self.xgame = xq.Xiangqi()
        self.set_mode("xboard")
        self.set_toast("中国象棋 · 完整规则")

    def start_solo_xq(self):
        if xq is None:
            self.set_toast("象棋引擎缺失: xiangqi.py")
            return
        if self.playing:
            self.set_toast("当前对局还没结束")
            return
        self.close_menu()
        self.game = "xiangqi"
        self.xgame = xq.Xiangqi()
        self._xq_reset_state()
        self.solo = True
        self.playing = True
        self.connecting = False
        self.peer_name = "单机AI"
        self.peer_remark = ""
        self.peer_addr = "本机"
        self.my_stone = random.choice((xq.RED, xq.BLACK))
        self.set_mode("xboard")
        self.set_toast("象棋单机试玩: 你执%s(先手为红)"
                       % ("红" if self.my_stone == xq.RED else "黑"))
        if self.xgame.turn != self.my_stone:
            self._xq_solo_after()

    def _xq_solo_after(self):
        if (self.solo and self.game == "xiangqi" and self.playing
                and not self.game_over and self.xgame
                and self.xgame.turn != self.my_stone):
            self.root.after(random.randint(350, 800), self._xq_solo_move)

    def _xq_solo_move(self):
        if not (self.solo and self.game == "xiangqi" and self.playing
                and not self.game_over and self.xgame):
            return
        if self.xgame.turn == self.my_stone:
            return
        mv = xq.pick_move(self.xgame, self.xgame.turn, depth=2, time_limit=0.6)
        if mv:
            self._xq_apply(mv)

    # ---------- 浏览器设置(本地HTTP服务, 整页布局) ----------
    SETTINGS_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8">
<title>桌宠控制台</title><style>
*{box-sizing:border-box}
body{font-family:"Microsoft YaHei",sans-serif;background:#eef0f4;margin:0;color:#333}
aside{position:fixed;left:0;top:0;bottom:0;width:220px;background:#fff;box-shadow:2px 0 10px rgba(0,0,0,.05);padding:26px 14px;z-index:10}
aside h1{font-size:17px;margin:0 8px 24px;color:#222}
aside button{display:block;width:100%;text-align:left;padding:11px 14px;margin-bottom:6px;border:0;border-radius:10px;background:none;font-size:14px;color:#555;cursor:pointer}
aside button:hover{background:#f2f4f8}
aside button.active{background:#e8f0ff;color:#3d7dff;font-weight:bold}
main{margin-left:220px;padding:30px 40px;max-width:1080px}
h2{font-size:19px;margin:0 0 6px}
.sub{color:#98a0ab;font-size:13px;margin-bottom:20px}
.card{background:#fff;border-radius:16px;box-shadow:0 2px 10px rgba(0,0,0,.06);padding:22px;margin-bottom:20px}
section{display:none}
section.active{display:block}
input{padding:8px 12px;border:1px solid #dcdfe6;border-radius:9px;font-size:13.5px;outline:none}
input:focus{border-color:#3d7dff}
button.op{padding:8px 18px;border:0;border-radius:9px;background:#3d7dff;color:#fff;cursor:pointer;font-size:13.5px}
button.op:hover{background:#2f66d9}
button.op.del{background:#e5484d}
button.op.mini{padding:4px 12px;font-size:12.5px}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.keyrow{display:flex;align-items:center;gap:14px;padding:9px 2px;border-bottom:1px solid #eef0f4}
.keyrow:last-child{border-bottom:0}
.keyrow .lb{width:110px;font-size:14px;color:#444}
.keycap{min-width:74px;padding:6px 14px;border:1px solid #d7dce5;border-radius:8px;background:#f7f9fc;color:#2552a8;font-size:13px;cursor:pointer;font-weight:bold}
.keycap:hover{border-color:#3d7dff;background:#eef4ff}
.keycap.cap{background:#fff4e5;border-color:#e8a33d;color:#9a6100}
.skins{display:grid;grid-template-columns:repeat(auto-fill,minmax(108px,1fr));gap:14px}
.skinbox{text-align:center;cursor:pointer;padding:10px 6px;border-radius:12px;border:2px solid transparent;background:#f7f8fa;transition:border-color .12s}
.skinbox:hover{border-color:#b9d0ff}
.skinbox.sel{border-color:#3d7dff;background:#eef4ff}
.skinbox img{width:80px;height:104px;object-fit:contain}
.skinbox .nm{font-size:13px;margin-top:6px;color:#333}
.skinbox .cnt{font-size:11px;color:#98a0ab}
.acts{display:grid;grid-template-columns:repeat(auto-fill,minmax(96px,1fr));gap:12px;margin-top:16px}
.act{text-align:center;cursor:pointer;padding:8px 4px;border-radius:11px;background:#f7f8fa;border:2px solid transparent;transition:all .12s}
.act:hover{border-color:#3d7dff;background:#eef4ff;transform:translateY(-2px)}
.act img{width:64px;height:84px;object-fit:contain}
.act .nm{font-size:11.5px;color:#444;margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
table{width:100%;border-collapse:collapse;font-size:13.5px}
td{padding:7px;border-bottom:1px solid #eef0f4}
.win{color:#2a8a3a;font-weight:bold}.lose{color:#a83a3a;font-weight:bold}.draw{color:#888;font-weight:bold}
.muted{color:#98a0ab;font-size:13px}
#toast{position:fixed;bottom:26px;left:50%;transform:translateX(-50%);background:#333;color:#fff;padding:10px 22px;border-radius:99px;font-size:13.5px;opacity:0;transition:opacity .25s;pointer-events:none;z-index:99}
#toast.show{opacity:.92}
</style></head><body>
<aside>
<h1>🐾 桌宠控制台</h1>
<button class="active" data-sec="skin" onclick="showSec('skin',this)">🎭 形象与动作</button>
<button data-sec="pets" onclick="showSec('pets',this)">📦 角色包</button>
<button data-sec="board" onclick="showSec('board',this)">♟️ 棋盘设置</button>
<button data-sec="keys" onclick="showSec('keys',this)">🎮 游戏按键</button>
<button data-sec="name" onclick="showSec('name',this)">✏️ 昵称</button>
<button data-sec="friend" onclick="showSec('friend',this)">👥 好友 IP</button>
<button data-sec="rec" onclick="showSec('rec',this)">📊 战绩统计</button>
<button data-sec="about" onclick="showSec('about',this)">❓ 关于</button>
</aside>
<main>
<section id="sec-skin" class="active">
  <h2>形象与动作</h2>
  <div class="sub">点卡片切换形象; 选中视频形象后, 点下面的动作卡桌宠会立即表演</div>
  <div class="card">
    <h2 style="font-size:15px">桌宠大小</h2>
    <div class="row" style="margin-top:10px">
      <input type="range" id="pscale" min="0.5" max="2.5" step="0.05" style="flex:1;min-width:180px" oninput="document.getElementById('pval').textContent=Math.round(this.value*100)+'%'">
      <span id="pval" style="font-size:13px;width:52px;text-align:right"></span>
      <button class="op" onclick="saveAll()">应用</button>
    </div>
    <div class="muted" style="margin-top:6px">拖到想要的尺寸后点应用, 桌宠立即变大/变小</div>
  </div>
  <div class="card"><div class="skins" id="skins"></div></div>
  <div class="card" id="actcard" style="display:none">
    <h2 style="font-size:15px" id="acttitle"></h2>
    <div class="acts" id="acts"></div>
  </div>
</section>
<section id="sec-pets">
  <h2>角色包下载</h2>
  <div class="sub">精简安装包不带桌宠视频形象, 在这里按需下载(每个角色约 1.2~2GB, 需临时占用约 2 倍磁盘空间); 装完在「形象与动作」里切换<br>
  已在别处装过角色? 把那份安装目录里的 <b>pets\\anims</b> 文件夹整个拷到本程序目录同位置, 重启即可, 无需重复下载</div>
  <div class="card">
    <div id="petsbox"><div class="muted">加载中…</div></div>
    <div id="petsprog" style="display:none;margin-top:14px">
      <div class="muted" id="petsmsg"></div>
      <div style="background:#e8ebf2;border-radius:99px;height:14px;margin-top:8px;overflow:hidden">
        <div id="petsbar" style="background:#3d7dff;height:100%;width:0%;border-radius:99px;transition:width .3s"></div>
      </div>
    </div>
  </div>
</section>
<section id="sec-board">
  <h2>棋盘设置</h2>
  <div class="sub">棋盘外观独立于桌宠大小; 五子棋和之后的象棋共用这套参数<br>
  颜色留空 = 用默认配色; 窗口背景不填则保持透明抠图</div>
  <div class="card">
    <h2 style="font-size:15px">棋盘大小</h2>
    <div class="row" style="margin-top:10px">
      <input type="range" id="bscale" min="0.6" max="2.5" step="0.05" style="flex:1;min-width:180px" oninput="document.getElementById('bval').textContent=Math.round(this.value*100)+'%'">
      <span id="bval" style="font-size:13px;width:52px;text-align:right"></span>
    </div>
    <div class="muted" style="margin-top:6px">影响棋盘窗口、格子与棋子、底栏的整体大小; 桌宠在对局画面中央随棋盘等比缩放</div>
  </div>
  <div class="card">
    <h2 style="font-size:15px">颜色</h2>
    <div class="row" style="margin-top:10px;align-items:center;gap:12px;flex-wrap:wrap">
      <label style="font-size:14px">棋盘颜色 <input type="color" id="bbg" style="width:44px;height:30px;border:none;background:none;vertical-align:middle"></label>
      <label style="font-size:13px"><input type="checkbox" id="bbg_off"> 棋盘透明(默认)</label>
      <label style="font-size:14px">线条颜色 <input type="color" id="bline" style="width:44px;height:30px;border:none;background:none;vertical-align:middle"></label>
      <label style="font-size:14px">窗口背景 <input type="color" id="bframe" style="width:44px;height:30px;border:none;background:none;vertical-align:middle"></label>
      <label style="font-size:13px"><input type="checkbox" id="bframe_off"> 窗口背景透明(默认)</label>
    </div>
    <div class="muted" style="margin-top:8px">棋盘颜色=棋盘底板; 线条颜色=网格线; 窗口背景=整个棋盘窗口的底色</div>
    <div class="row" style="margin-top:12px">
      <button class="op" onclick="saveBoard()">应用棋盘设置</button>
      <button class="op" style="background:#9aa3b2" onclick="resetBoard()">恢复默认</button>
    </div>
  </div>
</section>
<section id="sec-keys">
  <h2>游戏按键</h2>
  <div class="sub">坦克大战 / 炸弹人共用这套按键; 点右边的键帽, 再按下你想用的键即可。支持字母、数字、方向键和空格</div>
  <div class="card">
    <div id="keyrows"></div>
    <div class="row" style="margin-top:16px">
      <button class="op" onclick="resetKeys()">恢复默认</button>
      <span class="muted">默认: WASD / 方向键移动, 空格开炮 / 放弹</span>
    </div>
  </div>
</section>
<section id="sec-name">
  <h2>昵称</h2>
  <div class="sub">桌宠身上不显示名字; 昵称用于对弈时向对方标识自己</div>
  <div class="card"><div class="row"><input id="name" style="width:260px"> <button class="op" onclick="saveAll()">保存</button></div></div>
</section>
<section id="sec-friend">
  <h2>好友 IP</h2>
  <div class="sub">添加常一起玩的对手, 桌宠右键菜单里点名字直接约战</div>
  <div class="card"><table id="ftab"></table>
  <div class="row" style="margin-top:14px">备注 <input id="fname" style="width:110px" placeholder="如:小明">
  地址 <input id="faddr" style="width:170px" placeholder="IP:端口">
  <button class="op" onclick="addFriend()">添加</button></div></div>
</section>
<section id="sec-rec">
  <h2>战绩统计</h2>
  <div class="sub">保存在程序目录 config.json, 上限 200 条; 单机试玩不计入</div>
  <div class="card">
    <div class="row">
      <div id="stats" style="font-size:14px"></div>
      <select id="oppfilter" onchange="recFilter=this.value;renderRecs()"
              style="margin-left:auto;padding:6px 10px;border-radius:8px;border:1px solid #dcdfe6;font-size:13px;background:#fff"></select>
    </div>
    <table id="byopp"></table>
    <div style="font-size:14px;font-weight:bold;margin:16px 0 6px">对局明细</div><table id="rtab"></table>
    <div class="row" style="margin-top:16px"><button class="op del" onclick="clearRec()">清空全部记录</button></div>
  </div>
</section>
<section id="sec-about">
  <h2>关于</h2>
  <div class="card"><div class="muted">
    五子棋桌宠 · 双人对战版<br>
    当前版本：<b id="appver" style="color:#3d7dff"></b><br><br>
    · 左键按住桌宠可拖到桌面任意位置, 位置自动记住<br>
    · 右键桌宠弹出菜单: 五子棋 / 单机试玩 / 动作 / 设置 / 隐藏<br>
    · 「单机试玩」= 内置 AI 的测试模式, 不联网不计战绩, 用来验证五子棋功能<br>
    · 「动作」面板可随时让角色表演指定动作<br>
    · 滚轮调节透明度 0%~100%, Ctrl+Q 全局隐藏/呼出<br>
    · 视频形象资源来自大肥鱼桌宠动作包 (CC BY-NC-SA 4.0, 立绘 lokicorvus/crosspet, 仅限个人非商业使用)
  </div></div>
</section>
</main>
<div id="toast"></div>
<script>
let C = null, curSkin = -1;
function showSec(id, btn){
  document.querySelectorAll('section').forEach(s=>s.classList.remove('active'));
  document.getElementById('sec-'+id).classList.add('active');
  document.querySelectorAll('aside button').forEach(b=>b.classList.remove('active'));
  btn.classList.add('active');
  if(id==='pets') loadPets();
}
let toastTimer = null;
function toast(t){ const el=document.getElementById('toast'); el.textContent=t; el.classList.add('show');
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>el.classList.remove('show'),2200); }
async function load(){
  C = await (await fetch('/api/config')).json();
  document.getElementById('appver').textContent = C.version || '开发版';
  document.getElementById('name').value = C.name;
  const sk = document.getElementById('skins'); sk.innerHTML='';
  C.skins.forEach((s,i)=>{
    const d=document.createElement('div'); d.className='skinbox'+(i===C.skin?' sel':'');
    if(s.thumb){ const im=new Image(); im.src='/petimg/'+encodeURI(s.thumb); d.appendChild(im); }
    else if(s.file){ const im=new Image(); im.src='/pets/'+s.file; d.appendChild(im); }
    const n=document.createElement('div'); n.className='nm'; n.textContent=s.name; d.appendChild(n);
    if(s.anims){ const c=document.createElement('div'); c.className='cnt'; c.textContent=s.anims.length+' 个动作'; d.appendChild(c); }
    d.onclick=()=>{ C.skin=i; saveAll(); };
    sk.appendChild(d);
  });
  renderActs();
  const ft=document.getElementById('ftab'); ft.innerHTML='';
  C.friends.forEach((f,i)=>{
    const tr=document.createElement('tr');
    tr.innerHTML='<td>'+f.name+'</td><td>'+f.addr+'</td><td style="text-align:right"><button class="op del mini" onclick="delFriend('+i+')">删除</button></td>';
    ft.appendChild(tr);
  });
  if(!C.friends.length) ft.innerHTML='<tr><td class="muted">还没有好友, 在下方添加后可在右键菜单一键约战</td></tr>';
  document.getElementById('pscale').value = C.pet_scale || 1;
  document.getElementById('pval').textContent = Math.round((C.pet_scale||1)*100)+'%';
  fillBoardUI();
  renderKeys();
  const sel = document.getElementById('oppfilter');
  const opps = [...new Set(C.records.map(r=>r.opp))];
  sel.innerHTML = '<option value="__all__">全部对手</option>' +
    opps.map(o=>`<option value="${o}">${o}</option>`).join('');
  sel.value = (recFilter!=='__all__' && opps.includes(recFilter)) ? recFilter : '__all__';
  recFilter = sel.value;
  renderRecs();
}
let recFilter = '__all__';
function previewFallback(el){
  el.outerHTML = '<div style="width:76px;height:76px;background:#f6f7fb;border-radius:10px;flex:none;display:flex;align-items:center;justify-content:center;font-size:30px">🐾</div>';
}
function renderRecs(){
  const list = recFilter==='__all__' ? C.records : C.records.filter(r=>r.opp===recFilter);
  const st=document.getElementById('stats');
  const cnt={win:0,lose:0,draw:0}; const by={};
  list.forEach(r=>{ cnt[r.r]++; const d=by[r.opp]=by[r.opp]||{win:0,lose:0,draw:0,addr:r.addr}; d[r.r]++; });
  st.textContent = recFilter==='__all__'
    ? `共 ${list.length} 局：${cnt.win} 胜 / ${cnt.lose} 负 / ${cnt.draw} 和`
    : `vs ${recFilter}：共 ${list.length} 局，${cnt.win} 胜 / ${cnt.lose} 负 / ${cnt.draw} 和`;
  const bo=document.getElementById('byopp'); bo.innerHTML='';
  Object.keys(by).forEach(k=>{
    const d=by[k];
    bo.innerHTML += `<tr><td>${k}<span class="muted" style="margin-left:6px">(${d.addr||'-'})</span></td><td>${d.win+d.lose+d.draw}局</td><td>${d.win}胜 ${d.lose}负 ${d.draw}和</td></tr>`;
  });
  if(!Object.keys(by).length) bo.innerHTML='<tr><td class="muted">暂无对局数据</td></tr>';
  const rt=document.getElementById('rtab'); rt.innerHTML='';
  list.slice(-15).reverse().forEach(r=>{
    const cls = r.r==='win'?'win':(r.r==='lose'?'lose':'draw');
    const mark = r.r==='win'?'胜':(r.r==='lose'?'负':'和');
    rt.innerHTML += `<tr><td>${r.t}</td><td>vs ${r.opp}<span class="muted" style="margin-left:6px">(${r.addr||'-'})</span></td><td class="${cls}">${mark}</td></tr>`;
  });
  if(!list.length) rt.innerHTML='<tr><td class="muted">还没有对局记录, 快去邀请好友切磋吧</td></tr>';
}
function renderActs(){
  const card=document.getElementById('actcard'), box=document.getElementById('acts');
  const s = C.skins[C.skin];
  if(!s || !s.anims){ card.style.display='none'; return; }
  card.style.display='block';
  document.getElementById('acttitle').textContent = '🎭 ' + s.name + ' 的动作 (点击触发)';
  box.innerHTML='';
  s.anims.forEach(a=>{
    const d=document.createElement('div'); d.className='act';
    const im=new Image(); im.src='/petimg/'+encodeURI(s.animbase+'/'+a+'/preview.png'); im.loading='lazy';
    d.appendChild(im);
    const n=document.createElement('div'); n.className='nm'; n.textContent=a; d.appendChild(n);
    d.onclick=()=>triggerAnim(a);
    box.appendChild(d);
  });
}
async function triggerAnim(a){
  const res = await fetch('/api/trigger',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({anim:a})});
  const j = await res.json();
  if(j.ok) toast('🎭 桌宠正在表演: ' + a); else toast('触发失败');
}
async function saveAll(){
  C.name = document.getElementById('name').value.trim() || C.name;
  const ps = parseFloat(document.getElementById('pscale').value);
  if(!isNaN(ps)) C.pet_scale = ps;
  const res = await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:C.name,skin:C.skin,friends:C.friends,pet_scale:C.pet_scale})});
  const j = await res.json(); if(j.ok){ toast('已保存, 桌宠自动生效'); await load(); }
}
let capturing = '';
const KEY_DEFAULTS = {up:'w',down:'s',left:'a',right:'d',fire:'space'};
const KEY_NAMES = {up:'向上',down:'向下',left:'向左',right:'向右',fire:'开炮 / 放弹'};
function keyLabel(k){
  if(k==='space') return '空格';
  if(k==='Up') return '↑'; if(k==='Down') return '↓';
  if(k==='Left') return '←'; if(k==='Right') return '→';
  if(k==='Return') return '回车';
  return k && k.length===1 ? k.toUpperCase() : k;
}
function renderKeys(){
  const box=document.getElementById('keyrows'); if(!box||!C)return;
  const ks=Object.assign({},KEY_DEFAULTS,C.arena_keys||{});
  box.innerHTML='';
  for(const name of ['up','left','down','right','fire']){
    const row=document.createElement('div'); row.className='keyrow';
    row.innerHTML='<span class="lb">'+KEY_NAMES[name]+'</span>';
    const b=document.createElement('button'); b.className='keycap';
    b.textContent=keyLabel(ks[name]);
    b.onclick=()=>captureKey(name,b);
    row.appendChild(b); box.appendChild(row);
  }
}
function normKey(e){
  const k=e.key;
  if(k===' ') return 'space';
  if(/^[a-zA-Z0-9]$/.test(k)) return k.toLowerCase();
  const map={ArrowUp:'Up',ArrowDown:'Down',ArrowLeft:'Left',ArrowRight:'Right',
             Enter:'Return',Shift:'Shift_L',Control:'Control_L',Alt:'Alt_L'};
  if(map[k]) return map[k];
  const punct={',':'comma','.':'period','/':'slash',';':'semicolon',"'":'apostrophe',
               '[':'bracketleft',']':'bracketright','-':'minus','=':'equal','\\\\':'backslash'};
  return punct[k]||'';
}
function captureKey(name,btn){
  if(capturing)return;
  capturing=name; btn.classList.add('cap'); btn.textContent='按下按键…';
  const done=async e=>{
    if(!capturing)return;
    e.preventDefault(); document.removeEventListener('keydown',done,true);
    const action=capturing; capturing='';
    if(e.key==='Escape'){renderKeys();return;}
    const k=normKey(e); if(!k){toast('这个键不能用, 换一个试试');renderKeys();return;}
    const old=Object.assign({},KEY_DEFAULTS,C.arena_keys||{});
    const conflict=Object.keys(old).find(n=>n!==action&&old[n]===k);
    if(conflict) old[conflict]=old[action];   // 冲突就交换, 不出现两个动作同键
    old[action]=k; C.arena_keys=old;
    await saveKeys();
  };
  document.addEventListener('keydown',done,true);
}
async function saveKeys(){
  const body={name:C.name,skin:C.skin,friends:C.friends,pet_scale:C.pet_scale,
              board_scale:C.board_scale,board_bg:C.board_bg,board_line:C.board_line,
              board_frame:C.board_frame,arena_keys:C.arena_keys};
  const res=await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const j=await res.json(); if(j.ok){toast('按键已保存, 下局生效');await load();}
  else toast('保存失败');
}
async function resetKeys(){ C.arena_keys=Object.assign({},KEY_DEFAULTS); await saveKeys(); }
function fillBoardUI(){
  document.getElementById('bscale').value = C.board_scale || 0.8;
  document.getElementById('bval').textContent = Math.round((C.board_scale||1)*100)+'%';
  const hasBg = !!C.board_bg;
  document.getElementById('bbg').value = hasBg ? C.board_bg : '#f7f3ea';
  document.getElementById('bbg_off').checked = !hasBg;
  document.getElementById('bline').value = C.board_line || '#8f8f8f';
  const hasFrame = !!C.board_frame;
  document.getElementById('bframe').value = hasFrame ? C.board_frame : '#ffffff';
  document.getElementById('bframe_off').checked = !hasFrame;
}
async function saveBoard(){
  C.board_scale = parseFloat(document.getElementById('bscale').value);
  C.board_bg = document.getElementById('bbg_off').checked ? '' : document.getElementById('bbg').value;
  C.board_line = document.getElementById('bline').value;
  C.board_frame = document.getElementById('bframe_off').checked ? '' : document.getElementById('bframe').value;
  const res = await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:C.name,skin:C.skin,friends:C.friends,pet_scale:C.pet_scale,board_scale:C.board_scale,board_bg:C.board_bg,board_line:C.board_line,board_frame:C.board_frame})});
  const j = await res.json(); if(j.ok){ toast('已保存, 下次进棋盘生效'); await load(); }
}
async function resetBoard(){
  document.getElementById('bscale').value = 0.8;
  document.getElementById('bval').textContent = '80%';
  document.getElementById('bbg_off').checked = true;
  document.getElementById('bline').value = '#8f8f8f';
  document.getElementById('bframe').value = '#ffffff';
  document.getElementById('bframe_off').checked = true;
  await saveBoard();
}
async function addFriend(){
  const nm=document.getElementById('fname').value.trim(), ad=document.getElementById('faddr').value.trim();
  if(!nm||!ad){alert('请填写备注和地址');return;}
  C.friends.push({name:nm,addr:ad});
  document.getElementById('fname').value=''; document.getElementById('faddr').value='';
  await saveAll();
}
async function delFriend(i){ C.friends.splice(i,1); await saveAll(); }
async function clearRec(){ if(!confirm('确定清空全部对局记录?'))return;
  await fetch('/api/clear_records',{method:'POST'}); await load(); }
let petsTimer = null;
async function loadPets(){
  const box = document.getElementById('petsbox');
  try{
    const j = await (await fetch('/api/pets_catalog')).json();
    if(!j.ok){ box.innerHTML = '<div class="muted">'+(j.error||'下载源未配置')+' <a href="#" onclick="loadPets();return false">重试</a></div>'; return; }
    // 下载进行中时也照常渲染列表(按钮禁用), 绝不让页面停在"加载中…"白等
    box.innerHTML = '';
    if(!j.roles.length){ box.innerHTML = '<div class="muted">下载源里还没有角色包</div>'; }
    j.roles.forEach(r=>{
      const d=document.createElement('div');
      d.style.cssText='display:flex;align-items:center;gap:14px;padding:10px;border:1px solid #eef0f4;border-radius:12px;margin-bottom:10px';
      const img = r.preview
        ? '<img src="'+(r.preview.startsWith('/')?r.preview:encodeURI(r.preview))+'" onerror="previewFallback(this)" style="width:76px;height:76px;object-fit:contain;background:#f6f7fb;border-radius:10px;flex:none">'
        : '<div style="width:76px;height:76px;background:#f6f7fb;border-radius:10px;flex:none;display:flex;align-items:center;justify-content:center;font-size:30px">🐾</div>';
      d.innerHTML = img
        + '<div style="flex:1;min-width:0"><b style="font-size:15px">'+r.name+'</b><div class="muted" style="margin-top:3px">'+r.dir+' · '+r.mb+' MB'+(r.installed?' · 已安装 ✓':'')+'</div></div>'
        + (r.installed
           ? '<button class="op mini" disabled style="background:#9bb8e8">已安装</button>'
           : '<button class="op" '+(j.busy?'disabled style="opacity:.5"':'onclick="dlRole(&quot;'+r.dir+'&quot;)"')+'>下载安装</button>');
      box.appendChild(d);
    });
    if(j.busy){ document.getElementById('petsprog').style.display='block'; pollPets(); }
  }catch(e){ box.innerHTML = '<div class="muted">加载失败 <a href="#" onclick="loadPets();return false">重试</a></div>'; }
}
async function dlRole(dir){
  const j = await (await fetch('/api/pets_download',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({dir:dir})})).json();
  if(!j.ok){ toast(j.error||'无法开始下载'); return; }
  document.getElementById('petsprog').style.display='block';
  pollPets();
}
async function cancelPets(){
  await fetch('/api/pets_cancel',{method:'POST'});
  clearTimeout(petsTimer);
  document.getElementById('petsmsg').textContent='正在取消…';
}
async function pollPets(){
  clearTimeout(petsTimer);
  const j = await (await fetch('/api/pets_status')).json();
  const prog = document.getElementById('petsprog');
  prog.style.display='block';
  document.getElementById('petsmsg').innerHTML = (j.msg||'')
    + ' <a href="#" onclick="cancelPets();return false" style="color:#e5484d;margin-left:10px">取消下载</a>';
  document.getElementById('petsbar').style.width = (j.total? Math.round(j.got/j.total*100):0)+'%';
  if(j.phase==='done'){
    prog.style.display='none';
    toast('角色包已安装, 桌宠换新形象啦'); await load(); await loadPets(); return;
  }
  if(j.phase==='error'){
    if((j.msg||'').startsWith('已取消')){ toast('已取消下载'); }
    else toast('下载失败: '+(j.msg||''));
    prog.style.display='none'; await loadPets(); return;
  }
  if(j.phase!=='idle') petsTimer = setTimeout(pollPets, 800);
}
load();
</script></body></html>"""

    def _right_press(self, e):
        """右键: 桌宠待机时在旁边弹出卡片菜单, 其他模式作为拖动"""
        self._touch()
        if self.mode == "pet":
            self.toggle_menu()
        else:
            self._drag_begin(e)

    # ---------- 侧边卡片菜单(挂桌宠旁边, 桌宠保持可见) ----------
    # 风格参照"大肥鱼桌宠"设置弹窗: 白圆角卡片 + emoji条目 + › + 蓝色胶囊按钮
    MENU_BG = "#ffffff"
    MENU_ROW = "#f7f8fa"
    MENU_ROW_HOVER = "#eef0f4"
    MENU_BORDER = "#e5e7eb"
    MENU_BLUE = "#3d7dff"
    MENU_BLUE_HOVER = "#2f66d9"
    MENU_RED = "#e5484d"

    def toggle_menu(self):
        if self.menu_win is not None:
            self.close_menu()
        else:
            self.open_menu()

    def close_menu(self):
        self._close_anim_picker()
        if self.menu_win is not None:
            try:
                self.menu_win.destroy()
            except Exception:
                pass
            self.menu_win = None
        self.menu_canvas = None
        self.menu_expanded = False

    def open_menu(self):
        if self.menu_win is not None:
            return
        mw = tk.Toplevel(self.root)
        self.menu_win = mw
        mw.overrideredirect(True)
        mw.attributes("-topmost", True)
        mw.withdraw()      # 先不映射, 画完再显示, 避免默认位置的闪现
        if getattr(self, "_test_mode", False):
            mw.attributes("-alpha", 0.0)   # 铁律: 测试实例任何窗口都不上屏
        mw.configure(bg=self.MENU_BG)
        mw.bind("<Motion>", lambda e: self._touch())
        mw.bind("<Escape>", lambda e: self.close_menu())

        cv = tk.Canvas(mw, width=236, height=400, bg=self.MENU_BG,
                       highlightthickness=0, bd=0)
        cv.pack()
        self.menu_canvas = cv
        self._draw_menu()

    def _menu_toggle_games(self):
        """右键卡片里的「游戏中心」: 在同一张卡片内展开/收起游戏列表。"""
        if self.menu_win is None:
            return
        self.menu_expanded = not self.menu_expanded
        self._draw_menu()

    def _draw_menu(self):
        """整张右键卡片重画(游戏中心展开时也走这里), height 按内容自适应。"""
        cv = self.menu_canvas
        mw = self.menu_win
        if cv is None or mw is None:
            return
        cv.delete("all")

        W, PAD = 236, 12
        friends = self.cfg["friends"]
        px, py = self._pos
        x = px + SIZE_PET[0] + 6
        if x + W > mw.winfo_screenwidth():
            x = max(0, px - W - 6)

        def rr(x1, y1, x2, y2, r, fill, tags=()):
            """圆角矩形: 两块矩形 + 四个饼形角"""
            cv.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill,
                                outline=fill, tags=tags)
            cv.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill,
                                outline=fill, tags=tags)
            for bx, by, st in ((x1, y1, 90), (x2 - 2 * r, y1, 0),
                               (x2 - 2 * r, y2 - 2 * r, 270),
                               (x1, y2 - 2 * r, 180)):
                cv.create_arc(bx, by, bx + 2 * r, by + 2 * r, start=st,
                              extent=90, style=tk.PIESLICE, fill=fill,
                              outline=fill, tags=tags)

        def _fire(cmd):
            # canvas tag 回调里同步重绘/销毁窗口会让 Tk 事件派发死锁,
            # 一律延迟到下一个事件循环, 当前事件先派发完再执行。
            self.root.after(0, cmd)

        def item(y, h, icon, txt, cmd, fg="#333333", bg=None, radius=10,
                 arrow="›"):
            """一条 emoji + 文字 + 箭头的圆角条目, 悬停变色"""
            bg = bg or self.MENU_ROW
            stag = f"s{y}"
            ttag = f"t{y}"
            rr(PAD, y, W - PAD, y + h, radius, bg, stag)
            cv.create_text(PAD + 13, y + h / 2, text=icon,
                           font=("Segoe UI Emoji", 11), anchor="w",
                           tags=ttag, fill=fg)
            cv.create_text(PAD + 40, y + h / 2, text=txt,
                           font=("Microsoft YaHei", 10), anchor="w",
                           tags=ttag, fill=fg)
            cv.create_text(W - PAD - 14, y + h / 2, text=arrow,
                           fill="#b8bcc6", font=("Microsoft YaHei", 11),
                           tags=ttag)
            cv.tag_bind(stag, "<Button-1>",
                        lambda e: (self._touch(), _fire(cmd)))
            cv.tag_bind(stag, "<Enter>",
                        lambda e: cv.itemconfig(stag, fill=self.MENU_ROW_HOVER))
            cv.tag_bind(stag, "<Leave>",
                        lambda e: cv.itemconfig(stag, fill=bg))
            # 文字/箭头是最上层命中项, 必须同样绑定, 否则点文字无反应
            cv.tag_bind(ttag, "<Button-1>",
                        lambda e: (self._touch(), _fire(cmd)))
            cv.tag_bind(ttag, "<Enter>",
                        lambda e: cv.itemconfig(stag, fill=self.MENU_ROW_HOVER))
            cv.tag_bind(ttag, "<Leave>",
                        lambda e: cv.itemconfig(stag, fill=bg))

        # 卡片圆角描边(底层灰 + 上层白, 形成 1px 圆角边框)
        rr(0, 0, W, 400, 16, self.MENU_BORDER, "card")
        rr(1, 1, W - 1, 398, 15, self.MENU_BG, "card")

        # 标题: 昵称 + 右上角 ✕
        cv.create_text(PAD + 4, 18, text=f"👋 {self.cfg['name']}",
                       font=("Microsoft YaHei", 12, "bold"), anchor="w",
                       fill="#333333")
        xc = cv.create_text(W - PAD - 2, 18, text="✕", fill="#b0b4bf",
                            font=("Microsoft YaHei", 11))
        cv.tag_bind(xc, "<Button-1>", lambda e: self.close_menu())

        # 主功能条目(当前是视频桌宠时加"动作"面板入口)
        y = 40
        skin = self.skins[self.cfg["skin"] % len(self.skins)]
        rows = [
            ("🎲", "游戏中心", self._menu_toggle_games),
            ("⚙️", "设置", self.open_settings),
            ("🙈", "隐藏", self.hide),
        ]
        if tnk is None or bmb is None or xq is None:
            # 游戏模块不全时退回老入口, 不让用户没游戏可玩
            rows[:0] = [("♟️", "五子棋", lambda: self._menu_goto_board()),
                        ("🀄", "中国象棋", lambda: self._menu_goto_xq()),
                        ("🎮", "单机试玩", self.start_solo)]
        if skin.get("pack"):
            rows.insert(1, ("🎭", "动作", self._open_anim_picker))
        # 首行固定是「游戏中心」, 展开区紧跟它下面(手风琴子项), 其余项顺延
        icon, txt, cmd = rows[0]
        arrow = "⌄" if (txt == "游戏中心" and self.menu_expanded) else "›"
        item(y, 36, icon, txt, cmd, arrow=arrow)
        y += 44

        # 就地展开: 紧贴游戏中心下方, 不额外写「选择游戏」标题
        if self.menu_expanded and tnk is not None and bmb is not None and xq is not None:
            for icon, name, key in (("♟️", "五子棋", "gomoku"),
                                    ("🀄", "中国象棋", "xiangqi"),
                                    ("🎯", "坦克大战", "tank"),
                                    ("💣", "炸弹人", "bomber")):
                rh, bw, bh = 34, 48, 20
                stag = f"gs{y}"
                rr(PAD, y, W - PAD, y + rh, 8, self.MENU_ROW, stag)
                gtag = f"gt{y}"
                cv.create_text(PAD + 10, y + rh / 2, text=f"{icon} {name}",
                               anchor="w", fill="#333333",
                               font=("Microsoft YaHei", 9, "bold"),
                               tags=gtag)
                # 名字是最上层命中项: 点名字等同点「联机」
                cv.tag_bind(gtag, "<Button-1>",
                            lambda e, k=key: (self._touch(),
                                              _fire(lambda: self._menu_start_game(k, False))))
                cv.tag_bind(gtag, "<Enter>",
                            lambda e, t=stag: cv.itemconfig(t, fill=self.MENU_ROW_HOVER))
                cv.tag_bind(gtag, "<Leave>",
                            lambda e, t=stag: cv.itemconfig(t, fill=self.MENU_ROW))
                cv.tag_bind(stag, "<Enter>",
                            lambda e, t=stag: cv.itemconfig(t, fill=self.MENU_ROW_HOVER))
                cv.tag_bind(stag, "<Leave>",
                            lambda e, t=stag: cv.itemconfig(t, fill=self.MENU_ROW))
                for bx, label, color, hover, solo in (
                        (W - PAD - 6 - bw * 2 - 5, "联机", "#4a6a42", "#3b5535", False),
                        (W - PAD - 6 - bw, "单机AI", self.MENU_BLUE,
                         self.MENU_BLUE_HOVER, True)):
                    by = y + (rh - bh) / 2
                    btag, ttag = f"gb{y}_{bx}", f"gbt{y}_{bx}"
                    rr(bx, by, bx + bw, by + bh, bh // 2, color, btag)
                    cv.create_text(bx + bw / 2, by + bh / 2, text=label,
                                   fill="#ffffff", font=("Microsoft YaHei", 8),
                                   tags=ttag)
                    cmd = (lambda k: (lambda: self._menu_start_game(k, solo)))(key)
                    for tg in (btag, ttag):
                        cv.tag_bind(tg, "<Button-1>",
                                    lambda e, c=cmd: (self._touch(), _fire(c)))
                        cv.tag_bind(tg, "<Enter>",
                                    lambda e, t=btag, h=hover: cv.itemconfig(t, fill=h))
                        cv.tag_bind(tg, "<Leave>",
                                    lambda e, t=btag, c=color: cv.itemconfig(t, fill=c))
                y += rh + 6
            y += 2

        # 动作/设置/隐藏 等其余项顺延到游戏列表下面
        for icon, txt, cmd in rows[1:]:
            item(y, 36, icon, txt, cmd)
            y += 44

        # 好友分组
        cv.create_text(PAD + 4, y + 8, text=f"👥 好友 ({len(friends)})",
                       font=("Microsoft YaHei", 9), anchor="w", fill="#9aa0ab")
        y += 24
        if friends:
            for f in friends[:8]:
                item(y, 30, "🤝", f"切磋 · {f['name']}",
                     lambda fr=f: self._menu_invite(fr), radius=9)
                y += 36
        else:
            cv.create_text(PAD + 8, y + 14,
                           text="浏览器设置里添加好友后,\n点名字直接约战",
                           font=("Microsoft YaHei", 9), anchor="w",
                           fill="#b0b4bf", justify="left")
            y += 40
        y += 4

        # 退出程序(红字条目, 无 ›)
        item(y, 34, "🚪", "退出程序", self.quit_app, fg=self.MENU_RED)
        y += 42

        # 右下角蓝色胶囊 关闭 按钮
        bw, bh = 72, 30
        btag = f"btn{y}"
        btxt = f"btnt{y}"
        rr(W - PAD - bw, y, W - PAD, y + bh, bh // 2, self.MENU_BLUE, btag)
        cv.create_text(W - PAD - bw / 2, y + bh / 2, text="关闭",
                       font=("Microsoft YaHei", 10), fill="#ffffff",
                       tags=btxt)
        cv.tag_bind(btag, "<Button-1>", lambda e: self.close_menu())
        cv.tag_bind(btxt, "<Button-1>", lambda e: self.close_menu())
        cv.tag_bind(btag, "<Enter>",
                    lambda e: cv.itemconfig(btag, fill=self.MENU_BLUE_HOVER))
        cv.tag_bind(btag, "<Leave>",
                    lambda e: cv.itemconfig(btag, fill=self.MENU_BLUE))
        cv.tag_bind(btxt, "<Enter>",
                    lambda e: cv.itemconfig(btag, fill=self.MENU_BLUE_HOVER))
        cv.tag_bind(btxt, "<Leave>",
                    lambda e: cv.itemconfig(btag, fill=self.MENU_BLUE))

        # 高度按实际内容计算, 避免底部被截断
        H = y + bh + 12
        cv.configure(height=H)
        cv.delete("card")
        rr(0, 0, W, H, 16, self.MENU_BORDER, "card")
        rr(1, 1, W - 1, H - 1, 15, self.MENU_BG, "card")
        cv.tag_lower("card")
        if getattr(self, "_test_mode", False):
            mw.geometry(f"{W}x{H}-32000-32000")   # 测试实例绝不落屏内
        else:
            # 双向夹紧屏幕, 防止靠边时菜单超出桌面显示不全
            x = min(max(x, 0), max(0, mw.winfo_screenwidth() - W - 8))
            py = min(max(py, 0), max(0, mw.winfo_screenheight() - H - 8))
            mw.geometry(f"{W}x{H}+{x}+{py}")
            mw.deiconify()

    def _menu_start_game(self, tab, solo=False):
        """菜单内联游戏入口: 关菜单 -> 起联机/单机, 不再另开游戏中心窗口。"""
        if self.playing and self.mode != "pet":
            self.set_toast("当前对局还没结束")
            self.close_menu()
            return
        self.close_menu()
        if self.panel_open:
            self.close_game_panel()
        if self.playing:
            # 桌宠态残留的旧单机对局状态, 换新游戏中直接清掉
            self._net_reset_quiet()
        if tab == "gomoku":
            if solo:
                self.start_solo()
            else:
                self._menu_goto_board()
        elif tab == "xiangqi":
            if solo:
                self.start_solo_xq()
            else:
                self._menu_goto_xq()
        else:
            self.game = self.arena_kind = tab
            if solo:
                self.start_solo_arena()
            else:
                self._menu_goto_arena(tab)

    def _menu_goto_board(self):
        self.close_menu()
        self.set_mode("board")

    # ---------- 单机试玩(游戏测试模式: 内置简单 AI, 无需联网) ----------
    def start_solo(self):
        if self.playing:
            self.set_toast("当前对局还没结束")
            return
        self.close_menu()
        self.solo = True
        self.playing = True
        self.connecting = False
        self.peer_name = "单机AI"
        self.peer_remark = ""
        self.peer_addr = "本机"
        self.board = [[0] * N for _ in range(N)]
        self.game_over = False
        self.result = None
        self.resigned = self.peer_resigned = False
        self.awaiting_new = False
        self.new_req_pending = False
        self.win_cells = None
        self.last_move = None
        self.my_stone = random.choice((BLACK, WHITE))
        self.turn = BLACK
        self.set_mode("board")
        self.set_toast("单机试玩: 你执%s"
                       % ("黑(先手)" if self.my_stone == BLACK else "白(AI先手)"))
        if self.turn != self.my_stone:
            self.root.after(600, self._solo_move)

    def _solo_after(self):
        """轮到 AI 时安排一手(延迟一点, 像在思考)"""
        if (self.solo and self.playing and not self.game_over
                and self.turn != self.my_stone):
            self.root.after(random.randint(400, 900), self._solo_move)

    def _solo_move(self):
        if not (self.solo and self.playing and not self.game_over):
            return
        if self.turn == self.my_stone:
            return
        x, y = self._solo_pick()
        self.apply_move(x, y, self.turn)

    def _line_cnt(self, x, y, dx, dy, stone):
        """假设 (x,y) 落 stone, 统计该方向连子数与两端开放数"""
        cnt, opens = 1, 0
        for sgn in (1, -1):
            i, j = x + dx * sgn, y + dy * sgn
            while 0 <= i < N and 0 <= j < N and self.board[j][i] == stone:
                cnt += 1
                i += dx * sgn
                j += dy * sgn
            if 0 <= i < N and 0 <= j < N and self.board[j][i] == 0:
                opens += 1
        return cnt, opens

    def _pt_score(self, x, y, stone):
        """在 (x,y) 落 stone 的进攻价值(简化棋型评分)"""
        total = 0
        for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
            cnt, opens = self._line_cnt(x, y, dx, dy, stone)
            if cnt >= 5:
                total += 1000000        # 连五
            elif cnt == 4:
                total += 50000 if opens == 2 else 8000      # 活四/冲四
            elif cnt == 3:
                total += 3000 if opens == 2 else 300        # 活三/眠三
            elif cnt == 2:
                total += 200 if opens == 2 else 30
            else:
                total += 5 * opens
        return total

    def _solo_pick(self):
        """AI 选点: 进攻分 + 0.9×防守权重, 取最高分"""
        cands = set()
        has = False
        for yy in range(N):
            for xx in range(N):
                if self.board[yy][xx]:
                    has = True
                    for dyy in (-2, -1, 0, 1, 2):
                        for dxx in (-2, -1, 0, 1, 2):
                            nx, ny = xx + dxx, yy + dyy
                            if 0 <= nx < N and 0 <= ny < N \
                                    and not self.board[ny][nx]:
                                cands.add((nx, ny))
        if not cands:
            return N // 2, N // 2
        other = 3 - self.turn
        order = list(cands)
        random.shuffle(order)           # 同分随机, AI 不走死板棋
        best, bs = order[0], -1.0
        for x, y in order:
            s = (self._pt_score(x, y, self.turn)
                 + 0.9 * self._pt_score(x, y, other))
            if s > bs:
                best, bs = (x, y), s
        return best

    def _menu_invite(self, f):
        """点好友直接发起切磋"""
        if self.playing or self.connecting:
            self.close_menu()
            self.set_toast("当前对局还没结束")
            return
        self.close_menu()
        self.set_mode("board")
        self.entry_ip.delete(0, "end")
        self.entry_ip.insert(0, f["addr"])
        self.peer_remark = f["name"]
        self.set_toast(f"正在邀请 {f['name']} 切磋…")
        self.invite()

    # ---------- 动作触发(桌宠视频皮肤的动作库) ----------
    def trigger_anim(self, name):
        """让桌宠立即表演指定动作(右键菜单/网页设置/测试共用)"""
        skin = self.skins[self.cfg["skin"] % len(self.skins)]
        if not skin.get("pack") or name not in skin["anims"]:
            return False
        if self.playing:
            self.set_toast("对局中不能切动作")
            return False
        self._pack_anim = name
        self._pack_loops = 0
        if self.mode != "pet":
            self.set_mode("pet")       # 会重置 _anim_t 并重绘
        else:
            self._anim_t = 0
            self._draw_pet_frame()
        self._start_anim()             # 确保动画链在跑(_anim_running 防重复)
        self.set_toast(f"🎭 {name}")
        return True

    def _open_anim_picker(self):
        """动作选择窗: 列出当前角色全部动作, 点击即触发"""
        skin = self.skins[self.cfg["skin"] % len(self.skins)]
        if not skin.get("pack"):
            self.set_toast("当前形象没有动作库")
            return
        self.close_menu()
        pw = tk.Toplevel(self.root)
        self.anim_win = pw
        pw.overrideredirect(True)
        pw.attributes("-topmost", True)
        pw.configure(bg=self.MENU_BG)
        pw.bind("<Escape>", lambda e: self._close_anim_picker())

        W2, PAD2, ROWH = 210, 12, 32
        anims = skin["anims"]
        px, py = self._pos
        x = px + SIZE_PET[0] + 6
        if x + W2 > pw.winfo_screenwidth():
            x = max(0, px - W2 - 6)

        cv = tk.Canvas(pw, width=W2, height=340, bg=self.MENU_BG,
                       highlightthickness=0, bd=0)
        cv.pack()

        def rr(x1, y1, x2, y2, r, fill, tags=()):
            cv.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill,
                                outline=fill, tags=tags)
            cv.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill,
                                outline=fill, tags=tags)
            for bx, by, st in ((x1, y1, 90), (x2 - 2 * r, y1, 0),
                               (x2 - 2 * r, y2 - 2 * r, 270),
                               (x1, y2 - 2 * r, 180)):
                cv.create_arc(bx, by, bx + 2 * r, by + 2 * r, start=st,
                              extent=90, style=tk.PIESLICE, fill=fill,
                              outline=fill, tags=tags)

        # 窗口高度按内容算, 上限 340(超出滚动), 再夹紧屏幕
        total = 36 + len(anims) * ROWH + 10
        VH = max(120, min(total + 8, 340,
                          pw.winfo_screenheight() - 60))
        rr(0, 0, W2, VH, 16, self.MENU_BORDER, "card")
        rr(1, 1, W2 - 1, VH - 1, 15, self.MENU_BG, "card")
        cv.tag_lower("card")

        # 标题: 当前角色名 + 动作数 + ✕
        cv.create_text(PAD2 + 4, 18, text=f"🎭 {skin['name']} ({len(anims)})",
                       font=("Microsoft YaHei", 11, "bold"), anchor="w",
                       fill="#333333")
        xc = cv.create_text(W2 - PAD2 - 2, 18, text="✕", fill="#b0b4bf",
                            font=("Microsoft YaHei", 11))
        cv.tag_bind(xc, "<Button-1>", lambda e: self._close_anim_picker())

        # 可滚动动作列表(矩形与文字分离 tag: hover 只改底色, 否则文字也会变色成"空白")
        ly = 36
        for a in anims:
            rtag, ttag = f"r{ly}", f"t{ly}"
            rr(PAD2, ly, W2 - PAD2, ly + ROWH - 6, 9, self.MENU_ROW, rtag)
            cv.create_text(PAD2 + 12, ly + (ROWH - 6) / 2, text=a,
                           font=("Microsoft YaHei", 10), anchor="w",
                           fill="#333333", tags=ttag)
            for tg in (rtag, ttag):
                cv.tag_bind(tg, "<Button-1>",
                            lambda e, nm=a: (self._close_anim_picker(),
                                             self.trigger_anim(nm)))
                cv.tag_bind(tg, "<Enter>",
                            lambda e, tg=rtag: cv.itemconfig(
                                tg, fill=self.MENU_ROW_HOVER))
                cv.tag_bind(tg, "<Leave>",
                            lambda e, tg=rtag: cv.itemconfig(
                                tg, fill=self.MENU_ROW))
            ly += ROWH
        # 列表区: 窗口高度夹紧屏幕, 防止超出桌面
        cv.configure(scrollregion=(0, 0, W2, total))
        cv.configure(height=VH)
        cv.bind("<MouseWheel>", lambda e: cv.yview_scroll(
            -1 if e.delta > 0 else 1, "units"))
        py = min(max(py, 0), max(0, pw.winfo_screenheight() - VH - 8))
        pw.geometry(f"{W2}x{VH}+{x}+{py}")

    def _close_anim_picker(self):
        if getattr(self, "anim_win", None) is not None:
            try:
                self.anim_win.destroy()
            except Exception:
                pass
            self.anim_win = None

    def open_settings(self):
        """在默认浏览器打开设置页"""
        port = self._ensure_settings_server()
        if port:
            webbrowser.open(f"http://127.0.0.1:{port}/")
            self.set_toast("设置已在浏览器打开")

    def _ensure_settings_server(self):
        if self._srv_port:
            return self._srv_port
        app = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, obj, code=200):
                data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == "/":
                    data = app.SETTINGS_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                elif self.path == "/api/config":
                    with app.cfg_lock:
                        snap = {
                            "version": app.version,
                            "name": app.cfg["name"],
                            "skin": app.cfg["skin"],
                            "pet_scale": app.cfg.get("pet_scale", 1.0),
                            "board_scale": app.cfg.get("board_scale", 1.0),
                            "board_bg": app.cfg.get("board_bg", ""),
                            "board_line": app.cfg.get("board_line", ""),
                            "board_frame": app.cfg.get("board_frame", ""),
                            "arena_keys": arena_keys(app.cfg),
                            "skins": [{"name": s["name"], "file": s["file"],
                                       "thumb": s.get("thumb"),
                                       "animbase": s.get("animbase"),
                                       "anims": s.get("anims")}
                                      for s in app.skins],
                            "friends": list(app.cfg["friends"]),
                            "records": list(app.cfg["records"]),
                        }
                    self._json(snap)
                elif self.path == "/api/pets_catalog":
                    if not PET_CATALOG_URL:
                        self._json({"ok": False,
                                    "error": "下载源未配置(精简包未内置 catalog 地址)"})
                    else:
                        try:
                            cat = app._pets_catalog_get()
                            roles = []
                            for r in cat.get("roles", []):
                                d = str(r.get("dir") or "")
                                pdir = os.path.join(ANIMS_DIR, d)
                                installed = (os.path.isdir(pdir) and
                                             os.path.isfile(
                                                 os.path.join(pdir, "pack.json")))
                                preview = ""
                                if installed:
                                    # 本地包预览: 第一个动作目录的 preview.png
                                    try:
                                        a0 = sorted(
                                            x for x in os.listdir(pdir)
                                            if os.path.exists(os.path.join(
                                                pdir, x, "preview.png")))[0]
                                        preview = ("/petimg/anims/%s/%s/preview.png"
                                                   % (d, a0))
                                    except (OSError, IndexError):
                                        pass
                                elif r.get("preview"):
                                    # 未安装的角色: 走本地代理路由, 由服务端直连下载并缓存。
                                    # 直接给浏览器远程 URL 会被系统代理拦截 -> 满屏碎图
                                    preview = "/pets_preview/" + d + ".png"
                                roles.append({
                                    "dir": d,
                                    "name": str(r.get("name") or d),
                                    "mb": round(int(r.get("bytes") or 0) / 1e6),
                                    "installed": installed,
                                    "preview": preview})
                            with app._pets_lock:
                                busy = app._pets_state["phase"] not in (
                                    "idle", "done", "error")
                            self._json({"ok": True, "roles": roles,
                                        "busy": busy})
                        except Exception as e:
                            self._json({"ok": False,
                                        "error": f"下载源不可达: {e}"[:120]})
                elif self.path == "/api/pets_status":
                    with app._pets_lock:
                        snap = dict(app._pets_state)
                    self._json(snap)
                elif self.path.startswith("/pets_preview/"):
                    # 未安装角色的预览图: 服务端直连下载+缓存, 浏览器不碰外网
                    fn = os.path.basename(unquote(
                        self.path[len("/pets_preview/"):]))
                    data = app._pets_preview_get(fn)
                    if data:
                        self.send_response(200)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Cache-Control", "max-age=604800")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                    else:
                        self.send_response(404)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                elif self.path.startswith("/petimg/"):
                    # 视频桌宠动作预览图(pets/anims/... 下的 png)
                    rel = unquote(self.path[len("/petimg/"):])
                    fp = os.path.normpath(os.path.join(PETS_DIR, rel))
                    base = os.path.normpath(PETS_DIR)
                    if (fp.startswith(base + os.sep) and fp.endswith(".png")
                            and os.path.exists(fp)):
                        with open(fp, "rb") as f:
                            data = f.read()
                        self.send_response(200)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                    else:
                        self._json({"error": "not found"}, 404)
                elif self.path.startswith("/pets/"):
                    fn = os.path.basename(self.path[len("/pets/"):])
                    fp = os.path.join(PETS_DIR, fn)
                    if os.path.exists(fp) and fn.endswith(".png"):
                        with open(fp, "rb") as f:
                            data = f.read()
                        self.send_response(200)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                    else:
                        self._json({"error": "not found"}, 404)
                else:
                    self._json({"error": "not found"}, 404)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    data = json.loads(self.rfile.read(n).decode("utf-8"))
                except Exception:
                    self._json({"ok": False, "error": "bad json"}, 400)
                    return
                if self.path == "/api/config":
                    app._apply_web_config(data)
                    self._json({"ok": True})
                elif self.path == "/api/trigger":
                    # 网页点动作 → 事件队列 → UI 线程让桌宠表演
                    app.eq.put(("trigger", str(data.get("anim") or "")[:40]))
                    self._json({"ok": True})
                elif self.path == "/api/pets_download":
                    d = str(data.get("dir") or "").strip()
                    if not d or d != os.path.basename(d) or d.startswith("."):
                        self._json({"ok": False, "error": "非法角色名"}, 400)
                        return
                    try:
                        cat = app._pets_catalog_get()
                        if not any(r.get("dir") == d
                                   for r in cat.get("roles", [])):
                            self._json({"ok": False, "error": "没有这个角色"})
                            return
                    except Exception as e:
                        self._json({"ok": False,
                                    "error": f"下载源不可达: {e}"[:120]})
                        return
                    ok, err = app._pets_start_download(d)
                    self._json({"ok": ok, "error": err})
                elif self.path == "/api/pets_cancel":
                    # 卡在连接/下载时可主动取消, 不会永远停在"加载中"
                    app._pets_cancel.set()
                    with app._pets_lock:
                        app._pets_state.update(phase="error",
                                               msg="已取消下载")
                    self._json({"ok": True})
                elif self.path == "/api/clear_records":
                    with app.cfg_lock:
                        app.cfg["records"] = []
                    app.save_cfg()
                    self._json({"ok": True})
                else:
                    self._json({"error": "not found"}, 404)

        class _SettingsServer(ThreadingHTTPServer):
            # Windows 下 SO_REUSEADDR 允许双绑定(与常驻旧进程同端口时请求会被
            # 旧进程截走), 必须禁用复用让 bind 真失败, 才能换到下一个端口
            allow_reuse_address = False

        for port in range(27192, 27212):
            try:
                srv = _SettingsServer(("127.0.0.1", port), Handler)
            except OSError:
                continue
            srv.daemon_threads = True
            self._srv = srv
            self._srv_port = port
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            return port
        self.set_toast("⚠ 设置服务端口被占用")
        return 0

    # ---------- 角色包在线下载(GitHub Release) ----------
    def _pets_open_url(self, url, timeout=30):
        """直连打开 URL(绕过系统代理, 防本机代理劫持), 返回 bytes"""
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        opener.addheaders = [("User-Agent", "chessboard-desktop-pet")]
        with opener.open(url, timeout=timeout) as r:
            return r.read()

    @staticmethod
    def _pets_catalog_urls(url):
        """catalog 候选地址: 原地址 + 备用镜像 + 直连, 挂了自动换。
        实测 ghfast.top 会间歇性 10054 重置, gh-proxy.com 可用, 故多候选兜底。"""
        urls = [url]
        # 从 "https://<mirror>/https://github.com/..." 提取 github 原始地址
        m = re.match(r"^https://[^/]+/(https://github\.com/.+)$", url)
        if m:
            gh = m.group(1)
            for mirror in ("https://gh-proxy.com/", "https://ghfast.top/"):
                cand = mirror + gh
                if cand not in urls:
                    urls.append(cand)
            if gh not in urls:
                urls.append(gh)
        elif url.startswith("https://ghfast.top/"):
            gh = url[len("https://ghfast.top/"):]
            cand = "https://gh-proxy.com/" + gh
            if cand not in urls:
                urls.append(cand)
            if gh not in urls:
                urls.append(gh)
        return urls

    def _pets_catalog_get(self, force=False):
        """拉取并缓存角色包目录(catalog.json), 支持 moved_to 跳到新版目录;
        全部镜像都拉不到时回退最近一次缓存, 页面不至于卡死"""
        now = time.time()
        if (not force and self._pets_catalog
                and now - self._pets_catalog_at < 300):
            return self._pets_catalog
        url = PET_CATALOG_URL
        cat = None
        last_err = None
        for _ in range(3):          # 最多跟 3 跳 moved_to
            for u in self._pets_catalog_urls(url):
                try:
                    cat = json.loads(
                        self._pets_open_url(u, timeout=10).decode("utf-8"))
                    break
                except Exception as e:
                    last_err = e
            if cat is None:
                if self._pets_catalog:      # 有旧缓存先顶上
                    return self._pets_catalog
                raise RuntimeError(f"下载源不可达: {last_err}")
            nxt = str(cat.get("moved_to") or "")
            if nxt and nxt != url:
                url = nxt
                continue
            break
        cat["_fetched_url"] = url
        self._pets_catalog = cat
        self._pets_catalog_at = now
        return cat

    def _pets_preview_get(self, fn):
        """角色包预览图: 服务端直连下载缓存后返回 PNG bytes。
        浏览器直连外网会被系统代理劫持 -> 碎图, 所以走本地路由中转。
        缓存放在程序目录 pets/_previews/, 升级不会覆盖已缓存的图。
        """
        if not fn.endswith(".png") or fn != os.path.basename(fn):
            return None
        role = fn[:-4]
        cache_dir = os.path.join(PETS_DIR, "_previews")
        os.makedirs(cache_dir, exist_ok=True)
        fp = os.path.join(cache_dir, fn)
        if os.path.isfile(fp):
            try:
                with open(fp, "rb") as f:
                    return f.read()
            except OSError:
                pass
        try:
            cat = self._pets_catalog_get()
        except Exception:
            return None
        r = next((x for x in cat.get("roles", []) if x.get("dir") == role), None)
        if not r or not r.get("preview"):
            return None
        # 逐个镜像试, 直连绕过代理; 校验 PNG 魔数防拿到错误页
        bases = [str(b) for b in (cat.get("mirrors") or [cat.get("base")]) if b]
        for b in list(bases):               # gh-proxy 兜底(防 CDN 缓存旧 ghfast)
            m = re.match(r"^https://[^/]+/(https://github\.com/.+)$", b)
            if m:
                cand = "https://gh-proxy.com/" + m.group(1)
                if cand not in bases:
                    bases.append(cand)
        for base in bases:
            if not base:
                continue
            url = str(base).rstrip("/") + "/" + str(r["preview"])
            try:
                data = self._pets_open_url(url, timeout=20)
                if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                    continue
                with open(fp, "wb") as f:
                    f.write(data)
                return data
            except Exception:
                continue
        return None

    def _pets_start_download(self, role_dir):
        with self._pets_lock:
            if self._pets_state["phase"] not in ("idle", "done", "error"):
                return False, "已有下载任务在进行中"
            self._pets_cancel.clear()
            self._pets_state.update(phase="prepare", dir=role_dir,
                                    got=0, total=0, msg="准备下载…")
        threading.Thread(target=self._pets_download_thread, args=(role_dir,),
                         daemon=True).start()
        return True, ""

    def _pets_download_thread(self, role_dir):
        st = self._pets_state
        tmp_dir = os.path.join(os.path.dirname(PETS_DIR), "_pets_dl")
        tmp_zip = os.path.join(tmp_dir, f"{role_dir}.zip")
        try:
            cat = self._pets_catalog_get(force=True)
            entry = next((r for r in cat.get("roles", [])
                          if r.get("dir") == role_dir), None)
            if not entry:
                raise RuntimeError("下载源里没有这个角色")
            fname = str(entry["file"])
            total = int(entry.get("bytes") or 0)
            want_sha = str(entry.get("sha256") or "")
            bases = [str(b).rstrip("/") for b in (cat.get("mirrors")
                                                  or [cat.get("base")]) if b]
            # 镜像兜底: 任一 base 里提取 github 原始地址, 补 gh-proxy 候选。
            # 防止 catalog 被 CDN 缓存成旧版(ghfast 挂)时下载全失败。
            for b in list(bases):
                m = re.match(r"^https://[^/]+/(https://github\.com/.+)$", b)
                if m:
                    cand = "https://gh-proxy.com/" + m.group(1)
                    if cand not in bases:
                        bases.append(cand)

            os.makedirs(tmp_dir, exist_ok=True)
            last_err = None
            # 已下完整 zip(上次下载完但没校验/解压就被中断): 直接复用, 秒过!
            reuse_zip = (os.path.isfile(tmp_zip) and total
                         and os.path.getsize(tmp_zip) == total)
            if reuse_zip:
                with self._pets_lock:
                    st.update(phase="download", got=total, total=total,
                              msg="发现已下载完成的文件, 直接校验安装…")
            for bi, base in ([] if reuse_zip else enumerate(bases)):
                # 逐镜像尝试, 镜像挂了快速换下一个
                if self._pets_cancel.is_set():
                    return
                url = f"{base}/{fname}"
                try:
                    with self._pets_lock:
                        st.update(phase="download", got=0, total=total,
                                  msg=f"连接下载源…({base.split('/')[2]} "
                                      f"{bi+1}/{len(bases)})")
                    if self._pets_range_ok(url):
                        # 多镜像轮换: 每段分到不同镜像, 提并发又避开单源限流。
                        # 先探测哪些镜像支持 Range(最多探 3 个, 别在探测上耗太久)
                        good = []
                        for b in bases:
                            if self._pets_cancel.is_set():
                                return
                            try:
                                full = f"{b}/{fname}"
                                if self._pets_range_ok(full):
                                    good.append(full)   # 存完整文件 URL, 供分段直接用
                            except Exception:
                                pass
                            if len(good) >= 3:
                                break
                        self._pets_dl_segmented(url, tmp_zip, total,
                                                urls=good or [url])
                    else:
                        self._pets_dl_stream(url, tmp_zip, total)
                    break
                except Exception as e:
                    if self._pets_cancel.is_set():
                        return              # 用户取消: 不再试下一个镜像
                    last_err = e
                    # 注意: 不删 .segN 分段文件, 换镜像后可从断点继续;
                    #       只在整体成功或彻底失败时清理(见下面)
                    try:
                        if os.path.isfile(tmp_zip):
                            os.remove(tmp_zip)
                    except OSError:
                        pass
            else:
                if not reuse_zip:
                    raise RuntimeError(f"下载失败: {last_err}")

            if self._pets_cancel.is_set():
                return
            if want_sha:                # 分段下载无法边下边算, 下载完统一校验
                with self._pets_lock:
                    st.update(msg="校验文件完整性…")
                h = hashlib.sha256()
                with open(tmp_zip, "rb") as f:
                    for chunk in iter(lambda: f.read(1 << 22), b""):
                        h.update(chunk)
                if h.hexdigest() != want_sha:
                    # 分段被污染: 清掉续传凭据, 下次从头下(避免反复校验失败)
                    for fp in (f"{tmp_zip}.seg{i}" for i in range(32)):
                        try:
                            os.remove(fp)
                        except OSError:
                            pass
                    raise RuntimeError("文件校验不符(下载不完整), 请重试")

            if self._pets_cancel.is_set():
                return
            with self._pets_lock:
                st.update(phase="extract", msg="解压安装中…(约 1~3 分钟)")
            prefix = f"pets/anims/{role_dir}/"
            with zipfile.ZipFile(tmp_zip) as zf:
                names = [i.filename.replace("\\", "/") for i in zf.infolist()
                         if not i.is_dir()]
                bad = [n for n in names
                       if not n.startswith(prefix) or ".." in n.split("/")
                       or n.startswith("/")]
                if bad:
                    raise RuntimeError(f"压缩包内容异常: {bad[:3]}")
                dst = os.path.join(ANIMS_DIR, role_dir)
                if os.path.isdir(dst):
                    shutil.rmtree(dst)      # 重装 = 覆盖旧角色包
                os.makedirs(dst)
                zf.extractall(os.path.dirname(PETS_DIR))
            os.remove(tmp_zip)
        except Exception as e:
            try:
                if os.path.isfile(tmp_zip):
                    os.remove(tmp_zip)
                # 彻底失败才清分段; 用户取消则保留供下次续传
                if not self._pets_cancel.is_set():
                    for fp in (f"{tmp_zip}.seg{i}" for i in range(32)):
                        try:
                            os.remove(fp)
                        except OSError:
                            pass
            except OSError:
                pass
            if self._pets_cancel.is_set():
                return              # 取消 API 已写好 "已取消下载", 别覆盖
            with self._pets_lock:
                st.update(phase="error", msg=str(e)[:120])
            self.eq.put(("pets_failed", str(e)[:80]))
            return
        if self._pets_cancel.is_set():
            return
        with self._pets_lock:
            st.update(phase="done", msg="安装完成")
        self.eq.put(("pets_installed", role_dir))

    def _pets_open(self, url, timeout=30, range_req=None):
        """带旁路代理的 urllib open"""
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        headers = {"User-Agent": "chessboard-desktop-pet"}
        if range_req is not None:
            headers["Range"] = range_req
        req = urllib.request.Request(url, headers=headers)
        return opener.open(req, timeout=timeout)

    def _pets_range_ok(self, url):
        """下载源是否支持断点 Range(不支持则退回单流下载)"""
        for attempt in range(3):          # 429 限流时短暂退避重试, 不直接放弃镜像
            try:
                # 8 秒探不到就换镜像: 本机代理对 github.com 直连会读超时,
                # 若在这里傻等 20 秒再退回单流, 页面就会长时间停在"连接中"
                with self._pets_open(url, timeout=8, range_req="bytes=0-0") as r:
                    return (int(r.getcode() or 0) == 206
                            and "/" in (r.headers.get("Content-Range") or ""))
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 2:
                    time.sleep(1 + attempt)
                    continue
                if e.code in (416, 501):  # 服务端明确不支持 Range
                    return False
                raise                     # 其他 HTTP 错误: 快速换镜像
        # 网络异常(超时/连接失败)直接向上抛, 由镜像循环立即换源

    def _pets_dl_segmented(self, url, path, total, nseg=12, urls=None):
        """分段并行下载 + 分段级断点续传 + 429 退避 + 多镜像轮换。

        实测每个镜像单连接仅 ~2MB/s, 单镜像 8 并发触发 429。改为:
        · 每段独立文件 path.segN, 失败只留未完成段, 重试从断点续
        · 多镜像轮换: 每段按 i%N 分配不同镜像, 总并发提高又不撞单镜像限流
        · 429/超时指数退避, 重试时换下一个镜像
        """
        url_list = [u for u in (urls or [url]) if u] or [url]
        if not total:
            with self._pets_open(url_list[0], timeout=30) as r:
                total = int(r.headers.get("Content-Length") or 0)
            if not total:
                return self._pets_dl_stream(url_list[0], path, total)
        seg = (total + nseg - 1) // nseg
        bounds = [(i * seg, min((i + 1) * seg, total) - 1)
                  for i in range(nseg) if i * seg < total]
        seg_files = [f"{path}.seg{i}" for i in range(len(bounds))]

        def seg_size(i):
            try:
                return os.path.getsize(seg_files[i])
            except OSError:
                return 0

        want_sizes = [e - s + 1 for s, e in bounds]
        counter = [sum(min(seg_size(i), want_sizes[i])
                       for i in range(len(bounds)))]
        lock = threading.Lock()
        errors = []

        def seg_worker(i):
            s, e = bounds[i]
            want = want_sizes[i]
            fp = seg_files[i]
            for attempt in range(8):
                have = seg_size(i)
                if have >= want:
                    return                      # 这段已完整(断点续传命中)
                if self._pets_cancel.is_set():
                    raise RuntimeError("已取消")
                if attempt:
                    time.sleep(min(2 ** attempt, 15))
                # 轮换镜像: 首轮按段号分配, 重试换下一个, 避开单镜像 429
                seg_url = url_list[(i + attempt) % len(url_list)]
                try:
                    with self._pets_open(
                            seg_url, timeout=60,
                            range_req=f"bytes={s + have}-{e}") as r,\
                            open(fp, "ab") as f:
                        while True:
                            if self._pets_cancel.is_set():
                                raise RuntimeError("已取消")
                            chunk = r.read(262144)
                            if not chunk:
                                break
                            f.write(chunk)
                            with lock:
                                counter[0] += len(chunk)
                    if seg_size(i) >= want:
                        return
                    # 服务端提前结束: 截断到实际长度, 下轮续
                except urllib.error.HTTPError as ex:
                    if ex.code == 429:
                        with self._pets_lock:
                            self._pets_state["msg"] = (
                                f"下载源限流, 退避重试中…({attempt + 1}/8)")
                        continue
                    if attempt == 7:
                        errors.append(ex)
                        return
                except Exception as ex:
                    if attempt == 7:
                        errors.append(ex)
                        return
            errors.append(RuntimeError("分段重试次数用尽"))

        threads = [threading.Thread(target=seg_worker, args=(i,),
                                    daemon=True)
                   for i in range(len(bounds))]
        for t in threads:
            t.start()
        last_t, last_got = time.time(), counter[0]
        while any(t.is_alive() for t in threads):
            time.sleep(0.5)
            with lock:
                got = counter[0]
            now = time.time()
            spd = (got - last_got) / max(now - last_t, 0.001)
            last_t, last_got = now, got
            if errors:
                raise RuntimeError(f"分段下载失败: {errors[0]}")
            with self._pets_lock:
                st_msg = (f"下载中 {got/1e9:.2f}/{total/1e9:.2f} GB"
                          f"（{spd/1e6:.1f} MB/s, {nseg} 线程并行）")
                self._pets_state.update(got=got, total=total, msg=st_msg)
        for t in threads:
            t.join()
        if errors:
            raise RuntimeError(f"分段下载失败: {errors[0]}")
        # 所有段齐全 -> 顺序拼成 zip; 分段文件留作失败时的续传凭据
        with open(path, "wb") as out:
            for i, fp in enumerate(seg_files):
                if seg_size(i) != want_sizes[i]:
                    raise RuntimeError(f"分段 {i} 不完整, 将续传")
                with open(fp, "rb") as f:
                    while True:
                        chunk = f.read(1 << 20)
                        if not chunk:
                            break
                        out.write(chunk)
        for fp in seg_files:
            try:
                os.remove(fp)
            except OSError:
                pass

    def _pets_dl_stream(self, url, path, total):
        """单流顺序下载(镜像不支持 Range 时兜底)"""
        h_got = [0]
        with self._pets_open(url, timeout=60) as r, open(path, "wb") as f:
            if not total:
                total = int(r.headers.get("Content-Length") or 0)
                with self._pets_lock:
                    self._pets_state["total"] = total
            last_ui, last_t, last_got = 0.0, time.time(), 0
            while True:
                if self._pets_cancel.is_set():
                    raise RuntimeError("已取消")
                chunk = r.read(262144)
                if not chunk:
                    break
                f.write(chunk)
                h_got[0] += len(chunk)
                if time.time() - last_ui > 0.5:   # 半秒刷一次进度
                    last_ui = time.time()
                    now, got = time.time(), h_got[0]
                    spd = (got - last_got) / max(now - last_t, 0.001)
                    last_t, last_got = now, got
                    with self._pets_lock:
                        self._pets_state.update(
                            got=got, total=total,
                            msg=(f"下载中 {got/1e9:.2f}/{total/1e9:.2f} GB"
                                 f"（{spd/1e6:.1f} MB/s）"))

    def _pets_after_install(self, role_dir):
        """角色包装完: 重载形象列表; 原来只有 canvas 兜底形象时切到新形象"""
        self.skins = load_skin_list()
        with self.cfg_lock:
            cur = self.cfg.get("skin", 0)
            if not (0 <= cur < len(self.skins)):
                self.cfg["skin"] = 0
            elif all(self.skins[cur].get(k) is None
                     for k in ("pack", "img", "file")):
                # canvas 兜底 -> 找默认角色(claude), 找不到就选第一个
                idx = next((i for i, s in enumerate(self.skins)
                            if os.path.basename(s.get("animbase") or "")
                            == DEFAULT_PET_ROLE), 0)
                self.cfg["skin"] = idx
            self.save_cfg()
        self._anim_frames.clear()
        self._anim_lru.clear()
        self._apply_size()
        self.render()
        nm = next((s["name"] for s in self.skins
                   if os.path.basename(s.get("animbase") or "") == role_dir),
                  role_dir)
        self.set_toast(f"🎉 {nm} 已安装, 桌宠换新形象啦")

    def _apply_web_config(self, data):
        """浏览器保存的配置(昵称/形象/好友)"""
        with self.cfg_lock:
            nm = str(data.get("name", self.cfg["name"])).strip()[:12]
            if nm:
                self.cfg["name"] = nm
            skin = data.get("skin")
            if isinstance(skin, int) and 0 <= skin < len(self.skins):
                self.cfg["skin"] = skin
            friends = data.get("friends")
            if isinstance(friends, list):
                cleaned = []
                for f in friends[:20]:
                    if isinstance(f, dict) and valid_addr(str(f.get("addr", ""))):
                        cleaned.append({"name": (str(f.get("name", "")).strip() or "好友")[:8],
                                        "addr": str(f.get("addr", "")).strip()[:40]})
                self.cfg["friends"] = cleaned
            ps = data.get("pet_scale")
            try:
                ps = float(ps)
                if 0.5 <= ps <= 2.5:
                    self.cfg["pet_scale"] = round(ps, 2)
            except (TypeError, ValueError):
                pass
            bs = data.get("board_scale")
            try:
                bs = float(bs)
                if 0.6 <= bs <= 2.5:
                    self.cfg["board_scale"] = round(bs, 2)
            except (TypeError, ValueError):
                pass
            for key in ("board_bg", "board_line", "board_frame"):
                v = str(data.get(key) or "").strip().lower()
                if v == "" or re.fullmatch(r"#[0-9a-f]{6}", v):
                    self.cfg[key] = v
            ak = data.get("arena_keys")
            if isinstance(ak, dict):
                cleaned = dict(ARENA_KEY_DEFAULT)
                used = set()
                for name in cleaned:
                    k = norm_arena_key(ak.get(name))
                    if k and k not in used:
                        cleaned[name] = k
                        used.add(k)
                self.cfg["arena_keys"] = cleaned
            self.save_cfg()
        self.eq.put(("rescale",))

    def pick_friend(self, f):
        self.entry_ip.delete(0, "end")
        self.entry_ip.insert(0, f["addr"])
        self.peer_remark = f["name"]
        self.set_toast(f"已选择 {f['name']}, 点[发起对局]")

    # ---------- 状态文本 ----------
    def peer_display(self):
        return self.peer_name or self.peer_remark or (self.peer_addr or "对手")

    def board_status_text(self):
        if not self.playing:
            return "五子棋 · 输入对方IP或点好友发起"
        bn = self.cfg["name"] if self.my_stone == BLACK else self.peer_display()
        wn = self.peer_display() if self.my_stone == BLACK else self.cfg["name"]
        if self.game_over:
            return {"win": "你赢了 🎉", "lose": "你输了", "draw": "和棋"}.get(self.result, "对局结束")
        if self.turn == self.my_stone:
            return f"轮到你({self.cfg['name']})出子"
        cur = "黑" if self.turn == BLACK else "白"
        who = bn if self.turn == BLACK else wn
        return f"等对方出子… ({cur}·{who})"

    # ---------- 输入路由 ----------
    def _route_click(self, e):
        self._touch()
        if self.panel_open and self.panel_page == "home":
            return   # 选择页点击全由 canvas tag_bind 处理, 不走棋盘/hotspot 路由
        if self.mode == "pet":
            # 左键按住=拖动桌宠(可随意摆放, 松手记住位置); 单击无动作
            self._drag_begin(e)
            return
        lx = e.x_root - self.root.winfo_rootx()
        ly = e.y_root - self.root.winfo_rooty()
        if self.panel_open:
            ly -= self.PANEL_TAB_H     # 面板有 tab 条, canvas 往下挪了
        bm = self._bm()
        w = self.canvas.winfo_width() or bm.size[0]
        if ly < bm.topbar:
            if lx > w - 30:
                self.hide()
            else:
                self._drag_begin(e)
            return
        for x0, y0, x1, y1, fn, widget in self.hotspots:
            if x0 <= lx < x1 and y0 <= ly < y1:
                if widget is not None:
                    widget.focus_set()
                elif fn:
                    fn()
                return
        # 棋盘区域落子
        if self.mode == "board":
            self.on_click_xy(lx, ly)
        elif self.mode == "xboard":
            self.on_click_xq(lx, ly)

    def on_click_xy(self, lx, ly):
        if not self.playing or self.game_over or self.turn != self.my_stone:
            return
        bm = self._bm()
        margin, cell, topbar = bm.margin, bm.cell, bm.topbar
        x = round((lx - margin) / cell)
        y = round((ly - topbar - margin) / cell)
        if not (0 <= x < N and 0 <= y < N):
            return
        if abs(lx - (margin + x * cell)) > cell * 0.45:
            return
        if abs(ly - (topbar + margin + y * cell)) > cell * 0.45:
            return
        if self.board[y][x]:
            return
        self.apply_move(x, y, self.my_stone)
        self.send_msg({"t": "move", "x": x, "y": y})

    # ---------- 拖动 ----------
    def _drag_begin(self, e):
        self._dx = e.x_root - self._pos[0]
        self._dy = e.y_root - self._pos[1]
        self._dragging = True
        self._drag_moved = False

    def _drag_end(self, _):
        self._dragging = False
        # 桌宠被拖走后记住位置, 重启恢复(用户要求随便放桌面哪里)
        if (self.mode == "pet" and getattr(self, "_drag_moved", False)):
            self.cfg["pet_pos"] = [self._pos[0], self._pos[1]]
            self.save_cfg()

    def _drag_move(self, e):
        if not getattr(self, "_dragging", False):
            return
        self._drag_moved = True
        self._pos = (e.x_root - self._dx, e.y_root - self._dy)
        g = f"+{self._pos[0]}+{self._pos[1]}"
        self.root.geometry(g)
        self.iw.geometry(g)

    def _on_wheel(self, e):
        self._touch()
        step = 0.05 if e.delta > 0 else -0.05
        self.alpha = max(ALPHA_MIN, min(ALPHA_MAX, self.alpha + step))
        if self.mode in ("board", "xboard"):
            # 棋盘模式窗口必须全不透明(alpha<1 会让 MAGIC 抠色失效出白底),
            # 滚轮只记住数值, 回桌宠时才应用
            self.set_toast(f"透明度 {int(self.alpha * 100)}% (回桌宠后生效)")
            return
        self.root.attributes("-alpha", round(self.alpha, 2))
        self.set_toast(f"透明度 {int(self.alpha * 100)}%")

    # ---------- 对局 ----------
    def apply_move(self, x, y, stone):
        self.board[y][x] = stone
        self.last_move = (x, y)
        cells = check_win(self.board, x, y)
        if cells:
            self.win_cells = cells
            self._finish("win" if stone == self.my_stone else "lose")
        elif board_full(self.board):
            self._finish("draw")
        else:
            self.turn = WHITE if stone == BLACK else BLACK
        self.render()
        if self.solo and not self.game_over and self.turn != self.my_stone:
            self._solo_after()          # 玩家落子后轮到 AI

    def _finish(self, result):
        self.game_over = True
        self.result = result
        self._pick_mood_anim(result)
        self._bp_anim_t = 0            # 棋盘胜负动画从头播
        self._record(result)
        self.render()

    def _pick_mood_anim(self, result):
        """对局结束后按输赢挑一个情绪动作(等 5 秒空闲自动回桌宠时播放)。
        动作名因角色包而异, 用关键词模糊匹配; 匹配不到时赢棋兜底随机换、
        输棋保持原动作(不欢快乱跳)。直接改 _pack_anim, 不切模式不弹提示。"""
        skin = self.skins[self.cfg["skin"] % len(self.skins)]
        if not skin.get("pack") or result == "draw":
            return
        anims = skin.get("anims") or []
        if len(anims) < 2:
            return
        kw = MOOD_WIN_KW if result == "win" else MOOD_LOSE_KW
        pool = [a for a in anims if a != self._pack_anim and any(k in a for k in kw)]
        if not pool and result == "win":
            pool = [a for a in anims if a != self._pack_anim]
        if pool:
            self._pack_anim = random.choice(pool)
            self._pack_loops = 0
            if self.mode == "pet":
                self._anim_t = 0

    def _record(self, result):
        if self.solo:
            return                      # 单机试玩不计入战绩
        rec = {"t": time.strftime("%m-%d %H:%M"), "g": "gomoku",
               "opp": self.peer_display(), "addr": self.peer_addr or "-",
               "r": result}
        self.cfg["records"].append(rec)
        if len(self.cfg["records"]) > 200:
            self.cfg["records"] = self.cfg["records"][-200:]
        self.save_cfg()

    def resign(self):
        if self.game == "xiangqi":
            return self._xq_resign()
        if not (self.playing and not self.game_over):
            return
        self.send_msg({"t": "resign"})
        self.resigned = True
        self._finish("lose")

    def restart(self):
        """对局结束后的再来一局: 直接换色重开(双方都看到结果, 无需确认)"""
        if self.game in ("tank", "bomber"):
            if not (self.playing and self.game_over):
                return
            if self.solo:
                return self._arena_restart()
            self.send_msg({"t": "gnew_req"})
            return self._arena_restart()
        if self.game == "xiangqi":
            return self._xq_do_restart()
        if not (self.playing and self.game_over):
            return
        self.send_msg({"t": "restart"})
        self._do_restart()

    def _arena_restart(self):
        idx = self.my_idx if self.my_idx is not None else 0
        seed = self.arena.seed if self.arena is not None else None
        self._arena_new_game(idx, seed)
        if self.solo:
            self._arena_solo_after()
        self.render()
        if not self.solo:
            self.set_toast("新一局开始")

    def request_new(self):
        """对局中邀请新的一局, 需对方接受"""
        if self.game in ("tank", "bomber"):
            if not (self.playing and not self.game_over):
                return
            if self.solo:
                return self._arena_restart()
            self.send_msg({"t": "gnew_req"})
            self.awaiting_new = True
            self.awaiting_new_until = time.time() + 10
            self.set_toast("已邀请开新局, 等对方接受…")
            return
        if self.game == "xiangqi":
            return self._xq_request_new()
        if not (self.playing and not self.game_over):
            return
        if self.solo:                   # 单机: 直接重开
            self._do_restart()
            return
        self.send_msg({"t": "new_req"})
        self.awaiting_new = True
        self.awaiting_new_until = time.time() + 10
        self.set_toast("已邀请开新局, 等对方接受…")

    def accept_new(self):
        if self.game in ("tank", "bomber"):
            if not self.new_req_pending:
                return
            self.new_req_pending = False
            self.send_msg({"t": "gnew_ok"})
            return self._arena_restart()
        if self.game == "xiangqi":
            return self._xq_accept_new()
        if not self.new_req_pending:
            return
        self.new_req_pending = False
        self.send_msg({"t": "new_ok"})
        self._do_restart()

    def _do_restart(self):
        if self.game == "xiangqi":
            return self._xq_do_restart()
        self.my_stone = WHITE if self.my_stone == BLACK else BLACK
        self.board = [[0] * N for _ in range(N)]
        self.game_over = False
        self.result = None
        self.resigned = False
        self.peer_resigned = False
        self.awaiting_new = False
        self.win_cells = None
        self.last_move = None
        self.turn = BLACK
        self.render()
        if self.solo and self.turn != self.my_stone:
            self._solo_after()          # 换色后若 AI 先手

    # ---------- 网络 ----------
    def send_msg(self, obj):
        if not (self.sock or self.conn):
            return
        try:
            data = (json.dumps(obj) + "\n").encode("utf-8")
            with self.send_lock:
                (self.sock or self.conn).sendall(data)
        except Exception:
            self.eq.put(("lost", "发送失败"))

    def _start_listener(self):
        def loop():
            try:
                ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                ls.bind(("", self.port))
                ls.listen(2)
                self.listen_sock = ls
            except Exception as e:
                self.eq.put(("port_busy", str(e)))
                return
            while True:
                try:
                    c, addr = ls.accept()
                except OSError:
                    return
                if self.playing:
                    try:
                        c.close()
                    except Exception:
                        pass
                    continue
                c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.conn = c
                self.peer_addr = f"{addr[0]}"
                self.eq.put(("conn_ok", addr[0]))
                threading.Thread(target=self.reader, args=(c,), daemon=True).start()

        threading.Thread(target=loop, daemon=True).start()

    def invite(self):
        if self.playing or self.connecting:
            return
        tgt = parse_target(self.entry_ip.get())
        if not tgt:
            self.set_toast("地址格式: IP 或 IP:端口")
            return
        self.connecting = True
        threading.Thread(target=self._connect_worker, args=tgt, daemon=True).start()

    def _connect_worker(self, host, port):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(4)
            s.connect((host, port))
            s.settimeout(None)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception as e:
            self.connecting = False
            self.eq.put(("conn_fail", str(e)))
            return
        self.sock = s
        self.peer_addr = host
        threading.Thread(target=self.reader, args=(s,), daemon=True).start()
        if self.game in ("tank", "bomber") and tnk is not None and bmb is not None:
            # 实时对战: 发起方定 seed(双方地图一致), 我是 0, 对方 1
            seed = random.randint(1, 1 << 30)
            self.send_msg({"t": "ghello", "name": self.cfg["name"],
                           "kind": self.game, "seed": seed, "i": 0})
            self.eq.put(("gstart", self.game, 0, seed))
        elif self.game == "xiangqi" and xq is not None:
            # 象棋: 独立握手前缀, 与五子棋协议互不干扰
            self.send_msg({"t": "xhello", "name": self.cfg["name"]})
            mine = random.choice((xq.RED, xq.BLACK))
            self.send_msg({"t": "xcolor", "yours": xq.other(mine)})
            self.eq.put(("xstart_game", mine))
        else:
            self.send_msg({"t": "hello", "name": self.cfg["name"]})
            mine = random.choice((BLACK, WHITE))
            self.send_msg({"t": "color", "yours": WHITE if mine == BLACK else BLACK})
            self.eq.put(("start_game", mine))

    def reader(self, c):
        try:
            f = c.makefile("r", encoding="utf-8")
            while True:
                line = f.readline(MSG_LIMIT)
                if not line:
                    break
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                t = msg.get("t")
                if t == "ghello":
                    kind = msg.get("kind")
                    if kind in ("tank", "bomber"):
                        # 应答方跟随发起方游戏类型, 用对方 seed, 我是 1
                        seed = int(msg.get("seed") or 1)
                        self.eq.put(("peer_name", str(msg.get("name") or "")[:12]))
                        self.send_msg({"t": "gpeer", "name": self.cfg["name"]})
                        self.eq.put(("gstart", kind, 1, seed))
                elif t == "gpeer":
                    self.eq.put(("peer_name", str(msg.get("name") or "")[:12]))
                elif t == "gstate":
                    self.eq.put(("gstate", msg.get("s")))
                elif t == "gfire":
                    self.eq.put(("gfire", msg.get("i")))
                elif t == "gbomb":
                    self.eq.put(("gbomb", msg.get("i")))
                elif t == "ghit":
                    self.eq.put(("ghit", msg.get("i"), msg.get("hp")))
                elif t == "gdead":
                    self.eq.put(("gdead", msg.get("i")))
                elif t == "gnew_req":
                    self.eq.put(("gnew_req",))
                elif t == "gnew_ok":
                    self.eq.put(("gnew_ok",))
                elif t == "hello":
                    self.eq.put(("peer_name", str(msg.get("name") or "")[:12]))
                    self.send_msg({"t": "peer", "name": self.cfg["name"]})
                elif t == "peer":
                    self.eq.put(("peer_name", str(msg.get("name") or "")[:12]))
                elif t == "color":
                    self.eq.put(("start_game", msg.get("yours")))
                elif t == "move":
                    self.eq.put(("remote_move", msg.get("x"), msg.get("y")))
                elif t == "xhello":
                    self.eq.put(("peer_name", str(msg.get("name") or "")[:12]))
                    self.send_msg({"t": "peer", "name": self.cfg["name"]})
                elif t == "xcolor":
                    self.eq.put(("xstart_game", msg.get("yours")))
                elif t == "xmove":
                    self.eq.put(("xremote_move", msg.get("f"), msg.get("to")))
                elif t == "xrestart":
                    self.eq.put(("xrestart",))
                elif t == "xnew_req":
                    self.eq.put(("xnew_req",))
                elif t == "xnew_ok":
                    self.eq.put(("xnew_ok",))
                elif t == "xresign":
                    self.eq.put(("xpeer_resign",))
                elif t == "restart":
                    self.eq.put(("restart",))
                elif t == "new_req":
                    self.eq.put(("new_req",))
                elif t == "new_ok":
                    self.eq.put(("new_ok",))
                elif t == "resign":
                    self.eq.put(("peer_resign",))
                elif t == "bye":
                    self.eq.put(("lost", "对方离开了"))
                    break
        except Exception:
            pass
        self.eq.put(("lost", "连接已断开"))

    def disconnect(self):
        self.send_msg({"t": "bye"})
        self._net_reset()
        self.set_toast("已断开")

    def _net_reset(self):
        for s in (self.sock, self.conn):
            if s:
                try:
                    s.close()
                except Exception:
                    pass
        self.sock = None
        self.conn = None
        self.playing = False
        self.connecting = False
        self.my_stone = 0
        self.board = [[0] * N for _ in range(N)]
        self.game_over = False
        self.result = None
        self.resigned = False
        self.peer_resigned = False
        self.awaiting_new = False
        self.win_cells = None
        self.last_move = None
        self.turn = BLACK
        self.new_req_pending = False
        self.peer_name = ""
        self.peer_remark = ""
        self.keys.clear()
        self.arena_fx = []
        # 实时对战状态清(五子棋路径无 game 属性时也不受影响)
        if getattr(self, "game", "gomoku") in ("tank", "bomber"):
            self.my_idx = None
        # 象棋状态一并清(五子棋路径无 game 属性时也不受影响)
        if getattr(self, "game", "gomoku") == "xiangqi":
            self.xsel, self.xhints, self.x_last, self.x_check = None, [], None, False
            if xq is not None:
                self.xgame = xq.Xiangqi()
        self.render()

    # ---------- 事件队列 ----------
    def _poll(self):
        try:
            while True:
                ev = self.eq.get_nowait()
                self._handle(ev)
        except queue.Empty:
            pass
        self._keep_order()
        self._auto_idle()
        if self.toast and time.time() > self.toast_until:
            self.toast = None
            self.render()
        self.root.after(80, self._poll)

    def _keep_order(self):
        # 面板模式是单窗口(iw is root), lift 自己无意义且会跟 DWM 打架 → 跳过
        if not self.panel_open:
            try:
                self.iw.lift(self.root)
            except tk.TclError:
                pass
        if self.menu_win is not None:
            try:
                self.menu_win.lift()
            except tk.TclError:
                pass

    def _auto_idle(self):
        """5 秒无操作: 侧边菜单收起, 空闲棋盘回桌宠待机(对局中除外)"""
        if time.time() - self.last_active < IDLE_SECONDS:
            return
        if self.menu_win is not None:
            self.close_menu()
        if self.panel_open:
            return   # 游戏面板打开时不自动回桌宠(面板由用户显式关闭)
        if self.mode in ("board", "xboard"):
            if self.game_over and not self.new_req_pending:
                self.set_mode("pet")
            elif not self.playing and not self.connecting:
                self.set_mode("pet")
        elif self.mode == "arena":
            # 实时对局中不自动回桌宠; 结束后/未开局空闲才回
            if (not self.playing and not self.connecting) or (
                    self.game_over and not self.new_req_pending):
                self.set_mode("pet")
        if self.new_req_pending and time.time() > self.new_req_until:
            self.new_req_pending = False
            self.render()

    def _handle(self, ev):
        k = ev[0]
        if k == "toggle":
            if self.root.state() == "withdrawn":
                self.show()
            else:
                self.hide()
        elif k == "hotkey_fail":
            self.set_toast("⚠ Ctrl+Q 被占用, 用菜单[隐藏]")
        elif k == "port_busy":
            self.set_toast(f"⚠ 端口被占用: {ev[1][:30]}")
        elif k == "trigger":
            self.trigger_anim(ev[1])
        elif k == "conn_fail":
            self.connecting = False
            self.set_toast(f"⚠ 连不上: {ev[1][:36]}")
        elif k == "conn_ok":
            if not self.playing:
                self.playing = True
                if self.game in ("tank", "bomber"):
                    if self.arena is None:
                        self.arena_kind = self.game
                        self._arena_new_game(0)
                    self.set_mode("arena")
                    self._arena_start_loop()
                elif self.mode != "board" and self.mode != "xboard":
                    self.set_mode("xboard" if self.game == "xiangqi" else "board")
                else:
                    self.render()
        elif k == "gstart":
            # 实时对局正式开始: kind / 我的 idx / 地图 seed(双方一致)
            kind, idx, seed = ev[1], ev[2], ev[3]
            self.game = kind
            self.arena_kind = kind
            self.solo = False
            self.playing = True
            self.connecting = False
            self._arena_new_game(idx, seed)
            self.set_mode("arena")
            self._arena_start_loop()
            self.set_toast(f"对手 {self.peer_name or '已连接'} · 你{'先' if idx == 0 else '后'}手")
        elif k == "gstate":
            s = ev[1]
            if (self.arena is not None and self.playing and not self.game_over
                    and self.my_idx is not None and isinstance(s, dict)):
                self.arena.apply_state(1 - self.my_idx, s)
        elif k == "gfire":
            if self.arena is not None and self.arena_kind == "tank" and not self.game_over:
                idx = ev[1]
                if isinstance(idx, int) and 0 <= idx < 2:
                    self.arena.fire(idx)
        elif k == "gbomb":
            if self.arena is not None and self.arena_kind == "bomber" and not self.game_over:
                idx = ev[1]
                if isinstance(idx, int) and 0 <= idx < 2:
                    self.arena.place_bomb(idx)
        elif k == "ghit":
            # 被对方炮弹命中: 同步血量(本地 tick 也会判定, 以消息为准)
            if self.arena is not None and self.arena_kind == "tank":
                idx, hp = ev[1], ev[2]
                if isinstance(idx, int) and isinstance(hp, int):
                    t = self.arena.tanks[idx]
                    t.hp = hp
                    if hp <= 0:
                        t.alive = False
                    self.arena_fx.append(("hit", idx, hp))
        elif k == "gdead":
            if self.arena is not None and self.arena_kind == "bomber":
                idx = ev[1]
                if isinstance(idx, int) and 0 <= idx < 2:
                    self.arena.players[idx].alive = False
                    self.arena_fx.append(("dead", idx))
                    if self.arena.result is None:
                        self._arena_finish(1 - idx)
        elif k == "gnew_req":
            if self.game in ("tank", "bomber") and self.playing:
                if self.game_over:
                    self.send_msg({"t": "gnew_ok"})
                    self._arena_restart()
                else:
                    self.new_req_pending = True
                    self.new_req_until = time.time() + 10
                    self.render()
        elif k == "gnew_ok":
            if self.game in ("tank", "bomber") and self.playing and self.awaiting_new:
                self.awaiting_new = False
                self._arena_restart()
        elif k == "peer_name":
            self.peer_name = ev[1]
            self.render()
        elif k == "start_game":
            if not self.playing:
                self.playing = True
            if self.mode != "board":
                self.set_mode("board")
            self.connecting = False
            self.my_stone = ev[1]
            self.board = [[0] * N for _ in range(N)]
            self.game_over = False
            self.result = None
            self.resigned = False
            self.peer_resigned = False
            self.win_cells = None
            self.last_move = None
            self.turn = BLACK
            self.render()
        elif k == "remote_move":
            x, y = ev[1], ev[2]
            if (self.playing and not self.game_over and self.turn != self.my_stone
                    and isinstance(x, int) and isinstance(y, int)
                    and 0 <= x < N and 0 <= y < N and not self.board[y][x]):
                self.apply_move(x, y, WHITE if self.my_stone == BLACK else BLACK)
        elif k == "xstart_game":
            if not self.playing:
                self.playing = True
            if xq is not None:
                self.game = "xiangqi"
                if self.mode != "xboard":
                    self.set_mode("xboard")
                self.connecting = False
                self.my_stone = ev[1]
                self._xq_new_game()
                self.render()
        elif k == "xremote_move":
            f, t = ev[1], ev[2]
            if (self.playing and not self.game_over and self.game == "xiangqi"
                    and self.xgame and self.xgame.turn != self.my_stone
                    and isinstance(f, list) and isinstance(t, list)
                    and len(f) == 2 and len(t) == 2):
                mv = ((f[0], f[1]), (t[0], t[1]))
                if mv in self.xgame.legal_moves(self.xgame.turn):
                    self._xq_apply(mv)
        elif k == "xrestart":
            if self.game == "xiangqi" and self.playing and self.game_over:
                self._xq_do_restart()
        elif k == "xnew_req":
            if self.game == "xiangqi" and self.playing:
                if self.game_over:
                    self.send_msg({"t": "xnew_ok"})
                    self._xq_do_restart()
                else:
                    self.new_req_pending = True
                    self.new_req_until = time.time() + 10
                    self.render()
        elif k == "xnew_ok":
            if self.game == "xiangqi" and self.playing and self.awaiting_new:
                self.awaiting_new = False
                self._xq_do_restart()
        elif k == "xpeer_resign":
            if self.game == "xiangqi" and self.playing and not self.game_over:
                self.peer_resigned = True
                self._xq_finish("win")
        elif k == "restart":
            if self.playing and self.game_over:
                self._do_restart()
        elif k == "new_req":
            if self.playing and not self.game_over:
                self.new_req_pending = True
                self.new_req_until = time.time() + 10
                self.render()
            elif self.playing and self.game_over:
                self.send_msg({"t": "new_ok"})
                self._do_restart()
        elif k == "new_ok":
            if self.playing and self.awaiting_new:
                self.awaiting_new = False
                self._do_restart()
        elif k == "peer_resign":
            if self.playing and not self.game_over:
                self.peer_resigned = True
                self._finish("win")
        elif k == "render":
            self.render()
        elif k == "rescale":
            # 设置页改了桌宠大小: 清帧缓存(旧尺寸帧全部失效)并重排窗口
            self._anim_frames.clear()
            self._anim_lru.clear()
            self._apply_size()
            self.render()
        elif k == "pets_installed":
            self._pets_after_install(ev[1])
        elif k == "pets_failed":
            self.set_toast(f"⚠ 角色包下载失败: {ev[1]}")
        elif k == "lost":
            self._net_reset()
            self.set_toast(f"⚠ {ev[1] if len(ev) > 1 else ''}")

    # ---------- 显隐 ----------
    def hide(self):
        self.close_menu()
        self.root.withdraw()
        self.iw.withdraw()

    def show(self):
        self.root.deiconify()
        self.iw.deiconify()
        self.root.attributes("-topmost", True)
        self.iw.attributes("-topmost", True)
        self._keep_order()
        if self.mode == "pet":
            self._draw_pet_frame()
            self._start_anim()

    def quit_app(self):
        self.save_cfg()
        self.close_menu()
        if self.panel_open:
            self.close_game_panel()   # 恢复 self.root/iw 为主窗再销毁
        try:
            self.iw.destroy()
        except Exception:
            pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    port = DEFAULT_PORT
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            print("端口参数无效, 使用默认", DEFAULT_PORT)
    App(port).run()


if __name__ == "__main__":
    main()
