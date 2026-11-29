# CD через Docker Compose (2.2.3)

## Назначение

Конвейер автоматического деплоя LabFlow через Docker Compose. Так как постоянного тестового сервера сейчас нет, целевой средой выступает **одноразовый GitHub Actions runner**: на нём поднимается полный стек, выполняются health/smoke-проверки, после чего окружение удаляется.

Когда появится реальный сервер, используется та же сборка образов и тот же `docker-compose.cd.yml`; добавляется только SSH-джоба `deploy-server`.

## Что делает pipeline

Файл: `.github/workflows/deploy.yml`

1. **Триггер**
   - `push` в `develop` — основной автоматический сценарий;
   - ручной запуск `workflow_dispatch` — становится доступен после появления workflow в default-ветке (`main`).

2. **wait-for-ci** (только для push в `develop`)
   - ждёт успешного завершения `CI Pipeline` для того же коммита;
   - если CI упал или был отменён — CD не запускается.

3. **build-images**
   - собирает `backend` и `frontend`;
   - пушит образы в GHCR:
     - `ghcr.io/<owner>/labflow-backend:<sha>`;
     - `ghcr.io/<owner>/labflow-frontend:<sha>`;
   - при запуске из `develop` дополнительно обновляет тег `develop`;
   - использует GitHub Actions cache.

4. **smoke-deploy** (ephemeral CD)
   - логинится в GHCR;
   - генерирует одноразовый `.env` со случайными паролями;
   - выполняет `docker compose pull` и `docker compose up -d --wait`;
   - проверяет:
     - `GET /health` backend;
     - `GET /health` через nginx frontend;
     - отдачу SPA (`<div id="root">`);
     - OpenAPI (`/api/v1/openapi.json`);
     - регистрацию, логин, `/auth/me` и список работ `/works`;
   - при ошибке выводит логи контейнеров;
   - всегда выполняет `docker compose down -v --remove-orphans`.

5. **deploy-server** (выключена по умолчанию)
   - SSH-деплой на будущий сервер;
   - сохраняет предыдущий commit и теги образов;
   - обновляет код и `.env`, выполняет `docker compose pull/up`;
   - проверяет `DEPLOY_HEALTH_URL`;
   - при ошибке откатывается на предыдущий commit и образы.

## Файлы

- `.github/workflows/deploy.yml` — CD-конвейер.
- `docker-compose.cd.yml` — override для CD:
  - backend/frontend/telegram-bot берутся из GHCR;
  - frontend получает healthcheck;
  - Telegram-бот выключен профилем `telegram` до готовности 4.5.3.

## Ручной запуск

После появления workflow в default-ветке (`main`):

```bash
gh workflow run "CD Pipeline" --ref develop
gh run list --workflow "CD Pipeline" --limit 5
gh run watch <run-id>
```

Или в GitHub: **Actions → CD Pipeline → Run workflow**.

До этого CD запускается автоматически на `push` в `develop`. При ручном запуске из feature-ветки тег `develop` не обновляется — только SHA-тег.

## Переменные и секреты

### Ephemeral CD

Дополнительные секреты не нужны: используется встроенный `GITHUB_TOKEN` с правами `packages: write`.

### Будущий сервер

Включение:

- repository variable `DEPLOY_ENABLED=true`;
- secrets:
  - `DEPLOY_HOST` — hostname/IP сервера;
  - `DEPLOY_USER` — SSH-пользователь;
  - `DEPLOY_SSH_KEY` — приватный SSH-ключ;
  - `DEPLOY_PORT` — опционально, по умолчанию `22`;
- variables:
  - `DEPLOY_PATH` — путь к git-клону, по умолчанию `/opt/labflow`;
  - `DEPLOY_HEALTH_URL` — URL health-check, проверяется **на сервере** через SSH, например `http://localhost:8000/health` или `https://labflow.example.com/health`.

Требования к серверу:

- Docker + Docker Compose plugin;
- git-клон ветки `develop` в `DEPLOY_PATH`;
- заполненный `.env` (см. `.env.example`); для сервера обязательно задайте `MINIO_PUBLIC_ENDPOINT` как публичный адрес MinIO, иначе pre-signed URL будут указывать на `localhost`;
- `curl` для health-check;
- для приватных GHCR-пакетов — заранее выполненный `docker login ghcr.io` на сервере;
- SSH-доступ по ключу.

## Локальная проверка compose-конфигурации

```bash
export BACKEND_IMAGE=ghcr.io/<owner>/labflow-backend:<sha>
export FRONTEND_IMAGE=ghcr.io/<owner>/labflow-frontend:<sha>
docker compose -f docker-compose.yml -f docker-compose.cd.yml config
```

Поднять стек с опубликованными образами:

```bash
docker compose -f docker-compose.yml -f docker-compose.cd.yml pull
docker compose -f docker-compose.yml -f docker-compose.cd.yml up -d --wait --wait-timeout 180
```

Остановить и удалить данные:

```bash
docker compose -f docker-compose.yml -f docker-compose.cd.yml down -v --remove-orphans
```

Telegram-бот в CD-режиме выключен. Включить при необходимости:

```bash
docker compose -f docker-compose.yml -f docker-compose.cd.yml --profile telegram up -d
```

## Rollback на сервере

Джоба `deploy-server` перед обновлением сохраняет:

- `.deploy_prev_commit` — предыдущий commit;
- `.deploy_prev_images` — предыдущие `BACKEND_IMAGE` / `FRONTEND_IMAGE`.

При падении деплоя или health-check выполняется:

1. `git reset --hard` на предыдущий commit;
2. восстановление тегов образов в `.env`;
3. `docker compose pull`;
4. `docker compose up -d --wait`.

Если предыдущие теги не сохранены (первый деплой), rollback невозможен — job завершится ошибкой с пояснением.

## Ограничения

- Постоянного тестового сервера нет: проверяется ephemeral-сценарий на GitHub runner.
- Джоба `deploy-server` не проверена на реальном сервере — включится после его появления.
- Telegram-доставка и E2E по 4.5.3 в CD не входят.
- CD проверяет health и базовый API-сценарий, но не заменяет полный интеграционный/E2E-прогон.

## Связь с 2.2.4

Задача 2.2.4 требует smoke-проверку `docker compose up` на «чистой» машине не менее двух раз подряд. Каждый запуск `CD Pipeline` использует новый GitHub runner, поэтому для проверки достаточно выполнить workflow дважды:

```bash
gh workflow run "CD Pipeline" --ref develop
gh workflow run "CD Pipeline" --ref develop
```
