"""Школы: у каждого класса — своя школа, у школы — своя программа (КТП) поверх примерной.

Хранится в Redis:
    schools            — {id: {name, place, by, created}}: школы, которые завели учителя (школа пилота есть всегда)
    tclass_<код>       — поле school: школа класса (у старых классов поля нет — это школа пилота)
    tprofile_<учитель> — поле school: где работает учитель (у учителей до этой версии — школа пилота)

Школу заводит сам учитель при регистрации: ищет свою по названию, а если её нет — добавляет. Администратору
приходит сообщение; лишнюю школу он удаляет или объединяет с другой (/schools). Данные не смешиваются:
учитель по-прежнему видит только учеников, которые сами вступили в его класс по коду.
"""
import random
import string
from typing import Tuple

from app.handlers.tutor.common import *  # noqa: F401,F403
from app.services.programs import HOME_SCHOOL

HOME_NAME, HOME_PLACE = "СОШ п. Верхнеказымский", "п. Верхнеказымский"
SCHOOL_ID_CHARS = string.ascii_lowercase + string.digits
# Слова, которые есть почти в каждом названии — при поиске не учитываем
STOP_WORDS = {"школа", "сош", "оош", "моу", "мбоу", "мкоу", "гбоу", "мaоу", "маоу", "муниципальное", "бюджетное",
              "общеобразовательное", "учреждение", "средняя", "основная", "общеобразовательная", "п", "пос", "посёлок",
              "поселок", "г", "город", "с", "село", "д", "им", "имени", "no", "№"}


def _words(text: str) -> List[str]:
    clean = "".join(ch if ch.isalnum() else " " for ch in (text or "").lower().replace("ё", "е"))
    return [w for w in clean.split() if w not in STOP_WORDS]


