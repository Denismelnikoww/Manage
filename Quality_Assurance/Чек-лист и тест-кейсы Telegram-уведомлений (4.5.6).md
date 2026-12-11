# Отчёт по задаче 4.5.6 — Чек-лист и тест-кейсы доставки Telegram-уведомлений

**Задача ИСР:** 4.5.6. [QA] Чек-лист и тест-кейсы доставки уведомлений, отказоустойчивость при недоступном API, повторы.
**Исполнитель:** Кулов Дамир (роль: QA)
**Период выполнения:** 1 декабря 2026 г.
**Статус:** Выполнено. Подготовлены чек-лист и 107 тест-кейсов `TC-TG-001…107` для функционального прогона в задаче 4.5.7.
**Связанные документы:** [[Спецификация Telegram-уведомлений (Триггеры и шаблоны)]], [[User Stories]], [[Use Cases]], [[Матрица ролей и прав доступа]], [[Спецификация API (OpenAPI)]], [[Схема базы данных (ERD)]], [[Definition of Done]], [[Матрица трассировки требований (RTM)]], [[Тест-план и черновики тест-кейсов]], [[Smoke-тесты окружения]]
**Связанные задачи:** 4.5.1 (done), 4.5.2 (done), 4.5.3 (done), 4.5.4 (done), 4.5.5 (done), 4.5.6 (текущая), 4.5.7 (прогон и баг-репорты)

---

## 1. Цель и объём

Подготовить исполнимый набор проверок модуля Telegram-уведомлений до начала функционального прогона 4.5.7. Набор должен подтвердить, что:

- привязка и отвязка Telegram работают через deep-link, одноразовый токен и `X-Service-Token`;
- события `NEW_SUBMISSION`, `STATUS_CHANGED_ACCEPTED`, `STATUS_CHANGED_REWORK`, `NEW_COMMENT` формируются в правильных бизнес-сценариях и не формируются в запрещённых;
- получатель определяется корректно: преподаватель — по автору работы или всем активным преподавателям, студент — только владелец сдачи;
- сообщения соответствуют шаблонам, экранируют HTML и укладываются в лимиты Telegram;
- доставка не блокирует HTTP-запрос пользователя и укладывается в SLA ≤ 10 секунд при доступном Bot API;
- retry-политика выдерживает `5xx`, таймауты, `429` с `retry_after` и не зацикливается на постоянных ошибках `400`/`403`;
- недоступность Telegram, отвязка аккаунта и выключенные уведомления не ломают загрузку отчёта, смену статуса и комментирование;
- журнал `notification_logs` пригоден для аудита и повторной отправки.

Вне объёма задачи 4.5.6: фактический прогон на реальном боте, нагрузочное тестирование и пентест. Эти проверки выполняются в 4.5.7 или выносятся в отдельный контур.

## 2. Источники требований

| Документ | Что используется |
|---|---|
| [[Спецификация Telegram-уведомлений (Триггеры и шаблоны)]], разделы 1–5 | Принципы доставки, каталог триггеров, шаблоны, retry-политика, FR-06.1–FR-06.7 |
| [[User Stories]], US-10, US-11, US-12 | Привязка аккаунта, SLA 10 секунд, уведомления преподавателю о новой сдаче, graceful degradation |
| [[Use Cases]], UC-07, UC-08 | Основные и альтернативные потоки привязки и доставки |
| [[Матрица ролей и прав доступа]], разделы 3.2, 4–7 | `X-Service-Token`, права на `/telegram/*`, изоляция получателей |
| [[Спецификация API (OpenAPI)]], раздел Telegram | `POST /telegram/link-token`, `DELETE /telegram/unlink`, `POST /telegram/internal/bind` |
| [[Схема базы данных (ERD)]], разделы 3.6, 4 | `users.telegram_id`, `users.notifications_enabled`, `telegram_auth_tokens`, `notification_logs` |
| [[Definition of Done]], D7, D8, D10 | Целостность, события уведомлений, соответствие контракту |
| [[Матрица трассировки требований (RTM)]], FR-06, NFR-05, US-10–US-12 | Трассировка проверок |
| [[Тест-план и черновики тест-кейсов]], раздел 5.1.1 | Исходные `TC-TG-001…005`, `TC-E2E-001`, smoke #18 |

## 3. Объект тестирования и состояние сборки

