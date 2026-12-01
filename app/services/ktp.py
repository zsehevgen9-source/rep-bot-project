"""КТП учителя из файла: поурочное планирование (Word, Excel или PDF) → темы уроков по классам и их даты.

Рассчитан на рабочие программы из Конструктора (edsoo.ru): раздел «ПОУРОЧНОЕ ПЛАНИРОВАНИЕ», перед каждой таблицей —
«N КЛАСС», в таблице «№ | Тема урока | Количество часов | Дата изучения | …». Строка урока — номер, тема и (если
есть) дата. Тематическое планирование («1.1 Раздел…») не берём: там разделы, а не уроки.
"""
import io
import re
import zipfile
from datetime import date, timedelta
from typing import Any, Dict, Iterator, List, Optional, Tuple
from xml.etree import ElementTree

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
GRADE_RE = re.compile(r"(?<!\d)(1[01]|[1-9])\s*[-–]?\s*(?:й\s*)?КЛАСС", re.IGNORECASE)
DATE_RE = re.compile(r"^(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?$")
NUM_RE = re.compile(r"^\d{1,3}\.?$")
MAX_LESSONS = 250            # в году у предмета не больше ~200 уроков: больше — не таблица уроков
QUARTER_STARTS = [(9, 1), (11, 1), (1, 1), (4, 1)]   # как в programs.QUARTERS


class KtpError(Exception):
    pass


# ---------- события документа: заголовок «N КЛАСС» или строка таблицы ----------

Event = Tuple[str, Any]       # ("text", "строка") | ("row", ["ячейка", …])


def _docx_events(data: bytes) -> Iterator[Event]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = ElementTree.fromstring(z.read("word/document.xml"))
    body = root.find(f"{_W}body")
    for block in (body if body is not None else []):
        if block.tag == f"{_W}p":
            yield "text", "".join(t.text or "" for t in block.iter(f"{_W}t"))
        elif block.tag == f"{_W}tbl":
            for row in block.iter(f"{_W}tr"):
                cells = []
                for cell in row.findall(f"{_W}tc"):
                    paras = ["".join(t.text or "" for t in p.iter(f"{_W}t")) for p in cell.iter(f"{_W}p")]
                    cells.append(" ".join(p.strip() for p in paras if p.strip()))
                yield "row", cells


def _xlsx_events(data: bytes) -> Iterator[Event]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ElementTree.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{_S}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{_S}t")))
        sheets = sorted((n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[-1]))
        roots = [ElementTree.fromstring(z.read(n)) for n in sheets]
    for root in roots:
        for row in root.iter(f"{_S}row"):
            cells = []
            for c in row.iter(f"{_S}c"):
                value, inline = c.find(f"{_S}v"), c.find(f"{_S}is")
                if c.get("t") == "s" and value is not None and (value.text or "").isdigit():
                    i = int(value.text)
                    cells.append(shared[i] if i < len(shared) else "")
                elif inline is not None:
                    cells.append("".join(t.text or "" for t in inline.iter(f"{_S}t")))
                else:
                    cells.append(value.text if value is not None and value.text else "")
            joined = " ".join(cells)
            if GRADE_RE.search(joined) and not any(NUM_RE.match(x.strip()) for x in cells[:1]):
                yield "text", joined
            yield "row", [x.strip() for x in cells]


def _pdf_events(data: bytes) -> Iterator[Event]:
    import pdfplumber     # таблицы PDF читаем по линиям ячеек: текст в ячейке переносится на несколько строк
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            tables = page.find_tables()
            words = page.extract_words()
            items: List[Tuple[float, Event]] = []
            # заголовки «N КЛАСС» вне таблиц — по строкам текста страницы
            lines: Dict[int, List[str]] = {}
            for w in words:
                if any(t.bbox[1] <= w["top"] <= t.bbox[3] and t.bbox[0] <= w["x0"] <= t.bbox[2] for t in tables):
                    continue
                lines.setdefault(round(w["top"]), []).append(w["text"])
            for top, ws in lines.items():
                items.append((top, ("text", " ".join(ws))))
            for t in tables:
                for i, row in enumerate(t.extract()):
                    items.append((t.bbox[1] + i * 0.01, ("row", [" ".join((c or "").split()) for c in row])))
            for _, event in sorted(items, key=lambda x: x[0]):
                yield event


# ---------- уроки ----------

def _excel_date(serial: str) -> Optional[date]:
    try:
        n = float(serial)
    except ValueError:
        return None
    return date(1899, 12, 30) + timedelta(days=int(n)) if 40000 < n < 60000 else None


