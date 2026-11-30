# Deribit Price Service

Тестовое задание на позицию junior backend-разработчика. Приложение каждую
минуту получает **index price** для `btc_usd` и `eth_usd` с Deribit, сохраняет
наблюдения в PostgreSQL и предоставляет три метода чтения на FastAPI.

Стек: Python 3.12, FastAPI, SQLAlchemy, Psycopg 3, PostgreSQL, aiohttp,
Celery, Redis, Alembic, pytest. Для запуска подготовлены **ровно два контейнера**:
`app` и `postgres`.

## Соответствие заданию

| Пункт | Реализация |
| --- | --- |
| Каждую минуту получать `btc_usd` и `eth_usd` | Две задачи Celery Beat с `crontab(minute="*")` |
| Использовать index price | `GET /api/v2/public/get_index_price`, поле `result.index_price` |
| Сохранять тикер, цену, UNIX timestamp | Таблица `prices`: `ticker`, `price`, `timestamp` |
| Внешнее API на FastAPI | `src/deribit_prices/api.py` |
| Все сохранённые данные по валюте | `GET /api/v1/prices?ticker=btc_usd` |
| Последняя сохранённая цена | `GET /api/v1/prices/latest?ticker=btc_usd` |
| Фильтр по дате | `GET /api/v1/prices/by-date?ticker=btc_usd&date=2026-11-30` |
| Обязательный query-параметр `ticker` в каждом методе | Валидация FastAPI; отсутствие или неверное значение дают `422` |
| PostgreSQL | SQLAlchemy + Psycopg 3; схема через Alembic |
| README, развёртывание, Design decisions | Разделы ниже |
| Периодический сбор через Celery | `celery_app.py`, отдельные worker и beat |
| Unit-тесты основных методов | `tests/unit/`; дополнительно `tests/integration/` с PostgreSQL |
| Два контейнера | `compose.yaml`: только `app` и `postgres` |
| aiohttp-клиент | `client.py` и `collector.py` |
| Чистая архитектура и ООП | Клиент, сервис, репозиторий и управление БД разделены |
| Без глобальных runtime-объектов | Фабрики приложений; зависимости передаются через конструкторы |
| Публикация и CI | Подготовлены GitHub Actions и инструкция загрузки на GitHub; `.gitlab-ci.yml` сохранён для размещения на GitLab по исходному условию |

## Быстрый запуск: Docker Compose

Нужны Docker Engine с Docker Compose v2. На Windows можно использовать
Docker Desktop в режиме Linux containers. Устанавливать Python, PostgreSQL
или Redis на компьютер для этого способа запуска не нужно.

Откройте терминал в каталоге проекта. Создайте файл настроек:

**PowerShell (Windows):**

```powershell
Copy-Item .env.example .env
```

**Linux / macOS / Git Bash:**

```bash
cp .env.example .env
```

Запустите приложение:

```bash
docker compose up --build -d --wait
docker compose ps
```

На первом запуске автоматически выполняется `alembic upgrade head`.
В `docker compose ps` должны быть два сервиса: `app` и `postgres`.
В контейнере приложения Supervisor запускает API, Redis, Celery worker и
один Celery Beat. Redis и PostgreSQL не публикуют порты на хост в основной конфигурации.

Документация API:

- Swagger UI: <http://localhost:8000/docs>
- ReDoc: <http://localhost:8000/redoc>
- OpenAPI JSON: <http://localhost:8000/openapi.json>

Первые автоматические записи появятся на ближайшей минутной границе UTC —
обычно в течение 60 секунд, если Deribit доступен. До первой записи `/latest`
возвращает `404`, а история — `[]`. Для немедленной проверки можно собрать
обе цены один раз:

```bash
docker compose exec app python -m deribit_prices collect
```

Или только один тикер:

```bash
docker compose exec app python -m deribit_prices collect --ticker eth_usd
```

Просмотр логов и корректная остановка с сохранением данных:

```bash
docker compose logs -f app
docker compose down
```

Данные PostgreSQL находятся в volume `postgres_data`, состояние Redis и Beat —
в `app_state`. Обычные остановка и пересоздание контейнеров не удаляют эти volumes.

## API

Все три прикладных метода — `GET`. У каждого обязателен query-параметр
`ticker`. Допустимы только `btc_usd` и `eth_usd`, в нижнем регистре.
Автоматические страницы `/docs`, `/redoc` и `/openapi.json` являются
документацией, а не методами получения цен.

