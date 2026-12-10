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
│   │       ├── reference_context.py # блоки правил и фрагментов в промпте, запрос поиска, пост-проверка
│   │       ├── parsing.py       # txt/md/docx/pdf/rtf в plain text
│   │       ├── chunking.py      # разбиение текста референса на чанки
│   │       ├── embeddings.py    # эмбеддинги: api (OpenAI-совместимый) или hash
│   │       ├── reference_index.py # коллекция Qdrant, индексация и поиск по папке
│   │       └── similarity.py    # поиск скопированных строк референсов
│   ├── alembic/versions/    # 0001 baseline, 0002 kind/analysis_status, 0003 референсы и правила
│   ├── tests/
│   ├── requirements.txt
│   └── Dockerfile
│
└── frontend/
    ├── src/
    │   ├── components/      # редактор, sidebar, панель строки, панель AI,
    │   │                    # ReferencesManager, ReferenceTextsPanel, RulesManager,
    │   │                    # ReferencesRequiredDialog, ReferenceIndexBadge
    │   ├── api/             # клиент к backend
    │   ├── hooks/           # autosave и прочие хуки
    │   ├── lib/             # lyrics, reference (коды ошибок и расширения файлов), utils
    │   ├── types/           # типы данных
    │   ├── App.tsx
    │   └── main.tsx
    ├── package.json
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
- `reference_texts`: id (int), folder_id (FK, ON DELETE CASCADE), title, source (`paste`/`file`), filename, text, index_status, index_error, chunks_count, indexed_at, created_at, updated_at.
- `rules`: id (int), category, title, text, source, is_active, is_default, seed_key (unique), position, created_at, updated_at.

Отдельные таблицы для sections, lines, words, hooks, effects, styles и genres не создаются, пока они не нужны.

## Инфраструктура

- Четыре сервиса в Docker Compose: frontend, backend, postgres, qdrant.
- Данные PostgreSQL хранятся в Docker volume `pgdata`, индекс референсов — в volume `qdrant_data`.
- Порты Qdrant наружу не публикуются; backend обращается к нему по `http://qdrant:6333`.
- Запуск: `docker compose up -d --build`.
- Переменные окружения: `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `SESSION_SECRET`, ключ AI-провайдера, `AI_EMBEDDING_MODEL`, `EMBEDDING_PROVIDER`, `EMBEDDING_BASE_URL`, `EMBEDDING_API_KEY`, `QDRANT_URL`, `QDRANT_API_KEY`, `QDRANT_COLLECTION`, `REFERENCE_SEARCH_TOP_K`. Значения в репозиторий не коммитятся, в репозитории лежит только `.env.example`.
