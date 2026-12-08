# Filament Tracker

В версии 0.4.0 добавлено действие «Добавить расход» у катушки: расход в целых
граммах вычитается из актуального остатка с защитой от перерасхода.
API: `POST /api/filaments/{id}/consume`, тело `{"weight_used_g": 25}`.

Раздел «История расхода» показывает дату, катушку, списанный вес и остаток после
каждой операции «Добавить расход» или «Израсходована». В списке катушек ссылка
«История» открывает записи выбранной катушки. Записи доступны после удаления
катушки. История пополняется с момента обновления. API для чтения журнала —
`GET /api/filaments/consumption` с необязательным фильтром `filament_id`.

Личный трекер филамента для 3D-печати: количество, стоимость, бренд, личный рейтинг катушек. Исходное ТЗ (архив) — [`docs/archive/TZ.md`](docs/archive/TZ.md), планы на будущее — [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Стек

- **Backend:** Python 3.13, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, [uv](https://docs.astral.sh/uv/)
- **DB:** SQLite
- **Auth:** JWT в httpOnly cookie, один пользователь
- **Frontend:** React + Vite + TypeScript, TanStack Table, Recharts, React Router
- **Proxy:** Caddy (reverse proxy + автоматический HTTPS)
- **Деплой:** Docker Compose

## Структура

```
backend/
  app/
    main.py          # FastAPI app, роуты смонтированы под /api
    config.py         # настройки из .env
    database.py        # engine, SessionLocal, get_db
    models.py         # SQLAlchemy-модели: Filament, Brand, Material, Currency, ReorderRule
    schemas.py         # Pydantic-схемы
    crud.py           # CRUD + агрегации для статистики
    auth.py           # JWT, bcrypt, get_current_user
    routers/
      auth.py          # /api/auth/login, /logout, /me
      filaments.py       # /api/filaments CRUD
      settings.py        # /api/settings/brands, /materials, /currencies, /reorder-rules
      stats.py          # /api/stats/*
  alembic/            # миграции БД
  pyproject.toml / uv.lock
  Dockerfile

frontend/
  src/
    api/              # обёртки над fetch к /api/*
    pages/             # Login, Overview, FilamentList, FilamentForm, Stats, Settings
    App.tsx            # роутинг, проверка сессии
  nginx.conf           # раздача статики + прокси /api для локального docker compose
  Dockerfile

caddy/
  Caddyfile.example      # реальный Caddyfile с доменом не коммитится (см. .gitignore)

docker-compose.yml       # backend + frontend + caddy
docs/
  ROADMAP.md            # что не реализовано / отложено
  DEPLOY.md            # инструкция по деплою на VPS
  archive/
    TZ.md              # исходное ТЗ (архив, не обновляется)
```

## Что реализовано

- CRUD катушек (`/api/filaments`): фильтры по бренду/материалу, сортировка, пагинация, `price_per_kg` считается на лету
- Авторизация: логин/логаут, JWT в httpOnly cookie, все `/api/filaments/*` и `/api/stats/*` защищены
- Статистика (`/api/stats/*`): расходы и остаток по брендам/материалам, распределение рейтингов, общая сводка (вложено — с разбивкой по валюте, если их несколько)
- Остатки (`/api/stats/overview`): сводка «с первого взгляда» — сколько пластика по типу/цвету (со свотчем цвета) и позиции для дозаказа по суммарному запасу материала/цвета; правила бренда учитывают суммарный запас этого бренда. В списке показаны остаток и порог; стартовая страница приложения
- Настройки (`/api/settings/*`): справочники брендов, типов филамента и валют — просмотр и добавление новых значений; одна валюта помечена как базовая (по умолчанию RUB), её можно сменить; правила порога «пора дозаказать» по материалу+цвету, опционально с привязкой к производителю (без правила — общий порог 300 г)
- Фронтенд: страница логина, страница остатков (стартовая), таблица катушек с инлайн-редактированием остатка и свотчем цвета, форма добавления/редактирования (бренд/материал — подсказки из справочников настроек, валюта — выбор из списка, цвет — палитра + свой оттенок), страница статистики с графиками, страница настроек
- Docker: отдельные образы backend (uv, миграции накатываются при старте контейнера) и frontend (multi-stage, nginx), полная сборка через `docker-compose.yml` с Caddy как единственной точкой входа

Не реализовано / отложено — см. [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Локальный запуск

### Десктопный прототип для Windows

Добавлена оболочка Tauri с автоматически запускаемым backend и локальной SQLite-базой.
Пользовательская установка не требует Docker/Python/Node. Сборка, расположение данных,
проверки и текущие ограничения описаны в [`desktop/README.md`](desktop/README.md).
Прототип ещё требует проверки полного установщика на чистой Windows.
Бренды добавляются один раз в «Настройки → Бренды» и выбираются из списка в форме катушки.
Доступны 18 предзаполненных брендов, включая «Нонейм». Десктоп проверяет GitHub
Releases в фоне и по кнопке в настройках, а установщик запускает после подтверждения.
Для быстрого добавления катушки цена не требуется: покупка, рейтинг и заметки
находятся в необязательном блоке «Дополнительно» и могут быть заполнены позже.
Материал, цвет и вес обязательны. При отсутствии выбранного бренда сохраняется «Нонейм».
В настройках десктопа можно вручную скачать полную резервную копию базы `.db`
на свой компьютер; приложение при этом можно не закрывать.
На главном экране диаграмма остатков по цветам показывает вес и процент каждого
цвета с учётом выбранных фильтров.

### Вариант 0 — один скрипт (Windows, PowerShell)

```powershell
.\scripts\dev.ps1
```

Проверяет `python`/`uv`/`npm` в PATH. При первом запуске создаёт `backend/.env`, спрашивает пароль для `admin` (Enter — будет пароль `admin`) и сам генерирует `SECRET_KEY` и bcrypt-хэш — руками ничего заполнять не нужно. Дальше сам делает `uv sync` + `alembic upgrade head` и `npm install`, поднимает backend и frontend каждый в своём окне PowerShell и открывает `localhost:5173` в браузере. По сути автоматизирует «Вариант 1» ниже — Docker он не трогает.

### Вариант 0.5 — один скрипт, только Docker (без Caddy, для не-разработчика)

Не нужны `python`/`uv`/`npm` на хосте — только [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```powershell
.\scripts\run-local.ps1
```

При первом запуске спрашивает пароль для `admin` (Enter — будет `admin`), сама генерирует `SECRET_KEY` и bcrypt-хэш через сам backend-образ (без Python на хосте) и создаёт корневой `.env` — руками ничего заполнять не нужно, включая экранирование `$` в хэше. Дальше поднимает `backend` и `frontend` через `docker compose` без Caddy (`docker-compose.local.yml`) и открывает `http://localhost:8080`. Остановить — `.\scripts\stop-local.ps1` (данные в `./data` сохраняются).

### Вариант 1 — напрямую

Backend:
```bash
cd backend
uv sync
cp ../.env.example .env   # заполнить SECRET_KEY, ADMIN_USERNAME, ADMIN_PASSWORD_HASH
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

Frontend (в отдельном терминале, есть прокси `/api` → `localhost:8000` в `vite.config.ts`):
```bash
cd frontend
npm install
npm run dev
```

### Вариант 2 — через Docker Compose

```bash
cp .env.example .env      # заполнить, см. предупреждение про "$" в bcrypt-хэше внутри файла
cp caddy/Caddyfile.example caddy/Caddyfile   # для локального теста заменить домен на ":80"
docker compose up -d --build
```

Подробности по продовому деплою (firewall, бэкапы, fail2ban) — [`docs/DEPLOY.md`](docs/DEPLOY.md).

Хэш пароля для `ADMIN_PASSWORD_HASH`:
```bash
cd backend && uv run python -c "import bcrypt; print(bcrypt.hashpw(b'пароль', bcrypt.gensalt()).decode())"
```

## Лицензия

[GNU AGPL-3.0](LICENSE). Код открыт; любые модификации, которые распространяются или предоставляются пользователям по сети (в том числе как онлайн-сервис), должны публиковаться под той же лицензией. До v0.3.3 включительно проект распространялся под MIT — уже опубликованные под MIT версии остаются под ней.