| Метод | Query-параметры | Успешный ответ |
| --- | --- | --- |
| `GET /api/v1/prices` | `ticker` — обязательный | Все сохранённые наблюдения, от старых к новым |
| `GET /api/v1/prices/latest` | `ticker` — обязательный | Одно наблюдение с максимальным timestamp |
| `GET /api/v1/prices/by-date` | `ticker`, `date` — обязательные | Наблюдения за календарную дату UTC, от старых к новым |

Примеры:

```bash
curl "http://localhost:8000/api/v1/prices?ticker=btc_usd"
curl "http://localhost:8000/api/v1/prices/latest?ticker=eth_usd"
curl "http://localhost:8000/api/v1/prices/by-date?ticker=btc_usd&date=2026-11-30"
```

В Windows PowerShell используйте `curl.exe` вместо `curl`, если `curl`
является псевдонимом `Invoke-WebRequest`.

Пример формы ответа `/latest` (значения приведены для иллюстрации):

```json
{
  "ticker": "btc_usd",
  "price": "58443.18",
  "timestamp": 1796052703
}
```

История и фильтр возвращают массив таких объектов. Цена в JSON — строка,
чтобы клиент не потерял точность десятичного числа.

`date` имеет строго формат `YYYY-MM-DD`. Например, `2026-11-30` означает
интервал от `2026-11-30 00:00:00 UTC` включительно до `2026-12-01 00:00:00 UTC`
не включительно. Время компьютера пользователя и локальный часовой пояс
браузера не меняют этот интервал.

### Ошибки и пустые результаты

| Ситуация | Ответ |
| --- | --- |
| Для истории или даты нет данных | `200`, `[]` |
| Для последней цены ещё нет данных | `404`, `{"detail":"No stored prices for btc_usd"}` |
| Нет `ticker`, неизвестный тикер, нет `date` или неверная дата | `422` с описанием ошибки валидации |
| База данных недоступна | `503`, `{"detail":"Database temporarily unavailable"}` |
| Попытка `POST` на методы цен | `405 Method Not Allowed` |

API читает только сохранённые данные. Запрос `/latest` не обращается к бирже.
Если биржа временно недоступна, ранее сохранённые цены остаются доступны,
а возраст последней записи можно определить по `timestamp`.

## Структура проекта

| Путь | Ответственность |
| --- | --- |
| `src/deribit_prices/domain.py` | `Ticker` и неизменяемый `PriceSnapshot` |
| `src/deribit_prices/client.py` | HTTP-клиент и проверка ответа Deribit |
| `src/deribit_prices/collector.py` | Получение снимка и транзакционное сохранение |
| `src/deribit_prices/celery_app.py` | Фабрика Celery, задача, расписание, CLI worker/beat |
| `src/deribit_prices/database.py` | ORM-модель, engine и управление сессиями |
| `src/deribit_prices/repository.py` | SQL-запросы чтения и записи |
| `src/deribit_prices/service.py` | Прикладные операции и обработка отсутствующей цены |
| `src/deribit_prices/api.py` | Фабрика FastAPI, зависимости, HTTP-контракт |
| `src/deribit_prices/settings.py` | Валидация настроек из окружения и `.env` |
| `src/deribit_prices/healthcheck.py` | Проверка процессов, брокера, API и доступа к БД |
| `src/deribit_prices/__main__.py` | Одноразовый сбор `python -m deribit_prices collect` |
| `migrations/` | Версионируемая схема PostgreSQL |
| `docker/` | Supervisor, Redis, entrypoint |
| `tests/unit/`, `tests/integration/` | Изолированные тесты и проверки настоящей PostgreSQL |
| `requirements.lock`, `requirements-dev.lock` | Зафиксированные версии зависимостей |
| `.github/workflows/ci.yml` | GitHub Actions: lint, миграции, тесты с PostgreSQL и покрытие |
| `.gitlab-ci.yml` | Аналогичные проверки при размещении проекта на GitLab |
| `docs/verification.md` | Результаты фактически выполненных проверок |

```mermaid
flowchart TD
    User["HTTP-клиент"] --> API
    subgraph App["Контейнер app"]
        Beat["Celery Beat: каждую минуту"] --> Redis["Redis: очередь"]
        Redis --> Worker["Celery worker + aiohttp"]
        API["FastAPI + PriceService"]
    end
    Worker --> Deribit["Deribit: index price"]
    Worker --> DB["Контейнер postgres"]
    API --> DB
```

## Модель данных

Таблица `prices`:

| Поле | Тип | Назначение |
| --- | --- | --- |
| `id` | `BIGINT GENERATED BY DEFAULT AS IDENTITY` | Внутренний первичный ключ |
| `ticker` | `VARCHAR(7)` | `btc_usd` или `eth_usd` |
| `price` | `NUMERIC` | Положительная конечная десятичная цена |
| `timestamp` | `BIGINT` | UNIX timestamp получения ответа, в секундах |

