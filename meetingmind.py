#!/usr/bin/env python3
"""
MeetingMind - 智能会议纪要助手
主入口：系统托盘 + 全局热键 + 隐藏窗口启动
"""

import os
import sys
import threading
import webbrowser
import logging
from datetime import datetime

# 路径设置
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

# 日志
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(BASE_DIR, "meetingmind.log")),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("MeetingMind")

from config import FLASK_HOST, FLASK_PORT, APP_NAME, HOTKEY_START, HOTKEY_STOP, HOTKEY_TOGGLE
from ui.app import run as run_flask


def get_icon_path():
    """获取图标路径"""
    paths = [
        os.path.join(BASE_DIR, "assets", "icon.png"),
        os.path.join(BASE_DIR, "assets", "icon.ico"),
        os.path.join(BASE_DIR, "icon.png"),
    ]
    for p in paths:
        if os.path.exists(p):
            return p
    return None


def create_tray_icon():
    """创建系统托盘图标（兼容 macOS / Windows / Linux）"""
    icon_path = get_icon_path()

    # 尝试使用 pystray
    try:
        from pystray import Icon, Menu, MenuItem, MenuItem as MI
        import PIL.Image
        HAS_PYSTRAY = True
    except ImportError:
        HAS_PYSTRAY = False

    # 尝试使用 rumps（macOS 专用）
    try:
        import rumps
        HAS_RUMPS = True
    except ImportError:
        HAS_RUMPS = False

    return HAS_PYSTRAY, HAS_RUMPS, icon_path


