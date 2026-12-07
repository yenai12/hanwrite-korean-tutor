"""Xuất phiếu học tập thật bằng python-docx, không lưu khóa API vào tài liệu."""

from dataclasses import replace
from datetime import datetime
from io import BytesIO
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from assessment import deduction_rows, format_score, total_score
from models import CRITERION_MAXIMA
from rendering import character_counts, review_parts, sentence_count
from topics import TOPIC_BY_ID
from workflow import LearningSession, combined_review


_HIGHLIGHT_STYLE = (
    ("language-error", "FFE0E0", "9F2020"),
    ("above-level", "FFE2BD", "7C3D00"),
    ("good-part", "D7F3E3", "0F5132"),
)


def _shading(fill: str):
    shade = OxmlElement("w:shd")
    shade.set(qn("w:val"), "clear")
    shade.set(qn("w:color"), "auto")
    shade.set(qn("w:fill"), fill)
    return shade


def _font(style, size=12):
    properties = style.element.get_or_add_rPr()
    style.font.name = "Times New Roman"
    fonts = properties.get_or_add_rFonts()
    for attr in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        fonts.attrib.pop(qn(f"w:{attr}"), None)
    for attr, value in (("ascii", "Times New Roman"), ("hAnsi", "Times New Roman"),
                        ("eastAsia", "Malgun Gothic"), ("cs", "Times New Roman")):
        fonts.set(qn(f"w:{attr}"), value)
    style.font.color.rgb = RGBColor.from_string("223A34")
    style.font.size = Pt(size)
    language = properties.find(qn("w:lang"))
    if language is None:
        language = OxmlElement("w:lang")
        properties.insert_element_before(language, "w:eastAsianLayout", "w:specVanish", "w:oMath")
    language.set(qn("w:val"), "vi-VN")
    language.set(qn("w:eastAsia"), "ko-KR")


def _table(doc, headers, rows, widths):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        border = OxmlElement(f"w:{side}")
        for name, value in (("val", "single"), ("sz", "4"), ("color", "D9D9D9")):
            border.set(qn(f"w:{name}"), value)
        borders.append(border)
    table._tbl.tblPr.insert_element_before(
        borders, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange"
    )
    table.autofit = False
    for column, width in zip(table.columns, widths):
        column.width = Inches(width)
    for cell, text in zip(table.rows[0].cells, headers):
        cell.text = text
        cell._tc.get_or_add_tcPr().append(_shading("E7F0EC"))
        for run in cell.paragraphs[0].runs:
            run.bold = True
    header_repeat = OxmlElement("w:tblHeader")
    table.rows[0]._tr.get_or_add_trPr().append(header_repeat)
    for values in rows:
        for cell, value in zip(table.add_row().cells, values):
            cell.text = str(value)
    for row in table.rows:
        for cell, width in zip(row.cells, widths):
            cell.width = Inches(width)
            props = cell._tc.get_or_add_tcPr()
            margins = OxmlElement("w:tcMar")
            for side in ("top", "left", "bottom", "right"):
                margin = OxmlElement(f"w:{side}")
                margin.set(qn("w:w"), "90")
                margin.set(qn("w:type"), "dxa")
                margins.append(margin)
            props.insert_element_before(
                margins,
                "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark",
                "w:headers", "w:cellIns", "w:cellDel", "w:cellMerge", "w:tcPrChange",
            )
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.space_after = Pt(4)
                for run in paragraph.runs:
                    run.font.size = Pt(11)
    for paragraph in table.rows[0].cells[0].paragraphs:
        paragraph.paragraph_format.keep_with_next = True
    return table