Ограничения БД проверяют тикер, положительную конечную цену и неотрицательное
время. `UNIQUE(ticker, timestamp)` не даёт вставить два наблюдения одного
тикера в одну и ту же секунду. PostgreSQL создаёт для этого ограничения
составной B-tree индекс, используемый также при чтении.

## Design decisions

### 1. Явные зависимости и отсутствие глобального состояния

FastAPI создаётся функцией `create_app()`, Celery — `create_celery()`.
Нет глобальных `app`, engine, DB-сессии, HTTP-сессии или экземпляра настроек.
Ресурсы принадлежат конкретному приложению или конкретному запуску задачи.
В lifespan FastAPI создаётся `Database`, а при завершении освобождается engine.
Классы, функции и обязательные константы ревизии Alembic не являются
изменяемыми глобальными ресурсами.

Клиент отвечает за HTTP, репозиторий — за SQL, сервис — за прикладные операции,
роуты — за HTTP-контракт. `PriceReader` описывает небольшой интерфейс чтения,
поэтому сервис и API можно проверить с подменённым репозиторием.

### 2. Обычные SQLAlchemy-сессии и асинхронный HTTP-клиент

Для небольшого сервиса использованы синхронные SQLAlchemy/Psycopg-сессии.
Методы FastAPI объявлены через `def`, поэтому FastAPI исполняет их в thread pool.
Не требуется передавать async-engine между разными event loop Celery.

Сетевой клиент написан на `aiohttp`. Celery-задача вызывает `asyncio.run()`,
создаёт HTTP-сессию внутри этого event loop и закрывает её до его завершения.
Новый DB engine создаётся внутри выполняемой задачи, после HTTP-запроса,
поэтому соединение не наследуется от родительского процесса worker.
Транзакция PostgreSQL не удерживается во время ожидания биржи.

### 3. Celery Beat и отдельная задача на каждый тикер

Beat отправляет по одной задаче для каждого индекса на каждой минутной
границе. Не используется бесконечный цикл внутри FastAPI. Две задачи позволяют
обрабатывать ошибки и повторы BTC и ETH независимо. На весь экземпляр
приложения должен работать **один Beat**; масштабировать весь контейнер
`app` вместе с Beat нельзя без изменения схемы запуска.

Номинальный интервал — одна минута. При недоступности биржи или БД возможны
пропуски: приложение не подставляет старую цену с новым временем и не
выдумывает исторические значения после простоя.

### 4. Ошибки, повторы и доставка

HTTP timeout по умолчанию — 10 секунд. Сетевые ошибки, HTTP `429`, `5xx`,
временные JSON-RPC ошибки `10028`, `10040`, `10066` и `OperationalError`
PostgreSQL допускают до трёх повторов Celery после первой попытки.
Используется экспоненциальная задержка с базой 5 секунд, максимумом 30 секунд
и jitter. Устаревшая задача из очереди истекает через 55 секунд, поэтому
реальное число повторов может быть меньше предела.

Неверный JSON, неверная структура/цена и постоянные HTTP/JSON-RPC ошибки
не сохраняются и автоматически не повторяются. Используются late acknowledgments.
Доставка задач может повторяться. Уникальность пары `(ticker, timestamp)`
устраняет только точное совпадение наблюдений в одну секунду; это **не гарантия
exactly-once** для задачи, повторно получающей новую цену в другое время.

### 5. Точность цены

Числовое значение `result.index_price` разбирается сразу в `Decimal`, без
промежуточного `float`. PostgreSQL хранит его в `NUMERIC` без фиксированного
scale: нет скрытого округления до заранее выбранного числа знаков.
В JSON цена сериализуется строкой. `estimated_delivery_price`, цена сделки
и mark price не подменяют требуемый индекс.

### 6. UNIX seconds и UTC

`timestamp` — `int(time.time())` после получения и проверки ответа.
Это время наблюдения нашим приложением в секундах, не миллисекундах.
Оно не выдаётся за время расчёта индекса самой биржей: метод Deribit не
предоставляет отдельное время расчёта `index_price` в объекте результата.

Сутки для фильтра определены как полуоткрытый UTC-интервал `[start, end)`.
Так соседние даты не пересекаются, а запись ровно в полночь попадает только
в следующие сутки. Запрос последней цены сортирует по времени наблюдения.

### 7. Ровно два контейнера

