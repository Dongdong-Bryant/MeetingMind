import io
import wave
import threading
import numpy as np
from datetime import datetime

try:
    import sounddevice as sd
    HAS_SOUNDDEVICE = True
except ImportError:
    HAS_SOUNDDEVICE = False

try:
    import pyaudio
    HAS_PYAUDIO = True
except ImportError:
    HAS_PYAUDIO = False

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import SAMPLE_RATE, CHANNELS, CHUNK_SIZE, RECORDINGS_DIR


class AudioRecorder:
    """跨平台音频录制器，支持 WAV 实时流"""

    def __init__(self, sample_rate=SAMPLE_RATE, channels=CHANNELS, chunk_size=CHUNK_SIZE):
        self.sample_rate = sample_rate
        self.channels = channels
        self.chunk_size = chunk_size
        self._running = False
        self._thread = None
        self._frames = []
        self._raw_frames = []  # 保存原始 PCM 数据用于实时流
        self._lock = threading.Lock()
        self._bytes_per_sample = 2  # 16-bit

        # 录音文件
        self._current_file = None
        self._current_wav = None

        # 回调
        self.on_audio_chunk = None  # (pcm_data, timestamp)

    # ─── 公开 API ────────────────────────────────────────────

    def start(self, output_path=None):
        """开始录制，返回 wav 文件路径"""
        if self._running:
            return

        if output_path is None:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_path = os.path.join(RECORDINGS_DIR, f"recording_{ts}.wav")

        self._current_file = output_path
        self._frames = []
        self._raw_frames = []
        self._running = True

        self._thread = threading.Thread(target=self._record_loop, daemon=True)
        self._thread.start()
        return output_path

    def stop(self):
        """停止录制，返回 wav 文件路径"""
        if not self._running:
            return None

        self._running = False
        if self._thread:
            self._thread.join(timeout=3)

        # 写入 WAV 文件
        if self._frames and self._current_file:
            self._write_wav(self._current_file, self._frames)

        path = self._current_file
        self._current_file = None
        return path

    def is_recording(self):
        return self._running

    def get_latest_pcm(self, seconds=30):
        """获取最近 N 秒的 PCM 数据（字节串），用于实时转写"""
        with self._lock:
            if not self._raw_frames:
                return b""
            # 取最后 N 秒的数据
            max_frames = int(self.sample_rate * seconds / self.chunk_size)
            recent = self._raw_frames[-max_frames:]
            return b"".join(recent)

    # ─── 内部实现 ────────────────────────────────────────────

    def _record_loop(self):
        """在子线程中执行录音"""
        if HAS_SOUNDDEVICE:
            self._record_sounddevice()
        elif HAS_PYAUDIO:
            self._record_pyaudio()
        else:
            raise RuntimeError("未找到音频库，请安装 sounddevice 或 pyaudio")

    def _record_sounddevice(self):
        """使用 sounddevice 录音"""
        q = sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype='int16',
            blocksize=self.chunk_size,
            device=None,
            callback=self._sd_callback
        )
        with q:
            while self._running:
                sd.sleep(int(self.chunk_size * 1000 / self.sample_rate))

    def _sd_callback(self, indata, frames, time_info, status):
        """sounddevice 回调"""
        if status:
            print(f"[Audio] 录音状态警告: {status}", flush=True)
        pcm_bytes = indata.tobytes()
        with self._lock:
            self._frames.append(pcm_bytes)
            self._raw_frames.append(pcm_bytes)
        if self.on_audio_chunk:
            self.on_audio_chunk(pcm_bytes, time_info.inputBufferAdcTime)

    def _record_pyaudio(self):
        """使用 pyaudio 录音"""
        p = pyaudio.PyAudio()
        stream = p.open(
            format=pyaudio.paInt16,
            channels=self.channels,
            rate=self.sample_rate,
            input=True,
            frames_per_buffer=self.chunk_size,
            stream_callback=self._pa_callback
        )
        stream.start_stream()
        while self._running:
            import time; time.sleep(0.1)
        stream.stop_stream()
        stream.close()
        p.terminate()

    def _pa_callback(self, in_data, frame_count, time_info, status):
        """pyaudio 回调"""
        with self._lock:
            self._frames.append(in_data)
            self._raw_frames.append(in_data)
        if self.on_audio_chunk:
            self.on_audio_chunk(in_data, time_info.currentTime)
        return (in_data, pyaudio.paContinue)

    def _write_wav(self, path, frames):
        """将 frames 写入 WAV 文件"""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with wave.open(path, 'wb') as wf:
            wf.setnchannels(self.channels)
            wf.setsampwidth(self._bytes_per_sample)
            wf.setframerate(self.sample_rate)
            wf.writeframes(b"".join(frames))


# ─── 音频文件转 PCM ───────────────────────────────────────────

def read_wav_pcm(wav_path):
    """读取 wav 文件，返回 (pcm_bytes, sample_rate)"""
    with wave.open(wav_path, 'rb') as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())

    # 转为标准格式（16-bit 单声道 16kHz）
    audio_data = np.frombuffer(frames, dtype=np.int16)
    if n_channels == 2:
        audio_data = audio_data[::2]  # 取左声道

    # 重采样（如果需要）
    if framerate != SAMPLE_RATE:
        try:
            import scipy.signal as signal
            num_samples = int(len(audio_data) * SAMPLE_RATE / framerate)
            audio_data = signal.resample(audio_data, num_samples)
        except Exception:
            pass

    return audio_data.astype(np.int16).tobytes(), SAMPLE_RATE


# ─── 麦克风设备检测 ─────────────────────────────────────────

def list_devices():
    """列出所有音频输入设备"""
    if HAS_SOUNDDEVICE:
        return sd.query_devices()
    return []


if __name__ == "__main__":
    print("可用音频设备:")
    for d in list_devices():
        print(f"  [{d['name']}] 输入通道: {d['max_input_channels']}")
