"""API мини-приложения: кабинет учителя — профиль, классы, ученики, слабые темы, задания, результаты, фото решений.

Данные те же, что у кабинета в чате (tclass_<код>, tclasses_<учитель>, tprofile_<учитель>), а действия
(создать класс, задание, напоминание…) выполняют те же методы бота через QuietApi: ученикам уведомления
приходят в чат как обычно, а ответы самому учителю показывает приложение.
"""
from typing import Any, Dict, List, Optional

from app.handlers.tutor.common import DEFAULT_TITLES, SUBJECTS, load_json, subject_title
from app.handlers.tutor.teacher import TEACHER_SUBJECTS
from app.services.programs import programs


class TeacherAPIMixin:

    async def _teacher_or_403(self, h, uid: int) -> None:
        from app.webapp.api import ApiError
        if not await h._is_teacher(uid):
            raise ApiError(403, "Кабинет учителя — только для учителей", "not_teacher")

    async def _class_or_404(self, h, uid: int, code: Any) -> Dict[str, Any]:
        from app.webapp.api import ApiError
        data = await h._own_tclass(uid, str(code or "").upper())
        if not data:
            raise ApiError(404, "Класс не найден", "no_class")
        return data

    def _mine_subjects(self, h, data: Dict[str, Any], uid: int, profile: Dict[str, Any]) -> List[str]:
        return data["teachers"].get(str(uid)) or h._class_subjects(profile, data["grade"])

    # ---------- кабинет: профиль и список классов ----------

    async def teacher_home(self, uid: int) -> Dict[str, Any]:
        async with self._handler() as h:
            await self._teacher_or_403(h, uid)
            profile = await h._tprofile(uid)
            school = await h.teacher_school(uid)
            classes = []
            for code in load_json(await h.redis.get_state(f"tclasses_{uid}"), []):
                data = await h._tclass(code)
                if not data:
                    continue
                mine = h._mine(data, uid)
                classes.append({"code": code, "name": data["name"], "grade": data["grade"],
                                "students": len(data["students"]), "owner": data.get("owner") == uid,
                                "homeroom": h._homeroom(data) == uid,
                                "subjects": ", ".join(DEFAULT_TITLES[x] for x in data["teachers"].get(str(uid)) or []),
                                "assignments": len(mine)})
            classes.sort(key=lambda c: not c["homeroom"])     # свой класс — первым
            return {
                "school": {"id": school, "title": await h.school_title(school)} if school else None,
                "profile": {"kind": profile.get("kind"), "subjects": profile.get("subjects") or [],
                            "homeroom": bool(profile.get("homeroom")), "homeroom_ok": h._homeroom_ok(profile),
                            "name": profile.get("name") or "", "line": h._profile_line(profile) if profile.get("kind") else ""},
                "subject_options": [{"id": sid, "title": DEFAULT_TITLES[sid]} for sid in TEACHER_SUBJECTS],
                "grades": h._teacher_grades(profile) if profile.get("kind") else list(range(1, 12)),
                "classes": classes,
            }

    # ---------- школа учителя: найти свою или добавить ----------

    async def schools_search(self, uid: int, query: Any) -> Dict[str, Any]:
        async with self._handler() as h:
            await self._teacher_or_403(h, uid)
            found = await h.find_schools(str(query or "")[:120])
            return {"schools": [{"id": sid, "title": await h.school_title(sid)} for sid, _ in found]}

    async def teacher_school(self, uid: int, school_id: Any = None, name: Any = None, place: Any = None) -> Dict[str, Any]:
        """Учитель выбрал школу из найденных (school_id) или добавил свою (name, place)."""
        from app.webapp.api import ApiError
        async with self._handler() as h:
            await self._teacher_or_403(h, uid)
            if school_id:
                if not await h.set_teacher_school(uid, str(school_id)):
                    raise ApiError(404, "Такой школы нет", "no_school")
            else:
                name = " ".join(str(name or "").split())
                if len(name) < 3:
                    raise ApiError(400, "Напишите название школы")
                await h.set_teacher_school(uid, await h.add_school(uid, name, str(place or "")))
        return await self.teacher_home(uid)

    async def teacher_profile(self, uid: int, kind: Any, subjects: Any, name: Any, homeroom: Any = None) -> Dict[str, Any]:
        from app.webapp.api import ApiError
        async with self._handler() as h:
            await self._teacher_or_403(h, uid)
            if kind not in ("primary", "subject"):
                raise ApiError(400, "Выберите: начальные классы или предметник")
            subjects = [s for s in (subjects or []) if s in TEACHER_SUBJECTS] if kind == "subject" else []
            homeroom = bool(homeroom) and kind == "subject"   # учитель начальных классов — руководитель и так
            if kind == "subject" and not subjects and not homeroom:
                raise ApiError(400, "Отметьте хотя бы один предмет или «Классный руководитель»")
            name = " ".join(str(name or "").split())[:40]
            if not name:
                raise ApiError(400, "Напишите, как к вам обращаться")
            profile = await h._tprofile(uid)
            profile.update({"kind": kind, "subjects": subjects, "homeroom": homeroom, "name": name})
            await h._save_tprofile(uid, profile)
        return await self.teacher_home(uid)

    async def teacher_class_new(self, uid: int, grade: Any, name: Any) -> Dict[str, Any]:
        from app.webapp.api import ApiError
        async with self._handler() as h:
            await self._teacher_or_403(h, uid)
            if not isinstance(grade, int) or grade not in SUBJECTS or not str(name or "").strip():
                raise ApiError(400, "Укажите класс и название")
            before = set(load_json(await h.redis.get_state(f"tclasses_{uid}"), []))
            await h.create_class(self._quiet(h, uid), str(name), grade)
            new = [c for c in load_json(await h.redis.get_state(f"tclasses_{uid}"), []) if c not in before]
            if not new:
                raise ApiError(400, "Не получилось создать класс")
            return {"code": new[0]}

    async def teacher_class_link(self, uid: int, code: Any) -> Dict[str, Any]:
        from app.webapp.api import ApiError
        async with self._handler() as h:
            await self._teacher_or_403(h, uid)
            clean = "".join(ch for ch in str(code or "").upper() if ch.isalnum())
            await h.link_class(self._quiet(h, uid), clean)
            data = await h._own_tclass(uid, clean[:6])
            if not data or data.get("tkey") != clean[6:]:
                raise ApiError(400, self._last_note(h, "Класса с таким кодом нет"), "code")
            return {"code": data["code"]}

    async def teacher_class_kick(self, uid: int, code: Any, teacher: Any) -> Dict[str, Any]:
        from app.webapp.api import ApiError
        async with self._handler() as h:
            data = await self._class_or_404(h, uid, code)
            if not str(teacher).isdecimal() or not await h.remove_teacher(data, uid, int(teacher)):
                raise ApiError(403, "Этого учителя убрать нельзя", "forbidden")
        return await self.teacher_class(uid, code)

    async def teacher_class_remove(self, uid: int, code: Any) -> Dict[str, Any]:
        """Владелец — удаляет класс, учитель-предметник — отключается от него."""
        async with self._handler() as h:
            data = await self._class_or_404(h, uid, code)
            message = self._quiet(h, uid)
            if data.get("owner") == uid:
                await h.delete_class(message, data["code"])
            else:
                await h.unlink_class(message, data["code"])
        return await self.teacher_home(uid)

    # ---------- класс ----------

    async def teacher_class(self, uid: int, code: Any) -> Dict[str, Any]:
        async with self._handler() as h:
            data = await self._class_or_404(h, uid, code)
            tcode = await h._teacher_code(data)
            profile = await h._tprofile(uid)
            mine_subjects = self._mine_subjects(h, data, uid, profile)
            view_subjects = await h._view_subjects(data, uid)   # классный руководитель — все предметы класса
            head = h._homeroom(data)
            students, weak, parents = [], {}, []
            for sid_ in data["students"]:
                s = await h._student_week(sid_)
                marks = [m["mark"] for m in s["marks"]]
                students.append({"id": sid_, "name": s["name"], "days": s["days"], "solved": s["solved"],
                                 "accuracy": round(100 * s["first"] / s["solved"]) if s["solved"] else None,
                                 "avg_mark": round(sum(marks) / len(marks), 1) if marks else None,
                                 "streak": s["streak"], "weak": len(s["weak"])})
                if head == uid:
                    parents.append({"id": sid_, "name": s["name"], "parents": len(await h._parents_of(sid_))})
                for e in s["weak"]:
                    if e.get("grade") == data["grade"] and e.get("subject_id") in view_subjects:
                        key = (e["subject_id"], e["topic"])
                        weak[key] = weak.get(key, 0) + 1
            teachers = []
            for t, subj in data["teachers"].items():
                kind = (await h._tprofile(int(t))).get("kind")
                teachers.append({"id": int(t) if h._can_remove_teacher(data, uid, int(t)) else None,   # есть id — можно убрать
                                 "name": await h._teacher_name(int(t)), "homeroom": int(t) == head,
                                 "what": "начальные классы" if kind == "primary" else ", ".join(DEFAULT_TITLES[x] for x in subj)})
            today = await h._local_date(uid)
            assignments = []
            for task in reversed(h._mine(data, uid)[-20:]):
                res = list(task["results"].values())
                assignments.append({
                    "id": task["id"], "subject": subject_title(data["grade"], task["subject_id"]), "topic": task["topic"],
                    "created": task.get("created"), "due": task.get("due"), "done": len(res),
                    "photos": sum(1 for r in res if r.get("photo")),
                    "avg_mark": round(sum(r["mark"] for r in res) / len(res), 1) if res else None,
                })
            return {
                "code": data["code"], "tcode": tcode, "name": data["name"], "grade": data["grade"], "owner": data.get("owner") == uid,
                "homeroom": head == uid,
                "parents": sorted(parents, key=lambda p: p["name"]) if head == uid else None,
                "teachers": teachers,
                "students": sorted(students, key=lambda s: s["name"]),
                "week": {"active": sum(1 for s in students if s["solved"]), "solved": sum(s["solved"] for s in students)},
                "weak": [{"subject_id": sid, "subject": subject_title(data["grade"], sid), "topic": topic, "count": n}
                         for (sid, topic), n in sorted(weak.items(), key=lambda kv: -kv[1])[:10]],
                "subjects": [{"id": sid, "title": title,
                              "now": programs.current_topics(data["grade"], sid, today, school=await h.class_program_source(data, sid))[:4],
                              "program": await h.ktp_label(data, sid)}
                             for title, sid in SUBJECTS[data["grade"]] if sid in mine_subjects],
                "assignments": assignments,
                **(await self.class_extras(h, uid, data)),
            }

    # ---------- 📚 программа предмета в классе: КТП учителя, «сейчас проходим тему» ----------

    async def _my_subject(self, h, uid: int, code: Any, subject_id: Any) -> Dict[str, Any]:
        from app.webapp.api import ApiError
        data = await self._class_or_404(h, uid, code)
        if subject_id not in self._mine_subjects(h, data, uid, await h._tprofile(uid)):
            raise ApiError(400, "Это не ваш предмет в этом классе")
        return data

    async def ktp_info(self, uid: int, code: Any, subject_id: Any) -> Dict[str, Any]:
        async with self._handler() as h:
            data = await self._my_subject(h, uid, code, subject_id)
            info = await h.ktp_topics(data, subject_id, uid)
            mine = await h.teacher_ktp(uid, subject_id, data["grade"])
            return {**info, "label": await h.ktp_label(data, subject_id), "own": bool(mine and mine.get("file")),
                    "subject": subject_title(data["grade"], subject_id)}

    async def ktp_parse(self, uid: int, code: Any, subject_id: Any, file: Any, name: Any) -> Dict[str, Any]:
        """Файл КТП из приложения (base64): разбираем и показываем, что нашли. Применяется после ktp_apply."""
        import base64
        from app.services.ktp import KtpError
        from app.webapp.api import ApiError
        async with self._handler() as h:
            data = await self._my_subject(h, uid, code, subject_id)
            text = str(file or "")
            try:
                raw = base64.b64decode(text.split(",", 1)[1] if text.startswith("data:") else text, validate=False)
            except ValueError:
                raw = b""
            if len(raw) < 100:
                raise ApiError(400, "Файл не получен — попробуйте ещё раз")
            if len(raw) > 6 * 1024 * 1024:
                raise ApiError(400, "Файл больше 6 МБ — сохраните программу без картинок или только поурочное планирование")
            try:
                return await h.ktp_preview(uid, data, subject_id, raw, str(name or ""))
            except KtpError as e:
                raise ApiError(400, str(e), "ktp")

    async def ktp_apply(self, uid: int, code: Any, subject_id: Any) -> Dict[str, Any]:
        from app.webapp.api import ApiError
        async with self._handler() as h:
            await self._my_subject(h, uid, code, subject_id)
            grades = await h.ktp_apply(uid)
            if not grades:
                raise ApiError(409, "Проверка устарела — загрузите файл ещё раз", "expired")
            return {"grades": grades}

    async def ktp_now(self, uid: int, code: Any, subject_id: Any, index: Any) -> Dict[str, Any]:
        from app.webapp.api import ApiError
        async with self._handler() as h:
            data = await self._my_subject(h, uid, code, subject_id)
            topic = await h.ktp_set_now(uid, data, subject_id, index if isinstance(index, int) else -1)
            if not topic:
                raise ApiError(400, "Нет такой темы")
            return {"topic": topic}

    async def ktp_reset(self, uid: int, code: Any, subject_id: Any) -> Dict[str, Any]:
        async with self._handler() as h:
            data = await self._my_subject(h, uid, code, subject_id)
            await h.ktp_reset(uid, subject_id, data["grade"])
            return {"label": await h.ktp_label(data, subject_id)}

    async def teacher_student(self, uid: int, code: Any, student: Any) -> Dict[str, Any]:
        from app.webapp.api import ApiError
        async with self._handler() as h:
            data = await self._class_or_404(h, uid, code)
            if not isinstance(student, int) or student not in data["students"]:
                raise ApiError(404, "Ученика нет в этом классе")
            return {"report": await h.student_report_for(data, uid, student)}

    # ---------- задания ----------

    async def teacher_assign(self, uid: int, code: Any, subject_id: Any, topic: Any, due: Any = None) -> Dict[str, Any]:
        from app.webapp.api import ApiError
        async with self._handler() as h:
            data = await self._class_or_404(h, uid, code)
            if subject_id not in self._mine_subjects(h, data, uid, await h._tprofile(uid)):
                raise ApiError(400, "Это не ваш предмет в этом классе")
            topic = " ".join(str(topic or "").split())[:100]
            if not topic:
                raise ApiError(400, "Напишите тему задания")
            await h.create_assignment(self._quiet(h, uid), data["code"], subject_id, topic)
            note = next((n for n in h.api.notes if n.startswith("✅ Задание")), self._last_note(h, ""))
            if due:
                mine = h._mine(await h._tclass(data["code"]), uid)
                if mine:
                    await h.set_due(uid, data["code"], mine[-1]["id"], str(due))
            return {"ok": True, "note": note.split("\n")[0]}

    async def teacher_assignment(self, uid: int, code: Any, aid: Any) -> Dict[str, Any]:
        from app.webapp.api import ApiError
        async with self._handler() as h:
            data = await self._class_or_404(h, uid, code)
            task = next((a for a in h._mine(data, uid) if a["id"] == str(aid)), None)
            if not task:
                raise ApiError(404, "Задание не найдено")
            rows = []
            for student in data["students"]:
                r = task["results"].get(str(student))
                photo = (r or {}).get("photo")
                rows.append({"id": student, "name": (await h._student_week(student))["name"],
                             "done": bool(r), "mark": (r or {}).get("mark"), "right": (r or {}).get("right"),
                             "total": (r or {}).get("total"), "photo": bool(photo),
                             "photo_checked": bool(photo and photo.get("checked"))})
            return {"id": task["id"], "subject": subject_title(data["grade"], task["subject_id"]),
                    "topic": task["topic"], "created": task.get("created"), "due": task.get("due"),
                    "students": sorted(rows, key=lambda r: (not r["done"], r["name"]))}

    async def teacher_remind(self, uid: int, code: Any, aid: Any) -> Dict[str, Any]:
        async with self._handler() as h:
            data = await self._class_or_404(h, uid, code)
            await h.remind_assignment(self._quiet(h, uid), data["code"], str(aid))
            note = next((n for n in h.api.notes if n.startswith("🔔")), "🔔 Напомнил")
            return {"note": note}

    async def teacher_photo(self, uid: int, code: Any, aid: Any, student: Any) -> Optional[bytes]:
        """Фото решения ученика (картинка скачивается из MAX и отдаётся приложению)."""
        async with self._handler() as h:
            data = await self._class_or_404(h, uid, code)
            task = next((a for a in h._mine(data, uid) if a["id"] == str(aid)), None)
            photo = ((task or {}).get("results", {}).get(str(student)) or {}).get("photo")
            if not photo or not photo.get("url"):
                return None
            if str(photo["url"]).startswith("appimg:"):          # фото прислано из приложения — лежит в Redis
                import base64
                raw = await h.redis.get_state(f"appimg_{photo['url'][len('appimg:'):]}")
                return base64.b64decode(raw) if raw else None
            return await h.api.download_image(photo["url"])