Celery необходим брокер. Чтобы буквально выполнить дополнительное условие
о двух контейнерах, Redis расположен вместе с API, worker и Beat в `app`;
PostgreSQL вынесен во второй контейнер. Процессами и их остановкой управляет
Supervisor. Приложение работает не от root.

Это осознанный компромисс для тестового задания. При самостоятельном
масштабировании production-системы API, worker, Beat и Redis разумно
разнести, но тогда контейнеров станет больше двух. В текущем проекте
дополнительный Redis-контейнер не создаётся.

### 8. Полная история, миграции и воспроизводимость

По заданию метод истории возвращает **все** сохранённые данные выбранной
валюты: скрытого лимита или обязательной пагинации нет. При длительном
накоплении данных следующим развитием будут отдельный пагинированный
метод и политика хранения.

Alembic управляет схемой, вместо `create_all()` на каждом старте API.
В Docker, GitHub Actions и GitLab CI установка выполняется из lock-файлов с точными
версиями, а не из незакреплённых последних релизов. Контейнерные базовые
образы закреплены по версиям Python/PostgreSQL, но не по digest.

## Настройки

Системное окружение имеет приоритет над `.env`. Настройки валидируются
при создании приложения.

| Переменная | По умолчанию | Назначение |
| --- | --- | --- |
| `POSTGRES_USER` | `deribit` в Compose | Пользователь PostgreSQL |
| `POSTGRES_PASSWORD` | `deribit_local` в Compose | Пароль для локального запуска |
| `POSTGRES_DB` | `deribit` в Compose | Имя БД |
| `APP_PORT` | `8000` | Локальный HTTP-порт |
| `DATABASE_URL` | Формируется Compose | Подключение `postgresql+psycopg://...` |
| `BROKER_URL` | `redis://127.0.0.1:6379/0` | Брокер Celery внутри app |
| `DERIBIT_BASE_URL` | `https://www.deribit.com/api/v2/` | Основной публичный API Deribit |
| `HTTP_TIMEOUT_SECONDS` | `10` | Общий HTTP timeout, допустимо до 30 секунд |
| `HTTP_TRUST_ENV` | `false` | Учитывать системные HTTP proxy-настройки |
| `LOG_LEVEL` | `INFO` | Уровень логов Celery/CLI; Uvicorn настроен на info |
| `CELERY_SCHEDULE_FILE` | `/var/lib/deribit/celerybeat-schedule` в Docker | Состояние Beat |

В приведённом Compose URL составляется из `POSTGRES_*`, поэтому для
этих значений используются буквы ASCII, цифры и `_`. Для специальных
символов в пароле задайте корректно percent-encoded `DATABASE_URL` в своей
конфигурации вместо автоматического составления URL. Инициализационные
переменные образа PostgreSQL применяются при создании нового volume;
изменение `.env` само по себе не меняет пароль существующей БД.

Если сеть требует HTTP-прокси, явно включите `HTTP_TRUST_ENV=true` и задайте
`HTTPS_PROXY`/`HTTP_PROXY`. Compose передаёт эти значения и `NO_PROXY` в app.
Проверка TLS остаётся включённой. Для обычного запуска прокси не нужен.
Ключи API Deribit не требуются для выбранного публичного метода.

## Тесты и проверки

Для локальных тестов нужен Python 3.12. Создайте и активируйте venv:

```bash
python -m venv .venv
```

В PowerShell: `.venv\Scripts\Activate.ps1`.
В Linux/macOS: `source .venv/bin/activate`.

Установите зависимости и выполните unit-тесты:

```bash
python -m pip install -r requirements-dev.lock
python -m pip install --no-deps -e .
ruff check .
ruff format --check .
pytest tests/unit -q
```

Unit-тестам не нужны интернет, PostgreSQL или Redis. HTTP-клиент проверяется
на локальном HTTP-сервере aiohttp; исключения сети моделируются отдельно.
API проверяется через TestClient с подменой зависимости.

### Интеграционные тесты PostgreSQL

Используйте отдельную БД с именем, заканчивающимся на `_test`. Тесты
откажутся работать с другим именем. Миграции применяются автоматически;
изменения строк каждого теста откатываются внешней транзакцией.

Для доступа из локального Python к PostgreSQL в том же Compose добавлен
dev override, который открывает порт БД только на loopback. Число сервисов
остаётся равным двум:

```bash
docker compose -f compose.yaml -f compose.dev.yaml up -d --wait
docker compose exec postgres createdb -U deribit deribit_test
```

Команда создания БД нужна один раз. Далее задайте URL с настройками вашего
`.env`. Для значений из примера:

**PowerShell:**

```powershell
$env:TEST_DATABASE_URL="postgresql+psycopg://deribit:deribit_local@127.0.0.1:5432/deribit_test"
pytest tests/integration -q
```

