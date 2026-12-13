# AI Song Builder — структура проекта

## Стек

```text
React (TypeScript, Vite, TailwindCSS, shadcn/ui)
   ↓
FastAPI (SQLAlchemy)
   ↓            ↘
PostgreSQL      Qdrant (индекс референсов)

FastAPI
   ↓
AI Provider (чат) + OpenAI-совместимый /embeddings
```

Не использовать без явной необходимости: Redis, Celery, RabbitMQ, Kafka, microservices, векторную БД, LangChain, сложную agent-архитектуру, CQRS, DDD.

Исключение по задаче #54: Qdrant разрешён только как индекс референсных текстов (смысловой поиск при генерации). Других векторных БД не добавлять.

## Дерево проекта

```text
text-writer/
├── GOAL.md
├── STRUCTURE.md
├── CLAUDE.md
├── AGENTS.md
├── README.md
├── docker-compose.yml
├── .env.example
│
├── backend/
│   ├── app/
│   │   ├── main.py          # точка входа FastAPI, роутеры
│   │   ├── config.py        # настройки из окружения
│   │   ├── database.py      # подключение SQLAlchemy к PostgreSQL
│   │   ├── migrations.py    # конфиг Alembic
│   │   ├── models.py        # таблицы songs, messages, presets, reference_folders, reference_texts, rules
│   │   ├── schemas.py       # Pydantic-схемы запросов и ответов
│   │   ├── auth.py          # приватный вход по ADMIN_EMAIL / ADMIN_PASSWORD
│   │   ├── songs.py         # CRUD песен, autosave, привязка папки референсов
│   │   ├── presets.py       # пресеты жанра
│   │   ├── references.py    # папки референсов, тексты, загрузка файлов, переиндексация
│   │   ├── rules.py         # правила генерации: список, категории, правка
│   │   ├── ai.py            # эндпоинты AI-запросов
│   │   └── services/
│   │       ├── ai.py            # вызовы AI-провайдера, сборка контекста песни, валидация ответа
│   │       ├── reference_context.py # блоки правил, целых текстов образцов и запрещённых слов, запрос поиска
│   │       ├── reference_profile.py # профиль рифмовки референса без LLM, ленивая достройка
│   │       ├── critic.py        # второй проход LLM: замечания к сгенерированному тексту
│   │       ├── quality.py       # механические проверки текста, разбор и проверка запрещённых слов
│   │       ├── parsing.py       # txt/md/docx/pdf/rtf в plain text
│   │       ├── chunking.py      # разбиение текста референса на чанки
│   │       ├── embeddings.py    # эмбеддинги: api (OpenAI-совместимый) или hash
│   │       ├── reference_index.py # коллекция Qdrant, индексация, поиск чанков и выбор референсов
│   │       └── similarity.py    # поиск скопированных строк и рифмопар референсов
│   ├── alembic/versions/    # 0001 baseline, 0002 kind/analysis_status, 0003 референсы и правила,
│   │                        # 0004 правила качества, 0005 рифмовка пресета, 0006 профиль рифмовки
│   ├── tests/               # pytest: промпт и референсы, профиль, запрещённые слова, критик
│   ├── requirements.txt
│   └── Dockerfile
│
└── frontend/
    ├── src/
    │   ├── components/      # редактор, sidebar, панель строки, панель AI,
    │   │                    # ReferencesManager, ReferenceTextsPanel, ReferenceStyleProfileCard,
    │   │                    # RulesManager, ReferencesRequiredDialog, ReferenceIndexBadge
    │   ├── api/             # клиент к backend
    │   ├── hooks/           # autosave и прочие хуки
    │   ├── lib/             # lyrics, reference (коды ошибок и расширения файлов), utils
    │   ├── types/           # типы данных
    │   ├── App.tsx
    │   └── main.tsx
    ├── package.json
    ├── nginx.conf           # статика и прокси /api/ на backend, таймауты 180 с
    └── Dockerfile
```

Backend и frontend не переусложнять. Файл разделяется дальше только тогда, когда становится действительно большим.

## Модель данных (MVP)

Базовые таблицы:

- `songs`: id (UUID), title, idea, story, lyrics, track_settings (JSONB), analysis (JSONB), generation_settings (JSONB), preset_id, reference_folder_id (FK на reference_folders, ON DELETE SET NULL), created_at, updated_at.
- `messages`: id (UUID), song_id (FK на songs), role, content, metadata (JSONB), created_at.

Исключение по задаче #54 — разрешённые дополнительно:

- `presets`: пресеты жанра (name, genre, bpm, energy, style/negative prompt, description).
- `reference_folders`: id (int), name (unique), index_status, index_error, indexed_at, created_at, updated_at.
- `reference_texts`: id (int), folder_id (FK, ON DELETE CASCADE), title, source (`paste`/`file`), filename, text, style_profile (JSONB, профиль рифмовки), index_status, index_error, chunks_count, indexed_at, created_at, updated_at.
- `rules`: id (int), category, title, text, source, is_active, is_default, seed_key (unique), position, created_at, updated_at. Категория `banned_words` — жёсткий список запрещённых слов; стартовых правил в ней нет.

Отдельные таблицы для sections, lines, words, hooks, effects, styles и genres не создаются, пока они не нужны.

## Инфраструктура

- Четыре сервиса в Docker Compose: frontend, backend, postgres, qdrant.
- Данные PostgreSQL хранятся в Docker volume `pgdata`, индекс референсов — в volume `qdrant_data`.
- Порты Qdrant наружу не публикуются; backend обращается к нему по `http://qdrant:6333`.
- `frontend` отдаётся nginx по `frontend/nginx.conf`: статика из сборки и прокси `/api/` на `http://songs-backend:8000`. `proxy_read_timeout` и `proxy_send_timeout` — 180 с: генерация с критиком и ретраем может идти дольше дефолтных 60 с.
- Запуск: `docker compose up -d --build`.
- Переменные окружения: `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `SESSION_SECRET`, ключ AI-провайдера, `AI_TEMPERATURE`, `AI_MAX_TOKENS`, `AI_CRITIC_ENABLED`, `AI_CRITIC_MODEL`, `AI_CRITIC_TIMEOUT`, `AI_EMBEDDING_MODEL`, `EMBEDDING_PROVIDER`, `EMBEDDING_BASE_URL`, `EMBEDDING_API_KEY`, `QDRANT_URL`, `QDRANT_API_KEY`, `QDRANT_COLLECTION`, `REFERENCE_SEARCH_CHUNK_LIMIT`, `REFERENCE_MAX_REFS`, `REFERENCE_MIN_SCORE`, `REFERENCE_FULL_TEXTS_MAX`, `REFERENCE_TEXT_MAX_CHARS`, `REFERENCE_BLOCK_LIMIT`. `REFERENCE_SEARCH_TOP_K` осталась в `config.py`, но кодом не читается — считается устаревшей. Значения в репозиторий не коммитятся, в репозитории лежит только `.env.example`.
