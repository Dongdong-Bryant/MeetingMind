import os
import sys
import threading
import time
import datetime

sys_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, sys_path)

from flask import Flask, render_template_string, request, jsonify, Response
from meeting.core import MeetingManager
from export.exporter import export_meeting, MeetingExporter

app = Flask(__name__, static_folder=None)
app.config['JSON_AS_ASCII'] = False

# 全局管理器
manager = None
_server_thread = None
_flask_app = None


def init_manager():
    global manager
    if manager is None:
        manager = MeetingManager()


# ─── SSE 事件流 ────────────────────────────────────────────────

def sse_stream():
    """SSE 流：推送实时更新到前端"""
    import queue
    q = queue.Queue()

    def on_transcript_update(text):
        q.put(f"event: transcript\ndata: {text}\n\n")

    def on_minutes_update(delta):
        q.put(f"event: minutes_delta\ndata: {delta}\n\n")

    def on_status_change(status):
        q.put(f"event: status\ndata: {status}\n\n")

    def on_segment_done(seg):
        q.put(f"event: segment\ndata: {seg.get('transcript','')}\n\n")

    if manager:
        old_transcript = manager.on_transcript_update
        old_minutes = manager.on_minutes_update
        old_status = manager.on_status_change
        old_segment = manager.on_segment_done

        manager.on_transcript_update = on_transcript_update
        manager.on_minutes_update = on_minutes_update
        manager.on_status_change = on_status_change
        manager.on_segment_done = on_segment_done

        try:
            while True:
                try:
                    msg = q.get(timeout=30)
                    yield msg
                except queue.Empty:
                    yield f"event: heartbeat\ndata: \n\n"
                    # 恢复旧回调
                    manager.on_transcript_update = old_transcript
                    manager.on_minutes_update = old_minutes
                    manager.on_status_change = old_status
                    manager.on_segment_done = old_segment
                    break
        except GeneratorExit:
            manager.on_transcript_update = old_transcript
            manager.on_minutes_update = old_minutes
            manager.on_status_change = old_status
            manager.on_segment_done = old_segment


# ─── 页面路由 ─────────────────────────────────────────────────

HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MeetingMind - 智能会议助手</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}

  :root {{
    --primary: #4f8ef7;
    --danger: #e53935;
    --success: #43a047;
    --bg: #f0f4f8;
    --card: #ffffff;
    --text: #1a1a2e;
    --text-light: #666;
    --border: #e0e6ed;
    --radius: 12px;
  }}

  body {{
    font-family: -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif;
    background: var(--bg);
    color: var(--text);
    min-height: 100vh;
  }}

  /* 顶部导航 */
  header {{
    background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
    color: white;
    padding: 0 32px;
    height: 60px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    position: fixed;
    top: 0; left: 0; right: 0;
    z-index: 100;
    box-shadow: 0 2px 20px rgba(0,0,0,0.2);
  }}
  .logo {{ font-size: 20px; font-weight: 700; display: flex; align-items: center; gap: 10px; }}
  .logo .icon {{ font-size: 24px; }}
  .header-right {{ display: flex; align-items: center; gap: 16px; font-size: 13px; color: rgba(255,255,255,0.7); }}
  .header-right .dot {{ width: 8px; height: 8px; border-radius: 50%; background: #43a047; }}

  /* 主容器 */
  .container {{
    max-width: 1400px;
    margin: 0 auto;
    padding: 80px 32px 40px;
  }}

  /* 录制控制卡片 */
  .control-card {{
    background: var(--card);
    border-radius: var(--radius);
    padding: 32px;
    box-shadow: 0 4px 24px rgba(0,0,0,0.06);
    margin-bottom: 24px;
    display: flex;
    align-items: center;
    gap: 32px;
    flex-wrap: wrap;
  }}

  .rec-status {{
    display: flex;
    align-items: center;
    gap: 12px;
    flex: 1;
    min-width: 300px;
  }}
  .rec-indicator {{
    width: 56px; height: 56px;
    border-radius: 50%;
    display: flex; align-items: center; justify-content: center;
    font-size: 24px;
    transition: all 0.3s;
    cursor: pointer;
    border: 3px solid var(--border);
  }}
  .rec-indicator.idle {{ background: #f5f5f5; }}
  .rec-indicator.recording {{
    background: #ffebee;
    border-color: var(--danger);
    animation: pulse 1.5s infinite;
  }}
  .rec-indicator.processing {{ background: #fff8e1; border-color: #ffa000; }}
  @keyframes pulse {{
    0%, 100% {{ transform: scale(1); }}
    50% {{ transform: scale(1.08); }}
  }}

  .rec-info h2 {{
    font-size: 18px;
    margin-bottom: 4px;
  }}
  .rec-info .sub {{
    font-size: 13px;
    color: var(--text-light);
  }}
  .rec-time {{
    font-size: 32px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    color: var(--primary);
    font-family: 'SF Mono', 'Fira Code', monospace;
  }}

  .rec-controls {{
    display: flex;
    gap: 12px;
    align-items: center;
  }}

  /* 按钮 */
  .btn {{
    padding: 10px 24px;
    border-radius: 8px;
    border: none;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    transition: all 0.2s;
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }}
  .btn:disabled {{ opacity: 0.5; cursor: not-allowed; }}
  .btn-primary {{ background: var(--primary); color: white; }}
  .btn-primary:hover:not(:disabled) {{ background: #3b7de8; transform: translateY(-1px); }}
  .btn-danger {{ background: var(--danger); color: white; }}
  .btn-danger:hover:not(:disabled) {{ background: #d32f2f; }}
  .btn-success {{ background: var(--success); color: white; }}
  .btn-success:hover:not(:disabled) {{ background: #388e3c; }}
  .btn-outline {{
    background: transparent;
    border: 2px solid var(--border);
    color: var(--text);
  }}
  .btn-outline:hover:not(:disabled) {{ border-color: var(--primary); color: var(--primary); }}

  /* 会议信息表单 */
  .meeting-form {{
    display: flex;
    gap: 12px;
    align-items: center;
    flex-wrap: wrap;
  }}
  .meeting-form input {{
    padding: 8px 14px;
    border: 2px solid var(--border);
    border-radius: 8px;
    font-size: 14px;
    outline: none;
    transition: border-color 0.2s;
    font-family: inherit;
  }}
  .meeting-form input:focus {{ border-color: var(--primary); }}
  .meeting-form input.title-input {{ width: 300px; }}

  /* 进度条 */
  .progress-bar {{
    background: var(--border);
    border-radius: 4px;
    height: 4px;
    overflow: hidden;
    margin-top: 8px;
  }}
  .progress-bar .fill {{
    height: 100%;
    background: var(--primary);
    transition: width 0.5s;
    border-radius: 4px;
  }}

  /* 两栏布局 */
  .two-col {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 24px;
    margin-bottom: 24px;
  }}
  @media (max-width: 900px) {{
    .two-col {{ grid-template-columns: 1fr; }}
  }}

  /* 卡片 */
  .card {{
    background: var(--card);
    border-radius: var(--radius);
    box-shadow: 0 4px 24px rgba(0,0,0,0.06);
    overflow: hidden;
  }}
  .card-header {{
    padding: 20px 24px 16px;
    border-bottom: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
  }}
  .card-title {{
    font-size: 15px;
    font-weight: 600;
    display: flex;
    align-items: center;
    gap: 8px;
  }}
  .card-body {{
    padding: 20px 24px;
    min-height: 300px;
    max-height: 60vh;
    overflow-y: auto;
  }}
  .card-body::-webkit-scrollbar {{ width: 4px; }}
  .card-body::-webkit-scrollbar-thumb {{ background: var(--border); border-radius: 2px; }}

  /* 转写内容 */
  .transcript-text {{
    font-size: 14px;
    line-height: 2;
    color: var(--text);
    white-space: pre-wrap;
    word-break: break-word;
  }}
  .transcript-text .new {{
    color: var(--primary);
    animation: fadeIn 0.3s;
  }}
  @keyframes fadeIn {{ from { opacity: 0; transform: translateY(5px); } to {{ opacity: 1; transform: none; }} }}

  .empty-state {{
    text-align: center;
    padding: 60px 20px;
    color: var(--text-light);
  }}
  .empty-state .emoji {{ font-size: 48px; margin-bottom: 16px; }}
  .empty-state p {{ font-size: 14px; line-height: 1.8; }}

  /* 会议纪要 */
  .minutes-content {{
    font-size: 14px;
    line-height: 1.9;
    color: var(--text);
    white-space: pre-wrap;
  }}

  /* 导出按钮组 */
  .export-btns {{
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
  }}

  /* 历史会议 */
  .history-item {{
    padding: 16px 0;
    border-bottom: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }}
  .history-item:last-child {{ border-bottom: none; }}
  .history-item:hover {{ background: #f8f9fb; margin: 0 -24px; padding: 16px 24px; }}
  .history-title {{ font-weight: 600; font-size: 14px; }}
  .history-meta {{ font-size: 12px; color: var(--text-light); margin-top: 4px; }}
  .history-actions {{ display: flex; gap: 8px; }}

  /* Toast 通知 */
  #toast {{
    position: fixed;
    bottom: 30px;
    right: 30px;
    background: #1a1a2e;
    color: white;
    padding: 12px 24px;
    border-radius: 8px;
    font-size: 14px;
    opacity: 0;
    transform: translateY(20px);
    transition: all 0.3s;
    z-index: 1000;
    pointer-events: none;
  }}
  #toast.show {{ opacity: 1; transform: none; }}
  #toast.success {{ background: var(--success); }}
  #toast.error {{ background: var(--danger); }}

  /* 加载动画 */
  .typing-indicator {{
    display: flex; gap: 4px; padding: 12px 0;
  }}
  .typing-indicator span {{
    width: 8px; height: 8px;
    background: var(--primary);
    border-radius: 50%;
    animation: bounce 1.2s infinite;
    opacity: 0.5;
  }}
  .typing-indicator span:nth-child(2) {{ animation-delay: 0.2s; }}
  .typing-indicator span:nth-child(3) {{ animation-delay: 0.4s; }}
  @keyframes bounce {{
    0%, 80%, 100% {{ transform: scale(1); opacity: 0.5; }}
    40% {{ transform: scale(1.4); opacity: 1; }}
  }}

  /* 实时转写动画 */
  .live-dot {{
    display: inline-block;
    width: 8px; height: 8px;
    background: var(--danger);
    border-radius: 50%;
    animation: blink 1s infinite;
    margin-right: 6px;
  }}
  @keyframes blink {{
    0%, 100% {{ opacity: 1; }}
    50% {{ opacity: 0.3; }}
  }}

</style>
</head>
<body>

<header>
  <div class="logo">
    <span class="icon">🎙️</span>
    MeetingMind
  </div>
  <div class="header-right">
    <span id="connection-status">● 已连接</span>
  </div>
</header>

<div class="container">

  <!-- 录制控制区 -->
  <div class="control-card">
    <div class="rec-status">
      <div class="rec-indicator idle" id="rec-btn" onclick="toggleRecording()" title="点击开始/停止录制">
        ▶
      </div>
      <div class="rec-info">
        <h2 id="rec-status-text">等待开始录制</h2>
        <div class="sub" id="rec-sub-text">点击开始，或按 Ctrl+Alt+M</div>
        <div class="rec-time" id="rec-timer" style="display:none;">00:00:00</div>
        <div class="progress-bar" id="gen-progress" style="display:none;">
          <div class="fill" style="width:0%"></div>
        </div>
      </div>
    </div>

    <div class="meeting-form">
      <input type="text" id="meeting-title" placeholder="会议标题（可选）" class="title-input">
      <input type="text" id="meeting-participants" placeholder="参会人（逗号分隔，可选）" style="width:220px;">
      <button class="btn btn-primary" id="start-btn" onclick="startMeeting()">
        ▶ 开始录制
      </button>
      <button class="btn btn-danger" id="stop-btn" onclick="stopMeeting()" style="display:none;">
        ■ 停止录制
      </button>
      <button class="btn btn-success" id="generate-btn" onclick="generateMinutes()" style="display:none;">
        ✨ 生成纪要
      </button>
    </div>
  </div>

  <!-- 转写 + 纪要 -->
  <div class="two-col" id="content-area" style="display:none;">

    <!-- 实时转写 -->
    <div class="card">
      <div class="card-header">
        <div class="card-title">
          📝 实时转写
          <span id="live-indicator" style="display:none;">
            <span class="live-dot"></span>识别中
          </span>
        </div>
        <span style="font-size:12px;color:var(--text-light)" id="seg-count"></span>
      </div>
      <div class="card-body">
        <div id="transcript-container">
          <div class="empty-state">
            <div class="emoji">🎤</div>
            <p>开始录制后，语音将实时转为文字<br>每30秒自动转写一段</p>
          </div>
        </div>
      </div>
    </div>

    <!-- 会议纪要 -->
    <div class="card">
      <div class="card-header">
        <div class="card-title">📋 会议纪要</div>
        <div class="export-btns" id="export-btns" style="display:none;">
          <button class="btn btn-outline" onclick="doExport('markdown')" title="Markdown 格式">📄 MD</button>
          <button class="btn btn-outline" onclick="doExport('pdf')" title="PDF 格式">📕 PDF</button>
          <button class="btn btn-outline" onclick="doExport('docx')" title="Word 格式">📘 Word</button>
          <button class="btn btn-outline" onclick="doExport('txt')" title="纯文本">📝 TXT</button>
        </div>
      </div>
      <div class="card-body">
        <div id="minutes-container">
          <div class="empty-state">
            <div class="emoji">📝</div>
            <p>录制完成后，点击「生成纪要」<br>AI 将自动整理成结构化会议纪要</p>
          </div>
        </div>
        <div id="generating-indicator" class="typing-indicator" style="display:none;">
          <span></span><span></span><span></span>
        </div>
      </div>
    </div>

  </div>

  <!-- 历史记录 -->
  <div class="card" id="history-card">
    <div class="card-header">
      <div class="card-title">📁 历史会议</div>
    </div>
    <div class="card-body" id="history-list">
      <div class="empty-state">
        <div class="emoji">📂</div>
        <p>暂无历史记录</p>
      </div>
    </div>
  </div>

</div>

<!-- Toast -->
<div id="toast"></div>

<script>
// ─── 状态 ──────────────────────────────────────────────────
let isRecording = false;
let meetingId = null;
let timerInterval = null;
let startTime = null;
let transcript = "";
let minutesContent = "";
let evtSource = null;

// ─── SSE 连接 ───────────────────────────────────────────────
function connectSSE() {
  if (evtSource) { evtSource.close(); }
  evtSource = new EventSource('/stream');
  evtSource.addEventListener('transcript', function(e) {
    appendTranscript(e.data);
  });
  evtSource.addEventListener('minutes_delta', function(e) {
    appendMinutes(e.data);
  });
  evtSource.addEventListener('status', function(e) {
    handleStatus(e.data);
  });
  evtSource.addEventListener('segment', function(e) {
    if (e.data) appendTranscript(e.data);
  });
  evtSource.onerror = function() {
    // 重连
    setTimeout(connectSSE, 3000);
  };
}

function appendTranscript(text) {
  if (!text) return;
  const container = document.getElementById('transcript-container');
  const empty = container.querySelector('.empty-state');
  if (empty) empty.remove();

  transcript += text;
  // 只保留最后 5000 字显示
  const display = transcript.slice(-5000);

  const live = document.getElementById('live-indicator');
  const existing = container.querySelector('.transcript-text');
  if (existing) {
    existing.textContent = display;
  } else {
    const el = document.createElement('div');
    el.className = 'transcript-text';
    el.textContent = display;
    container.appendChild(el);
  }
  container.scrollTop = container.scrollHeight;
}

function appendMinutes(delta) {
  const container = document.getElementById('minutes-container');
  const empty = container.querySelector('.empty-state');
  if (empty) empty.remove();

  minutesContent += delta;
  let existing = container.querySelector('.minutes-content');
  if (!existing) {
    existing = document.createElement('div');
    existing.className = 'minutes-content';
    container.appendChild(existing);
  }
  existing.textContent = minutesContent;
  container.scrollTop = container.scrollHeight;
}

function handleStatus(status) {
  if (status === 'recording') {
    showRecordingUI();
  } else if (status === 'processing' || status === 'generating') {
    showProcessingUI();
  } else if (status === 'done') {
    showDoneUI();
  }
}

// ─── 录制控制 ────────────────────────────────────────────────
async function toggleRecording() {
  if (isRecording) {
    await stopMeeting();
  } else {
    await startMeeting();
  }
}

async function startMeeting() {
  const title = document.getElementById('meeting-title').value.trim();
  const participants = document.getElementById('meeting-participants').value.trim();

  const resp = await fetch('/api/meeting/start', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      title: title || undefined,
      participants: participants ? participants.split(',').map(s=>s.trim()).filter(Boolean) : []
    })
  });
  const data = await resp.json();
  if (data.error) { toast(data.error, 'error'); return; }

  meetingId = data.id;
  isRecording = true;
  showRecordingUI();
  connectSSE();
  toast('开始录制', 'success');
}

async function stopMeeting() {
  if (!isRecording) return;
  const btn = document.getElementById('rec-btn');
  btn.innerHTML = '⏳'; btn.className = 'rec-indicator processing';

  const resp = await fetch('/api/meeting/stop', {method: 'POST'});
  const data = await resp.json();
  isRecording = false;
  clearInterval(timerInterval);
  if (evtSource) { evtSource.close(); evtSource = null; }
  showProcessingUI();
  toast('录制已停止，正在处理…', 'success');
}

async function generateMinutes() {
  if (!meetingId) return;
  const btn = document.getElementById('generate-btn');
  btn.disabled = true;
  btn.innerHTML = '⏳ 生成中…';
  document.getElementById('generating-indicator').style.display = 'flex';

  const resp = await fetch('/api/meeting/minutes', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({streaming: true})
  });
  // 简单处理：等结果
  const data = await resp.json();
  if (data.error) { toast(data.error, 'error'); return; }
  toast('纪要生成完成', 'success');
  showDoneUI();
  loadHistory();
}

async function doExport(fmt) {
  const resp = await fetch(`/api/export?fmt=${fmt}`, {method: 'POST'});
  const data = await resp.json();
  if (data.error) { toast(data.error, 'error'); return; }
  const path = data.path || data[fmt];
  if (path) {
    toast(`已导出至: ${path}`, 'success');
    // 自动打开文件
    window.open(`file://${path}`, '_blank');
  }
}

// ─── UI 状态切换 ─────────────────────────────────────────────
function showRecordingUI() {
  const btn = document.getElementById('rec-btn');
  btn.innerHTML = '⏹';
  btn.className = 'rec-indicator recording';
  document.getElementById('rec-status-text').textContent = '正在录制…';
  document.getElementById('rec-sub-text').textContent = '点击停止，或按 Ctrl+Alt+M';
  document.getElementById('start-btn').style.display = 'none';
  document.getElementById('stop-btn').style.display = 'inline-flex';
  document.getElementById('rec-timer').style.display = 'block';
  document.getElementById('live-indicator').style.display = 'inline-flex';
  document.getElementById('content-area').style.display = 'grid';
  startTimer();
}

function showProcessingUI() {
  const btn = document.getElementById('rec-btn');
  btn.innerHTML = '⏹';
  btn.className = 'rec-indicator processing';
  document.getElementById('rec-status-text').textContent = '处理中…';
  document.getElementById('rec-sub-text').textContent = '正在合并转写结果';
  document.getElementById('stop-btn').style.display = 'none';
  document.getElementById('generate-btn').style.display = 'inline-flex';
  document.getElementById('live-indicator').style.display = 'none';
  document.getElementById('rec-timer').style.display = 'none';
  clearInterval(timerInterval);
}

function showDoneUI() {
  document.getElementById('rec-status-text').textContent = '处理完成';
  document.getElementById('rec-sub-text').textContent = '纪要已生成';
  document.getElementById('generate-btn').style.display = 'none';
  document.getElementById('export-btns').style.display = 'flex';
  document.getElementById('generating-indicator').style.display = 'none';
  document.getElementById('rec-timer').style.display = 'none';
  const btn = document.getElementById('rec-btn');
  btn.innerHTML = '✅';
  btn.className = 'rec-indicator idle';
}

// ─── 计时器 ─────────────────────────────────────────────────
function startTimer() {
  startTime = Date.now();
  timerInterval = setInterval(() => {
    const elapsed = Math.floor((Date.now() - startTime) / 1000);
    const h = String(Math.floor(elapsed / 3600)).padStart(2,'0');
    const m = String(Math.floor((elapsed % 3600) / 60)).padStart(2,'0');
    const s = String(elapsed % 60).padStart(2,'0');
    document.getElementById('rec-timer').textContent = `${h}:${m}:${s}`;
  }, 1000);
}

// ─── 历史 ────────────────────────────────────────────────────
async function loadHistory() {
  const resp = await fetch('/api/meetings');
  const meetings = await resp.json();
  const list = document.getElementById('history-list');
  if (!meetings || meetings.length === 0) {
    list.innerHTML = '<div class="empty-state"><div class="emoji">📂</div><p>暂无历史记录</p></div>';
    return;
  }
  list.innerHTML = meetings.map(m => `
    <div class="history-item">
      <div>
        <div class="history-title">${m.title}</div>
        <div class="history-meta">${m.start_time ? m.start_time.slice(0,16).replace('T',' ') : ''} · ${m.participants ? m.participants.join(', ') : '未知'}</div>
      </div>
      <div class="history-actions">
        <button class="btn btn-outline" onclick="loadMeeting('${m.id}')">查看</button>
        <button class="btn btn-outline" onclick="reExport('${m.id}')">导出</button>
      </div>
    </div>
  `).join('');
}

async function loadMeeting(id) {
  const resp = await fetch(`/api/meeting/${id}`);
  const m = await resp.json();
  if (!m) return;
  // 简单显示
  document.getElementById('content-area').style.display = 'grid';
  const tc = document.getElementById('transcript-container');
  tc.innerHTML = m.transcript
    ? `<div class='transcript-text'>${m.transcript}</div>`
    : '<div class="empty-state"><div class="emoji">📝</div><p>无转写记录</p></div>';
  const mc = document.getElementById('minutes-container');
  mc.innerHTML = m.minutes
    ? `<div class='minutes-content'>${m.minutes}</div>`
    : '<div class="empty-state"><div class="emoji">📝</div><p>无会议纪要</p></div>';
  document.getElementById('export-btns').style.display = 'flex';
  meetingId = m.id;
  toast('已加载: ' + m.title, 'success');
}

async function reExport(id) {
  const resp = await fetch(`/api/export?fmt=all`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({meeting_id: id})
  });
  const data = await resp.json();
  if (data.markdown) toast('已导出至: ' + data.markdown, 'success');
  else toast('导出失败', 'error');
}

// ─── Toast ───────────────────────────────────────────────────
function toast(msg, type='info') {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.className = `show ${type}`;
  setTimeout(() => el.className = '', 3000);
}

// ─── 初始化 ──────────────────────────────────────────────────
loadHistory();
</script>
</body>
</html>
"""


# ─── API 路由 ─────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template_string(HTML)


@app.route("/stream")
def stream():
    """SSE 实时事件流"""
    init_manager()
    return Response(
        sse_stream(),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
        }
    )


@app.route("/api/meeting/start", methods=["POST"])
def api_start():
    init_manager()
    data = request.get_json() or {}
    try:
        m = manager.start_meeting(
            title=data.get("title"),
            participants=data.get("participants", [])
        )
        return jsonify({
            "id": m.id,
            "title": m.title,
            "status": m.status
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/meeting/stop", methods=["POST"])
def api_stop():
    init_manager()
    try:
        m = manager.stop_meeting()
        return jsonify({
            "id": m.id,
            "status": m.status,
            "transcript_length": len(m.transcript)
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/meeting/minutes", methods=["POST"])
def api_minutes():
    init_manager()
    data = request.get_json() or {}
    streaming = data.get("streaming", False)

    if streaming:
        # 流式：启动后台生成，SSE 推送（前端通过 /stream 接收）
        def background():
            manager.generate_minutes()
        threading.Thread(target=background, daemon=True).start()
        return jsonify({"status": "generating"})
    else:
        # 同步
        result = manager.generate_minutes_sync()
        return jsonify({
            "minutes": result,
            "status": manager.current_meeting.status
        })


@app.route("/api/meeting/<meeting_id>", methods=["GET"])
def api_get_meeting(meeting_id):
    init_manager()
    m = manager.load_meeting(meeting_id)
    if m is None:
        return jsonify({"error": "会议不存在"}), 404
    return jsonify(m.to_dict())


@app.route("/api/meetings", methods=["GET"])
def api_list():
    init_manager()
    meetings = manager.list_meetings()
    return jsonify([m.to_dict() for m in meetings])


@app.route("/api/export", methods=["POST"])
def api_export():
    init_manager()
    data = request.get_json() or {}
    fmt = request.args.get("fmt", "all")
    meeting_id = data.get("meeting_id") or (manager.current_meeting.id if manager.current_meeting else None)

    if not meeting_id:
        return jsonify({"error": "没有会议记录"}), 400

    if meeting_id and meeting_id != (manager.current_meeting.id if manager.current_meeting else None):
        meeting = manager.load_meeting(meeting_id)
    else:
        meeting = manager.current_meeting

    if not meeting:
        return jsonify({"error": "会议不存在"}), 404

    results = export_meeting(meeting, fmt=fmt)
    return jsonify(results)


# ─── 启动 ────────────────────────────────────────────────────

def run(host="127.0.0.1", port=18765):
    global _flask_app
    _flask_app = app
    app.run(
        host=host,
        port=port,
        debug=False,
        threaded=True,
        use_reloader=False
    )


if __name__ == "__main__":
    run()