**Linux / macOS:**

```bash
export TEST_DATABASE_URL="postgresql+psycopg://deribit:deribit_local@127.0.0.1:5432/deribit_test"
pytest tests/integration -q
```

Полный прогон с покрытием:

```bash
pytest --cov=deribit_prices --cov-report=term-missing
```

Без `TEST_DATABASE_URL` интеграционные тесты пропускаются с явной причиной;
такой запуск не следует выдавать за проверку PostgreSQL.

Проверяются корректные и повреждённые ответы биржи, временные и постоянные
ошибки, точность `Decimal`, commit/cleanup, обязательность query-параметров,
UTC-границы, пустые выборки, последнее наблюдение, ограничения БД,
повторная запись, расписание и ограниченное число повторов Celery.

## Запуск Python-процессов без контейнера приложения

Нужны работающие PostgreSQL и Redis, установленные зависимости и корректный
`DATABASE_URL`. Для локальных значений из `.env.example` раскомментируйте
строки `DATABASE_URL`, `BROKER_URL`, `CELERY_SCHEDULE_FILE` и поправьте адреса.
Не запускайте второй Beat одновременно с уже работающим Beat из Compose.

```bash
alembic upgrade head
uvicorn deribit_prices.api:create_app --factory --host 127.0.0.1 --port 8000
```

В отдельном терминале:

```bash
python -m deribit_prices.celery_app worker --loglevel=INFO --concurrency=1 --pool=prefork
```

Ещё в одном терминале:

```bash
python -m deribit_prices.celery_app beat --loglevel=INFO
```

Нативный запуск Celery рассчитан на Linux/macOS. На Windows используйте
Docker Desktop или WSL2; обычный Windows-терминал подходит для запросов к
API и запуска unit-тестов.

## Публикация на GitHub и CI

Для загрузки в аккаунт `11Marshal11` используйте пустой приватный репозиторий
с именем `deribit-price-service`. После его создания команды для публикации
из каталога проекта выглядят так:

```bash
git init -b main
git add .
git commit -m "Implement Deribit price collector and FastAPI service"
git remote add origin https://github.com/11Marshal11/deribit-price-service.git
git push -u origin main
```

Если каталог уже является Git-репозиторием, повторный `git init` не нужен.
Если `origin` уже настроен, сначала проверьте его через `git remote -v`.
`.env`, venv, данные БД и кеши исключены через `.gitignore`.

Конфигурация `.github/workflows/ci.yml` запускает **GitHub Actions** при push
в `main`, при pull request и вручную через `workflow_dispatch`. Проверки
выполняются на Python 3.12 с PostgreSQL 17: установка зависимостей из
`requirements-dev.lock`, lint, форматирование, миграции, unit-тесты и
интеграционные тесты. Используется отдельная БД `deribit_test`; результаты
тестов видны в логе задания, покрытие — также в его Summary.

Статус удалённого запуска проверяется во вкладке **Actions** после загрузки
кода. Наличие workflow в проекте само по себе не подтверждает создание
репозитория или успешное прохождение удалённого CI.

### Размещение на GitLab по исходному условию

В исходном задании указан GitLab. Поэтому `.gitlab-ci.yml` оставлен в
проекте: он запускает аналогичные проверки с PostgreSQL 17 и сохраняет
отчёты JUnit и coverage как artifacts. Для него нужен доступный GitLab Runner.

Чтобы разместить тот же код на GitLab, создайте там пустой проект и добавьте
отдельный remote, сохранив GitHub как `origin`:

```bash
git remote add gitlab https://gitlab.com/YOUR_NAMESPACE/deribit-price-service.git
git push -u gitlab main
```

Замените `YOUR_NAMESPACE` своим namespace. Размещение только на GitHub
само по себе не выполняет пункт исходного задания о публикации на GitLab.
При приватном репозитории предоставьте проверяющему доступ к проекту.

## Официальная документация

- [Deribit: public/get_index_price](https://docs.deribit.com/api-reference/market-data/public-get_index_price)
- [Deribit: коды ошибок](https://docs.deribit.com/articles/errors)
- [Celery: периодические задачи](https://docs.celeryq.dev/en/stable/userguide/periodic-tasks.html)
- [aiohttp: HTTP-клиент](https://docs.aiohttp.org/en/stable/client_quickstart.html)
- [aiohttp: работа с прокси](https://docs.aiohttp.org/en/stable/client_advanced.html#proxy-support)
- [FastAPI: query-параметры](https://fastapi.tiangolo.com/tutorial/query-params/)