def _writing(doc, text, concerns=(), errors=(), levels=(), positives=()):
    """Giữ các đoạn thực trong Word thay vì dồn cả bài vào một paragraph."""
    source_text = text if (concerns or errors or levels or positives) else text.strip()
    paragraph = doc.add_paragraph()
    for part, categories in review_parts(source_text, concerns, errors, levels, positives):
        for piece in re.split(r"(\n\s*\n)", part):
            if re.fullmatch(r"\n\s*\n", piece):
                paragraph = doc.add_paragraph()
            elif piece:
                run = paragraph.add_run(piece)
                style = next(((fill, color) for name, fill, color in _HIGHLIGHT_STYLE if name in categories), None)
                if style is not None:
                    fill, text_color = style
                    run.font.color.rgb = RGBColor.from_string(text_color)
                    rpr = run._r.get_or_add_rPr()
                    underline_color = (
                        "C49A00" if "ai-suspect" in categories
                        else "D97706" if "language-error" in categories and "above-level" in categories
                        else None
                    )
                    if underline_color:
                        underline = OxmlElement("w:u")
                        underline.set(qn("w:val"), "single")
                        underline.set(qn("w:color"), underline_color)
                        rpr.append(underline)
                    rpr.append(_shading(fill))
                elif "ai-suspect" in categories:
                    run.font.highlight_color = WD_COLOR_INDEX.YELLOW


def _draft_review(session: LearningSession):
    """Tạo review gộp cho bản nháp đã lưu, bỏ qua lượt chấm bị dừng hoặc bị từ chối."""
    return combined_review(replace(session, final_response=None, final_original="", last_review=None))


