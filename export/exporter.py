import os
import datetime
import re

sys_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys
sys.path.insert(0, sys_path)

from config import MEETINGS_DIR


class MeetingExporter:
    """会议纪要导出器：支持 Markdown / PDF / Word"""

    def __init__(self, meeting):
        self.meeting = meeting

    def export_markdown(self, output_path: str = None) -> str:
        """导出为 Markdown 文件"""
        if output_path is None:
            output_path = self._default_path("md")

        # 构建完整 Markdown
        content = self._build_markdown()

        with open(output_path, "w", encoding="utf-8") as f:
            f.write(content)
        return output_path

    def export_pdf(self, output_path: str = None) -> str:
        """导出为 PDF 文件"""
        if output_path is None:
            output_path = self._default_path("pdf")

        content = self._build_markdown()

        try:
            import markdown
            from weasyprint import HTML

            html_body = markdown.markdown(
                content,
                extensions=['tables', 'fenced_code', 'toc']
            )

            html_template = self._get_html_template(html_body)
            HTML(string=html_template).write_pdf(output_path)

        except ImportError as e:
            # 没有 weasyprint，降级到 HTML
            fallback = output_path.replace(".pdf", ".html")
            self._export_html(fallback)
            return fallback

        return output_path

    def export_docx(self, output_path: str = None) -> str:
        """导出为 Word 文件"""
        if output_path is None:
            output_path = self._default_path("docx")

        try:
            from docx import Document
            from docx.shared import Pt, RGBColor, Inches
            from docx.enum.text import WD_ALIGN_PARAGRAPH
        except ImportError:
            raise RuntimeError("请安装 python-docx: pip install python-docx")

        doc = Document()
        self._apply_docx_style(doc)

        # 标题
        title = doc.add_heading(self.meeting.title or "会议纪要", level=0)
        title.alignment = WD_ALIGN_PARAGRAPH.CENTER

        # 基本信息
        self._add_basic_info(doc)

        # 分隔线
        doc.add_paragraph("─" * 40)

        # 会议纪要正文
        self._render_minutes_to_docx(doc)

        # 原始转写（如果有）
        if self.meeting.transcript:
            doc.add_page_break()
            doc.add_heading("完整转写记录", level=1)
            p = doc.add_paragraph(self.meeting.transcript)
            p.style = doc.styles['Normal']
            p_format = p.paragraph_format
            p_format.space_after = Pt(6)

        doc.save(output_path)
        return output_path

    def export_txt(self, output_path: str = None) -> str:
        """导出为纯文本"""
        if output_path is None:
            output_path = self._default_path("txt")

        content = self._build_plain_text()

        with open(output_path, "w", encoding="utf-8") as f:
            f.write(content)
        return output_path

    # ─── 内部实现 ────────────────────────────────────────────

    def _default_path(self, ext: str) -> str:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_title = re.sub(r'[\\/:*?"<>|]', '_', self.meeting.title or "会议纪要")
        filename = f"{safe_title}_{ts}.{ext}"
        return os.path.join(MEETINGS_DIR, "exports", filename)

    def _build_markdown(self) -> str:
        parts = []

        # 标题
        parts.append(f"# {self.meeting.title or '会议纪要'}\n")

        # 基本信息
        parts.append("## 📋 基本信息\n")
        start = self.meeting.start_time
        if isinstance(start, str) and "T" in start:
            start = start.replace("T", " ").split(".")[0]
        parts.append(f"- **会议时间**：{start}")
        if self.meeting.end_time:
            end = self.meeting.end_time
            if isinstance(end, str) and "T" in end:
                end = end.replace("T", " ").split(".")[0]
            parts.append(f"- **结束时间**：{end}")
        if self.meeting.participants:
            parts.append(f"- **参会人员**：{', '.join(self.meeting.participants)}")
        parts.append(f"- **记录生成时间**：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}\n")

        # 会议纪要
        if self.meeting.minutes:
            parts.append("## 📝 会议纪要\n")
            parts.append(self.meeting.minutes)
            parts.append("\n")

        # 完整转写
        if self.meeting.transcript:
            parts.append("---\n\n## 📄 完整转写记录\n")
            parts.append("*以下为语音转文字的原始记录*\n\n")
            parts.append(self.meeting.transcript)
            parts.append("\n")

        return "\n".join(parts)

    def _build_plain_text(self) -> str:
        md = self._build_markdown()
        # 简单去掉 Markdown 标记
        lines = []
        for line in md.split("\n"):
            # 去掉 # ## 等标题标记
            stripped = line.lstrip("#*_|`")
            lines.append(stripped)
        return "\n".join(lines)

    def _get_html_template(self, body_html: str) -> str:
        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{self.meeting.title or '会议纪要'}</title>