def run_tray_pystray(flask_thread, on_quit):
    """使用 pystray 运行托盘（跨平台）"""
    import pystray
    from PIL import Image, ImageDraw

    # 生成图标图像
    def gen_icon():
        size = 64
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.ellipse([8, 8, 56, 56], fill=(79, 142, 247, 255))
        draw.rounded_rectangle([20, 16, 44, 40], radius=6, fill=(255, 255, 255, 255))
        draw.line([32, 40, 32, 50], fill=(255, 255, 255, 255), width=4)
        draw.line([22, 50, 42, 50], fill=(255, 255, 255, 255), width=4)
        return img

    icon_image = gen_icon()

    # 用列表包装，避免嵌套函数 global 声明问题
    _mgr = [_manager]  # 引用全局 _manager

    def get_meeting_manager():
        if _mgr[0] is None:
            from meeting.core import MeetingManager
            _mgr[0] = MeetingManager()
        return _mgr[0]

    def get_menu():
        is_recording = bool(_mgr[0] and _mgr[0].current_meeting
                             and _mgr[0].current_meeting.status == "recording")
        label = "🔴 录制中" if is_recording else "▶ 开始录制"

        return pystray.Menu(
            pystray.MenuItem(label, None, enabled=False),
            pystray.MenuItem("▶ 开始录制", lambda _: toggle_recording()),
            pystray.MenuItem("■ 停止录制", lambda _: stop_recording()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("🌐 打开界面", lambda _: open_ui()),
            pystray.MenuItem("📁 打开录音目录", lambda _: open_folder()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("❌ 退出", lambda _: quit_app()),
        )

    def update_menu(icon):
        icon.menu = get_menu()

    def toggle_recording():
        mgr = get_meeting_manager()
        if mgr.current_meeting and mgr.current_meeting.status == "recording":
            stop_recording()
        else:
            start_recording()
        if _tray_icon:
            update_menu(_tray_icon)

    def start_recording():
        mgr = get_meeting_manager()
        title = datetime.now().strftime("%m月%d日 %H:%M 会议")
        mgr.start_meeting(title=title)
        logger.info(f"开始录制: {title}")
        if _tray_icon:
            update_menu(_tray_icon)

    def stop_recording():
        mgr = _mgr[0]
        if mgr and mgr.current_meeting:
            mgr.stop_meeting()
            logger.info("录制已停止")
            if _tray_icon:
                update_menu(_tray_icon)

    def open_ui():
        webbrowser.open(f"http://{FLASK_HOST}:{FLASK_PORT}")

    def open_folder():
        from config import RECORDINGS_DIR
        webbrowser.open(f"file://{RECORDINGS_DIR}")

    def quit_app():
        stop_recording()
        if _flask_thread:
            import requests
            try:
                requests.get(f"http://{FLASK_HOST}:{FLASK_PORT}/shutdown", timeout=2)
            except Exception:
                pass
        on_quit()

    global _tray_icon
    _tray_icon = pystray.Icon(
        APP_NAME,
        icon_image,
        APP_NAME,
        menu=get_menu(),
    )
    _tray_icon.run()


def run_tray_rumps():
    """使用 rumps 运行托盘（macOS 原生）"""
    import rumps

    class MeetingMindApp(rumps.App):
        def __init__(self):
            super().__init__(APP_NAME, icon=None, template=True)
            self._mgr_ref = [_manager]  # 引用全局 _manager
            self.menu = [
                rumps.MenuItem("▶ 开始录制", callback=self.start_recording),
                rumps.MenuItem("■ 停止录制", callback=self.stop_recording),
                rumps.separator,
                rumps.MenuItem("🌐 打开界面", callback=lambda _: webbrowser.open(f"http://{FLASK_HOST}:{FLASK_PORT}")),
                rumps.MenuItem("📁 打开录音目录", callback=self.open_folder),
                rumps.separator,
                rumps.MenuItem("❌ 退出", callback=self.quit_app),
            ]
            self.is_recording = False

        def _get_mgr(self):
            if self._mgr_ref[0] is None:
                from meeting.core import MeetingManager
                self._mgr_ref[0] = MeetingManager()
            return self._mgr_ref[0]

        @rumps.clicked("▶ 开始录制")
        def start_recording(self, _):
            mgr = self._get_mgr()
            title = datetime.now().strftime("%m月%d日 %H:%M 会议")
            mgr.start_meeting(title=title)
            self.is_recording = True
            self.title = f"🔴 {APP_NAME}"
            logger.info(f"开始录制: {title}")

        @rumps.clicked("■ 停止录制")
        def stop_recording(self, _):
            mgr = self._mgr_ref[0]
            if mgr and mgr.current_meeting:
                mgr.stop_meeting()
                self.is_recording = False
                self.title = APP_NAME
                logger.info("录制已停止")

        @rumps.clicked("📁 打开录音目录")
        def open_folder(self, _):
            from config import RECORDINGS_DIR
            webbrowser.open(f"file://{RECORDINGS_DIR}")

        @rumps.clicked("❌ 退出")
        def quit_app(self, _):
            self.stop()

    app = MeetingMindApp()
    app.run()


def run_tray_fallback():
    """无托盘库时的降级方案：仅后台运行"""
    logger.warning("未安装系统托盘库，仅以后台模式运行")
    logger.info(f"请在浏览器打开: http://{FLASK_HOST}:{FLASK_PORT}")
    logger.info("按 Ctrl+C 退出")

    # 同时打开浏览器
    import webbrowser
    webbrowser.open(f"http://{FLASK_HOST}:{FLASK_PORT}")

    try:
        import time
        while True:
            time.sleep(10)
    except KeyboardInterrupt:
        logger.info("退出 MeetingMind")


def register_global_hotkeys(flask_port):
    """注册全局热键"""
    try:
        from keyboard import add_hotkey
        HAS_KEYBOARD = True
    except ImportError:
        HAS_KEYBOARD = False

    if not HAS_KEYBOARD:
        logger.warning("未安装 keyboard 库，全局热键不可用")
        return

    # 用列表包装避免 global 声明问题
    _mgr_ref = [_manager]

    def _get_mgr():
        if _mgr_ref[0] is None:
            from meeting.core import MeetingManager
            _mgr_ref[0] = MeetingManager()
        return _mgr_ref[0]

    def on_start():
        logger.info("热键触发: 开始录制")
        mgr = _get_mgr()
        title = datetime.now().strftime("%m月%d日 %H:%M 会议")
        mgr.start_meeting(title=title)
        logger.info(f"录制开始: {title}")

    def on_stop():
        logger.info("热键触发: 停止录制")
        mgr = _mgr_ref[0]
        if mgr and mgr.current_meeting:
            mgr.stop_meeting()
            logger.info("录制已停止")

    def on_toggle():
        mgr = _mgr_ref[0]
        if mgr and mgr.current_meeting and mgr.current_meeting.status == "recording":
            on_stop()
        else:
            on_start()

    try:
        add_hotkey(HOTKEY_START, on_start)
        add_hotkey(HOTKEY_STOP, on_stop)
        add_hotkey(HOTKEY_TOGGLE, on_toggle)
        logger.info(f"全局热键已注册: {HOTKEY_START}(开始) {HOTKEY_STOP}(停止) {HOTKEY_TOGGLE}(切换)")
    except Exception as e:
        logger.warning(f"注册热键失败: {e}")


# ─── 全局状态 ─────────────────────────────────────────────────
_manager = None
_tray_icon = None
_flask_thread = None


def main():
    global _manager, _flask_thread

    logger.info(f"启动 {APP_NAME} v1.0.0")
    logger.info(f"Web 界面: http://{FLASK_HOST}:{FLASK_PORT}")

    # 启动 Flask 服务（后台线程）
    flask_thread = threading.Thread(
        target=run_flask,
        kwargs={"host": FLASK_HOST, "port": FLASK_PORT},
        daemon=True
    )
    flask_thread.start()
    logger.info("Flask 服务已启动")

    # 等待 Flask 就绪
    import time
    time.sleep(1.5)

    # 自动打开浏览器
    webbrowser.open(f"http://{FLASK_HOST}:{FLASK_PORT}")
    logger.info("已打开浏览器")

    # 注册全局热键
    register_global_hotkeys(FLASK_PORT)

    # 启动系统托盘（根据可用库选择）
    def quit_callback():
        logger.info("退出 MeetingMind")
        sys.exit(0)

    try:
        run_tray_pystray(flask_thread, quit_callback)
    except Exception as e:
        logger.warning(f"pystray 启动失败: {e}，尝试 rumps…")
        try:
            run_tray_rumps()
        except Exception as e2:
            logger.warning(f"rumps 启动失败: {e2}，使用降级模式")
            run_tray_fallback()


if __name__ == "__main__":
    main()
