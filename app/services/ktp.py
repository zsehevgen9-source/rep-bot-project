"""КТП учителя из файла: поурочное планирование (Word, Excel или PDF) → темы уроков по классам и их даты.

Рассчитан на рабочие программы из Конструктора (edsoo.ru): раздел «ПОУРОЧНОЕ ПЛАНИРОВАНИЕ», перед каждой таблицей —
«N КЛАСС», в таблице «№ | Тема урока | Количество часов | Дата изучения | …». Строка урока — номер, тема и (если
есть) дата. Тематическое планирование («1.1 Раздел…») не берём: там разделы, а не уроки.
"""
import io
import re
import time
import zipfile
from datetime import date, timedelta
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple
from xml.etree import ElementTree

from app.services.documents import check_unzipped

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
GRADE_RE = re.compile(r"(?<!\d)(1[01]|[1-9])\s*[-–]?\s*(?:й\s*)?КЛАСС", re.IGNORECASE)
DATE_RE = re.compile(r"^(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?(?:г\.?|года)?$")
MONTHS = ("янв", "фев", "мар", "апр", "ма", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
WORD_DATE_RE = re.compile(r"^(\d{1,2})(янв|фев|мар|апр|ма(?=[йя])|июн|июл|авг|сен|окт|ноя|дек)[а-я]*\.?(?:\d{4})?(?:г\.?|года)?$")
NUM_RE = re.compile(r"^\d{1,3}[.)]?$")
TERM_RE = re.compile(r"четверт|триместр|полугоди|модул", re.IGNORECASE)
MAX_LESSONS = 250            # в году у предмета не больше ~200 уроков: больше — не таблица уроков
MAX_PDF_PAGES, MAX_PDF_SECONDS = 200, 60
PDF_TOO_BIG = "PDF слишком большой. Сохраните в отдельный файл только «Поурочное планирование» или загрузите Word (.docx)."
QUARTER_STARTS = [(9, 1), (11, 1), (1, 1), (4, 1)]   # как в programs.QUARTERS


class KtpError(Exception):
    pass


# ---------- события документа: заголовок «N КЛАСС» или строка таблицы ----------

Event = Tuple[str, Any]       # ("text", "строка") | ("row", ["ячейка", …])


def _docx_events(data: bytes) -> Iterator[Event]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        check_unzipped(z, "word/document.xml")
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
        check_unzipped(z, *[n for n in z.namelist() if re.match(r"xl/(sharedStrings|worksheets/sheet\d+)\.xml$", n)])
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


def _pdf_pages(data: bytes) -> Iterator[Tuple[List[Event], bool]]:
    """Страницы PDF: события сверху вниз и «низ таблицы не закрыт линией» (строка продолжится на следующей странице)."""
    import pdfplumber     # таблицы PDF читаем по линиям ячеек: текст в ячейке переносится на несколько строк
    started = time.monotonic()
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages) > MAX_PDF_PAGES:
            raise KtpError(PDF_TOO_BIG)
        for page in pdf.pages:
            # shortcut: время сверяем между страницами, одна очень тяжёлая страница не прерывается
            if time.monotonic() - started > MAX_PDF_SECONDS:
                raise KtpError(PDF_TOO_BIG)
            settings, bottom_open = {}, False
            sides = [e for e in page.edges if e["orientation"] == "v" and e["height"] > 5]
            if sides:     # у разорванной строки нет линии по краю страницы — без неё ячейка не находится
                top, bottom = min(e["top"] for e in sides), max(e["bottom"] for e in sides)
                settings = {"explicit_horizontal_lines": [top, bottom]}
                bottom_open = not any(e["orientation"] == "h" and e["width"] > 5 and abs(e["top"] - bottom) < 3
                                      for e in page.edges)
            tables = page.find_tables(settings)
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
            page.close()     # иначе разобранные страницы остаются в памяти
            yield [event for _, event in sorted(items, key=lambda x: x[0])], bottom_open


def _continues(prev: List[str], cells: List[str], bottom_open: bool) -> bool:
    """cells — вторая половина строки prev, разорванной между страницами (номер урока есть только у одной половины)."""
    if len(prev) != len(cells) or len(cells) < 2 or "тема урока" in " ".join(prev + cells).lower():
        return False
    numbered = [bool(NUM_RE.match(c[0])) for c in (prev, cells)]
    if sum(numbered) != 1 or (cells if numbered[0] else prev)[0]:
        return False
    text = next((c for c in cells[1:] if c), "")
    return bool(text) and (bottom_open or not text[0].isupper())


def join_pages(pages: Iterable[Tuple[List[Event], bool]]) -> List[Event]:
    """События страниц подряд: повторённую шапку таблицы пропускаем, разорванные строки соединяем."""
    out: List[Event] = []
    heads = set()
    tail, was_open = -1, False          # место последней строки таблицы прошлой страницы
    for events, bottom_open in pages:
        at_start, in_head, last = True, False, -1
        for kind, value in events:
            if kind == "row":
                if at_start and tuple(value) in heads:
                    continue
                if at_start and tail >= 0 and _continues(out[tail][1], value, was_open):
                    out[tail] = ("row", [" ".join(x for x in pair if x) for pair in zip(out[tail][1], value)])
                    at_start, last = False, tail
                    continue
                at_start = False
                in_head = "тема урока" in " ".join(value).lower() or (in_head and not _lesson(value))
                if in_head:
                    heads.add(tuple(value))
                last = len(out)
            out.append((kind, value))
        tail, was_open = last, bottom_open
    return out


