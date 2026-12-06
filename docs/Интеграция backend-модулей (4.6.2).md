# Интеграция backend-модулей (4.6.2)

**Задача:** [[wbs-4-6-2|4.6.2. [Backend] Связывание backend-модулей: Auth, работы, статусы, отчёты и Telegram; проверка передачи событий и прав.]]
**Ветка:** `feature/4.6.2-backend-integration`
**Статус:** закрыта 06.12.2026; интеграционный слой готов, реальная доставка Telegram подключена из WBS 4.5.3.

---

## 1. Граница ответственности

| Зона | Задача | Что делает |
|---|---|---|
| **4.6.2** | Интеграция | Определяет, **когда**, **кому** и **какое** событие отправить; связывает Auth, работы, статусы, отчёты и Telegram. |
| **4.5.3** | Доставка | Реализует bind API, отправку в Telegram Bot API, retry, очередь. |

4.6.2 не дублирует 4.5.3: бизнес-сервисы формируют событие и передают его в `NotificationGateway`. В `main.lifespan` вызывается `notifications.install()`, который подключает `TelegramNotificationGateway` и запускает периодический retry-воркер.

---

## 2. Контракт событий

| Событие | Триггер | Получатель | Условия пропуска |
|---|---|---|---|
| `NEW_SUBMISSION` | `reports.upload_report()` | Активные преподаватели (или автор работы, если появится `creator_id`) | Нет преподавателей; у получателя нет `telegram_id`; `notifications_enabled = false` |
| `STATUS_CHANGED_ACCEPTED` | `statuses.change_submission_status()` → `accepted` | Студент — владелец сдачи | Нет `telegram_id`; уведомления выключены |
| `STATUS_CHANGED_REWORK` | `statuses.change_submission_status()` → `needs_work` | Студент — владелец сдачи | Нет `telegram_id`; уведомления выключены |
| `NEW_COMMENT` | `reports.add_comment()` | Студент — владелец сдачи | Нет `telegram_id`; уведомления выключены |

### Важные правила

- При смене статуса с комментарием отправляется **только** `STATUS_CHANGED_*`, без дополнительного `NEW_COMMENT`.
- При повторной загрузке после `needs_work` выставляется `is_resubmission = true`.
- Если уведомление отправить нельзя, создаётся запись `NotificationLog` со статусом `skipped` и причиной:
  - `telegram_not_linked` — Telegram не привязан;
  - `notifications_disabled` — пользователь отключил рассылку.
- Ошибка уведомлений **не откатывает** загрузку отчёта, смену статуса или комментарий. Бизнес-данные уже закоммичены.

---

## 3. Payload событий

### `NewSubmissionEvent`

```python
submission_id: int
student_id: int
student_name: str
group_name: str
work_number: int
work_title: str
file_name: str
submitted_at: datetime | None
is_resubmission: bool
teacher_ids: tuple[int, ...]
```

### `StatusChangedEvent`

```python
submission_id: int
student_id: int
work_number: int
work_title: str
from_status: str
to_status: str
comment_text: str | None
teacher_id: int
teacher_name: str
```

### `NewCommentEvent`

```python
submission_id: int
student_id: int
work_number: int
work_title: str
status: str
comment_text: str
teacher_id: int
teacher_name: str
```

---

## 4. Интерфейс gateway

```python
class NotificationGateway(Protocol):
    def notify_new_submission(self, db: Session, event: NewSubmissionEvent) -> None: ...
    def notify_status_changed(self, db: Session, event: StatusChangedEvent) -> None: ...
    def notify_new_comment(self, db: Session, event: NewCommentEvent) -> None: ...
```

Текущая реализация по умолчанию — `DatabaseNotificationGateway`:

- рендерит текст через `app/bot/templates.py`;
- пишет событие в `notification_logs`;
- ставит `pending`, если Telegram привязан и рассылка включена;
- ставит `skipped`, если доставка невозможна;
- коммитит только свою транзакцию.

---

## 5. Как подключить 4.5.3

1. Реализовать `NotificationGateway` в модуле 4.5.3.
2. На старте приложения вызвать:

```python
from app.services import notification_events

notification_events.set_notification_gateway(TelegramNotificationGateway(...))
```