def _parse_date(text: str) -> Optional[str]:
    """«01.09.2026», «1.9.26», «01.09», «2026-09-01» или число из Excel → «MM-DD»."""
    text = (text or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        return f"{m.group(2)}-{m.group(3)}"
    d = _excel_date(text) if re.fullmatch(r"\d{5}(\.\d+)?", text) else None
    if d:
        return f"{d.month:02d}-{d.day:02d}"
    m = DATE_RE.match(text)
    if m:
        day, month = int(m.group(1)), int(m.group(2))
        if 1 <= day <= 31 and 1 <= month <= 12:
            return f"{month:02d}-{day:02d}"
    return None


def _lesson(cells: List[str]) -> Optional[Tuple[int, str, Optional[str]]]:
    cells = [c.strip() for c in cells]
    if len(cells) < 2 or not NUM_RE.match(cells[0]):
        return None
    topic = " ".join(cells[1].split()).strip(" .")
    if not topic or topic.lower().startswith(("итого", "общее количество")) or NUM_RE.match(topic):
        return None
    when = next((d for d in (_parse_date(c) for c in cells[2:]) if d), None)
    return int(cells[0].rstrip(".")), topic[:200], when


def lesson_sections(events: Iterator[Event]) -> List[Dict[str, Any]]:
    """Таблицы уроков по порядку: [{grade (или None), lessons: [{topic, date}]}]. Нумерация с 1 — новая таблица."""
    sections: List[Dict[str, Any]] = []
    grade: Optional[int] = None
    in_lessons = False          # после «ПОУРОЧНОЕ ПЛАНИРОВАНИЕ» или шапки «Тема урока»
    last_n = 0
    for kind, value in events:
        if kind == "text":
            text = value.upper()
            if "ПОУРОЧН" in text:
                in_lessons = True
            if "ТЕМАТИЧЕСК" in text and "ПОУРОЧН" not in text:
                in_lessons = False
            m = GRADE_RE.search(value)
            if m and len(value) < 80:
                grade = int(m.group(1))
            continue
        cells = value
        head = " ".join(cells).lower()
        if "тема урока" in head:
            in_lessons = True
            continue
        lesson = _lesson(cells)
        if not lesson:
            continue
        n, topic, when = lesson
        if not in_lessons and not when:
            continue
        if n == 1 or not sections or n <= last_n:
            sections.append({"grade": grade, "lessons": []})
        sections[-1]["lessons"].append({"topic": topic, "date": when})
        last_n = n
    # мелкие обрывки (одна-две строки) — не таблица уроков
    return [s for s in sections if 3 <= len(s["lessons"]) <= MAX_LESSONS]


def parse_ktp(data: bytes, filename: str = "") -> List[Dict[str, Any]]:
    """Разбор файла КТП. Ошибка KtpError — с понятным учителю текстом."""
    name = (filename or "").lower()
    try:
        if data[:5] == b"%PDF-" or name.endswith(".pdf"):
            events = list(_pdf_events(data))
        elif data[:2] == b"PK" and (name.endswith((".xlsx", ".xlsm")) or b"xl/workbook" in data[:4000]):
            events = list(_xlsx_events(data))
        elif data[:2] == b"PK":
            events = list(_docx_events(data))
        else:
            raise KtpError("Это не Word (.docx), не Excel (.xlsx) и не PDF. Старый формат .doc сохраните как .docx.")
    except KtpError:
        raise
    except Exception as e:
        raise KtpError(f"Не получилось открыть файл ({type(e).__name__}). Попробуйте сохранить его ещё раз как .docx.")
    sections = lesson_sections(iter(events))
    if not sections:
        raise KtpError("Не нашёл в файле таблицу уроков (раздел «Поурочное планирование»: № урока, тема, дата).")
    return sections


# ---------- программа для бота: темы по четвертям и даты ----------

def _quarter_of(mmdd: str) -> int:
    month = int(mmdd[:2])
    if 9 <= month <= 10:
        return 0
    if 11 <= month <= 12:
        return 1
    if 1 <= month <= 3:
        return 2
    return 3


def to_program(lessons: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Уроки → {quarters, dates}. Даты есть почти у всех — четверти по датам; нет — темы делим на 4 части поровну."""
    topics = [l["topic"] for l in lessons]
    dates = [l.get("date") for l in lessons]
    with_dates = sum(1 for d in dates if d)
    if with_dates >= len(lessons) * 0.8:
        # пропуски дат заполняем предыдущей датой, чтобы порядок сохранился
        filled, prev = [], None
        for d in dates:
            prev = d or prev or "09-01"
            filled.append(prev)
        quarters: List[List[str]] = [[], [], [], []]
        q = 0
        for topic, d in zip(topics, filled):
            q = max(q, _quarter_of(d))          # четверть не идёт назад (опечатка в дате не ломает порядок)
            quarters[q].append(topic)
        return {"quarters": quarters, "dates": filled}
    n = len(topics)
    bounds = [round(n * i / 4) for i in range(5)]
    return {"quarters": [topics[bounds[i]:bounds[i + 1]] for i in range(4)], "dates": None}
