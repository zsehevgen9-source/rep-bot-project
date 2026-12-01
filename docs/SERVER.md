# Маячок на сервере: бот работает, когда компьютер выключен

Бот переезжает с домашнего компьютера на **виртуальный сервер** — компьютер в дата-центре, который работает круглосуточно.
Входящие подключения боту не нужны (он сам забирает сообщения у MAX), поэтому **домен и сертификат не нужны**.
Нужен сервер с Ubuntu, 2 ГБ памяти и 20 ГБ диска.

Ниже — на примере **Yandex Cloud** (аккаунт и оплата там уже есть: YandexGPT и озвучка работают через него).
Подойдёт и любой другой российский VPS с Ubuntu 22.04/24.04 — тогда пропустите шаг 2 и возьмите у хостинга IP-адрес, логин и пароль/ключ.

> Данные детей остаются в России (серверы Yandex Cloud) — это важно для закона о персональных данных (152-ФЗ).

---

## Шаг 1. Ключ для входа на сервер (на своём компьютере, один раз)

1. Откройте **PowerShell** (Пуск → напишите «PowerShell»).
2. Вставьте команду и нажмите Enter:
   ```
   ssh-keygen -t ed25519
   ```
   На все вопросы просто жмите **Enter** (три раза).
3. Покажите открытую часть ключа:
   ```
   type $HOME\.ssh\id_ed25519.pub
   ```
   Появится строка вида `ssh-ed25519 AAAA… имя@компьютер` — скопируйте её **целиком**, она понадобится на шаге 2.
   Это открытый ключ, его можно вставлять на сайты. Файл `id_ed25519` без `.pub` — секретный, его никому не отправляйте.

## Шаг 2. Создать сервер в Yandex Cloud

