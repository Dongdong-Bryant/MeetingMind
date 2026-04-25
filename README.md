# MeetingMind 🎙️

**智能会议纪要助手** — 开箱即用，完全本地运行，录音 → 转写 → 生成专业会议纪要，一气呵成。

---

## 功能特性

- 🎤 **实时录音转写** — 录制同时，每 30 秒自动转写一段，实时看到文字
- ✨ **AI 生成纪要** — 会议结束后，一键生成结构完整的 Markdown 格式会议纪要
- 📤 **多格式导出** — 支持 Markdown / PDF / Word / TXT 一键导出
- 🖥️ **系统托盘常驻** — 最小化到托盘，不占窗口，后台静默运行
- ⌨️ **全局热键** — 无需切换窗口，随时 Ctrl+Alt+M 开始/停止录音
- 📁 **历史会议管理** — 所有会议记录本地存储，随时查看和重新导出
- 🔒 **完全隐私** — 录音和转写文件保存在本地，仅 API 调用走网络

---

## 目录结构

```
MeetingMind/
├── meetingmind.py          # 主入口
├── config.py               # 配置文件
├── audio/
│   └── recorder.py         # 音频录制
├── api/
│   └── minimax.py          # MiniMax API（转写+生成纪要）
├── meeting/
│   └── core.py             # 会议核心逻辑
├── export/
│   └── exporter.py         # 多格式导出
├── ui/
│   └── app.py               # Web 界面
├── assets/
│   └── icon.png            # 应用图标
└── requirements.txt         # 依赖列表
```

---

## 安装

### 1. 安装依赖

```bash
cd MeetingMind
pip install -r requirements.txt
```

### 2. 配置 MiniMax API

**方式 A：通过 CC Switch（你当前的配置）**
```bash
export ANTHROPIC_BASE_URL=http://127.0.0.1:15721
export ANTHROPIC_AUTH_TOKEN=PROXY_MANAGED
```
> 程序已自动读取 `~/.claude/settings.json` 中的 CC Switch 配置，无需额外设置。

**方式 B：直接使用 MiniMax API**
```bash
export MINIMAX_API_KEY=你的API密钥
export MINIMAX_GROUP_ID=你的GroupID
```

### 3. 启动

```bash
python3 meetingmind.py
```

浏览器会自动打开 `http://127.0.0.1:18765`

---

## 使用方法

### 方式一：Web 界面操作

1. 打开界面，在顶部输入会议标题（可选）和参会人（可选）
2. 点击 **▶ 开始录制**
3. 会议进行中，右侧实时看到转写文字
4. 会议结束后点击 **■ 停止录制**
5. 点击 **✨ 生成纪要**，稍等片刻，AI 自动整理出完整会议纪要
6. 选择格式导出（Markdown / PDF / Word / TXT）

### 方式二：全局热键（无需打开界面）

| 热键 | 功能 |
|------|------|
| `Ctrl+Alt+R` | 开始录制 |
| `Ctrl+Alt+S` | 停止录制 |
| `Ctrl+Alt+M` | 切换录制状态 |

### 方式三：托盘菜单

程序启动后会在 macOS 菜单栏显示图标，右键菜单：
- 开始/停止录制
- 打开界面
- 打开录音目录
- 退出

---

## 工作原理

```
用户开始录制
    ↓
系统录音（麦克风 → WAV 文件）
    ↓
每 30 秒截取音频片段 → MiniMax STT API → 转写文字
    ↓
用户停止录制
    ↓
合并所有转写片段
    ↓
全文发给 MiniMax Chat API → AI 生成结构化会议纪要
    ↓
一键导出（Markdown / PDF / Word）
```

---

## 输出格式示例

```
# 会议纪要

## 📋 基本信息
- **会议时间**：2026-04-25 14:00
- **结束时间**：2026-04-25 15:30
- **参会人员**：张总、李明、王芳

## 📝 会议纪要

### 一、项目进展
- 张总：产品 V2.0 已完成内测，收集到 47 条反馈
- 李明：性能问题已定位，下周一出补丁

### 二、讨论要点
[...]

### 三、决议与结论
1. 4月底前完成性能优化
2. 5月第一周上线公测

### 四、行动项
| 任务 | 负责人 | 截止时间 |
|------|--------|----------|
| 性能优化 | 李明 | 4月30日 |
| 用户手册更新 | 王芳 | 5月3日 |

### 五、遗留问题
[...]

### 六、下一步计划
[...]
```

---

## 数据存储

| 内容 | 路径 |
|------|------|
| 录音文件（WAV） | `~/MeetingMind_Recordings/` |
| 会议记录（JSON） | `~/MeetingMind_Meetings/` |
| 导出文件 | `~/MeetingMind_Meetings/exports/` |

---

## 常见问题

**Q: 录音听不到对方的声音？**
> MeetingMind 默认录制系统默认麦克风输入。如需录制系统声音（如视频会议软件的声音），需要安装额外虚拟驱动（macOS: Soundflower, BlackHole）。

**Q: 托盘图标不显示？**
> 检查是否安装了 `pystray` 和 `Pillow`。macOS 上建议安装 rumps：`pip install rumps`

**Q: 转写失败？**
> 检查 CC Switch 是否正在运行，以及 MiniMax API 额度是否充足。

---

## License

MIT
