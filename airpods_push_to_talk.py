#!/usr/bin/env python3
"""AirPods push-to-talk microphone switch for Windows.

The program shows the AirPods capture endpoint while a shortcut is held and
hides it when the shortcut is released. It uses only the Python standard
library and calls the same Windows audio-policy operation used by the Sound
control panel.
"""

import ctypes
from ctypes import wintypes
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk


CREATE_NO_WINDOW = 0x08000000
VK = {
    "SPACE": 0x20, "TAB": 0x09, "ENTER": 0x0D, "ESC": 0x1B,
    "BACKSPACE": 0x08, "DELETE": 0x2E, "INSERT": 0x2D,
    "HOME": 0x24, "END": 0x23, "PAGEUP": 0x21, "PAGEDOWN": 0x22,
    "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
    "RALT": 0xA5, "LALT": 0xA4, "ALT": 0xA4,
    "RCTRL": 0xA3, "LCTRL": 0xA2, "CTRL": 0xA2,
    "RSHIFT": 0xA1, "LSHIFT": 0xA0, "SHIFT": 0xA0,
    "LWIN": 0x5B, "RWIN": 0x5C, "WIN": 0x5B,
}
for _i in range(1, 13):
    VK[f"F{_i}"] = 0x6F + _i
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    VK[_c] = ord(_c)

MODIFIER_GROUPS = {
    "CTRL": {0xA2, 0xA3},
    "SHIFT": {0xA0, 0xA1},
    "ALT": {0xA4, 0xA5},
    "WIN": {0x5B, 0x5C},
}
MODIFIER_NAMES = {value: name for name, values in MODIFIER_GROUPS.items() for value in values}
MODIFIER_NAMES.update({0xA5: "RAlt", 0xA4: "LAlt", 0xA3: "RCtrl", 0xA2: "LCtrl",
                       0xA1: "RShift", 0xA0: "LShift", 0x5B: "LWin", 0x5C: "RWin"})


def run_hidden(command):
    return subprocess.run(command, capture_output=True, text=True,
                          creationflags=CREATE_NO_WINDOW, encoding="utf-8",
                          errors="replace")


def find_airpods_capture_endpoint():
    # 0.0.1 MMDEVAPI endpoints are capture endpoints. We deliberately do not
    # target the 0.0.0 playback endpoints or the Hands-Free playback endpoint.
    ps = r"""
$e = Get-PnpDevice -Class AudioEndpoint -ErrorAction SilentlyContinue |
  Where-Object { $_.FriendlyName -match 'AirPods' -and $_.InstanceId -match '\{0\.0\.1\.' } |
  Select-Object -First 1
if ($e) { $e.InstanceId }
"""
    result = run_hidden(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                         "-Command", ps])
    value = result.stdout.strip().splitlines()
    return value[-1].strip() if value else ""


def set_endpoint_visibility(instance_id, visible):
    if not instance_id:
        raise RuntimeError("没有找到 AirPods 的录音端点")

    # The Sound control panel hides/shows an endpoint through IPolicyConfig's
    # SetEndpointVisibility. PnP disable/enable is not equivalent and can turn
    # an MMDevice audio endpoint into a phantom device.
    prefix = "SWD\\MMDEVAPI\\"
    if instance_id.upper().startswith(prefix):
        endpoint_id = instance_id[len(prefix):]
    else:
        endpoint_id = instance_id
    safe_id = endpoint_id.replace("'", "''")
    source = r'''
using System;
using System.Runtime.InteropServices;
public static class AirPodsAudioPolicy {
  [ComImport, Guid("870af99c-171d-4f9e-af0d-e63df40c2bc9")]
  private class PolicyConfigClient {}
  [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown),
   Guid("f8679f50-850a-41cf-9c72-430f290290c8")]
  private interface IPolicyConfig {
    int GetMixFormat(string id, IntPtr format);
    int GetDeviceFormat(string id, bool def, IntPtr format);
    int ResetDeviceFormat(string id);
    int SetDeviceFormat(string id, IntPtr endpointFormat, IntPtr mixFormat);
    int GetProcessingPeriod(string id, bool def, IntPtr defPeriod, IntPtr minPeriod);
    int SetProcessingPeriod(string id, IntPtr period);
    int GetShareMode(string id, IntPtr mode);
    int SetShareMode(string id, IntPtr mode);
    int GetPropertyValue(string id, bool store, IntPtr key, IntPtr value);
    int SetPropertyValue(string id, bool store, IntPtr key, IntPtr value);
    int SetDefaultEndpoint(string id, int role);
    int SetEndpointVisibility(string id, int visible);
  }
  public static int SetVisibility(string id, int visible) {
    try {
      var policy = (IPolicyConfig)new PolicyConfigClient();
      return policy.SetEndpointVisibility(id, visible);
    } catch (Exception ex) {
      return Marshal.GetHRForException(ex);
    }
  }
}
'''
    ps = "$src = @'\n" + source + "\n'@\nAdd-Type $src\n" \
         + "$hr = [AirPodsAudioPolicy]::SetVisibility('" + safe_id + "', " \
         + ("1" if visible else "0") + ")\n" \
         + "if ($hr -lt 0) { throw ('HRESULT=0x{0:X8}' -f ($hr -band 0xffffffff)) }"
    result = run_hidden(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                         "-Command", ps])
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(("显示" if visible else "隐藏") + " AirPods 麦克风失败：" + detail)


