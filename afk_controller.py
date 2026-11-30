"""
AFK Controller - standalone Windows screen-tracking input helper.

Tracks a user-selected screen region with OpenCV template matching and can:
- cycle weapon keys 1,3,4,5,6,7,8,9,0
- send WASD movement based on target position (top-down mode)
- optionally steer the mouse toward the target (camera/aim mode)

Use only in games that permit input automation. This does not bypass anti-cheat
or interact with game memory/processes.
"""
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
import cv2
import numpy as np
import mss
import pyautogui

pyautogui.FAILSAFE = True  # Move mouse to top-left corner for PyAutoGUI failsafe.
pyautogui.PAUSE = 0

WEAPON_KEYS = ["1", "3", "4", "5", "6", "7", "8", "9", "0"]


class AFKController:
    def __init__(self, root):
        self.root = root
        self.root.title("AFK Controller")
        self.root.attributes("-topmost", True)
        self.root.resizable(False, False)

        self.running = False
        self.stop_event = threading.Event()
        self.tracking_event = threading.Event()
        self.worker = None
        self.weapon_thread = None

        self.template = None
        self.template_w = 0
        self.template_h = 0
        self.target_center = None
        self.last_frame_shape = None
        self.held_keys = set()
        self.weapon_enabled = tk.BooleanVar(value=True)
        self.movement_enabled = tk.BooleanVar(value=True)
        self.mouse_enabled = tk.BooleanVar(value=False)
        self.mode = tk.StringVar(value="Top-down WASD")
        self.weapon_interval = tk.DoubleVar(value=0.8)
        self.deadzone = tk.IntVar(value=45)
        self.move_speed = tk.DoubleVar(value=1.0)
        self.mouse_gain = tk.DoubleVar(value=0.08)
        self.status = tk.StringVar(value="Ready. Select a target first.")

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}
        frame = ttk.Frame(self.root, padding=10)
        frame.grid(row=0, column=0, sticky="nsew")

        ttk.Label(frame, text="AFK CONTROLLER", font=("Segoe UI", 13, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8)
        )

        ttk.Button(frame, text="1. Select target on screen", command=self.select_target).grid(
            row=1, column=0, columnspan=2, sticky="ew", **pad
        )

        ttk.Checkbutton(frame, text="Weapon cycling (1,3,4,5,6,7,8,9,0)",
                        variable=self.weapon_enabled).grid(row=2, column=0, columnspan=2, sticky="w", **pad)
        ttk.Label(frame, text="Weapon interval (seconds)").grid(row=3, column=0, sticky="w", **pad)
        ttk.Spinbox(frame, from_=0.15, to=10.0, increment=0.05, textvariable=self.weapon_interval,
                    width=8).grid(row=3, column=1, sticky="e", **pad)

        ttk.Separator(frame).grid(row=4, column=0, columnspan=2, sticky="ew", pady=7)

        ttk.Checkbutton(frame, text="Automatic character movement",
                        variable=self.movement_enabled).grid(row=5, column=0, columnspan=2, sticky="w", **pad)
        ttk.Label(frame, text="Movement mode").grid(row=6, column=0, sticky="w", **pad)
        ttk.Combobox(frame, textvariable=self.mode, values=["Top-down WASD", "Mouse steer + forward"],
                     state="readonly", width=23).grid(row=6, column=1, sticky="e", **pad)
        ttk.Label(frame, text="Deadzone (pixels)").grid(row=7, column=0, sticky="w", **pad)
        ttk.Spinbox(frame, from_=5, to=300, increment=5, textvariable=self.deadzone,
                    width=8).grid(row=7, column=1, sticky="e", **pad)
        ttk.Label(frame, text="Movement strength").grid(row=8, column=0, sticky="w", **pad)
        ttk.Scale(frame, from_=0.2, to=2.0, variable=self.move_speed, orient="horizontal",
                  length=140).grid(row=8, column=1, sticky="e", **pad)

        ttk.Checkbutton(frame, text="Mouse tracking / camera steering",
                        variable=self.mouse_enabled).grid(row=9, column=0, columnspan=2, sticky="w", **pad)
        ttk.Label(frame, text="Mouse sensitivity").grid(row=10, column=0, sticky="w", **pad)
        ttk.Scale(frame, from_=0.01, to=0.3, variable=self.mouse_gain, orient="horizontal",
                  length=140).grid(row=10, column=1, sticky="e", **pad)

        ttk.Separator(frame).grid(row=11, column=0, columnspan=2, sticky="ew", pady=7)

        buttons = ttk.Frame(frame)
        buttons.grid(row=12, column=0, columnspan=2, sticky="ew", pady=5)
        ttk.Button(buttons, text="START", command=self.start).grid(row=0, column=0, padx=3)
        ttk.Button(buttons, text="PAUSE", command=self.pause).grid(row=0, column=1, padx=3)
        ttk.Button(buttons, text="STOP", command=self.stop).grid(row=0, column=2, padx=3)

        ttk.Label(frame, textvariable=self.status, wraplength=310, foreground="#1b5e20").grid(
            row=13, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 2)
        )
        ttk.Label(frame, text="Emergency: STOP button or move mouse to top-left corner.",
                  wraplength=310, foreground="#8a3b12").grid(
            row=14, column=0, columnspan=2, sticky="w", padx=8, pady=(3, 0)
        )

    def capture_screen(self):
        with mss.mss() as sct:
            mon = sct.monitors[1]  # Primary display
            shot = np.array(sct.grab(mon))
            frame = cv2.cvtColor(shot, cv2.COLOR_BGRA2BGR)
            return frame, mon

    def select_target(self):
        if self.running:
            messagebox.showinfo("Pause first", "Stop or pause automation before selecting a target.")
            return
        try:
            frame, _ = self.capture_screen()
            roi = cv2.selectROI("Select the moving target, then press ENTER (ESC cancels)",
                                frame, showCrosshair=True, fromCenter=False)
            cv2.destroyAllWindows()
            x, y, w, h = map(int, roi)
            if w < 8 or h < 8:
                self.status.set("Target selection cancelled.")
                return
            self.template = frame[y:y+h, x:x+w].copy()
            self.template_h, self.template_w = self.template.shape[:2]
            self.target_center = (x + w // 2, y + h // 2)
            self.status.set(f"Target selected ({w} x {h}). Press START.")
        except Exception as exc:
            messagebox.showerror("Screen capture error", str(exc))

    def start(self):
        if self.running:
            return
        if self.template is None:
            messagebox.showwarning("Select a target", "Click 'Select target on screen' first.")
            return
        self.stop_event.clear()
        self.running = True
        self.worker = threading.Thread(target=self.track_loop, daemon=True)
        self.worker.start()
        self.weapon_thread = threading.Thread(target=self.weapon_loop, daemon=True)
        self.weapon_thread.start()
        self.status.set("Running. Keep the game visible on the primary monitor.")

    def pause(self):
        if self.running:
            self.stop()
            self.status.set("Paused. Press START to resume.")

    def release_all(self):
        for key in list(self.held_keys):
            try:
                pyautogui.keyUp(key)
            except Exception:
                pass
        self.held_keys.clear()

    def stop(self):
        self.running = False
        self.stop_event.set()
        self.release_all()
        try:
            pyautogui.keyUp("w")
            pyautogui.keyUp("a")
            pyautogui.keyUp("s")
            pyautogui.keyUp("d")
        except Exception:
            pass
        self.status.set("Stopped.")

    def weapon_loop(self):
        index = 0
        while self.running and not self.stop_event.is_set():
            if self.weapon_enabled.get():
                key = WEAPON_KEYS[index % len(WEAPON_KEYS)]
                try:
                    pyautogui.press(key)
                except Exception:
                    pass
                index += 1
            try:
                interval = max(0.15, min(10.0, float(self.weapon_interval.get())))
            except Exception:
                interval = 0.8
            self.stop_event.wait(interval)

    def set_keys(self, desired):
        desired = set(desired)
        for key in self.held_keys - desired:
            pyautogui.keyUp(key)
        for key in desired - self.held_keys:
            pyautogui.keyDown(key)
        self.held_keys = desired

    def track_loop(self):
        miss_count = 0
        while self.running and not self.stop_event.is_set():
            try:
                frame, mon = self.capture_screen()
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                template_gray = cv2.cvtColor(self.template, cv2.COLOR_BGR2GRAY)

                # Search around last known position first; expand to full screen after misses.
                fh, fw = gray.shape
                if self.target_center and miss_count < 8:
                    cx, cy = self.target_center
                    radius = min(500, 140 + miss_count * 60)
                    x1 = max(0, cx - radius - self.template_w // 2)
                    y1 = max(0, cy - radius - self.template_h // 2)
                    x2 = min(fw, cx + radius + self.template_w // 2)
                    y2 = min(fh, cy + radius + self.template_h // 2)
                    search = gray[y1:y2, x1:x2]
                    offset_x, offset_y = x1, y1
                else:
                    search = gray
                    offset_x, offset_y = 0, 0

                if search.shape[0] < self.template_h or search.shape[1] < self.template_w:
                    miss_count += 1
                    self.stop_event.wait(0.08)
                    continue

                result = cv2.matchTemplate(search, template_gray, cv2.TM_CCOEFF_NORMED)
                _, score, _, loc = cv2.minMaxLoc(result)
                if score < 0.55:
                    miss_count += 1
                    self.set_keys([])
                    if miss_count > 20:
                        self._set_status("Target lost. Reacquiring...")
                    self.stop_event.wait(0.08)
                    continue

                miss_count = 0
                x = offset_x + loc[0]
                y = offset_y + loc[1]
                self.target_center = (x + self.template_w // 2, y + self.template_h // 2)

                if self.movement_enabled.get():
                    self.apply_movement(self.target_center, fw, fh)
                else:
                    self.set_keys([])

                if self.mouse_enabled.get():
                    self.apply_mouse(self.target_center, fw, fh)

                self._set_status(f"Tracking target (match {score:.2f}).")
                self.stop_event.wait(0.04)
            except pyautogui.FailSafeException:
                self.stop()
                self._set_status("Emergency stop activated.")
                break
            except Exception as exc:
                self.set_keys([])
                self._set_status(f"Tracking error: {exc}")
                self.stop_event.wait(0.2)
        self.set_keys([])

    def apply_movement(self, target, width, height):
        tx, ty = target
        dx = tx - width / 2
        dy = ty - height / 2
        dz = max(5, int(self.deadzone.get()))
        keys = []

        if self.mode.get() == "Top-down WASD":
            if dx > dz: keys.append("d")
            elif dx < -dz: keys.append("a")
            if dy > dz: keys.append("s")
            elif dy < -dz: keys.append("w")
        else:
            # Typical third-person/FPS approximation: move forward and steer camera horizontally.
            keys.append("w")
        self.set_keys(keys)

    def apply_mouse(self, target, width, height):
        dx = target[0] - width / 2
        dy = target[1] - height / 2
        dz = max(5, int(self.deadzone.get()))
        if abs(dx) < dz and abs(dy) < dz:
            return
        gain = max(0.01, min(0.3, float(self.mouse_gain.get())))
        mx = int(max(-35, min(35, dx * gain)))
        my = int(max(-25, min(25, dy * gain)))
        if mx or my:
            pyautogui.moveRel(mx, my, duration=0)

    def _set_status(self, value):
        self.root.after(0, lambda: self.status.set(value))

    def close(self):
        self.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = AFKController(root)
    root.mainloop()


if __name__ == "__main__":
    main()
