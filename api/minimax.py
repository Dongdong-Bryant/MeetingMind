import base64
import os
import json
import time
import threading
import requests

sys_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys
sys.path.insert(0, sys_path)

from config import MINIMAX_BASE_URL, MINIMAX_API_KEY, MINIMAX_GROUP_ID, STT_MODEL


class MiniMaxAPI:
    """MiniMax API 封装：STT 语音转写 + Chat 对话"""

    def __init__(self, base_url=None, api_key=None, group_id=None):
        self.base_url = (base_url or MINIMAX_BASE_URL).rstrip("/")
        self.api_key = api_key or MINIMAX_API_KEY
        self.group_id = group_id or MINIMAX_GROUP_ID
        self._session = requests.Session()
        self._session.headers.update({
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        })

    # ─── 语音转文字 ────────────────────────────────────────────

    def transcribe_audio(self, audio_path=None, audio_bytes=None,
                         language="zh", delay=0):
        """
        将音频文件转为文字
        audio_path: wav 文件路径（二选一）
        audio_bytes: 音频字节数据（二选一）
        language: 语言，zh/en
        delay: 延迟（秒），用于模拟实时流
        """
        if delay > 0:
            time.sleep(delay)

        # 构造 multipart 请求
        if audio_path:
            files = {"file": open(audio_path, "rb")}
        elif audio_bytes:
            files = {"file": ("audio.wav", audio_bytes, "audio/wav")}
        else:
            raise ValueError("必须提供 audio_path 或 audio_bytes")

        data = {
            "model": STT_MODEL,
            "language": language,
        }

        # 通过 CC Switch 代理时使用 OpenAI 兼容格式
        # STT 使用 v1/audio/transcriptions
        url = f"{self.base_url}/v1/audio/transcriptions"

        try:
            # 先尝试 OpenAI 兼容格式
            resp = self._session.post(url, files=files, data=data, timeout=120)
            if resp.status_code == 200:
                result = resp.json()
                return result.get("text", "")
            else:
                # 尝试 MiniMax 原生格式
                files = {"file": open(audio_path, "rb")} if audio_path else \
                    {"file": ("audio.wav", audio_bytes, "audio/wav")}
                url_native = f"{self.base_url}/v1/speech/识别"
                resp = self._session.post(url_native, files=files, timeout=120)
                if resp.status_code == 200:
                    return resp.text.strip()
                return f"[转写失败 {resp.status_code}]: {resp.text[:200]}"
        except Exception as e:
            return f"[转写异常]: {str(e)}"
        finally:
            if audio_path and "open" in locals():
                files["file"].close()

    def transcribe_realtime(self, pcm_bytes, sample_rate=16000):
        """
        实时转写 PCM 数据流（发送短音频片段）
        返回转写文本或空字符串
        """
        import wave
        import io as sio

        # 将 PCM bytes 包装为 WAV 格式（in-memory）
        buffer = sio.BytesIO()
        with wave.open(buffer, 'wb') as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        buffer.seek(0)
        wav_bytes = buffer.read()

        return self.transcribe_audio(audio_bytes=wav_bytes, delay=0)

    # ─── 生成会议纪要 ──────────────────────────────────────────

    def generate_meeting_minutes(self, transcript_text,
                                  meeting_title=None,
                                  participants=None,
                                  callback=None):
        """
        根据转写文本生成专业会议纪要
        transcript_text: 完整转写文本
        meeting_title: 会议标题（可选）
        participants: 参会人列表（可选）
        callback: 生成过程中的回调函数
        """
        prompt = self._build_minutes_prompt(
            transcript_text, meeting_title, participants
        )

        url = f"{self.base_url}/v1/chat/completions"

        messages = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content": prompt}
        ]

        try:
            resp = self._session.post(
                url,
                json={
                    "model": "MiniMax-M2.7",
                    "messages": messages,
                    "max_tokens": 4096,
                    "temperature": 0.3,
                    "stream": True,
                },
                stream=True,
                timeout=180
            )

            if resp.status_code != 200:
                return {
                    "error": f"API 请求失败 ({resp.status_code}): {resp.text[:200]}"
                }

            # 流式读取
            full_content = ""
            for line in resp.iter_lines():
                if not line:
                    continue
                line = line.decode("utf-8")
                if line.startswith("data: "):
                    data_str = line[6:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        delta = data.get("choices", [{}])[0].get("delta", {}).get("content", "")
                        if delta:
                            full_content += delta
                            if callback:
                                callback(delta)
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue

            return {
                "content": full_content,
                "success": True
            }

        except Exception as e:
            return {
                "error": f"生成失败: {str(e)}",
                "success": False
            }

    def generate_minutes_sync(self, transcript_text,
                               meeting_title=None,
                               participants=None):
        """同步版本（非流式）"""
        prompt = self._build_minutes_prompt(
            transcript_text, meeting_title, participants
        )

        url = f"{self.base_url}/v1/chat/completions"

        try:
            resp = self._session.post(
                url,
                json={
                    "model": "MiniMax-M2.7",
                    "messages": [
                        {"role": "system", "content": self._system_prompt()},
                        {"role": "user", "content": prompt}
                    ],
                    "max_tokens": 4096,
                    "temperature": 0.3,
                },
                timeout=180
            )

            if resp.status_code != 200:
                return {
                    "content": None,
                    "error": f"API 请求失败 ({resp.status_code}): {resp.text[:200]}"
                }

            result = resp.json()
            content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
            return {"content": content, "success": True}

        except Exception as e:
            return {"content": None, "error": str(e), "success": False}

    # ─── 提示词构建 ────────────────────────────────────────────

    @staticmethod
    def _system_prompt():
        return """你是一个专业的会议纪要助手。请根据会议转写文本，生成结构完整、专业规范的会议纪要。

要求：
1. 提取关键信息：会议主题、参会人员、时间地点
2. 列出所有讨论要点（按主题分类）
3. 明确标注每个议题的结论和决议
4. 提取所有行动项，包含：任务内容、负责人（若提到）、截止时间（若提到）
5. 记录遗留问题和下一步计划
6. 用中文输出，格式清晰，使用 Markdown

输出结构：
# 会议纪要

## 基本信息
## 会议摘要
## 讨论要点
## 决议与结论
## 行动项
## 遗留问题
## 下一步计划"""

    @staticmethod
    def _build_minutes_prompt(transcript, title=None, participants=None):
        parts = []
        if title:
            parts.append(f"会议标题：{title}")
        if participants:
            parts.append(f"参会人员：{', '.join(participants)}")
        parts.append(f"\n会议转写内容如下：\n{transcript}")
        return "\n".join(parts)


# ─── 快速测试 ─────────────────────────────────────────────────

if __name__ == "__main__":
    api = MiniMaxAPI()

    # 测试对话
    print("测试 MiniMax API 连接...")
    result = api.generate_minutes_sync(
        "张总：大家好，今天开个周会。李明：上周完成了用户调研。王芳：调研显示用户对性能最关注。张总：好，下周重点优化性能。",
        meeting_title="产品周会",
        participants=["张总", "李明", "王芳"]
    )
    if result.get("success"):
        print("✅ API 正常")
        print(result["content"][:500])
    else:
        print(f"❌ 失败: {result.get('error')}")
