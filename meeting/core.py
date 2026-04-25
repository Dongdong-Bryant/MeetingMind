import os
import json
import time
import threading
import datetime
import hashlib
import queue
from dataclasses import dataclass, field, asdict
from typing import Callable, Optional, List

sys_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys
sys.path.insert(0, sys_path)

from config import RECORDINGS_DIR, MEETINGS_DIR, SAMPLE_RATE, CHUNK_SIZE
from audio.recorder import AudioRecorder
from api.minimax import MiniMaxAPI


@dataclass
class MeetingSegment:
    """录音片段：包含音频文件和对应转写"""
    index: int
    audio_path: str
    transcript: str = ""
    start_time: float = 0.0
    end_time: float = 0.0
    status: str = "pending"  # pending / transcribing / done / error


@dataclass
class Meeting:
    """完整会议对象"""
    id: str
    title: str
    start_time: str  # ISO 格式
    end_time: Optional[str] = None
    participants: List[str] = field(default_factory=list)
    audio_file: str = ""
    segments: List[dict] = field(default_factory=list)
    transcript: str = ""  # 完整转写
    minutes: str = ""     # 生成的会议纪要
    status: str = "recording"  # recording / processing / done / error
    error: str = ""

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(**d)


class MeetingManager:
    """
    会议管理器：
    1. 控制录音（开始/停止）
    2. 定期转写录音片段
    3. 生成会议纪要
    4. 持久化存储
    """

    # 转写周期（秒）：每隔这么久截取一段音频去转写
    TRANSCRIBE_INTERVAL = 30

    def __init__(self, api: MiniMaxAPI = None):
        self.api = api or MiniMaxAPI()
        self.recorder = AudioRecorder(sample_rate=SAMPLE_RATE,
                                       chunk_size=CHUNK_SIZE)
        self.current_meeting: Optional[Meeting] = None
        self._transcribe_thread = None
        self._stop_transcribe = False
        self.self_check_interval = 10  # 秒：实时转写检查频率
        self.realtime_queue = queue.Queue()

        # 回调
        self.on_transcript_update: Optional[Callable] = None
        self.on_minutes_update: Optional[Callable] = None
        self.on_status_change: Optional[Callable] = None
        self.on_segment_done: Optional[Callable] = None
        self.on_error: Optional[Callable] = None

    # ─── 生命周期 ────────────────────────────────────────────

    def start_meeting(self, title: str = None,
                      participants: List[str] = None) -> Meeting:
        """开始一个新会议"""
        if self.current_meeting and self.current_meeting.status == "recording":
            raise RuntimeError("当前有会议正在录制中，请先停止")

        ts = datetime.datetime.now()
        meeting_id = ts.strftime("%Y%m%d_%H%M%S") + "_" + \
                     hashlib.md5(str(time.time()).encode()).hexdigest()[:6]

        if title is None:
            title = ts.strftime("%m月%d日 %H:%M 会议")

        self.current_meeting = Meeting(
            id=meeting_id,
            title=title,
            start_time=ts.isoformat(),
            participants=participants or [],
        )

        # 开始录音
        audio_file = self.recorder.start(
            output_path=os.path.join(RECORDINGS_DIR, f"meeting_{meeting_id}.wav")
        )
        self.current_meeting.audio_file = audio_file

        # 启动转写线程
        self._stop_transcribe = False
        self._transcribe_thread = threading.Thread(
            target=self._transcribe_loop, daemon=True
        )
        self._transcribe_thread.start()

        self._notify("status_change", "recording")
        return self.current_meeting

    def stop_meeting(self) -> Meeting:
        """停止当前会议"""
        if not self.current_meeting:
            raise RuntimeError("没有正在录制的会议")

        # 停止录音
        audio_path = self.recorder.stop()

        # 停止转写线程
        self._stop_transcribe = True
        if self._transcribe_thread:
            self._transcribe_thread.join(timeout=5)

        # 处理最后一段音频
        self._transcribe_remaining()

        # 合并转写
        self._merge_transcript()

        # 更新状态
        self.current_meeting.end_time = datetime.datetime.now().isoformat()
        self.current_meeting.status = "processing"

        self._notify("status_change", "processing")
        self._save_meeting()

        return self.current_meeting

    def generate_minutes(self, callback: Callable = None) -> str:
        """生成会议纪要（异步）"""
        if not self.current_meeting:
            raise RuntimeError("没有会议记录")

        if not self.current_meeting.transcript.strip():
            return ""

        self.current_meeting.status = "generating"

        def _stream_callback(delta):
            self.current_meeting.minutes += delta
            if self.on_minutes_update:
                self.on_minutes_update(delta)

        result = self.api.generate_meeting_minutes(
            transcript_text=self.current_meeting.transcript,
            meeting_title=self.current_meeting.title,
            participants=self.current_meeting.participants,
            callback=_stream_callback
        )

        if result.get("success"):
            self.current_meeting.status = "done"
            self.current_meeting.minutes = result["content"]
            self._save_meeting()
        else:
            self.current_meeting.status = "error"
            self.current_meeting.error = result.get("error", "未知错误")
            if self.on_error:
                self.on_error(result.get("error"))

        self._notify("status_change", self.current_meeting.status)
        return self.current_meeting.minutes

    def generate_minutes_sync(self) -> str:
        """同步版本"""
        if not self.current_meeting:
            raise RuntimeError("没有会议记录")
        if not self.current_meeting.transcript.strip():
            return ""

        self.current_meeting.status = "generating"
        result = self.api.generate_minutes_sync(
            transcript_text=self.current_meeting.transcript,
            meeting_title=self.current_meeting.title,
            participants=self.current_meeting.participants
        )

        if result.get("success"):
            self.current_meeting.minutes = result["content"]
            self.current_meeting.status = "done"
            self._save_meeting()
        else:
            self.current_meeting.error = result.get("error", "")
            self.current_meeting.status = "error"

        self._notify("status_change", self.current_meeting.status)
        return self.current_meeting.minutes or ""

    # ─── 离线处理：已有音频文件 ─────────────────────────────────

    def process_audio_file(self, audio_path: str,
                           title: str = None,
                           participants: List[str] = None) -> Meeting:
        """直接处理一个已有的音频文件"""
        ts = datetime.datetime.now()
        meeting_id = ts.strftime("%Y%m%d_%H%M%S") + "_" + \
                     hashlib.md5(str(time.time()).encode()).hexdigest()[:6]

        self.current_meeting = Meeting(
            id=meeting_id,
            title=title or os.path.basename(audio_path),
            start_time=ts.isoformat(),
            end_time=ts.isoformat(),
            participants=participants or [],
            audio_file=audio_path,
            status="processing",
        )

        # 在后台线程处理
        threading.Thread(target=self._process_audio_bg, daemon=True).start()
        return self.current_meeting

    def _process_audio_bg(self):
        """后台处理音频文件"""
        try:
            from audio.recorder import read_wav_pcm
            pcm_bytes, sr = read_wav_pcm(self.current_meeting.audio_file)
            transcript = self.api.transcribe_audio(
                audio_bytes=pcm_bytes
            )
            self.current_meeting.transcript = transcript
            self.generate_minutes_sync()
        except Exception as e:
            self.current_meeting.status = "error"
            self.current_meeting.error = str(e)
            self._notify("error", str(e))

    # ─── 历史会议 ─────────────────────────────────────────────

    def load_meeting(self, meeting_id: str) -> Optional[Meeting]:
        """从磁盘加载历史会议"""
        path = os.path.join(MEETINGS_DIR, f"{meeting_id}.json")
        if not os.path.exists(path):
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return Meeting.from_dict(data)

    def list_meetings(self) -> List[Meeting]:
        """列出所有历史会议"""
        meetings = []
        if not os.path.exists(MEETINGS_DIR):
            return meetings
        for fname in os.listdir(MEETINGS_DIR):
            if fname.endswith(".json"):
                path = os.path.join(MEETINGS_DIR, fname)
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                meetings.append(Meeting.from_dict(data))
        return sorted(meetings, key=lambda m: m.start_time, reverse=True)

    # ─── 内部实现 ────────────────────────────────────────────

    def _transcribe_loop(self):
        """定期转写线程"""
        segment_index = 0
        last_check_time = time.time()
        self._current_segment_audio = []

        # 收集音频回调
        def on_chunk(pcm_data, timestamp):
            self._current_segment_audio.append(pcm_data)
            self.realtime_queue.put(("chunk", timestamp))

        self.recorder.on_audio_chunk = on_chunk

        while not self._stop_transcribe:
            time.sleep(1)

            elapsed = time.time() - last_check_time
            if elapsed >= self.TRANSCRIBE_INTERVAL:
                last_check_time = time.time()

                if self._current_segment_audio:
                    # 合并并保存片段
                    pcm_data = b"".join(self._current_segment_audio)
                    self._current_segment_audio = []

                    seg = self._save_and_transcribe(pcm_data, segment_index)
                    segment_index += 1

                    if seg:
                        self.current_meeting.segments.append(seg)
                        self._notify("segment_done", seg)

    def _save_and_transcribe(self, pcm_data: bytes, index: int) -> Optional[dict]:
        """保存一个音频片段并转写"""
        import wave
        import io

        # 写入临时 WAV
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        seg_path = os.path.join(RECORDINGS_DIR, f"seg_{self.current_meeting.id}_{index}_{ts}.wav")

        buffer = io.BytesIO()
        with wave.open(buffer, 'wb') as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(pcm_data)
        buffer.seek(0)

        with open(seg_path, 'wb') as f:
            f.write(buffer.read())

        seg = {
            "index": index,
            "audio_path": seg_path,
            "transcript": "",
            "start_time": time.time() - self.TRANSCRIBE_INTERVAL,
            "end_time": time.time(),
            "status": "transcribing"
        }

        # 转写（同步）
        try:
            text = self.api.transcribe_audio(audio_path=seg_path)
            seg["transcript"] = text
            seg["status"] = "done"

            # 更新实时显示
            self._notify("transcript_update", text)
        except Exception as e:
            seg["status"] = "error"
            seg["transcript"] = f"[转写失败] {str(e)}"

        return seg

    def _transcribe_remaining(self):
        """处理剩余的音频"""
        if self._current_segment_audio:
            pcm_data = b"".join(self._current_segment_audio)
            seg = self._save_and_transcribe(pcm_data, len(self.current_meeting.segments))
            if seg:
                self.current_meeting.segments.append(seg)

    def _merge_transcript(self):
        """合并所有片段的转写"""
        parts = []
        for seg in self.current_meeting.segments:
            if seg.get("transcript"):
                parts.append(seg["transcript"])
        self.current_meeting.transcript = "\n\n".join(parts)

    def _save_meeting(self):
        """保存会议到磁盘"""
        os.makedirs(MEETINGS_DIR, exist_ok=True)
        path = os.path.join(MEETINGS_DIR, f"{self.current_meeting.id}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.current_meeting.to_dict(), f, ensure_ascii=False, indent=2)

    def _notify(self, event, data):
        callbacks = {
            "transcript_update": self.on_transcript_update,
            "minutes_update": self.on_minutes_update,
            "status_change": self.on_status_change,
            "segment_done": self.on_segment_done,
            "error": self.on_error,
        }
        cb = callbacks.get(event)
        if cb:
            try:
                cb(data)
            except Exception as e:
                print(f"[MeetingManager] 回调异常 ({event}): {e}")

    def add_participant(self, name: str):
        """中途添加参会人"""
        if self.current_meeting and name not in self.current_meeting.participants:
            self.current_meeting.participants.append(name)
