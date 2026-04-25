import os

# MiniMax API配置
# 从环境变量读取，或使用 CC Switch 本地代理
MINIMAX_BASE_URL = os.environ.get("MINIMAX_BASE_URL", "http://127.0.0.1:15721")
MINIMAX_API_KEY = os.environ.get("MINIMAX_API_KEY", "PROXY_MANAGED")
MINIMAX_GROUP_ID = os.environ.get("MINIMAX_GROUP_ID", "")

# 录音配置
SAMPLE_RATE = 16000
CHANNELS = 1
CHUNK_SIZE = 4096

# 应用配置
APP_NAME = "MeetingMind"
APP_VERSION = "1.0.0"
FLASK_HOST = "127.0.0.1"
FLASK_PORT = 18765

# 录音文件存储
RECORDINGS_DIR = os.path.join(os.path.expanduser("~"), "MeetingMind_Recordings")
MEETINGS_DIR = os.path.join(os.path.expanduser("~"), "MeetingMind_Meetings")
os.makedirs(RECORDINGS_DIR, exist_ok=True)
os.makedirs(MEETINGS_DIR, exist_ok=True)

# 全局热键
HOTKEY_START = "ctrl+alt+r"
HOTKEY_STOP = "ctrl+alt+s"
HOTKEY_TOGGLE = "ctrl+alt+m"

# MiniMax STT 模型
STT_MODEL = "speech-01"
