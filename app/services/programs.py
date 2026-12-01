"""Школьная программа по классам и предметам: темы по четвертям и учебники (авторы).

Файлы — data/programs/programs_*.json. По дате бот понимает, какие темы уже прошли и какая тема идёт сейчас.
Темп у школ разный, поэтому это ориентир: ученик всегда может написать свою тему.
"""
import glob
import json
import logging
import os
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data", "programs")

# Четверти: (начало, конец) как (месяц, день); каникулы относим к предыдущей четверти
QUARTERS = [((9, 1), (10, 31)), ((11, 1), (12, 31)), ((1, 1), (3, 31)), ((4, 1), (5, 31))]


HOME_SCHOOL = "vk"   # СОШ п. Верхнеказымский — школа пилота: её КТП лежит в programs_school.json


class Programs:
    """Примерная (федеральная) программа для всех и КТП отдельных школ поверх неё.

    Файлы: programs_1-4.json … programs_10-11.json — примерная программа; programs_school.json — КТП школы
    пилота (HOME_SCHOOL); schools/<id>.json — КТП других школ ({"school_id": "...", "grades": {...}}).
    Во всех методах school — какая школа; если у неё нет своего КТП по предмету — берётся примерная программа.
    """

    def __init__(self, data_dir: str = DATA_DIR):
        self.data_dir = data_dir
        self.base: Dict[str, Dict[str, Any]] = {}                       # класс -> предмет -> программа
        self.schools: Dict[str, Dict[str, Dict[str, Any]]] = {}         # школа -> класс -> предмет -> КТП
        self.base_authors: Dict[str, Dict[str, List[str]]] = {}
        self.loaded = False

    @property
    def grades(self) -> Dict[str, Dict[str, Any]]:
        """Для совместимости: программа школы пилота поверх примерной."""
        merged = {g: dict(s) for g, s in self.base.items()}
        for g, subjects in self.schools.get(HOME_SCHOOL, {}).items():
            merged.setdefault(g, {}).update(subjects)
        return merged

    def load(self) -> None:
        self.base, self.schools, self.base_authors = {}, {}, {}
        for path in sorted(glob.glob(os.path.join(self.data_dir, "programs_*.json"))):
            data = self._read(path)
            if not data:
                continue
            if data.get("school"):
                self.add_school_program(HOME_SCHOOL, data)
                continue
            for grade, subjects in data.get("grades", {}).items():
                for sid, entry in subjects.items():
                    self.base.setdefault(grade, {})[sid] = dict(entry)
                    self.base_authors.setdefault(grade, {})[sid] = entry.get("authors") or \
                        data.get("authors", {}).get(sid) or []
        for path in sorted(glob.glob(os.path.join(self.data_dir, "schools", "*.json"))):
            data = self._read(path)
            if data and data.get("school_id"):
                self.add_school_program(str(data["school_id"]), data)
        self.loaded = True
        total = sum(len(s) for s in self.base.values())
        logger.info("Программы загружены: примерная — %d предметов, КТП школ: %d", total, len(self.schools))

    @staticmethod
    def _read(path: str) -> Optional[Dict[str, Any]]:
        try:
            return json.load(open(path, encoding="utf-8"))
        except (OSError, ValueError) as e:
            logger.error("Не удалось прочитать программу %s: %s", path, e)
            return None

    def add_school_program(self, school: str, data: Dict[str, Any]) -> None:
        """КТП школы поверх примерной программы (по тем предметам и классам, что в нём есть)."""
        for grade, subjects in (data.get("grades") or {}).items():
            for sid, entry in subjects.items():
                entry = dict(entry)
                entry["school"] = True
                self.schools.setdefault(school, {}).setdefault(str(grade), {})[sid] = entry

    def _ensure(self) -> None:
        if not self.loaded:
            self.load()

    def _entry(self, grade: int, subject_id: str, school: Any) -> Optional[Dict[str, Any]]:
        """school — id школы или уже готовая программа (КТП учителя: {quarters, dates, anchor})."""
        if isinstance(school, dict):
            return school
        self._ensure()
        own = self.schools.get(school or "", {}).get(str(grade), {}).get(subject_id)
        return own or self.base.get(str(grade), {}).get(subject_id)

    def quarters(self, grade: int, subject_id: str, school: Optional[str] = HOME_SCHOOL) -> Optional[List[List[str]]]:
        entry = self._entry(grade, subject_id, school)
        return entry.get("quarters") if entry else None

    def has(self, grade: int, subject_id: str, school: Optional[str] = HOME_SCHOOL) -> bool:
        return bool(self.quarters(grade, subject_id, school))

    def authors_for(self, grade: int, subject_id: str, school: Optional[str] = HOME_SCHOOL) -> List[str]:
        """Учебники: учебник школы — первым, остальные авторы примерной программы — для выбора."""
        self._ensure()
        base = self.base_authors.get(str(grade), {}).get(subject_id, [])
        own = (self.schools.get(school or "", {}).get(str(grade), {}).get(subject_id) or {}).get("authors") or []
        return list(dict.fromkeys(list(own) + list(base)))

    def topics(self, grade: int, subject_id: str, school: Optional[str] = HOME_SCHOOL) -> List[str]:
        return [t for q in (self.quarters(grade, subject_id, school) or []) for t in q]

    def is_school(self, grade: int, subject_id: str, school: Optional[str] = HOME_SCHOOL) -> bool:
        """Программа взята из рабочей программы (КТП) школы, а не примерная."""
        return bool((self._entry(grade, subject_id, school) or {}).get("school"))

    def position(self, grade: int, subject_id: str, today: Optional[date] = None,
                 school: Optional[str] = HOME_SCHOOL) -> Optional[Tuple[int, int]]:
        """(номер четверти 0–3, номер текущей темы во всей программе) или None, если программы нет."""
        quarters = self.quarters(grade, subject_id, school)
        if not quarters:
            return None
        today = today or date.today()
        entry = self._entry(grade, subject_id, school) or {}
        dates = entry.get("dates")
        topics_count = sum(len(q) for q in quarters)
        anchor = entry.get("anchor")
        if anchor and topics_count:
            # учитель отметил «сейчас проходим тему…»: дальше идём в среднем темпе предмета (уроков в неделю)
            try:
                since = (today - date.fromisoformat(anchor["date"])).days
                index = int(anchor["i"]) + max(0, int(since / 7 * topics_count / 34))
            except (KeyError, ValueError, TypeError):
                index = 0
            return self._quarter_of_index(quarters, min(index, topics_count - 1)), min(index, topics_count - 1)
        if dates and len(dates) == topics_count:
            # КТП школы с датами уроков: текущая тема — последняя, чья дата уже наступила
            index = by_date(dates, today)
            bounds, total = [], 0
            for q in quarters:
                total += len(q)
                bounds.append(total)
            return next(i for i, b in enumerate(bounds) if index < b), index
        quarter, fraction = quarter_position(today)
        done_before = sum(len(q) for q in quarters[:quarter])
        in_quarter = len(quarters[quarter])
        if not in_quarter:                      # в этой четверти тем нет (КТП короче года)
            return self._quarter_of_index(quarters, max(0, done_before - 1)), max(0, min(done_before, topics_count) - 1)
        index = done_before + min(in_quarter - 1, int(fraction * in_quarter))
        return quarter, index

    @staticmethod
    def _quarter_of_index(quarters: List[List[str]], index: int) -> int:
        total = 0
        for q, topics in enumerate(quarters):
            total += len(topics)
            if index < total:
                return q
        return len(quarters) - 1

    def passed_topics(self, grade: int, subject_id: str, today: Optional[date] = None,
                      school: Optional[str] = HOME_SCHOOL) -> List[str]:
        """Темы, которые к сегодняшнему дню уже прошли (включая текущую)."""
        pos = self.position(grade, subject_id, today, school)
        return self.topics(grade, subject_id, school)[: pos[1] + 1] if pos else []

    def current_topics(self, grade: int, subject_id: str, today: Optional[date] = None, around: int = 1,
                       school: Optional[str] = HOME_SCHOOL) -> List[str]:
        """Тема, которая по программе идёт сейчас, и соседние (для вопроса «какую тему проходили?»)."""
        pos = self.position(grade, subject_id, today, school)
        if not pos:
            return []
        topics = self.topics(grade, subject_id, school)
        i = pos[1]
        return [topics[j] for j in (i, i - 1, i + 1) if 0 <= j < len(topics)][: around * 2 + 1]


def _school_key(month: int, day: int) -> Tuple[int, int, int]:
    """Порядок дней внутри учебного года: сентябрь–декабрь раньше января–августа."""
    return (0 if month >= 9 else 1, month, day)


def by_date(dates: List[Optional[str]], today: date) -> int:
    """Номер последней темы, дата которой («MM-DD») уже наступила. Летом — последняя тема года."""
    if today.month in (6, 7, 8):
        return len(dates) - 1
    now = _school_key(today.month, today.day)
    index = 0
    for i, d in enumerate(dates):
        if not d:
            continue
        month, day = int(d[:2]), int(d[3:])
        if _school_key(month, day) <= now:
            index = i
        else:
            break
    return index


def quarter_position(today: date) -> Tuple[int, float]:
    """(четверть 0–3, какая доля четверти прошла 0..1). Летом — конец 4-й четверти (год пройден)."""
    if today.month in (6, 7, 8):
        return 3, 1.0
    for index, ((m1, d1), (m2, d2)) in enumerate(QUARTERS):
        start, end = date(today.year, m1, d1), date(today.year, m2, d2)
        if start <= today <= end:
            return index, (today - start).days / max(1, (end - start).days)
    return 0, 0.0


programs = Programs()
