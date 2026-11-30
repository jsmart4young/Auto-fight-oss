import ctypes
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
import cv2
import mss
import numpy as np

# ==============================================================================
# WINDOWS HARDWARE INPUT (SendInput with Scan Codes for 3D Games)
# ==============================================================================
user32 = ctypes.windll.user32

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
MOUSEEVENTF_MOVE = 0x0001

SCAN_CODES = {
    'w': 0x11, 'a': 0x1E, 's': 0x1F, 'd': 0x20,
    '1': 0x02, '2': 0x03, '3': 0x04, '4': 0x05,
    '5': 0x06, '6': 0x07, '7': 0x08, '8': 0x09,
    '9': 0x0A, '0': 0x0B
}

ULONG_PTR = ctypes.POINTER(ctypes.c_ulong)


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUTunion(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_ulong),
        ("union", _INPUTunion),
    ]


class InputController:
    def __init__(self):
        self.held_keys = set()
        self.lock = threading.Lock()

    def key_down(self, key: str):
        sc = SCAN_CODES.get(key.lower())
        if sc is None:
            return
        with self.lock:
            if key in self.held_keys:
                return
            extra = ctypes.c_ulong(0)
            ii_ = _INPUTunion()
            ii_.ki = KEYBDINPUT(0, sc, KEYEVENTF_SCANCODE, 0, ctypes.pointer(extra))
            x = INPUT(INPUT_KEYBOARD, ii_)
            user32.SendInput(1, ctypes.byref(x), ctypes.sizeof(x))
            self.held_keys.add(key)

    def key_up(self, key: str):
        sc = SCAN_CODES.get(key.lower())
        if sc is None:
            return
        with self.lock:
            extra = ctypes.c_ulong(0)
            ii_ = _INPUTunion()
            ii_.ki = KEYBDINPUT(
                0, sc, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0, ctypes.pointer(extra)
            )
            x = INPUT(INPUT_KEYBOARD, ii_)
            user32.SendInput(1, ctypes.byref(x), ctypes.sizeof(x))
            self.held_keys.discard(key)

    def tap_key(self, key: str, duration: float = 0.04):
        self.key_down(key)
        time.sleep(duration)
        self.key_up(key)

    def move_mouse_relative(self, dx: int, dy: int):
        if dx == 0 and dy == 0:
            return
        extra = ctypes.c_ulong(0)
        ii_ = _INPUTunion()
        ii_.mi = MOUSEINPUT(int(dx), int(dy), 0, MOUSEEVENTF_MOVE, 0, ctypes.pointer(extra))
        x = INPUT(INPUT_MOUSE, ii_)
        user32.SendInput(1, ctypes.byref(x), ctypes.sizeof(x))

    def release_all(self):
        for key in list(SCAN_CODES.keys()):
            self.key_up(key)
        with self.lock:
            self.held_keys.clear()