<style>
  body {{ font-family: -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif;
         max-width: 800px; margin: 40px auto; padding: 0 20px;
         color: #1a1a1a; line-height: 1.8; }}
  h1 {{ font-size: 22px; border-bottom: 2px solid #1a73e8; padding-bottom: 10px; }}
  h2 {{ font-size: 18px; color: #1a73e8; margin-top: 30px; }}
  h3 {{ font-size: 15px; color: #333; }}
  table {{ border-collapse: collapse; width: 100%; margin: 15px 0; }}
  th, td {{ border: 1px solid #ddd; padding: 8px 12px; text-align: left; }}
  th {{ background: #f5f5f5; }}
  code {{ background: #f5f5f5; padding: 2px 6px; border-radius: 3px; }}
  pre {{ background: #f5f5f5; padding: 15px; border-radius: 6px; overflow-x: auto; }}
  blockquote {{ border-left: 4px solid #1a73e8; margin: 15px 0; padding: 10px 20px;
                background: #f8f9fa; }}
  .meta {{ background: #f8f9fa; padding: 15px; border-radius: 8px; margin: 20px 0; }}
  @media print {{ body {{ margin: 20px; }} }}
</style>
</head>
<body>
{body_html}
</body>
</html>"""

    def _export_html(self, output_path: str) -> str:
        import markdown
        content = self._build_markdown()
        body_html = markdown.markdown(content)
        html = self._get_html_template(body_html)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html)
        return output_path

    def _apply_docx_style(self, doc):
        pass  # 使用默认样式，有需要可以扩展

    def _add_basic_info(self, doc):
        from docx.shared import Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        start = self.meeting.start_time
        if isinstance(start, str) and "T" in start:
            start = start.replace("T", " ").split(".")[0]

        info = [
            ("会议时间", start),
        ]
        if self.meeting.end_time:
            end = self.meeting.end_time
            if isinstance(end, str) and "T" in end:
                end = end.replace("T", " ").split(".")[0]
            info.append(("结束时间", end))
        if self.meeting.participants:
            info.append(("参会人员", ", ".join(self.meeting.participants)))
        info.append(("记录生成", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))

        for label, value in info:
            p = doc.add_paragraph()
            run1 = p.add_run(f"{label}：")
            run1.bold = True
            run1.font.size = Pt(11)
            run2 = p.add_run(value)
            run2.font.size = Pt(11)

    def _render_minutes_to_docx(self, doc):
        """将 Markdown 格式的 minutes 解析并写入 docx"""
        from docx.shared import Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        if not self.meeting.minutes:
            return

        lines = self.meeting.minutes.split("\n")
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if not line:
                i += 1
                continue

            # 标题
            if line.startswith("### "):
                doc.add_heading(line[4:], level=3)
            elif line.startswith("## "):
                doc.add_heading(line[3:], level=2)
            elif line.startswith("# "):
                doc.add_heading(line[2:], level=1)
            elif line.startswith("- ") or line.startswith("* "):
                # 列表项
                p = doc.add_paragraph(style='List Bullet')
                # 处理 **bold** 文本
                self._add_formatted_para(p, line[2:])
            elif re.match(r'^\d+\.', line):
                # 编号列表
                p = doc.add_paragraph(style='List Number')
                num_part = re.match(r'^(\d+\.\s*)', line).group(1)
                self._add_formatted_para(p, line[len(num_part):])
            else:
                # 普通段落
                p = doc.add_paragraph()
                self._add_formatted_para(p, line)

            i += 1

    def _add_formatted_para(self, para, text: str):
        """在段落中添加文本，处理 **bold** 和 *italic*"""
        from docx.shared import Pt

        parts = re.split(r'(\*\*[^*]+\*\*|\*[^*]+\*)', text)
        for part in parts:
            run = para.add_run(part)
            run.font.size = Pt(11)
            if part.startswith("**") and part.endswith("**"):
                run.bold = True
            elif part.startswith("*") and part.endswith("*"):
                run.italic = True


# ─── 快捷导出函数 ─────────────────────────────────────────────

def export_meeting(meeting, fmt: str = "all", output_dir: str = None) -> dict:
    """
    一键导出会议纪要
    fmt: "markdown" | "pdf" | "docx" | "txt" | "all"
    """
    exporter = MeetingExporter(meeting)
    results = {}

    formats = ["markdown", "pdf", "docx", "txt"] if fmt == "all" else [fmt]
    os.makedirs(os.path.join(MEETINGS_DIR, "exports"), exist_ok=True)

    for f in formats:
        try:
            if f == "markdown":
                results["markdown"] = exporter.export_markdown()
            elif f == "pdf":
                results["pdf"] = exporter.export_pdf()
            elif f == "docx":
                results["docx"] = exporter.export_docx()
            elif f == "txt":
                results["txt"] = exporter.export_txt()
        except Exception as e:
            results[f] = f"导出失败: {str(e)}"

    return results