# ---------- уроки ----------

def _excel_date(serial: str) -> Optional[date]:
    try:
        n = float(serial)
    except ValueError:
        return None
    return date(1899, 12, 30) + timedelta(days=int(n)) if 40000 < n < 60000 else None


def _parse_date(text: str) -> Optional[str]:
    """«01.09.2026 г.», «1.9.26», «01.09», «1 сентября», «2026-09-01» или число из Excel → «MM-DD»."""
    text = "".join((text or "").lower().split())      # в узком столбце PDF дата разорвана: «01.09. 2026»
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        return f"{m.group(2)}-{m.group(3)}"
    d = _excel_date(text) if re.fullmatch(r"\d{5}(\.\d+)?", text) else None
    if d:
        return f"{d.month:02d}-{d.day:02d}"
    m = DATE_RE.match(text)
    if m:
        day, month = int(m.group(1)), int(m.group(2))
    else:
        m = WORD_DATE_RE.match(text)
        if not m:
            return None
        day, month = int(m.group(1)), MONTHS.index(m.group(2)) + 1
    return f"{month:02d}-{day:02d}" if 1 <= day <= 31 and 1 <= month <= 12 else None


def _lesson(cells: List[str], col: int = 1) -> Optional[Tuple[int, str, Optional[str]]]:
    """Строка урока: номер, тема (столбец col) и дата, если есть."""
    cells = [c.strip() for c in cells]
    if len(cells) <= col or not NUM_RE.match(cells[0]):
        return None
    topic = " ".join(cells[col].split()).strip(" .")
    if not topic or topic.lower().startswith(("итого", "общее количество")) or NUM_RE.match(topic):
        return None
    if _parse_date(topic) and not re.search("[а-яё]{3}", topic.lower()):     # тема «8 марта» — можно, «01.09» — нет
        return None
    when = next((d for d in (_parse_date(c) for c in cells[col + 1:] + cells[1:col]) if d), None)
    return int(cells[0].rstrip(".)")), topic[:200], when


def _year_order(mmdd: str) -> int:
    """Место дня в учебном году: сентябрь — первый месяц."""
    return (int(mmdd[:2]) - 9) % 12 * 100 + int(mmdd[3:])


def _same_year(old: Dict[str, Any], new: Dict[str, Any]) -> bool:
    """new продолжает old (нумерация с 1 в каждой четверти), а не другой вариант планирования того же класса."""
    if old["grade"] != new["grade"]:
        return False
    before = [l["date"] for l in old["lessons"] if l["date"]]
    after = [l["date"] for l in new["lessons"] if l["date"]]
    if before and after:
        return _year_order(after[0]) >= _year_order(before[-1])
    return new["term"] and not before and not after


def lesson_sections(events: Iterator[Event]) -> List[Dict[str, Any]]:
    """Таблицы уроков по порядку: [{grade (или None), lessons: [{topic, date}], gaps: [пропущенные номера]}].

    Нумерация с 1 — новая таблица; таблицы четвертей одного класса соединяем."""
    sections: List[Dict[str, Any]] = []
    grade: Optional[int] = None
    in_lessons = False          # после «ПОУРОЧНОЕ ПЛАНИРОВАНИЕ» или шапки «Тема урока»
    last_n = 0
    col, width = 1, 0           # столбец темы по шапке и сколько в ней столбцов
    term = False                # после прошлого урока было «2 четверть», «II полугодие»…
    for kind, value in events:
        if kind == "text":
            text = value.upper()
            term = term or bool(TERM_RE.search(value))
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
            col, width = max(1, next((i for i, c in enumerate(cells) if "тема урока" in c.lower()), 1)), len(cells)
            continue
        lesson = _lesson(cells, col if len(cells) == width else 1)
        if not lesson:
            term = term or bool(TERM_RE.search(head))
            continue
        n, topic, when = lesson
        if not in_lessons and not when:
            continue
        if n == 1 or not sections or n < last_n:
            sections.append({"grade": grade, "lessons": [], "term": term, "numbers": set()})
        sections[-1]["lessons"].append({"topic": topic, "date": when})
        sections[-1]["numbers"].add(n)
        last_n, term = n, False
    merged: List[Dict[str, Any]] = []
    for s in sections:
        numbers = s.pop("numbers")
        s["gaps"] = sorted(set(range(1, max(numbers))) - numbers)
        if merged and _same_year(merged[-1], s):
            merged[-1]["lessons"] += s["lessons"]
            merged[-1]["gaps"] += s["gaps"]
        else:
            merged.append(s)
    # мелкие обрывки (одна-две строки) — не таблица уроков
    return [s for s in merged if 3 <= len(s["lessons"]) <= MAX_LESSONS]


def parse_ktp(data: bytes, filename: str = "") -> List[Dict[str, Any]]:
    """Разбор файла КТП. Ошибка KtpError — с понятным учителю текстом."""
    name = (filename or "").lower()
    try:
        if data[:5] == b"%PDF-" or name.endswith(".pdf"):
            events = join_pages(_pdf_pages(data))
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