# ==============================================================================
# SCREEN REGION SELECTOR (Drag box over target on screen)
# ==============================================================================
class TargetSelectorOverlay:
    def __init__(self, parent, callback):
        self.callback = callback
        self.top = tk.Toplevel(parent)
        self.top.attributes("-fullscreen", True)
        self.top.attributes("-alpha", 0.35)
        self.top.attributes("-topmost", True)
        self.top.configure(bg="black")
        self.top.config(cursor="cross")

        self.canvas = tk.Canvas(self.top, bg="black", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.start_x = 0
        self.start_y = 0
        self.rect = None

        self.canvas.create_text(
            self.top.winfo_screenwidth() // 2,
            60,
            text="DRAG A BOX AROUND YOUR TARGET (Press ESC to cancel)",
            fill="#00FF66",
            font=("Segoe UI", 16, "bold"),
        )

        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.top.bind("<Escape>", lambda e: self.top.destroy())

    def on_press(self, event):
        self.start_x = event.x
        self.start_y = event.y
        self.rect = self.canvas.create_rectangle(
            self.start_x, self.start_y, self.start_x, self.start_y,
            outline="#00FF66", width=2
        )

    def on_drag(self, event):
        if self.rect:
            self.canvas.coords(self.rect, self.start_x, self.start_y, event.x, event.y)

    def on_release(self, event):
        x1 = min(self.start_x, event.x)
        y1 = min(self.start_y, event.y)
        x2 = max(self.start_x, event.x)
        y2 = max(self.start_y, event.y)
        self.top.destroy()

        if (x2 - x1) >= 10 and (y2 - y1) >= 10:
            self.top.after(150, lambda: self.capture_template(x1, y1, x2 - x1, y2 - y1))

    def capture_template(self, left, top, width, height):
        with mss.mss() as sct:
            monitor = {"left": int(left), "top": int(top), "width": int(width), "height": int(height)}
            img = np.array(sct.grab(monitor))
            gray = cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
            self.callback(gray, (left, top, width, height))


# ==============================================================================
# MAIN AFK CONTROLLER ENGINE & FLOATING OVERLAY
# ==============================================================================
class AFKControllerApp:
    WEAPON_SEQUENCE = ['1', '3', '4', '5', '6', '7', '8', '9', '0']

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("AFK Gaming Controller")
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.92)
        self.root.configure(bg="#181A1F")
        self.root.resizable(False, False)

        self.inputs = InputController()

        # State flags
        self.running = False
        self.paused = False
        self.stop_event = threading.Event()

        # Feature toggles
        self.var_afk_mode = tk.BooleanVar(value=True)
        self.var_tracking = tk.BooleanVar(value=True)
        self.var_movement = tk.BooleanVar(value=True)
        self.var_mouse = tk.BooleanVar(value=True)
        self.var_weapons = tk.BooleanVar(value=True)

        # Tunable parameters
        self.var_weapon_interval = tk.DoubleVar(value=2.0)
        self.var_move_speed = tk.DoubleVar(value=0.85)
        self.var_track_freq = tk.IntVar(value=30)
        self.var_mouse_sens = tk.DoubleVar(value=0.35)
        self.var_detect_thresh = tk.DoubleVar(value=0.65)
        self.var_reacquire_delay = tk.DoubleVar(value=3.0)

        # Tracking state
        self.template = None
        self.target_pos = None
        self.prev_target_pos = None
        self.target_velocity = (0.0, 0.0)
        self.last_seen_time = 0.0
        self.target_locked = False
        self.status_text = tk.StringVar(value="STATUS: IDLE (F12 = Emergency Stop)")

        self._build_ui()
        self._start_hotkey_listener()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#181A1F")
        style.configure("TLabel", background="#181A1F", foreground="#E6E8EC", font=("Segoe UI", 9))
        style.configure("Header.TLabel", background="#181A1F", foreground="#61AFEF", font=("Segoe UI", 10, "bold"))
        style.configure("TCheckbutton", background="#181A1F", foreground="#E6E8EC", font=("Segoe UI", 9))

        main = ttk.Frame(self.root, padding=10)
        main.pack(fill=tk.BOTH, expand=True)

        # Status Banner
        lbl_status = tk.Label(
            main, textvariable=self.status_text, bg="#21252B", fg="#98C379",
            font=("Segoe UI", 9, "bold"), pady=5, padx=6
        )
        lbl_status.pack(fill=tk.X, pady=(0, 8))

        # Main Control Buttons
        btn_frame = ttk.Frame(main)
        btn_frame.pack(fill=tk.X, pady=(0, 8))

        tk.Button(
            btn_frame, text="START", bg="#2E7D32", fg="white", font=("Segoe UI", 9, "bold"),
            width=9, relief="flat", command=self.start_automation
        ).pack(side=tk.LEFT, padx=2)

        tk.Button(
            btn_frame, text="PAUSE", bg="#D97706", fg="white", font=("Segoe UI", 9, "bold"),
            width=9, relief="flat", command=self.toggle_pause
        ).pack(side=tk.LEFT, padx=2)

        tk.Button(
            btn_frame, text="STOP (F12)", bg="#C62828", fg="white", font=("Segoe UI", 9, "bold"),
            width=11, relief="flat", command=self.emergency_stop
        ).pack(side=tk.LEFT, padx=2)

        # Target Selector Button
        tk.Button(
            main, text="Select Target on Screen", bg="#2563EB", fg="white",
            font=("Segoe UI", 9, "bold"), relief="flat", pady=4,
            command=self.open_target_selector
        ).pack(fill=tk.X, pady=(0, 8))

        # Feature Toggles
        ttk.Label(main, text="AUTOMATION MODULES", style="Header.TLabel").pack(anchor="w")
        toggles = [
            ("AFK Farming Master Mode", self.var_afk_mode),
            ("Visual Object Tracking", self.var_tracking),
            ("Automatic Pursuit (WASD)", self.var_movement),
            ("Camera Mouse Control", self.var_mouse),