3. Не менять `reports.py` и `statuses.py` — они уже вызывают gateway.
4. Если 4.5.3 использует собственную очередь, убедиться, что запись в `notification_logs` делает **только один** компонент, иначе будут дубли.
5. Прогнать `tests/test_integration_wbs_462.py` с реальным gateway.

---

## 6. Проверка прав

| Сценарий | Ожидание |
|---|---|
| Студент загружает отчёт по чужой сдаче | `403` |
| Студент меняет статус чужой сдачи | `403` |
| Студент пытается выполнить `submitted → accepted` | `403` |
| Преподаватель принимает / отправляет на доработку | `200` |
| Преподаватель оставляет комментарий | `201` |
| Студент оставляет комментарий | `403` |
| `needs_work` без комментария | `400` |
| Повторная загрузка после `accepted` | `409` |
| Обращение к несуществующей сдаче | `404` |
| Событие при запрещённом переходе | Не создаётся |

Проверки Telegram bind API (`/telegram/internal/bind`, сервисный токен, TTL, повторное использование токена) реализованы в 4.5.3 и покрыты `backend/tests/test_telegram.py`.

---

## 7. Тесты

Файл: `backend/tests/test_integration_wbs_462.py` — 14 тестов:

- `NEW_SUBMISSION` при загрузке и признак повторной сдачи;
- `STATUS_CHANGED_ACCEPTED` / `STATUS_CHANGED_REWORK`;
- отсутствие дубля `NEW_COMMENT` при смене статуса;
- `NEW_COMMENT` при отдельном комментарии;
- получатели: преподаватель / студент;
- `skipped` без Telegram и при выключенных уведомлениях;
- inactive-преподаватели не получают уведомления;
- запрещённый переход не создаёт событие;
- сбой gateway не ломает upload и смену статуса.

Полный прогон backend: **133 passed** (включая 4.5.3 и ведомость 4.6.1).

---

## 8. Изменённые файлы

- `backend/app/services/notification_events.py` — контракт событий и gateway.
- `backend/app/services/reports.py` — `NEW_SUBMISSION`, `NEW_COMMENT`.
- `backend/app/services/statuses.py` — `STATUS_CHANGED_*`.
- `backend/tests/test_integration_wbs_462.py` — интеграционные тесты.
- `backend/app/services/notifications.py` — `TelegramNotificationGateway`, retry-воркер (4.5.3).
- `backend/app/api/v1/endpoints/telegram.py` — bind/unlink API (4.5.3).
- `backend/tests/test_telegram.py` — тесты привязки и доставки (4.5.3).

---

## 9. Что осталось до закрытия 4.6.2

- [x] Подключить реальную реализацию 4.5.3 вместо `DatabaseNotificationGateway`.
- [x] Сверить контракты с 4.6.1 в части событий, прав и кодов ошибок 4.6.2. Оставшиеся расхождения OpenAPI (UUID/int для `/submissions`, legacy-контракты auth и `/works`) переданы в 4.6.1.
- [x] Сквозной E2E с реальным Telegram-ботом вынесен в 4.6.4: для него нужен реальный `chat_id`; unit/integration-тесты и проверка `getMe` пройдены.
- [x] Обновить статус задачи и RTM после приёмки.

---

## 10. Приёмка

- **Дата закрытия:** 06.12.2026.
- **Тесты:** `tests/test_integration_wbs_462.py` — 14 passed; `tests/test_telegram.py` — 30 passed; полный backend — 133 passed.
- **Передано:** 4.6.1 — оставшиеся расхождения OpenAPI; 4.6.4 — реальный Telegram E2E.

---

## 11. Схема

```mermaid
sequenceDiagram
    participant S as Студент
    participant API as FastAPI
    participant B as reports / statuses
    participant G as NotificationGateway
    participant DB as notification_logs
    participant TG as Telegram (4.5.3)

    S->>API: upload / PATCH status / POST comment
    API->>B: бизнес-операция
    B->>B: commit бизнес-данных
    B->>G: событие (event)
    G->>DB: pending / skipped
    Note over G,TG: 4.5.3 читает очередь и отправляет
    TG-->>S: сообщение
```