def parse_shortcut(text):
    parts = [p.strip().upper().replace(" ", "") for p in text.split("+") if p.strip()]
    if not parts:
        raise ValueError("快捷键不能为空")
    trigger_name = parts[-1]
    if trigger_name not in VK:
        raise ValueError("不支持的按键：" + trigger_name)
    mods = []
    for part in parts[:-1]:
        if part not in MODIFIER_GROUPS:
            raise ValueError("组合键中的修饰键必须是 Ctrl、Shift、Alt 或 Win")
        mods.append(part)
    return mods, VK[trigger_name]


def display_vk(vk):
    if vk == 0xA5:
        return "RAlt"
    if vk in MODIFIER_NAMES:
        return MODIFIER_NAMES[vk]
    for name, value in VK.items():
        if value == vk:
            return name.title() if len(name) > 1 else name
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    return f"VK_{vk:02X}"


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]


class KeyboardHook:
    WH_KEYBOARD_LL = 13
    WM_KEYDOWN = 0x0100
    WM_KEYUP = 0x0101
    WM_SYSKEYDOWN = 0x0104
    WM_SYSKEYUP = 0x0105
    WM_QUIT = 0x0012
    LLKHF_INJECTED = 0x00000010
    KEYEVENTF_KEYUP = 0x00000002
    CALLBACK = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    def __init__(self, app):
        self.app = app
        self.down = set()
        self.hotkey_active = False
        self.forwarded_keys = []
        self.forward_thread = None
        self.thread = None
        self.thread_id = None
        self.hook_id = None
        self.callback = self.CALLBACK(self._callback)

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        if self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, self.WM_QUIT, 0, 0)
        if self.thread:
            self.thread.join(timeout=2)

    def _run(self):
        user32 = ctypes.windll.user32
        user32.SetWindowsHookExW.argtypes = [
            ctypes.c_int, self.CALLBACK, ctypes.c_void_p, wintypes.DWORD
        ]
        user32.SetWindowsHookExW.restype = ctypes.c_void_p
        user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL
        user32.CallNextHookEx.argtypes = [
            ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
        ]
        user32.CallNextHookEx.restype = ctypes.c_long
        self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        # The callback lives in this Python process, not in a native DLL.
        # Passing GetModuleHandleW(None) makes Windows look for a DLL module
        # that does not exist and SetWindowsHookExW fails with ERROR_MOD_NOT_FOUND.
        self.hook_id = user32.SetWindowsHookExW(self.WH_KEYBOARD_LL, self.callback,
                                                None, 0)
        if not self.hook_id:
            self.app.ui_queue.put(("error", "无法安装全局键盘钩子"))
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWindowsHookEx(self.hook_id)

    def _callback(self, n_code, w_param, l_param):
        suppress = False
        if n_code == 0:
            data = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            # Do not feed our delayed synthetic key back into the hotkey
            # state machine. It is intended for the input method only.
            if data.flags & self.LLKHF_INJECTED:
                return self._call_next(n_code, w_param, l_param)
            vk = int(data.vkCode)
            is_down = w_param in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN)
            is_up = w_param in (self.WM_KEYUP, self.WM_SYSKEYUP)
            if is_down:
                self.down.add(vk)
            elif is_up:
                self.down.discard(vk)

            if self.app.capture_mode:
                if is_down and (vk not in MODIFIER_NAMES or vk == 0xA5):
                    names = []
                    for group, values in MODIFIER_GROUPS.items():
                        if self.down.intersection(values) and vk not in values:
                            names.append(group.title())
                    if vk in MODIFIER_NAMES and vk not in (0xA5,):
                        names = [display_vk(vk)]
                        trigger = None
                    else:
                        trigger = display_vk(vk)
                    if trigger:
                        names.append(trigger)
                    self.app.ui_queue.put(("captured", "+".join(names)))
                    self.app.capture_mode = False
                elif is_down and vk == 0xA5:
                    self.app.ui_queue.put(("captured", "RAlt"))
                    self.app.capture_mode = False
            else:
                # In exclusive mode, prevent another global hotkey listener
                # (such as an input method) from seeing the same key event.
                suppress = self._handle_hotkey(vk, is_down, is_up)
        if suppress:
            return 1
        return self._call_next(n_code, w_param, l_param)

    def _call_next(self, n_code, w_param, l_param):
        user32 = ctypes.windll.user32
        user32.CallNextHookEx.argtypes = [
            ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
        ]
        user32.CallNextHookEx.restype = ctypes.c_long
        return user32.CallNextHookEx(self.hook_id, n_code, w_param, l_param)

    def _handle_hotkey(self, vk, is_down, is_up):
        try:
            mods, trigger = parse_shortcut(self.app.shortcut_text)
        except Exception:
            return False
        involved = vk == trigger or any(vk in MODIFIER_GROUPS[m] for m in mods)
        required_down = all(self.down.intersection(MODIFIER_GROUPS[m]) for m in mods)
        if is_down and vk == trigger and required_down and not self.hotkey_active:
            self.hotkey_active = True
            self.app.request_device(True)
            if self.app.doubao_link_mode:
                self._start_doubao_forward(mods, trigger)
        if is_up and (vk == trigger or any(vk in MODIFIER_GROUPS[m] for m in mods)):
            if self.hotkey_active:
                self.hotkey_active = False
                if self.app.doubao_link_mode:
                    self._release_doubao_forward()
                self.app.request_device(False)
        return bool((self.app.exclusive_hotkey or self.app.doubao_link_mode) and involved)

    def _select_modifier_keys(self, mods):
        selected = []
        for group in mods:
            pressed = sorted(self.down.intersection(MODIFIER_GROUPS[group]))
            selected.append(pressed[0] if pressed else min(MODIFIER_GROUPS[group]))
        return selected

    def _start_doubao_forward(self, mods, trigger):
        modifier_keys = self._select_modifier_keys(mods)

        def forward_after_ready():
            if not self.app.device_ready.wait(timeout=5.0):
                self.app.ui_queue.put(("error", "AirPods 麦克风切换超时，未启动豆包录音"))
                return
            # Endpoint visibility returns before the Bluetooth HFP profile is
            # always ready. Give Windows a short settling window before
            # starting Doubao's recorder.
            time.sleep(0.35)
            if not self.hotkey_active:
                return
            keys = modifier_keys + [trigger]
            self.forwarded_keys = keys
            self._send_keys(keys, key_up=False)

        self.forward_thread = threading.Thread(target=forward_after_ready, daemon=True)
        self.forward_thread.start()

    def _release_doubao_forward(self):
        keys = self.forwarded_keys
        self.forwarded_keys = []
        if keys:
            # Release the trigger first, then any modifiers.
            self._send_keys(keys, key_up=True)

    @staticmethod
    def _send_keys(keys, key_up):
        user32 = ctypes.windll.user32
        user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE,
                                       wintypes.DWORD, ctypes.c_size_t]
        user32.keybd_event.restype = None
        flags = KeyboardHook.KEYEVENTF_KEYUP if key_up else 0
        sequence = list(reversed(keys)) if key_up else list(keys)
        for vk in sequence:
            user32.keybd_event(vk, 0, flags, 0)

    def cancel_doubao_forward(self):
        self.hotkey_active = False
        self._release_doubao_forward()