class SchoolMixin:
    # ---------- данные ----------

    async def _schools(self) -> Dict[str, Dict[str, Any]]:
        data = load_json(await self.redis.get_state("schools"), {})
        data = data if isinstance(data, dict) else {}
        data.setdefault(HOME_SCHOOL, {"name": HOME_NAME, "place": HOME_PLACE})
        return data

    async def _save_schools(self, data: Dict[str, Dict[str, Any]]) -> None:
        await self.redis.set_state("schools", json.dumps(data, ensure_ascii=False))

    async def school_title(self, sid: Optional[str]) -> str:
        school = (await self._schools()).get(sid or "")
        if not school:
            return ""
        place = school.get("place") or ""
        return school["name"] + (f", {place}" if place and place.lower() not in school["name"].lower() else "")

    @staticmethod
    def class_school(data: Optional[Dict[str, Any]]) -> str:
        """Школа класса. Классы до этой версии — школа пилота."""
        return (data or {}).get("school") or HOME_SCHOOL

    async def teacher_school(self, uid: int) -> Optional[str]:
        """Школа учителя. Учитель, который уже работал в боте до этой версии, — из школы пилота; новый — None."""
        profile = await self._tprofile(uid)
        if "school" in profile:          # пустая строка — школу удалили, учитель выберет заново
            return profile["school"] or None
        if profile.get("kind") or load_json(await self.redis.get_state(f"tclasses_{uid}"), []):
            return HOME_SCHOOL
        return None

    async def student_school(self, uid: int) -> str:
        """Школа ученика — школа его класса. Без класса — школа пилота (так было до этой версии)."""
        code = await self.redis.get_state(f"my_tclass_{uid}")
        return self.class_school(await self._tclass(code)) if code else HOME_SCHOOL

    # ---------- поиск и добавление ----------

    async def find_schools(self, query: str, limit: int = 5) -> List[Tuple[str, Dict[str, Any]]]:
        """Похожие школы: совпадение слов названия и посёлка (номер школы должен совпасть точно)."""
        want = _words(query)
        if not want:
            return []
        numbers = {w for w in want if w.isdigit()}
        scored = []
        for sid, school in (await self._schools()).items():
            have = _words(f"{school.get('name', '')} {school.get('place', '')}")
            if numbers and not numbers & {w for w in have if w.isdigit()}:
                continue
            score = sum(1 for w in want if any(h.startswith(w) or w.startswith(h) for h in have if len(h) > 2 or h.isdigit()))
            if score:
                scored.append((score, sid, school))
        scored.sort(key=lambda x: (-x[0], x[2].get("name", "")))
        return [(sid, school) for _, sid, school in scored[:limit]]

    async def add_school(self, uid: int, name: str, place: str = "") -> str:
        name = " ".join(name.split())[:80]
        place = " ".join(place.split())[:60]
        schools = await self._schools()
        for _ in range(20):
            sid = "".join(random.choice(SCHOOL_ID_CHARS) for _ in range(6))
            if sid not in schools:
                break
        schools[sid] = {"name": name, "place": place, "by": uid, "created": topic_progress.now().date().isoformat()}
        await self._save_schools(schools)
        title = await self.school_title(sid)
        for admin in sorted(settings.admin_ids):
            if admin == uid:
                continue
            try:
                await self.api.send_message(user_id=admin, text=f"🏫 Новая школа в Маячке: {title} (id {sid}).\n"
                                                                 f"Добавил учитель {uid}. Все школы: /schools")
            except Exception as e:
                logger.warning("Не удалось сообщить администратору %s о школе: %s", admin, e)
        return sid

    async def set_teacher_school(self, uid: int, sid: str) -> bool:
        if sid not in await self._schools():
            return False
        profile = await self._tprofile(uid)
        profile["school"] = sid
        await self._save_tprofile(uid, profile)
        return True

    # ---------- в чате: «В какой школе вы работаете?» ----------

    async def ask_teacher_school(self, message: NormalizedMessage, note: str = "") -> None:
        await self.redis.set_state(f"awaiting_tschool_{message.user_id}", "true", ex=3600)
        await self._quiet(message, (f"{note}\n\n" if note else "") +
                          "🏫 В какой школе вы работаете?\n\nНапишите название и населённый пункт, например: "
                          "«Школа №2, п. Белоярский». Я найду её, а если её ещё нет в Маячке — вы её добавите.")

    async def school_search(self, message: NormalizedMessage, text: str) -> None:
        uid = message.user_id
        await self.redis.delete_state(f"awaiting_tschool_{uid}")
        query = " ".join(text.split())[:120]
        await self.redis.set_state(f"tschool_q_{uid}", query, ex=3600)
        found = await self.find_schools(query)
        titles = [await self.school_title(sid) for sid, _ in found]
        rows, lines = [], []
        for n, ((sid, _), title) in enumerate(zip(found, titles), 1):
            lines.append(f"{n}. {title}")
            # длинное название целиком — в тексте, на кнопке — номер
            rows.append([_btn(title if _vis_len(title) <= BUTTON_MAX else f"Школа {n} из списка", f"t_sch_{sid}")])
        rows.append([_btn("➕ Добавить мою школу", "t_schnew")])
        rows.append([_btn("✏️ Написать по-другому", "t_school")])
        text = ("Нашёл похожие школы — выберите свою:\n\n" + "\n".join(lines) +
                "\n\nЕсли вашей нет в списке — нажмите «➕ Добавить мою школу»." if found else
                f"Школы «{query}» в Маячке ещё нет. Добавить её? Название сохраню так, как вы написали.")
        await self._quiet(message, text, keyboard=_kb(rows))

    async def choose_school(self, message: NormalizedMessage, sid: str) -> None:
        if not await self._is_teacher(message.user_id) or not await self.set_teacher_school(message.user_id, sid):
            await self.show_teacher_menu(message)
            return
        await self.show_teacher_menu(message, note=f"✅ Школа: {await self.school_title(sid)}")

    async def add_school_from_query(self, message: NormalizedMessage) -> None:
        uid = message.user_id
        query = await self.redis.get_state(f"tschool_q_{uid}")
        if not await self._is_teacher(uid) or not query:
            await self.ask_teacher_school(message)
            return
        name, _, place = query.partition(",")
        sid = await self.add_school(uid, name.strip() or query, place.strip())
        await self.set_teacher_school(uid, sid)
        await self.redis.delete_state(f"tschool_q_{uid}")
        await self.show_teacher_menu(message, note=f"✅ Школа добавлена: {await self.school_title(sid)}. "
                                                   "Коллеги найдут её по названию, когда будут регистрироваться.")

    # ---------- администратор: /schools, удалить, объединить ----------

    async def _school_stats(self) -> Dict[str, Dict[str, int]]:
        stats: Dict[str, Dict[str, int]] = {}
        for tid in load_json(await self.redis.get_state("teachers"), []):
            school = await self.teacher_school(tid)
            if school:
                stats.setdefault(school, {"teachers": 0, "classes": 0, "students": 0})["teachers"] += 1
            for code in load_json(await self.redis.get_state(f"tclasses_{tid}"), []):
                data = await self._tclass(code)
                if data and data.get("owner") == tid:
                    s = stats.setdefault(self.class_school(data), {"teachers": 0, "classes": 0, "students": 0})
                    s["classes"] += 1
                    s["students"] += len(data["students"])
        return stats

    async def show_schools(self, message: NormalizedMessage) -> None:
        if not self._is_admin(message.user_id):
            await self.answer(message, "Эта команда доступна только администратору бота.")
            return
        schools, stats = await self._schools(), await self._school_stats()
        lines = ["🏫 Школы в Маячке", ""]
        for sid, school in schools.items():
            st = stats.get(sid, {"teachers": 0, "classes": 0, "students": 0})
            lines.append(f"• {await self.school_title(sid)} — id {sid}: учителей {st['teachers']}, "
                         f"классов {st['classes']}, учеников {st['students']}")
        lines += ["", "Удалить пустую школу: /school_del id",
                  "Объединить (классы и учителя первой перейдут во вторую): /school_merge id_откуда id_куда"]
        await self.answer(message, "\n".join(lines))

    async def merge_schools(self, source: str, target: str) -> int:
        """Классы и учителя школы source переходят в target; source удаляется. Возвращает число классов."""
        moved = 0
        for tid in load_json(await self.redis.get_state("teachers"), []):
            profile = await self._tprofile(tid)
            if profile.get("school") == source:
                profile["school"] = target
                await self._save_tprofile(tid, profile)
            for code in load_json(await self.redis.get_state(f"tclasses_{tid}"), []):
                data = await self._tclass(code)
                if data and self.class_school(data) == source:
                    data["school"] = target
                    await self._save_tclass(data)
                    moved += 1
        schools = await self._schools()
        schools.pop(source, None)
        await self._save_schools(schools)
        return moved

    async def school_admin_command(self, message: NormalizedMessage, command: str) -> None:
        if not self._is_admin(message.user_id):
            await self.answer(message, "Эта команда доступна только администратору бота.")
            return
        parts = command.split()
        schools = await self._schools()
        if parts[0] == "/school_del" and len(parts) == 2:
            sid = parts[1]
            if sid == HOME_SCHOOL or sid not in schools:
                await self.answer(message, "Такой школы нет (школу пилота удалить нельзя). Список: /schools")
                return
            if (await self._school_stats()).get(sid, {}).get("classes"):
                await self.answer(message, "В этой школе есть классы. Объедините её с другой: "
                                           f"/school_merge {sid} id_куда")
                return
            title = await self.school_title(sid)
            for tid in load_json(await self.redis.get_state("teachers"), []):
                profile = await self._tprofile(tid)
                if profile.get("school") == sid:     # учитель выберет школу заново при входе в кабинет
                    profile["school"] = ""
                    await self._save_tprofile(tid, profile)
            del schools[sid]
            await self._save_schools(schools)
            await self.answer(message, f"🗑 Школа «{title}» удалена.")
            return
        if parts[0] == "/school_merge" and len(parts) == 3:
            source, target = parts[1], parts[2]
            if source == target or source == HOME_SCHOOL or source not in schools or target not in schools:
                await self.answer(message, "Проверьте id школ (школу пилота можно только оставить). Список: /schools")
                return
            title = await self.school_title(source)
            moved = await self.merge_schools(source, target)
            await self.answer(message, f"✅ «{title}» объединена с «{await self.school_title(target)}». "
                                       f"Перенесено классов: {moved}.")
            return
        await self.answer(message, "Команды: /schools, /school_del id, /school_merge id_откуда id_куда")
