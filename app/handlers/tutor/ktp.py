"""КТП учителя: загрузка файла (Word, Excel, PDF) с проверкой и «📍 Сейчас проходим тему».

Хранится в Redis: ktp_<учитель>_<предмет>_<класс (1–11)> — {quarters, dates, anchor, file, uploaded, lessons}.
Чья программа у ученика по предмету: КТП учителя, который ведёт этот предмет в его классе → КТП школы →
примерная программа. Так в 7А и 7Б одной школы алгебра может идти по разным КТП, если учителя разные.
"""
import asyncio

from app.handlers.tutor.common import *  # noqa: F401,F403
from app.services import ktp as ktp_rules
from app.services.programs import programs

PENDING_TTL = 3600


class KtpMixin:
    # ---------- чья программа ----------

    async def teacher_ktp(self, uid: int, sid: str, grade: int) -> Optional[Dict[str, Any]]:
        rec = load_json(await self.redis.get_state(f"ktp_{uid}_{sid}_{grade}"), None)
        return rec if isinstance(rec, dict) and rec.get("quarters") else None

    async def class_program_source(self, data: Dict[str, Any], sid: str) -> Any:
        """Программа предмета в классе: КТП учителя этого предмета, иначе школа класса (её КТП или примерная)."""
        for t, subjects in data.get("teachers", {}).items():
            if sid in (subjects or []):
                rec = await self.teacher_ktp(int(t), sid, data["grade"])
                if rec:
                    return rec
        return self.class_school(data)

    async def program_source(self, uid: int, sid: str) -> Any:
        """Программа предмета у ученика — программа его класса; без класса — школа пилота."""
        code = await self.redis.get_state(f"my_tclass_{uid}")
        data = await self._tclass(code) if code else None
        if data and uid in data.get("students", []):
            return await self.class_program_source(data, sid)
        return await self.student_school(uid)

    async def ktp_label(self, data: Dict[str, Any], sid: str) -> str:
        source = await self.class_program_source(data, sid)
        if isinstance(source, dict):
            if source.get("anchor") and not source.get("file"):
                return "программа школы, текущая тема отмечена учителем"
            return f"КТП учителя ({source.get('file') or 'файл'}, загружен {source.get('uploaded', '')})"
        return "КТП школы" if programs.is_school(data["grade"], sid, source) else "примерная (федеральная) программа"

    # ---------- загрузка файла ----------

    async def ktp_preview(self, uid: int, data: Dict[str, Any], sid: str, raw: bytes, filename: str) -> Dict[str, Any]:
        """Разбираем файл и показываем, что нашли. Применяется только после «Всё верно» (ktp_apply)."""
        sections = await asyncio.get_running_loop().run_in_executor(None, ktp_rules.parse_ktp, raw, filename)
        grade = data["grade"]
        by_grade = {s["grade"]: s for s in sections if s["grade"]}
        found_grades = [s["grade"] for s in sections]
        if found_grades.count(grade) > 1 or (not by_grade and len(sections) > 1):
            raise ktp_rules.KtpError(f"В файле несколько таблиц уроков для {grade} класса или без подписи класса. "
                                     "Оставьте одну и загрузите файл ещё раз.")
        if grade in by_grade:
            chosen = {grade: by_grade[grade]}
        elif not by_grade and len(sections) == 1:
            chosen = {grade: sections[0]}           # в файле один класс без подписи — это класс учителя
        else:
            found = ", ".join(f"{g}" for g in sorted(by_grade)) or "без подписи классов"
            raise ktp_rules.KtpError(f"В файле уроки для классов: {found}, а «{data['name']}» — {grade} класс. "
                                     "Загрузите КТП своего класса.")
        # тот же файл подходит и другим классам учителя по этому предмету (например, КТП 1–4 классов)
        for code in load_json(await self.redis.get_state(f"tclasses_{uid}"), []):
            other = await self._tclass(code)
            if other and found_grades.count(other["grade"]) == 1 and sid in (other["teachers"].get(str(uid)) or []):
                chosen.setdefault(other["grade"], by_grade[other["grade"]])
        today = await self._local_date(uid)
        grades = []
        for g, section in sorted(chosen.items()):
            program = ktp_rules.to_program(section["lessons"])
            now = programs.current_topics(g, sid, today, school=program)
            grades.append({"grade": g, "lessons": len(section["lessons"]),
                           "dated": bool(program["dates"]), "first": [l["topic"] for l in section["lessons"][:3]],
                           "now": now[0] if now else None, "gaps": section["gaps"]})
        await self.redis.set_state(f"ktp_pending_{uid}", json.dumps({
            "sid": sid, "file": (filename or "КТП")[-60:],
            "programs": {str(g): ktp_rules.to_program(s["lessons"]) for g, s in chosen.items()},
        }, ensure_ascii=False), ex=PENDING_TTL)
        return {"subject": subject_title(grade, sid), "grades": grades}

    async def ktp_apply(self, uid: int) -> List[int]:
        pending = load_json(await self.redis.get_state(f"ktp_pending_{uid}"), None)
        if not isinstance(pending, dict):
            return []
        uploaded = topic_progress.now().date().strftime("%d.%m")
        for g, program in pending["programs"].items():
            rec = {**program, "school": True, "file": pending["file"], "uploaded": uploaded, "anchor": None}
            await self.redis.set_state(f"ktp_{uid}_{pending['sid']}_{g}", json.dumps(rec, ensure_ascii=False))
        await self.redis.delete_state(f"ktp_pending_{uid}")
        return sorted(int(g) for g in pending["programs"])

    async def ktp_reset(self, uid: int, sid: str, grade: int) -> None:
        await self.redis.delete_state(f"ktp_{uid}_{sid}_{grade}")

    # ---------- 📍 сейчас проходим тему ----------

    async def ktp_topics(self, data: Dict[str, Any], sid: str, uid: int) -> Dict[str, Any]:
        source = await self.class_program_source(data, sid)
        topics = programs.topics(data["grade"], sid, source)
        pos = programs.position(data["grade"], sid, await self._local_date(uid), source)
        return {"topics": topics, "current": pos[1] if pos else None}

    async def ktp_set_now(self, uid: int, data: Dict[str, Any], sid: str, index: int) -> Optional[str]:
        """Учитель отметил текущую тему: программа класса дальше идёт от неё. Возвращает тему или None."""
        grade = data["grade"]
        rec = await self.teacher_ktp(uid, sid, grade)
        if not rec:   # своего КТП нет — берём программу класса (школы или примерную) и отмечаем в ней тему
            source = await self.class_program_source(data, sid)
            quarters = programs.quarters(grade, sid, source)
            if not quarters:
                return None
            rec = {"quarters": quarters, "dates": None, "file": None, "school": True,
                   "uploaded": topic_progress.now().date().strftime("%d.%m")}
        topics = [t for q in rec["quarters"] for t in q]
        if not 0 <= index < len(topics):
            return None
        rec["anchor"] = {"i": index, "date": (await self._local_date(uid)).isoformat()}
        await self.redis.set_state(f"ktp_{uid}_{sid}_{grade}", json.dumps(rec, ensure_ascii=False))
        return topics[index]