1. Откройте [console.yandex.cloud](https://console.yandex.cloud) → ваш каталог → **Compute Cloud** → **Создать ВМ** (виртуальную машину).
2. Заполните (названия полей могут чуть отличаться):
   - **Образ**: Ubuntu **24.04 LTS**;
   - **Зона доступности**: любая, например `ru-central1-a`;
   - **Диск**: 20 ГБ (HDD подойдёт — дешевле);
   - **Вычислительные ресурсы** → своя конфигурация: платформа Intel Ice Lake, **vCPU: 2**, **гарантированная доля vCPU: 20%**, **RAM: 2 ГБ**;
   - **Прерываемая** — **выключить** (иначе Яндекс выключает сервер раз в сутки);
   - **Публичный IP-адрес**: Автоматически;
   - **Доступ**: по SSH-ключу. **Логин**: `mayak`. **SSH-ключ**: вставьте строку из шага 1;
   - **Имя ВМ**: `mayachok`.
3. Нажмите **Создать ВМ**. Через 1–2 минуты статус станет «Running».
4. Скопируйте **публичный IPv4-адрес** сервера (например, `51.250.12.34`) — дальше он везде вместо `IP`.

**Сколько стоит:** примерно 1 300–1 600 ₽ в месяц (2 vCPU с долей 20% и 2 ГБ памяти — около 1 220 ₽ за 30 дней, плюс диск и публичный адрес).
Точную сумму покажет калькулятор справа при создании ВМ. Деньги списываются с того же баланса, что и за YandexGPT.

## Шаг 3. Подготовить сервер

1. В PowerShell зайдите на сервер (вместо `IP` — адрес из шага 2):
   ```
   ssh mayak@IP
   ```
   На вопрос «Are you sure you want to continue connecting» напишите `yes` и Enter.
   Получилось, если строка стала начинаться с `mayak@mayachok:~$`.
2. Пока выйдите обратно: `exit`.

## Шаг 4. Сохранить данные с домашнего компьютера

Бот дома **должен быть запущен** (`docker compose up -d`).

1. Скачайте новый архив **mayachok-dlya-github.zip** (в нём есть скрипты для переезда) и распакуйте в папку проекта с заменой.
   Внутри архива папка `mayachok` — копируйте её **содержимое** в папку проекта.
2. Пересоберите бота дома, чтобы в нём появился инструмент переноса:
   ```
   docker compose up -d --build
   ```
3. В PowerShell в папке проекта:
   ```
   powershell -ExecutionPolicy Bypass -File scripts\export_data.ps1
   ```
   Появится папка **perenos**: копия базы, данные Redis (классы учителей, маяк, альбомы, карточки) и настройки `.env`.
4. **Сразу остановите бота дома** — два одинаковых бота одновременно мешают друг другу:
   ```
   docker compose stop bot
   ```

> В папке perenos — данные детей и токены. Никому её не отправляйте, только на свой сервер. После переезда её можно удалить.

## Шаг 5. Скопировать всё на сервер

В PowerShell, в папке, где лежат архив **mayachok-dlya-github.zip** и папка **perenos**:
```
scp mayachok-dlya-github.zip mayak@IP:~/
scp -r perenos mayak@IP:~/
```

## Шаг 6. Запустить бота на сервере

1. Зайдите на сервер: `ssh mayak@IP`
2. Распакуйте проект и подготовьте сервер (Docker, зеркало, подкачка, фаервол):
   ```
   sudo apt-get update && sudo apt-get install -y unzip
   unzip -q mayachok-dlya-github.zip
   bash mayachok/scripts/server_setup.sh
   exit
   ```
3. Зайдите снова (`ssh mayak@IP`) и запустите бота с вашими данными:
   ```
   cd mayachok
   bash scripts/server_import.sh ~/perenos
   ```
   Сборка займёт 3–7 минут. В конце: «Готово! Бот работает на сервере».
4. Проверьте: напишите боту в MAX `/start` — он должен ответить, и ваши ученики, классы и награды на месте.
   Посмотреть, что делает бот: `docker compose logs -f bot` (выход — Ctrl+C).

Теперь компьютер можно выключать. Сервер перезапускает бота сам — после сбоя и после перезагрузки сервера.

## Шаг 7. Мини-приложение по HTTPS (ссылка для организаторов)

MAX открывает мини-приложение только по **https**. Домен покупать не нужно: адрес будет вида
`https://51-250-12-34.sslip.io/` (бесплатный сервис sslip.io: имя = IP сервера), сертификат Let's Encrypt
сервер получит и будет продлевать сам.

1. В консоли Yandex Cloud проверьте, что у сервера открыты порты **80 и 443**: ВМ → «Сеть» → группа безопасности.
   Если группы безопасности нет — всё уже открыто, ничего делать не нужно.
2. На сервере, в папке `mayachok`:
   ```
   bash scripts/server_https.sh
   ```
   Через минуту появится: «Готово! Мини-приложение: https://…sslip.io/».
3. Откройте эту ссылку на телефоне в браузере — должно открыться приложение в демо-режиме (настоящие данные — только внутри MAX).
4. Отправьте организаторам **ссылку на бота** и **эту ссылку** — они привяжут приложение к боту.
5. Когда привяжут, включите кнопку приложения в меню бота: в `.env` поставьте `MINIAPP_BUTTON=true`
   (как менять `.env` — ниже) и выполните `docker compose up -d`.

Если позже появится свой домен — `bash scripts/server_https.sh ваш.домен.ru`
(в настройках домена A-запись должна указывать на IP сервера), а новую ссылку снова отправить организаторам.

---

## Как обновлять бота

Код бота лежит на GitHub: https://github.com/zsehevgen9-source/rep-bot-project

**Один раз** свяжите папку на сервере с GitHub (на сервере, команду целиком одной строкой):
```
cd ~/mayachok && git init -q && git remote add origin https://github.com/zsehevgen9-source/rep-bot-project.git && git fetch -q origin main && git reset -q --hard origin/main && git branch -M main && git branch -u origin/main
```
Файлы `.env`, база и данные учеников при этом не меняются.

**Каждое обновление** — одна команда на сервере:
```
bash ~/mayachok/scripts/server_update.sh
```
Скрипт возьмёт новую версию с GitHub, пересоберёт и перезапустит бота (2–3 минуты).

## Как поменять настройку в .env

```
ssh mayak@IP
cd mayachok
nano .env
```
Стрелками к нужной строке, исправьте, затем **Ctrl+O**, **Enter** (сохранить), **Ctrl+X** (выйти). Применить:
```
docker compose up -d
```

## Полезные команды (на сервере, в папке mayachok)

| Что сделать | Команда |
|---|---|
| Логи бота | `docker compose logs -f bot` |
| Логи HTTPS (мини-приложение) | `docker compose logs -f caddy` |
| Перезапустить бота | `docker compose restart bot` |
| Что запущено | `docker compose ps` |
| Остановить всё | `docker compose down` |
| Забрать копии базы домой (в PowerShell на компьютере) | `scp -r mayak@IP:~/mayachok/backups .` |

Копии базы (`bot_*.sql`) и Redis (`redis_*.rdb`: классы, школы, КТП) делаются сами раз в сутки в папку `backups` на сервере
(хранятся 14 последних).

## Восстановить базу (Postgres) из копии

Нужно, только если пропали или испортились профили учеников. Всё, что записано в базу после снятия копии, пропадёт.
Копия загружается в новую базу, и только после проверки базы меняются именами. Прежняя база не удаляется.

Выполняйте на сервере по порядку, в одном окне. Если шаг закончился ошибкой, бота не запускайте.

1. Посмотрите, какие копии есть (дата в имени файла):

   ```bash
   cd ~/mayachok && ls -lt backups/bot_*.sql
   ```

2. Укажите нужный файл:

   ```bash
   F=bot_2026-12-01.sql
   ```

3. Остановите бота и копирование (база должна работать):

   ```bash
   docker compose stop bot db-backup
   ```

4. Загрузите копию (весь блок целиком). В конце должно быть «ГОТОВО» и число профилей. Запишите имя базы `old_…`:

```bash
docker compose run --rm --no-deps -T -e F="$F" -e PGHOST=db --entrypoint sh db-backup -s <<'POSTGRES'
set -e
trap '[ $? = 0 ] || echo "ОШИБКА: бота не запускайте"' EXIT
export PGUSER="$POSTGRES_USER" PGDATABASE=postgres PGOPTIONS="-c client_min_messages=warning"
grep -q "PostgreSQL database dump complete" "/backups/$F"
t=$(date +%s); new="new_$t"; old="old_$t"
createdb -T template0 "$new" </dev/null
psql -q -X -v ON_ERROR_STOP=1 --single-transaction -d "$new" -f "/backups/$F" </dev/null >/dev/null
n=$(psql -X -v ON_ERROR_STOP=1 -d "$new" -Atc "select count(*) from student_profiles" </dev/null); [ "$n" -gt 0 ]
printf '%s\n' 'alter database :"db" rename to :"old";' 'alter database :"new" rename to :"db";' |
  psql -q -X -v ON_ERROR_STOP=1 --single-transaction -v db="$POSTGRES_DB" -v old="$old" -v new="$new" -f -
echo "ГОТОВО, профилей: $n. Прежняя база: $old"
POSTGRES
```

5. Запустите бота и копирование, проверьте, что ошибок нет:

   ```bash
   docker compose start bot db-backup && sleep 20 && docker compose logs --since 1m bot
   ```

Ошибка `is being accessed by other users` значит, что к базе кто-то подключён (например, DBeaver): закройте его и повторите шаг 4.

**Вернуть как было.** Подставьте имя базы из шага 4, выполните блоки, затем шаг 5:

```bash
docker compose stop bot db-backup
OLD=old_1234567890
```

```bash
docker compose run --rm --no-deps -T -e OLD="$OLD" -e PGHOST=db --entrypoint sh db-backup -s <<'POSTGRES'
set -e
trap '[ $? = 0 ] || echo "ОШИБКА: бота не запускайте"' EXIT
export PGUSER="$POSTGRES_USER" PGDATABASE=postgres
printf '%s\n' 'alter database :"db" rename to :"undo";' 'alter database :"old" rename to :"db";' |
  psql -q -X -v ON_ERROR_STOP=1 --single-transaction -v db="$POSTGRES_DB" -v old="$OLD" -v undo="undo_$(date +%s)" -f -
echo "ВОЗВРАЩЕНО"
POSTGRES
```

## Восстановить Redis из копии

Нужно, только если пропали классы, школы или КТП. Всё, что записано в Redis после снятия копии, пропадёт.
Просто положить файл в папку Redis нельзя: он запустится пустым. Прежние данные шаги ниже не удаляют, а откладывают.

Выполняйте на сервере по порядку, в одном окне. Если шаг закончился ошибкой, бота не запускайте.

1. Посмотрите, какие копии есть (дата — у самого файла):

   ```bash
   cd ~/mayachok && ls -lt backups/redis_*.rdb
   ```

2. Укажите нужный файл:

   ```bash
   F=redis_12.rdb
   ```

3. Остановите бота, копирование и Redis:

   ```bash
   docker compose stop bot redis-backup redis
   ```

4. Загрузите копию (весь блок целиком). В конце должно быть «ГОТОВО» и число записей. Запишите имя папки `old_…`:

```bash
docker compose run --rm --no-deps -T -e F="$F" -v "$PWD/backups:/backups:ro" --entrypoint sh redis -s <<'REDIS'
set -e
trap '[ $? = 0 ] || echo "ОШИБКА: бота не запускайте"' EXIT
redis-check-rdb "/backups/$F" >/dev/null
cp "/backups/$F" /data/new.rdb
old=old_$(date +%s); mkdir "/data/$old"
echo "Прежние данные: $old"
for x in appendonlydir dump.rdb; do if [ -e "/data/$x" ]; then mv "/data/$x" "/data/$old/"; fi; done
mv /data/new.rdb /data/dump.rdb
redis-server --dir /data --appendonly no --save "" --daemonize yes >/dev/null
for i in $(seq 60); do if [ "$(redis-cli ping 2>/dev/null)" = PONG ]; then break; fi; sleep 1; done
n=$(redis-cli dbsize); [ "$n" -gt 0 ]
[ "$(redis-cli config set appendonly yes)" = OK ]
for i in $(seq 60); do
  sleep 1; s=$(redis-cli info persistence | tr -d '\r')
  if echo "$s" | grep -qx aof_rewrite_in_progress:0 && echo "$s" | grep -qx aof_rewrite_scheduled:0; then break; fi
done
echo "$s" | grep -qx aof_rewrite_in_progress:0
echo "$s" | grep -qx aof_last_bgrewrite_status:ok
redis-cli shutdown nosave
chown -R redis:redis /data
echo "ГОТОВО, записей: $n"
REDIS
```

5. Запустите Redis и сверьте число записей с шагом 4 (чуть меньше — нормально: у части записей истёк срок):

   ```bash
   docker compose start redis && sleep 5 && docker compose exec redis redis-cli dbsize
   ```

6. Если число сошлось, запустите остальное:

   ```bash
   docker compose start bot redis-backup
   ```

**Вернуть как было.** Подставьте имя папки из шага 4, выполните блок, затем шаги 5 и 6:

```bash
docker compose stop bot redis-backup redis
OLD=old_1234567890
```

```bash
docker compose run --rm --no-deps -T -e OLD="$OLD" --entrypoint sh redis -s <<'REDIS'
set -e
trap '[ $? = 0 ] || echo "ОШИБКА: бота не запускайте"' EXIT
[ -d "/data/$OLD/appendonlydir" ]
new=new_$(date +%s); mkdir "/data/$new"
for x in appendonlydir dump.rdb; do if [ -e "/data/$x" ]; then mv "/data/$x" "/data/$new/"; fi; done
for x in appendonlydir dump.rdb; do if [ -e "/data/$OLD/$x" ]; then mv "/data/$OLD/$x" /data/; fi; done
echo "ВОЗВРАЩЕНО"
REDIS
```

## Если что-то пошло не так

- **`ssh: connect … timed out`** — проверьте IP и что ВМ в статусе Running.
- **`Permission denied (publickey)`** — при создании ВМ вставлен не тот ключ или логин не `mayak`. Ключ можно поменять в консоли ВМ → «Изменить».
- **Бот не отвечает** — `docker compose logs --tail 50 bot`, смотрите последние строки с ошибкой.
- **Бот отвечает дважды или «конфликт»** — дома бот не остановлен: на компьютере `docker compose stop bot`.
- **Не скачиваются образы Docker** — `server_setup.sh` уже настроил зеркало; если всё равно ошибка, повторите `bash scripts/server_import.sh ~/perenos` через несколько минут.