class TrayController:
    """Run the notification icon in a small WinForms helper process.

    Keeping the Windows tray callback outside Python avoids a Python 3.13/Tk
    native-callback crash.  The helper sends only ``show`` or ``exit`` over a
    localhost socket, which the Tk thread consumes through ``ui_queue``.
    """

    def __init__(self, app):
        self.app = app
        self.server = None
        self.listener = None
        self.stop_event = threading.Event()
        self.process = None

    def start(self):
        if self.process and self.process.poll() is None:
            return
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tray_helper.ps1")
        resources = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources")
        icon_path = os.path.join(resources, "airpods_mic_link.ico")
        if not os.path.isfile(script):
            raise RuntimeError("找不到托盘组件：" + script)
        if not os.path.isfile(icon_path):
            raise RuntimeError("找不到托盘图标：" + icon_path)
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(4)
        self.server.settimeout(0.5)
        port = self.server.getsockname()[1]
        self.stop_event.clear()
        self.listener = threading.Thread(target=self._listen, daemon=True)
        self.listener.start()
        self.process = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-WindowStyle", "Hidden", "-File", script,
             "-Port", str(port), "-ParentPid", str(os.getpid()),
             "-IconPath", icon_path],
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _listen(self):
        while not self.stop_event.is_set():
            try:
                connection, _ = self.server.accept()
            except (socket.timeout, OSError):
                continue
            try:
                command = connection.recv(64).decode("ascii", errors="ignore").strip()
                if command in ("show", "exit"):
                    self.app.ui_queue.put(("tray", command))
            finally:
                connection.close()

    def stop(self):
        self.stop_event.set()
        if self.server is not None:
            try:
                self.server.close()
            except OSError:
                pass
            self.server = None
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self.process.kill()
            self.process = None


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("AirPods Mic Link")
        self.root.resizable(False, False)
        resources = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources")
        icon_path = os.path.join(resources, "airpods_mic_link.ico")
        icon_png = os.path.join(resources, "airpods_mic_link_icon.png")
        self.window_icon = None
        try:
            if os.path.isfile(icon_path):
                self.root.iconbitmap(icon_path)
            if os.path.isfile(icon_png):
                self.window_icon = tk.PhotoImage(file=icon_png)
                self.root.iconphoto(True, self.window_icon)
        except tk.TclError:
            # The program remains usable if Windows/Tk cannot load an icon.
            self.window_icon = None
        self.ui_queue = queue.Queue()
        self.capture_mode = False
        self.exclusive_hotkey = True
        self.doubao_link_mode = True
        self.device_ready = threading.Event()
        self.device_id = ""
        self.desired_state = False
        self.state_lock = threading.Lock()
        self.worker = None
        self.tray = None
        self.exiting = False
        self.shortcut_var = tk.StringVar(value="RAlt")
        self.shortcut_text = "RAlt"
        self.shortcut_var.trace_add("write", self._shortcut_changed)
        self.device_var = tk.StringVar(value="正在扫描 AirPods 录音端点…")
        self.status_var = tk.StringVar(value="启动后默认关闭麦克风")

        frame = ttk.Frame(root, padding=14)
        frame.grid(sticky="nsew")
        ttk.Label(frame, text="AirPods 录音端点：").grid(row=0, column=0, sticky="w")
        ttk.Label(frame, textvariable=self.device_var, width=58).grid(row=1, column=0, columnspan=3, sticky="w")
        ttk.Button(frame, text="重新扫描", command=self.refresh_device).grid(row=0, column=2, sticky="e")

        ttk.Separator(frame).grid(row=2, column=0, columnspan=3, sticky="ew", pady=10)
        ttk.Label(frame, text="按住快捷键启用麦克风，松开后禁用：").grid(row=3, column=0, columnspan=3, sticky="w")
        ttk.Entry(frame, textvariable=self.shortcut_var, width=20).grid(row=4, column=0, sticky="w", pady=6)
        ttk.Button(frame, text="捕获快捷键", command=self.start_capture).grid(row=4, column=1, sticky="w", padx=6)
        ttk.Label(frame, text="例如：RAlt、F9、Ctrl+Space；Fn无法单独捕获").grid(row=4, column=2, sticky="w")

        self.exclusive_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            frame,
            text="独占快捷键（拦截按键，避免输入法同时响应）",
            variable=self.exclusive_var,
            command=self._exclusive_changed,
        ).grid(row=5, column=0, columnspan=3, sticky="w")
        self.doubao_link_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            frame,
            text="豆包一键联动（先切换麦克风，再启动豆包语音）",
            variable=self.doubao_link_var,
            command=self._doubao_link_changed,
        ).grid(row=6, column=0, columnspan=3, sticky="w")

        ttk.Button(frame, text="开启麦克风", command=lambda: self.request_device(True)).grid(row=7, column=0, pady=8, sticky="w")
        ttk.Button(frame, text="关闭麦克风", command=lambda: self.request_device(False)).grid(row=7, column=1, pady=8, sticky="w")
        ttk.Label(frame, textvariable=self.status_var, foreground="#245b2a").grid(row=8, column=0, columnspan=3, sticky="w")
        ttk.Label(frame, text="关闭窗口会隐藏到右下角托盘；从托盘菜单可显示窗口或退出程序。", foreground="#666666").grid(row=9, column=0, columnspan=3, sticky="w", pady=(8, 0))

        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self.refresh_device()
        self.keyboard = KeyboardHook(self)
        self.keyboard.start()
        self.root.after(100, self.process_ui_queue)

    def refresh_device(self):
        found = find_airpods_capture_endpoint()
        self.device_id = found
        if found:
            self.device_var.set(found)
            self.status_var.set("已找到 AirPods 录音端点；当前默认关闭")
            self.request_device(False)
        else:
            self.device_var.set("未找到，请先连接 AirPods Pro")
            self.status_var.set("等待 AirPods 连接")

    def start_capture(self):
        self.capture_mode = True
        self.status_var.set("请按普通键或组合键；Fn键本身无法被Windows识别")

    def _shortcut_changed(self, *_):
        # Keep a plain string for the keyboard-hook thread. Tk variables must
        # only be read from the Tk thread.
        self.shortcut_text = self.shortcut_var.get()

    def _exclusive_changed(self):
        self.exclusive_hotkey = bool(self.exclusive_var.get())

    def _doubao_link_changed(self):
        self.doubao_link_mode = bool(self.doubao_link_var.get())
        if self.doubao_link_mode:
            # Link mode must own the physical shortcut until the audio profile
            # is ready; otherwise Doubao starts recording too early.
            self.exclusive_hotkey = True
            self.exclusive_var.set(True)
            self.status_var.set("豆包联动已开启：请按住设置的快捷键开始语音输入")

    def request_device(self, enabled):
        if not self.device_id:
            self.ui_queue.put(("error", "没有找到 AirPods 录音端点，请先连接耳机后重新扫描"))
            return
        with self.state_lock:
            self.desired_state = enabled
            if enabled:
                self.device_ready.clear()
            else:
                self.device_ready.clear()
            if self.worker and self.worker.is_alive():
                return
            self.worker = threading.Thread(target=self._device_worker, daemon=True)
            self.worker.start()

    def _device_worker(self):
        current = None
        while True:
            with self.state_lock:
                desired = self.desired_state
                device_id = self.device_id
            if desired == current:
                return
            try:
                set_endpoint_visibility(device_id, desired)
                current = desired
                if desired:
                    self.device_ready.set()
                else:
                    self.device_ready.clear()
                self.ui_queue.put(("status", "麦克风已启用" if desired else "麦克风已关闭，保持高音质播放"))
            except Exception as exc:
                self.ui_queue.put(("error", str(exc)))
                return

    def process_ui_queue(self):
        try:
            while True:
                item = self.ui_queue.get_nowait()
                if item[0] == "status":
                    self.status_var.set(item[1])
                elif item[0] == "error":
                    self.status_var.set(item[1])
                elif item[0] == "captured":
                    self.shortcut_var.set(item[1])
                    self.status_var.set("快捷键已设置为 " + item[1])
                elif item[0] == "tray":
                    if item[1] == "show":
                        self.show_window()
                    elif item[1] == "exit":
                        self.exit_program()
        except queue.Empty:
            pass
        self.root.after(100, self.process_ui_queue)

    def hide_to_tray(self):
        if self.exiting:
            return
        if self.tray is None:
            self.tray = TrayController(self)
        try:
            self.tray.start()
        except Exception as exc:
            self.tray = None
            self.status_var.set("托盘图标创建失败：" + str(exc))
            return
        self.root.withdraw()

    def show_window(self):
        if self.exiting:
            return
        try:
            self.root.state("normal")
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            # A queued tray click can arrive while the application is closing.
            pass

    def exit_program(self):
        if self.exiting:
            return
        self.exiting = True
        self.keyboard.cancel_doubao_forward()
        try:
            if self.device_id:
                set_endpoint_visibility(self.device_id, False)
        except Exception:
            pass
        self.keyboard.stop()
        if self.tray is not None:
            self.tray.stop()
            self.tray = None
        self.root.destroy()

    # Kept for compatibility with callers that used the previous close method.
    def close(self):
        self.exit_program()


def main():
    if os.name != "nt":
        raise SystemExit("此程序只支持 Windows")
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
