# Деплой в Dokploy

Runbook описывает развёртывание AI Song Builder в Dokploy из одного Docker Compose приложения.

### Состав стека

- `postgres` — образ `postgres:16`, данные хранятся в volume `pgdata`.
- `qdrant` — образ `qdrant/qdrant:v1.19.2`, индекс референсных текстов, данные в volume `qdrant_data`. Порты наружу не публикуются, доступен только внутри Compose-сети на `http://qdrant:6333`.
- `backend` — FastAPI, порт 8000 доступен только внутри Compose-сети.
- `frontend` — nginx на порту 80 (только `expose`), проксирует `/api/` в `backend`; таймауты прокси — 180 с, подробнее ниже.

Публичный доступ открывает Traefik Dokploy через домен, привязанный к сервису `frontend`.

### Сети и имена сервисов

`backend` подключён только к сети стека и получает там алиас `songs-backend`, а nginx фронтенда проксирует `/api/` на `http://songs-backend:8000`. Короткое имя `backend` не используется: в общей сети `dokploy-network` оно занято чужим стеком, и `/api/` уходил в чужой контейнер. Алиас уникален, поэтому резолв не зависит от того, какие ещё контейнеры опубликованы в сетях Docker на сервере.

`backend` в `dokploy-network` не подключается: снаружи нужен только `frontend`. Сеть `dokploy-network` фронтенду подключает сам Dokploy для Traefik, в `docker-compose.yml` её нет.

### Таймауты прокси

`location /api/` в `frontend/nginx.conf` задаёт `proxy_read_timeout 180s` и `proxy_send_timeout 180s`. Один запрос генерации включает вызов модели (до 60 с), критик (до 30 с, `AI_CRITIC_TIMEOUT`) и повторную попытку (ещё до 60 с), поэтому дефолтных 60 с nginx не хватает — ответ обрывался бы 504. Если таймаут модели или критика увеличивают, таймауты в `frontend/nginx.conf` поднимают вместе с ними.

### Требования

- Dokploy с доступом к репозиторию проекта.
- Домен, направленный на сервер Dokploy (в репозитории домен не хранится).
- Ключ AI-провайдера и пароль PostgreSQL.
- Ключ модели эмбеддингов: `EMBEDDING_API_KEY` либо общий `AI_API_KEY`, если провайдер тот же.

### Переменные окружения

Задать во вкладке Environment приложения в Dokploy. Dokploy записывает их в `.env` рядом с `docker-compose.yml`.

```dotenv
POSTGRES_PASSWORD=
SESSION_SECRET=
ADMIN_EMAIL=
ADMIN_PASSWORD=
AI_API_KEY=
AI_BASE_URL=
AI_MODEL=
AI_TEMPERATURE=0.8
AI_MAX_TOKENS=
AI_CRITIC_ENABLED=true
AI_CRITIC_MODEL=
AI_CRITIC_TIMEOUT=30
AI_EMBEDDING_MODEL=
EMBEDDING_PROVIDER=
EMBEDDING_BASE_URL=
EMBEDDING_API_KEY=
QDRANT_API_KEY=
QDRANT_COLLECTION=
REFERENCE_SEARCH_CHUNK_LIMIT=30
REFERENCE_MAX_REFS=3
REFERENCE_MIN_SCORE=0.4
REFERENCE_FULL_TEXTS_MAX=3
REFERENCE_TEXT_MAX_CHARS=2500
REFERENCE_BLOCK_LIMIT=8000
COOKIE_SECURE=true
```

- `POSTGRES_PASSWORD` обязательна: Compose не запустит стек без неё.
- `COOKIE_SECURE=true` обязательна для HTTPS, чтобы cookie сессии передавалась с флагом `Secure`.
- `QDRANT_URL` задана в `docker-compose.yml` (`http://qdrant:6333`) и переопределять её не нужно.
- `QDRANT_API_KEY` нужна только если в Qdrant включён API-ключ; в закрытой Compose-сети можно оставить пустой.
- `EMBEDDING_PROVIDER=api` — боевой смысловой поиск; `hash` только для локальной разработки, семантики он не даёт.
- `EMBEDDING_BASE_URL` и `EMBEDDING_API_KEY` пустые — берутся `AI_BASE_URL` и `AI_API_KEY`.
- `AI_MAX_TOKENS` оставьте пустым или не задавайте: параметр просто не отправляется, а пустое значение в `.env` не разбирается как число.
- `AI_CRITIC_MODEL` пустой — замечания к тексту генерирует та же модель, что `AI_MODEL`.
- `REFERENCE_SEARCH_TOP_K` устарела: код её не читает, число чанков задаёт `REFERENCE_SEARCH_CHUNK_LIMIT`.
- Значения секретов не записывайте в репозиторий, логи и чаты.

### Домен и HTTPS

1. Открыть приложение в Dokploy, вкладка Domains.
2. Добавить домен для сервиса `frontend`, порт `80`.
3. Включить HTTPS (Let's Encrypt).

### Деплой и перезапуск

- Первый запуск: нажать Deploy после заполнения переменных окружения.
- После изменения домена или переменных окружения выполнить redeploy.

### Бэкапы

- Включить в Dokploy scheduled backups для сервиса `postgres`.
- Проверить восстановление бэкапа на тестовой базе данных.
- Данные `pgdata` не попадают в git: репозиторий их не сохраняет, восстановить их можно только из бэкапов Dokploy.
- Индекс в `qdrant_data` восстановлению не подлежит: после потери volume коллекция `reference_texts` пересоздаётся автоматически, тексты референсов берутся из `reference_texts` в PostgreSQL и индексируются кнопкой «Обновить» в разделе «Референсы».

### Известные риски

- Нет rate limit на `/auth/login` и AI-эндпоинты.
- Logout не отзывает токен: токен действует до истечения TTL (7 дней).
- Смена модели эмбеддингов требует пересоздания коллекции Qdrant: размерность меняется, без этого индексация и поиск возвращают ошибку о несовпадении размерности.
- Генерация зависит от Qdrant и сервиса эмбеддингов: при их недоступности AI-эндпоинты возвращают 503 с кодом `reference_unavailable`.
- Тестовые песни из локальной БД не переносятся в прод: удалить их вручную.

### Чеклист после деплоя

- Открыть домен: отображается экран входа по HTTPS.
- Войти под `ADMIN_EMAIL` и `ADMIN_PASSWORD`: вход работает.
- В ответе на вход есть заголовок `Set-Cookie` с атрибутом `Secure`.
- `/api/health` возвращает 200.
- `/api/presets` без сессии возвращает 401.
- Создать пресет и песню.
- Создать папку референсов, загрузить текст и нажать «Обновить»: статус папки переходит в «Индексировано».
- Открыть раздел «Правила»: стартовый набор на месте, правила включаются и выключаются.
- При пустом `AI_API_KEY` AI-эндпоинты возвращают 502.
- При остановленном `qdrant` генерация возвращает 503 `reference_unavailable`.
- Долгий AI-запрос не обрывается 504: генерация с критиком и ретраем приходит целиком, прокси ждёт до 180 с.

### Локальная разработка

Порты на хост больше не публикуются: `frontend` доступен только через `expose` для Traefik.
Для локальных проверок используйте compose override вне репозитория или `docker compose exec`.