Сборка `develop` на 1 декабря 2026 г. после merge 4.5.3 (PR #45, #47, #49) и интеграционного слоя 4.6.2.

| Компонент | Расположение | Состояние на 01.12.2026 |
|---|---|---|
| Модели журнала и токенов | `backend/app/models/notification.py` | Реализованы `notification_logs`, `telegram_auth_tokens`, статусы и типы событий |
| Привязка Telegram | `backend/app/api/v1/endpoints/telegram.py` | Реализованы link-token, internal bind, unlink; TTL 10 мин, `with_for_update()` |
| Сервис доставки | `backend/app/services/notifications.py` | Реализованы отправка, журнал, retry-воркер, `429`, HTML-fallback |
| Интеграционный слой событий | `backend/app/services/notification_events.py` | Реализованы `NEW_SUBMISSION`, `STATUS_CHANGED_*`, `NEW_COMMENT`, пропуски `skipped` |
| Шаблоны сообщений | `backend/app/bot/templates.py` | Реализованы 5 шаблонов, `html.escape`, обрезка комментария до 1000 символов |
| Бот aiogram3 | `backend/app/bot/main.py`, `handlers.py` | `/start` и `/start <token>`, bind через backend, ответы по шаблонам |
| UI привязки | `frontend/src/pages/ProfilePage.tsx`, `frontend/src/api/telegramApi.ts` | Кнопки привязки/отвязки; переключатель `notifications_enabled` отсутствует |
| Конфигурация | `backend/app/core/config.py`, `.env.example`, `docker-compose.yml` | Заданы токен бота, username, service token, TTL, `BACKEND_INTERNAL_URL` |
| Автотесты | `backend/tests/test_telegram.py`, `test_telegram_wbs_452.py`, `test_integration_wbs_462.py` | 54 теста Telegram-модуля и интеграции событий |

## 4. Окружение и методика подготовки

| Параметр | Значение |
|---|---|
| Дата подготовки | 01.12.2026 |
| Backend | FastAPI 0.115.6, SQLAlchemy 2.0.36, Python 3.11 |
| БД для автотестов | SQLite in-memory; PostgreSQL 16 в контуре прогона не поднимался |
| Telegram Bot API | Реальный токен отсутствует; отправка заменяется monkeypatch-функцией |
| HTTP-клиент | FastAPI `TestClient` (httpx 0.28.1) |
| Инструменты | `pytest 8.3.4`, статический анализ кода, `docker compose config` |
| Метод | Требования → матрица триггеров → чек-лист → тест-кейсы; готовность подтверждена автотестами и код-ревью |

**Результаты предварительной проверки:**

```text
pytest -q                                  133 passed
pytest tests/test_telegram.py -q            30 passed
pytest tests/test_telegram_wbs_452.py -q    10 passed
pytest tests/test_integration_wbs_462.py -q 14 passed
pytest tests/test_reports.py -q             21 passed
```

**Тестовые данные для 4.5.7:**

| Объект | Значение |
|---|---|
| Преподаватель A | `teacher.a@example.com`, роль `teacher`, группа `ВПР42`, `telegram_id=1001` |
| Преподаватель B | `teacher.b@example.com`, роль `teacher`, группа `ВПР43`, `telegram_id=1002` |
| Студент A (владелец) | `student.a@example.com`, группа `ВПР42`, `telegram_id=2001` |
| Студент B (одногруппник) | `student.b@example.com`, группа `ВПР42`, без Telegram |
| Студент C (другая группа) | `student.c@example.com`, группа `ВПР43`, `telegram_id=2003` |
| Работа | ЛР №7 «Отчёты и уведомления», группа `ВПР42`, `creator_id` не задан |
| Сдачи | `not_started`, `in_progress`, `submitted`, `needs_work`, `accepted` |
| Сценарии сбоя | `503`, таймаут, `429 retry_after=7`, `403 bot was blocked`, `400 chat not found`, `400 can't parse entities` |

## 5. Матрица триггеров и получателей

| Событие | Когда формируется | Получатель | Не должно формироваться |
|---|---|---|---|
| `NEW_SUBMISSION` | Успешная загрузка отчёта из `not_started`, `in_progress`, `needs_work` | Автор работы (`lab_works.creator_id`) или все активные `teacher` | Создание/редактирование работы, «Взять в работу» |
| `STATUS_CHANGED_ACCEPTED` | `PATCH /submissions/{id}/status` → `accepted` | Владелец сдачи | Отклонённый переход, повторный PATCH |
| `STATUS_CHANGED_REWORK` | `PATCH .../status` → `needs_work` с комментарием | Владелец сдачи | Переход без комментария, `accepted` |
| `NEW_COMMENT` | `POST /submissions/{id}/comments` | Владелец сдачи | Одновременный переход в `needs_work` (дедупликация) |
| `TG_LINK_SUCCESS` | Успешный `/start <token>` в боте | Инициатор привязки | Неверный/просроченный токен |
| `TG_UNLINK_INFO` | Опционально при отвязке | Инициатор | В MVP допускается только аудит |

## 6. Чек-лист приёмки модуля

| № | Проверка | TC | Готовность |
|---:|---|---|---|
| 1 | Deep-link генерируется только аутентифицированным пользователем | TC-TG-001 | Auto Ready |
| 2 | Токен одноразовый, TTL 10 минут, новый токен гасит предыдущий | TC-TG-002–007 | Auto Ready |
| 3 | Bind защищён `X-Service-Token`; без него — 403 | TC-TG-005 | Auto Ready |
| 4 | Отвязка очищает `telegram_id` и гасит неиспользованные токены | TC-TG-009–010 | Auto Ready |
| 5 | `/start` без токена, с неверным и с валидным токеном отвечает по шаблонам | TC-TG-010 | Manual Ready |
| 6 | Первичная сдача формирует `NEW_SUBMISSION` преподавателю | TC-TG-011, 020 | Auto Ready |
| 7 | Повторная сдача помечается как `is_resubmission` | TC-TG-012 | Auto Ready |
| 8 | «Взять в работу» и CRUD работ не создают уведомлений | TC-TG-013–014 | Auto Ready |
| 9 | `accepted` и `needs_work` уходят только владельцу сдачи | TC-TG-015–016, 021–023 | Auto Ready |
| 10 | `needs_work` с комментарием не дублируется `NEW_COMMENT` | TC-TG-017 | Auto Ready |
| 11 | Отдельный комментарий формирует `NEW_COMMENT` | TC-TG-018 | Auto Ready |
| 12 | Запрещённый переход и ошибка валидации не создают событий | TC-TG-024–025 | Auto Ready |
| 13 | В событии есть `submission_id`, студент, работа, файл/комментарий | TC-TG-026 | Auto Ready |
| 14 | Тексты соответствуют 5 шаблонам спецификации | TC-TG-027–033 | Auto Ready |
| 15 | HTML-спецсимволы экранируются во всех пользовательских полях | TC-TG-034 | Auto Ready |
| 16 | Длинный комментарий обрезается до 1000 символов с суффиксом | TC-TG-035–036 | Auto Ready |
| 17 | Время сдачи отображается в МСК `ДД.ММ.ГГГГ ЧЧ:ММ` | TC-TG-037 | Auto Ready |
| 18 | Привязанному пользователю создаётся `pending` | TC-TG-039 | Auto Ready |
| 19 | Без Telegram или при выключенных уведомлениях — `skipped` без попыток | TC-TG-040–041 | Auto Ready |
| 20 | Отправка не блокирует HTTP-запрос | TC-TG-042, 044 | Auto Ready |
| 21 | Успешная отправка: `sent`, `sent_at`, `attempts=1` | TC-TG-043 | Auto Ready |
| 22 | `5xx`/таймаут: 3 retry с backoff 5 → 15 → 45 секунд | TC-TG-047–050, 053 | Auto Ready |
| 23 | `429` учитывает `retry_after` | TC-TG-051–052 | Auto Ready |
| 24 | Воркер подхватывает `retrying` без нового события | TC-TG-054–056 | Auto Ready |
| 25 | Постоянные `403`/`400` не повторяются | TC-TG-062–063 | Auto Ready |
| 26 | Ошибка HTML-разметки даёт plain-text fallback | TC-TG-064–065 | Auto Ready |
| 27 | Сбой Telegram не ломает загрузку, статус и комментарий | TC-TG-067–070 | Auto Ready |
| 28 | Журнал хранит все поля для аудита и retry | TC-TG-075–081 | Auto Ready |
| 29 | В журналах и ответах нет токенов и секретов | TC-TG-083 | Static Ready |
| 30 | UI привязки корректно показывает состояние и ошибки | TC-TG-085–092 | Manual Ready |

## 7. Тест-кейсы

### 7.1. Привязка и отвязка Telegram

| ID | Проверка | Шаги / вход | Ожидаемый результат | Приоритет | Готовность |
|---|---|---|---|---|---|
| TC-TG-001 | Генерация ссылки без токена | `POST /telegram/link-token` без `Authorization` | 401, токен не создан | High | Auto Ready |
| TC-TG-002 | Генерация ссылки | `POST /telegram/link-token` с JWT студента | 200, `link_url=https://t.me/<bot>?start=<token>`, `expires_at` +10 мин | High | Auto Ready |
| TC-TG-003 | Токен сохранён в БД | После TC-TG-002 проверить `telegram_auth_tokens` | Запись с `user_id`, `token`, `is_used=false`, `expires_at` | High | Auto Ready |
| TC-TG-004 | Повторная генерация гасит предыдущий токен | Дважды вызвать `link-token` | Первый токен `is_used=true`, второй активен | High | Auto Ready |
| TC-TG-005 | Bind с неверным service token | `POST /telegram/internal/bind` с `X-Service-Token: wrong` | 403 `FORBIDDEN`, `telegram_id` не изменён | Critical | Auto Ready |
| TC-TG-006 | Bind с просроченным токеном | Токен с `expires_at = now − 1 мин` | 400 `INVALID_TOKEN`, привязки нет | High | Auto Ready |
| TC-TG-007 | Bind с использованным токеном | Повторно отправить тот же token | 400 `INVALID_TOKEN`, повторной привязки нет | High | Auto Ready |
| TC-TG-008 | Bind валидного токена | `chat_id=999888`, `telegram_username` | 200, `telegram_id` и username сохранены, токен `is_used=true` | High | Auto Ready |
| TC-TG-009 | Unlink очищает привязку | `DELETE /telegram/unlink` | 204, `telegram_id=null`, username очищен | High | Auto Ready |
| TC-TG-010 | Unlink гасит pending-токен | Сгенерировать токен, отвязать, выполнить bind | Bind → 400 `INVALID_TOKEN` | High | Auto Ready |
| TC-TG-011 | `/start` без токена | Написать боту `/start` | Информационный текст без привязки | Medium | Manual Ready |
| TC-TG-012 | `/start` с неверным токеном | `/start <unknown>` | Сообщение «ссылка недействительна или устарела» | Medium | Manual Ready |
| TC-TG-013 | `/start` с валидным токеном | `/start <token>` | `TG_LINK_SUCCESS`, chat_id сохранён | High | Manual Ready |
| TC-TG-014 | Перепривязка chat_id другому аккаунту | Bind chat_id, уже занятый другим user | Поведение зафиксировать: старый владелец отвязан, новый привязан; риск требует решения аналитика | Medium | Auto Ready |
| TC-TG-015 | Bind без service token | Убрать заголовок | 403 | Critical | Auto Ready |

### 7.2. Триггеры, маршрутизация и дедупликация

| ID | Проверка | Шаги / вход | Ожидаемый результат | Приоритет | Готовность |
|---|---|---|---|---|---|
| TC-TG-016 | Первичная сдача | Студент A загружает PDF из `in_progress` | `NEW_SUBMISSION` преподавателю, `is_resubmission=false` | High | Auto Ready |
| TC-TG-017 | Сдача из `not_started` | Загрузить PDF | `NEW_SUBMISSION`, статус `submitted` | High | Auto Ready |
| TC-TG-018 | Повторная сдача | `needs_work` → загрузить v2 | `NEW_SUBMISSION`, `is_resubmission=true` | High | Auto Ready |
| TC-TG-019 | Создание работы | Преподаватель создаёт работу | Уведомлений нет | Medium | Auto Ready |
| TC-TG-020 | «Взять в работу» | `not_started → in_progress` студентом | Уведомлений нет | Medium | Auto Ready |
| TC-TG-021 | Работа принята | `submitted → accepted` | `STATUS_CHANGED_ACCEPTED` только владельцу | High | Auto Ready |
| TC-TG-022 | Работа на доработку | `submitted → needs_work` + комментарий | `STATUS_CHANGED_REWORK` только владельцу | High | Auto Ready |
| TC-TG-023 | Нет дубля при `needs_work` | Проверить журнал после TC-TG-022 | Есть `STATUS_CHANGED_REWORK`, нет `NEW_COMMENT` | High | Auto Ready |
| TC-TG-024 | Отдельный комментарий | `POST .../comments` | `NEW_COMMENT` владельцу | High | Auto Ready |
| TC-TG-025 | Комментарий при `accepted` | `accepted` + опциональный комментарий | Есть только `STATUS_CHANGED_ACCEPTED` | Medium | Auto Ready |
| TC-TG-026 | Получатели `NEW_SUBMISSION` без автора | Работа без `creator_id` | Все активные преподаватели, неактивные исключены | High | Auto Ready |
| TC-TG-027 | Получатель `STATUS_CHANGED_*` | Смена статуса | Только владелец сдачи; другие студенты и преподаватели не получают | Critical | Auto Ready |
| TC-TG-028 | Запрещённый переход | Студент пытается `accepted` | 403, событие не создано | High | Auto Ready |
| TC-TG-029 | Ошибка валидации | `needs_work` без комментария | 400, событие не создано | High | Auto Ready |
| TC-TG-030 | Содержимое события | Проверить запись после сдачи | `submission_id`, `student_id`, `student_name`, `group_name`, `work_number`, `work_title`, `file_name`, `submitted_at` | High | Auto Ready |
| TC-TG-031 | Содержимое `NEW_COMMENT` | Проверить запись | `teacher_id`, `teacher_name`, `status`, `comment_text` | Medium | Auto Ready |
| TC-TG-032 | Нет события при ошибке загрузки | Неверный формат файла | 400, `notification_logs` не пополняется | High | Auto Ready |
| TC-TG-033 | Нет события при повторной загрузке в `submitted` | Upload в `submitted` | 409, событие не создано | High | Auto Ready |

### 7.3. Шаблоны, разметка и форматирование

| ID | Проверка | Шаги / вход | Ожидаемый результат | Приоритет | Готовность |
|---|---|---|---|---|---|
| TC-TG-034 | Шаблон `TG_LINK_SUCCESS` | `/start <token>` | Есть ФИО, роль, группа для студента, текст из §3.2 | Medium | Auto Ready |
| TC-TG-035 | Шаблон `NEW_SUBMISSION` первичный | Первичная сдача | Заголовок «Новая сдача работы», студент, группа, ЛР, файл, дата | High | Auto Ready |
| TC-TG-036 | Шаблон `NEW_SUBMISSION` повторный | Повторная сдача | Заголовок «Повторная сдача», «Новый файл» | High | Auto Ready |
| TC-TG-037 | Шаблон `STATUS_CHANGED_ACCEPTED` с комментарием | `accepted` + комментарий | Блок «Комментарий преподавателя» присутствует | High | Auto Ready |
| TC-TG-038 | Шаблон `STATUS_CHANGED_ACCEPTED` без комментария | `accepted` без комментария | Блок комментария отсутствует | Medium | Auto Ready |
| TC-TG-039 | Шаблон `STATUS_CHANGED_REWORK` | `needs_work` + комментарий | Есть «На доработке» и замечания | High | Auto Ready |
| TC-TG-040 | Шаблон `NEW_COMMENT` | Отдельный комментарий | Есть автор, текущий статус, текст | High | Auto Ready |
| TC-TG-041 | HTML-экранирование | ФИО, название, файл, комментарий с `<`, `>`, `&` | В тексте `&lt;`, `&gt;`, `&amp;`; сырых тегов нет | Critical | Auto Ready |
| TC-TG-042 | XSS в комментарии | Комментарий `<script>alert(1)</script>` | Скрипт не исполняется, текст экранирован | Critical | Auto Ready |
| TC-TG-043 | Обрезка комментария | Комментарий 1200 символов | 1000 символов + «… (полный текст доступен в LabFlow)» | Medium | Auto Ready |
| TC-TG-044 | Лимит Telegram | Максимальный комментарий 2000 символов | Итоговое сообщение < 4096 символов | High | Auto Ready |
| TC-TG-045 | Время в МСК | `submitted_at` в UTC | В сообщении `ДД.ММ.ГГГГ ЧЧ:ММ` по UTC+3 | Medium | Auto Ready |
| TC-TG-046 | NaN/None в полях | Пустые `full_name`, `group_name`, `submitted_at` | Подставляется `—` или email, ошибки нет | Low | Auto Ready |
| TC-TG-047 | Спецсимволы в имени файла | Файл `Отчёт <ЛР7>.pdf` | Имя экранировано в `<code>` | High | Auto Ready |
| TC-TG-048 | Длинное название работы | 255 символов | Не ломает разметку, сообщение отправляется | Low | Auto Ready |

### 7.4. Первичная доставка и SLA

| ID | Проверка | Шаги / вход | Ожидаемый результат | Приоритет | Готовность |
|---|---|---|---|---|---|
| TC-TG-049 | `pending` для привязанного | Событие для user с `telegram_id` и `notifications_enabled=true` | `notification_logs.status=pending`, `telegram_chat_id` заполнен | High | Auto Ready |
| TC-TG-050 | `skipped` без Telegram | `telegram_id=null` | `status=skipped`, `last_error=telegram_not_linked`, попыток нет | High | Auto Ready |
| TC-TG-051 | `skipped` при выключенных уведомлениях | `notifications_enabled=false` | `status=skipped`, `last_error=notifications_disabled` | High | Auto Ready |
| TC-TG-052 | Постановка в фон | Вызвать upload/status/comment | HTTP-ответ не ждёт Telegram; вызывается `schedule_dispatch` | High | Auto Ready |
| TC-TG-053 | Успешная отправка | `_send_telegram_message` → `200 ok` | `sent`, `sent_at`, `attempts=1`, `next_retry_at=null` | High | Auto Ready |
| TC-TG-054 | Порядок отправки | Несколько pending-записей | Отправка по возрастанию `id` | Medium | Auto Ready |
| TC-TG-055 | SLA ≤ 10 секунд | Реальный бот, доступный Bot API | От `created_at` до `sent_at` ≤ 10 секунд | High | Manual (4.5.7) |
| TC-TG-056 | Медленный Bot API не блокирует запрос | Задержка ответа 10 секунд | Пользовательский HTTP-запрос завершается без ожидания | High | Manual (4.5.7) |

### 7.5. Retry, `429` и временные ошибки

| ID | Проверка | Шаги / вход | Ожидаемый результат | Приоритет | Готовность |
|---|---|---|---|---|---|
| TC-TG-057 | Первый `5xx` | `503` | `retrying`, `attempts=1`, `next_retry_at ≈ now+5 с` | High | Auto Ready |
| TC-TG-058 | Второй `5xx` | Повторный `503` | `next_retry_at ≈ now+15 с`, `attempts=2` | High | Auto Ready |
| TC-TG-059 | Третий `5xx` | Повторный `503` | `next_retry_at ≈ now+45 с`, `attempts=3` | High | Auto Ready |
| TC-TG-060 | Четвёртая неудача | Повторный `503` | `failed`, `attempts=4`, `next_retry_at=null` | High | Auto Ready |
| TC-TG-061 | `429` с `retry_after` | Ответ `429`, `retry_after=7` | `retrying`, задержка 8 секунд (7 + 1) | High | Auto Ready |
| TC-TG-062 | `429` без `retry_after` | `429` без параметра | Применяется обычный backoff | Medium | Auto Ready |
| TC-TG-063 | Сетевой таймаут | `httpx` timeout / network error | `retrying`, ошибка `network: ...` | High | Auto Ready |
| TC-TG-064 | `429` не сжигает все попытки | Серия `429` | После 4 попыток — `failed`, без бесконечного цикла | High | Auto Ready |
| TC-TG-065 | `5xx` после успеха | Сначала `200`, затем ошибочная запись не создаётся | Повторной отправки `sent` нет | Medium | Auto Ready |

### 7.6. Воркер и повторная доставка

| ID | Проверка | Шаги / вход | Ожидаемый результат | Приоритет | Готовность |
|---|---|---|---|---|---|
| TC-TG-066 | Воркер подхватывает `retrying` | `next_retry_at` в прошлом | `send_due_notifications` отправляет запись без нового события | High | Auto Ready |
| TC-TG-067 | Воркер не берёт будущие записи | `next_retry_at` в будущем | Запись не отправляется | High | Auto Ready |
| TC-TG-068 | Воркер не повторяет `sent`/`failed`/`skipped` | Записи в этих статусах | Повторной отправки нет | High | Auto Ready |
| TC-TG-069 | Периодический запуск | `DISPATCH_INTERVAL_SECONDS=5` | Воркер вызывает `_safe_send_due` не реже раза в 5 секунд | Medium | Auto Ready |
| TC-TG-070 | Один диспетчер в процессе | Одновременный вызов executor и воркера | Блокировка не даёт отправить одну запись дважды | High | Auto Ready |
| TC-TG-071 | Несколько процессов backend | Два uvicorn-worker | Возможна двойная отправка; зафиксировать риск и решение (внешний scheduler/БД-блокировка) | High | Not run |
| TC-TG-072 | Перезапуск backend | Перезапуск при наличии `pending`/`retrying` | Записи подхватываются после старта, не теряются | High | Manual Ready |
| TC-TG-073 | Остановка воркера | `shutdown()` | Поток завершается, ошибок нет | Medium | Auto Ready |

### 7.7. Постоянные ошибки и fallback

| ID | Проверка | Шаги / вход | Ожидаемый результат | Приоритет | Готовность |
|---|---|---|---|---|---|
| TC-TG-074 | `403 bot was blocked` | Ответ `403` | `failed`, повторов нет | High | Auto Ready |
| TC-TG-075 | `400 chat not found` | Ответ `400 chat not found` | `failed`, `last_error` содержит описание | High | Auto Ready |
| TC-TG-076 | `400 can't parse entities` | HTML не разобран | Повторная отправка plain-text; при успехе `sent` | High | Auto Ready |
| TC-TG-077 | Fallback тоже неуспешен | HTML и plain-text → 400 | `failed`, `attempts=1` | Medium | Auto Ready |
| TC-TG-078 | Нет токена бота | `TELEGRAM_BOT_TOKEN=""` | `skipped`, `last_error=TELEGRAM_BOT_TOKEN не задан` | Medium | Auto Ready |
| TC-TG-079 | Неизвестный `event_type` | Запись с неизвестным типом | Отправка не падает; событие фиксируется/игнорируется по политике | Low | Manual Ready |
| TC-TG-080 | Некорректный `chat_id` | Строка/0/отрицательное значение | Ошибка обрабатывается, retry не зацикливается | Medium | Manual Ready |

### 7.8. Отказоустойчивость бизнес-операций

| ID | Проверка | Шаги / вход | Ожидаемый результат | Приоритет | Готовность |
|---|---|---|---|---|---|
| TC-TG-081 | Telegram недоступен при загрузке | Gateway/API падает | Upload → 200, отчёт сохранён, статус `submitted` | Critical | Auto Ready |
| TC-TG-082 | Telegram недоступен при смене статуса | Gateway/API падает | PATCH → 200, статус изменён, история записана | Critical | Auto Ready |
| TC-TG-083 | Telegram недоступен при комментарии | Gateway/API падает | POST → 201, комментарий сохранён | Critical | Auto Ready |
| TC-TG-084 | Ошибка записи журнала | Имитировать сбой `db.commit` в gateway | Бизнес-операция успешна, событие не блокирует ответ | High | Auto Ready |
| TC-TG-085 | Отклонённый переход | 403/400 | Нет события и нет retry-записи | High | Auto Ready |
| TC-TG-086 | Отвязка во время retry | `retrying` + `telegram_id=null` | `skipped`, попыток не тратится | High | Auto Ready |
| TC-TG-087 | Выключение уведомлений во время retry | `retrying` + `notifications_enabled=false` | `skipped`, попыток не тратится | High | Auto Ready |
| TC-TG-088 | Смена chat_id во время retry | `telegram_id` изменён | Старый `telegram_chat_id` не используется, `skipped` | High | Auto Ready |
| TC-TG-089 | Дубликаты бизнес-события | Повторный вызов upload/PATCH | Повторная загрузка → 409; повторный PATCH → 400/409; нового события нет | Medium | Auto Ready |

### 7.9. Журнал, аудит и наблюдаемость

| ID | Проверка | Шаги / вход | Ожидаемый результат | Приоритет | Готовность |
|---|---|---|---|---|---|
| TC-TG-090 | Поля журнала | Проверить `notification_logs` | `recipient_id`, `submission_id`, `event_type`, `message_text`, `status`, `attempts`, `last_error`, `next_retry_at`, `created_at`, `sent_at`, `telegram_chat_id` | High | Auto Ready |
| TC-TG-091 | Инкремент попыток | Каждая попытка | `attempts` увеличивается на 1 | High | Auto Ready |
| TC-TG-092 | Ошибка сохраняется | `503`/`429`/`403` | `last_error` содержит код и описание, не перезаписывается пустым значением | High | Auto Ready |
| TC-TG-093 | Успех очищает ошибку | После retry успех | `last_error=null`, `next_retry_at=null`, `sent_at` заполнен | High | Auto Ready |
| TC-TG-094 | Типы событий | Проверить enum | Только `TG_LINK_SUCCESS`, `NEW_SUBMISSION`, `STATUS_CHANGED_ACCEPTED`, `STATUS_CHANGED_REWORK`, `NEW_COMMENT`, `TG_UNLINK_INFO` | Medium | Auto Ready |
| TC-TG-095 | Статусы доставки | Проверить enum | Только `pending`, `retrying`, `sent`, `failed`, `skipped` | Medium | Auto Ready |
| TC-TG-096 | Нет секретов в логах | Проверить сообщения и `last_error` | Нет `TELEGRAM_BOT_TOKEN`, `X-Service-Token`, JWT | Critical | Static Ready |
| TC-TG-097 | Нет PII сверх необходимого | Проверить текст сообщения | Только ФИО, группа, работа, файл, комментарий | Medium | Static Ready |
| TC-TG-098 | `TG_LINK_SUCCESS` в журнале | Проверить после bind | В MVP ответ бота синхронный; запись в `notification_logs` не создаётся — зафиксировать как решение | Low | Static Ready |

### 7.10. UI привязки и настройки

| ID | Проверка | Шаги / вход | Ожидаемый результат | Приоритет | Готовность |
|---|---|---|---|---|---|
| TC-TG-099 | Кнопка привязки | Открыть профиль без Telegram | Кнопка «Привязать Telegram» отображается | Medium | Manual Ready |
| TC-TG-100 | Ссылка привязки | Нажать кнопку | Запрос `link-token`, открытие deep-link в новой вкладке | High | Manual Ready |
| TC-TG-101 | Состояние «подключено» | Пользователь с `telegram_id` | Профиль показывает подключение и username | High | Manual Ready |
| TC-TG-102 | Кнопка отвязки | Нажать «Отвязать» | Подтверждение, `DELETE /telegram/unlink`, состояние обновляется | High | Manual Ready |
| TC-TG-103 | Ошибка привязки | Backend недоступен | Понятное сообщение, интерфейс не зависает | Medium | Manual Ready |
| TC-TG-104 | Переключатель уведомлений | Профиль | Есть возможность включить/выключить `notifications_enabled` | Medium | Blocked (UI 4.5.4) |
| TC-TG-105 | Сохранение настройки | Выключить уведомления | Значение сохраняется в `users.notifications_enabled` | Medium | Blocked (API/UI) |
| TC-TG-106 | Роль студента | Привязка студентом | После `/start` отображается группа и роль «Студент» | Medium | Manual Ready |
| TC-TG-107 | Роль преподавателя | Привязка преподавателем | После `/start` отображается роль «Преподаватель» | Medium | Manual Ready |

## 8. Трассировка требований

| Требование | Проверки |
|---|---|
| US-10 AC 10.1–10.3 | TC-TG-001–015, 034, 099–102, 106–107 |
| US-11 AC 11.1–11.2 | TC-TG-016–018, 021–024, 049–056, 081–083 |
| US-12 AC 12.1–12.2 | TC-TG-019–020, 026, 049–051, 081–084 |
| FR-06.1 | TC-TG-001–015, 034 |
| FR-06.2 | TC-TG-006–007, 010, 012 |
| FR-06.3 | TC-TG-016–018, 026, 035–036 |
| FR-06.4 | TC-TG-021–023, 025, 037–039 |
| FR-06.5 | TC-TG-024, 031, 040–042 |
| FR-06.6 | TC-TG-057–065, 081–084 |
| FR-06.7 | TC-TG-050–051, 074–078, 086–088 |
| NFR-05 | TC-TG-052–056, 066–073 |
| DoD D7 | TC-TG-081–089 |
| DoD D8 | TC-TG-016–033, 081–084 |
| DoD D10 | TC-TG-001–010, 049–051, 090–095 |

## 9. Известные ограничения и риски

| № | Риск / ограничение | Влияние | Что делать в 4.5.7 |
|---:|---|---|---|
| 1 | Retry-воркер живёт в процессе backend; при нескольких uvicorn-worker возможна двойная отправка | Дубли сообщений при горизонтальном масштабировании | Проверить конфигурацию запуска; при необходимости вынести scheduler или добавить блокировку в БД |
| 2 | `lab_works.creator_id` отсутствует (BUG-427-08), поэтому `NEW_SUBMISSION` уходит всем активным преподавателям | Преподаватели других групп получают чужие сдачи | Проверить после исправления 4.2; до этого считать поведение известным ограничением |
| 3 | `TG_LINK_SUCCESS` не пишется в `notification_logs` | Нет аудита успешной привязки в журнале | Зафиксировать как решение MVP или добавить запись |
| 4 | Бот считает любой не-200 ответ bind API недействительным токеном | При недоступности backend пользователь видит «ссылка устарела» вместо ошибки сервиса | Проверить сообщение при `500`; уточнить UX |
| 5 | В профиле используется `user.is_telegram_linked`, которого нет в `UserResponse` | Статус привязки может отображаться неверно | Проверить UI-сценарии 101–102 |
| 6 | Нет переключателя `notifications_enabled` в UI | Нельзя выключить уведомления без отвязки | Отметить Blocked до реализации 4.5.4/4.5.5 |
| 7 | Реальный Bot API и PostgreSQL не использовались | Retry/`429` проверены на mock, часовые пояса — на SQLite | Выполнить smoke на контейнерном контуре |
| 8 | Нет дедупликации по ключу события | Повторный вызов бизнес-операции может создать дубль | Проверить TC-TG-089 идемпотентностью API |

## 10. Критерии выхода для 4.5.7

- все `Must`-кейсы `TC-TG-001…089` выполнены или оформлены дефектами;
- подтверждено, что сбой Telegram не откатывает загрузку, смену статуса и комментарий;
- подтверждено, что `5xx`, таймаут и `429` дают не более 3 retry и не зацикливаются на `400`/`403`;
- подтверждено, что `needs_work` не дублируется `NEW_COMMENT`, а `accepted` не создаёт `NEW_COMMENT`;
- проверены получатели: владелец сдачи, автор работы/преподаватели, отсутствие утечки другим студентам;
- проверены HTML-экранирование, обрезка комментария и лимит 4096 символов;
- проверены `skipped` для непривязанного Telegram и выключенных уведомлений;
- зафиксированы ограничения по масштабированию и UI-настройкам.

## 11. Выводы

Подготовлен полный набор проверок модуля Telegram-уведомлений: 30 пунктов чек-листа и 107 тест-кейсов `TC-TG-001…107`, покрывающих привязку, триггеры, маршрутизацию, шаблоны, доставку, retry, `429`, постоянные ошибки, отказоустойчивость бизнес-операций, журнал и UI.

Готовность подтверждена 54 автотестами Telegram-модуля и интеграции событий; полный backend-набор — 133 passed. Набор готов к выполнению в задаче 4.5.7. Основные риски прогона — отсутствие реального Bot API, ограничение retry-воркера одним процессом и неполный UI настроек уведомлений.

**Решение QA:** задача 4.5.6 выполнена; тест-кейсы переданы в 4.5.7. Модуль «Telegram-уведомления» по итогам подготовки **не оценивается как принятый** — решение будет принято после функционального прогона 4.5.7.