def export_session(session: LearningSession) -> bytes:
    if not session.sentences and not session.final_response:
        raise ValueError("Cần có phần viết đã được nhận xét để xuất phiếu.")
    topic = TOPIC_BY_ID[session.topic_id]
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    section.top_margin = section.bottom_margin = Inches(0.85)
    section.left_margin = section.right_margin = Inches(1)
    for name, size in (("Normal", 12), ("Title", 19), ("Heading 1", 15),
                       ("Heading 2", 13), ("List Bullet", 12), ("Footer", 10), ("Table Grid", 11)):
        _font(doc.styles[name], size)
    normal = doc.styles["Normal"].paragraph_format
    normal.line_spacing = 1.1
    normal.space_after = Pt(6)
    for name in ("Heading 1", "Heading 2"):
        doc.styles[name].paragraph_format.space_before = Pt(14)
        doc.styles[name].paragraph_format.space_after = Pt(6)
        doc.styles[name].paragraph_format.keep_with_next = True
    for border in doc.styles["Title"].element.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:val"), "nil")

    doc.core_properties.title = f"Phiếu luyện viết tiếng Hàn — {topic.name}"
    doc.core_properties.subject = "Luyện viết Sơ cấp TOPIK I"
    doc.core_properties.author = "Hanwrite"
    doc.add_heading("PHIẾU LUYỆN VIẾT TIẾNG HÀN", 0)
    try:
        today = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
    except ZoneInfoNotFoundError:
        # Windows không có tzdata vẫn giữ đúng UTC+7.
        from datetime import timedelta, timezone
        today = datetime.now(timezone(timedelta(hours=7)))
    doc.add_paragraph(f"Chủ đề: {topic.name} ({topic.korean})")
    if topic.unit_number is not None:
        doc.add_paragraph(f"Giáo trình: Bài {topic.unit_number} — {topic.unit_name} ({topic.korean})")
        doc.add_paragraph(f"Tiểu bài {topic.lesson_number}: {topic.lesson_title}")
    doc.add_paragraph(f"Trình độ: {session.level} (TOPIK I). Ngày học: {today:%d/%m/%Y}.")
    doc.add_paragraph(f"Dạng bài: {session.writing_type}.")
    doc.add_paragraph(f"Đề bài: {session.assignment_prompt}")
    doc.add_paragraph("Đã đánh giá bản viết hiện tại; học sinh có thể tiếp tục chỉnh sửa." if session.final_response else
                      f"Phiếu tạm thời: bản nháp có khoảng {sentence_count(session.paragraph)} câu. Chưa chấm bài.")
    if topic.unit_number is not None:
        doc.add_heading("Mục tiêu bài học", 1)
        for index, goal in enumerate(topic.learning_goals):
            doc.add_paragraph(goal, style="List Bullet")
            if index < len(topic.learning_goals_ko):
                doc.add_paragraph(topic.learning_goals_ko[index])

    doc.add_heading("Bài viết của học sinh", 1)
    original = session.final_original or session.student_draft
    response = session.final_response
    stopped = response is not None and not response.task_relevance.on_topic
    active_review = combined_review(session)
    if stopped:
        original_review = active_review if (active_review and active_review.original == original) else None
        concerns = original_review.authorship_concerns if original_review else response.authorship_concerns
        errors, levels, positives = [], [], []
    else:
        if active_review and active_review.original == original:
            original_review = active_review
        elif not response and session.sentences:
            original_review = _draft_review(session)
        else:
            original_review = None
        if original_review is not None:
            concerns = original_review.authorship_concerns
            errors = original_review.errors
            levels = original_review.level_concerns
            positives = getattr(original_review, "positive_highlights", [])
        elif response:
            concerns = response.authorship_concerns
            errors = response.errors
            levels = getattr(response, "level_concerns", [])
            positives = getattr(response, "positive_highlights", [])
        else:
            concerns, errors, levels, positives = [], [], [], []

    _writing(doc, original, concerns, errors, levels, positives)
    ran_review = (
        (original_review is not None and (original_review.language_reviewed or bool(concerns)))
        or (response is not None and (response.accepted or bool(concerns)))
    )
    if ran_review:
        doc.add_paragraph("Đỏ: lỗi ngôn ngữ; xanh: phần làm tốt; cam: ngoài phạm vi đang học; vàng: nghi vấn hỗ trợ AI. Dấu vượt trình độ/nghi vấn không tự trừ điểm.")
    for item in concerns:
        doc.add_paragraph(f"«{item.quote}» — {item.reason}", style="List Bullet")

    if not stopped and not response and active_review and active_review.original != original:
        doc.add_heading("Phần gốc vừa được nhận xét", 2)
        rejected_positives = getattr(active_review, "positive_highlights", [])
        _writing(doc, active_review.original, active_review.authorship_concerns,
                 active_review.errors, active_review.level_concerns, rejected_positives)
        for item in active_review.authorship_concerns:
            doc.add_paragraph(f"«{item.quote}» — {item.reason}", style="List Bullet")

    if positives:
        doc.add_heading("Phần làm tốt cần ghi nhận", 2)
        for item in positives:
            doc.add_paragraph(f"«{item.quote}» — {item.reason}", style="List Bullet")
    if levels:
        doc.add_heading("Phần vượt phạm vi cần xem lại", 2)
        for item in levels:
            doc.add_paragraph(f"{item.kind}: {item.quote}. {item.scope}. {item.reason}", style="List Bullet")
            doc.add_paragraph(f"Cách diễn đạt đơn giản hơn: {item.simpler_alternative}")
            doc.add_paragraph(item.source)

    if stopped and session.sentences:
        doc.add_heading("Bản nháp trước đó", 1)
        doc.add_paragraph("Phần viết đúng đề trước lượt chấm bị dừng vẫn được giữ nguyên.")
        preserved = _draft_review(session)
        if session.student_draft != session.draft:
            doc.add_heading("Bài viết gốc đã lưu", 2)
        _writing(
            doc,
            preserved.original,
            preserved.authorship_concerns,
            preserved.errors,
            preserved.level_concerns,
            getattr(preserved, "positive_highlights", []),
        )
        if session.student_draft != session.draft:
            doc.add_heading("Bản ghép đã chỉnh sửa", 2)
            _writing(doc, session.draft)
        with_spaces, without_spaces = character_counts(session.draft)
        doc.add_paragraph(f"Ký tự bản nháp: {with_spaces} có khoảng trắng; {without_spaces} không có khoảng trắng.")

    if not stopped:
        doc.add_heading("Bản đã sửa", 1)
        _writing(doc, session.paragraph)
        with_spaces, without_spaces = character_counts(session.paragraph)
        doc.add_paragraph(f"Ký tự bản đã sửa: {with_spaces} có khoảng trắng; {without_spaces} không có khoảng trắng.")
        doc.add_heading("Bản tham khảo tự nhiên hơn", 1)
        _writing(doc, response.reference_paragraph if response else
                 "Chưa có bản tham khảo. Yêu cầu chấm bài khi bạn muốn nhận đánh giá và bản tham khảo đúng trình độ.")

    if session.outline:
        doc.add_heading("Mạch ý của học sinh", 1)
        for item in session.outline:
            doc.add_paragraph(f"{item.heading}: {item.idea}", style="List Bullet")

    if response:
        doc.add_heading("Đánh giá bài viết", 1)
        doc.add_paragraph("Không phù hợp đề bài — Dừng chấm." if stopped else "Phù hợp đề bài — Chấm tiếp.")
        doc.add_paragraph(response.task_relevance.reason)
        if not stopped:
            doc.add_paragraph(f"Tổng điểm: {format_score(total_score(response.scores))}/5.")
            _table(doc, ("Tiêu chí", "Điểm", "Nhận xét"),
                   [(item.criterion, f"{format_score(item.score)}/{format_score(CRITERION_MAXIMA[item.criterion])}", item.comment)
                    for item in response.scores], (1.8, 1.0, 3.7))
            doc.add_heading("Chi tiết trừ điểm độ chính xác", 2)
            for _, amount, error in deduction_rows(session.final_original, response.errors):
                doc.add_paragraph(f"−{format_score(float(amount))}: {error.category}, {error.original} → {error.correction}. {error.explanation}", style="List Bullet")
            if not response.errors:
                doc.add_paragraph("Không có lỗi: 2 điểm.")

    doc.add_heading("Điểm sáng của bài", 1)
    for item in session.strengths:
        doc.add_paragraph(item, style="List Bullet")
    if not session.strengths:
        doc.add_paragraph("Chưa có nhận xét được ghi nhận.")

    doc.add_heading("Các lỗi đã ghi nhận trong phiên", 1)
    if session.errors:
        for error in session.errors:
            paragraph = doc.add_paragraph()
            paragraph.add_run(f"{error.category}: ").bold = True
            paragraph.add_run(f"{error.original} → {error.correction}. {error.explanation}")
    else:
        doc.add_paragraph("Chưa ghi nhận lỗi trong các câu đã được gia sư nhận xét.")

    doc.add_heading("Checklist ngữ pháp mục tiêu", 1)
    for grammar in topic.grammars(session.level):
        status = "Đã dùng đúng" if grammar.label in session.matched_grammars else "Chưa ghi nhận dùng đúng"
        doc.add_paragraph(f"{grammar.label}: {grammar.meaning}. {status}.", style="List Bullet")

    doc.add_heading("Từ vựng mở rộng", 1)
    if session.vocabulary:
        _table(doc, ("Từ tiếng Hàn", "Nghĩa tiếng Việt", "Ví dụ Sơ cấp"),
               [(item.word, item.meaning, item.example) for item in session.vocabulary], (1.3, 1.8, 3.4))
    else:
        doc.add_paragraph("Chưa có từ vựng mới được ghi nhận.")

    doc.add_heading("Đồng nghĩa và trái nghĩa", 1)
    if session.relations:
        _table(doc, ("Từ gốc", "Đồng nghĩa", "Trái nghĩa", "Mẹo sử dụng"),
               [(item.original_word, ", ".join(item.synonyms) or "Không có cặp phù hợp",
                 ", ".join(item.antonyms) or "Không có cặp phù hợp", item.usage_tip)
                for item in session.relations], (1.0, 1.3, 1.3, 2.9))
    else:
        doc.add_paragraph("Chưa có cặp từ phù hợp được ghi nhận.")

    footer = section.footer.paragraphs[0]
    footer.style = doc.styles["Footer"]
    footer.text = "Hanwrite — Từ ý tưởng đến bài viết"
    alignment_tab = OxmlElement("w:ptab")
    for attribute, value in (("alignment", "right"), ("relativeTo", "margin"), ("leader", "none")):
        alignment_tab.set(qn("w:" + attribute), value)
    footer.add_run()._r.append(alignment_tab)
    page = OxmlElement("w:fldSimple")
    page.set(qn("w:instr"), "PAGE")
    footer._p.append(page)
    output = BytesIO()
    doc.save(output)
    return output.getvalue()
