# Абрау-Дюрсо · бэкенд

Django REST API для [учебного проекта](docs/README.md). Для разработки и показа используем PostgreSQL. Проверено на Python 3.14.3 и PostgreSQL 19 под Windows. Для Django 6.1 нужен PostgreSQL 15 или новее.

## Первый запуск

Можно попросить агента подготовить локальное окружение по [правилам проекта](AGENTS.md#локальное-окружение). Для самостоятельной настройки выполняй команды из корня репозитория.

**Windows, PowerShell**

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Если `py` не видит установленный Python 3.14, укажи путь к нему, например `& "$env:LOCALAPPDATA\Python\pythoncore-3.14-64\python.exe" -m venv .venv`. Если PowerShell блокирует активацию, вместо `python` в следующих командах используй `.\.venv\Scripts\python.exe`.

**Linux, macOS**

```bash
python3.14 -m venv .venv
source .venv/bin/activate
```

Установи зависимости в активированном окружении и подготовь локальный файл настроек.

```sh
python -m pip install -r requirements.txt
python -m pip check
python init_env.py
```

Команда `python init_env.py` создаёт `.env` из [.env.example](.env.example), генерирует случайный `SECRET_KEY` и включает локальную отладку. Если `.env` уже есть, выполни ту же команду один раз. Она сохранит настройки БД, заполненный ключ и явно заданный `DEBUG`. После замены старого общего ключа войди заново. При обычном перезапуске ключ сохраняется.

При `DEBUG=True` доступны локальные хосты и [адреса фронтенда](docs/api.md#аутентификация). Для другого адреса задай `CORS_ALLOWED_ORIGINS` списком через запятую, со схемой и портом, без завершающего слеша. Список заменяет локальные значения.

### Выбор локальной базы

**PostgreSQL по умолчанию.** У каждого разработчика своя база. Если роль и пустая БД уже подготовлены, переходи к настройке `.env`. Иначе открой SQL Shell (psql) или выполни `psql -h 127.0.0.1 -U postgres -d postgres`. Один раз под администратором PostgreSQL создай роль и пустую БД. Команда `\password` запросит новый пароль для роли.

```sql
CREATE ROLE abrau LOGIN CREATEDB;
\password abrau
CREATE DATABASE abrau OWNER abrau;
```

В `.env` укажи пароль роли `abrau` в `DB_PASSWORD`. Если адрес, порт, имя базы или роли отличаются от [примера](.env.example), измени их там же. Переменные процесса имеют приоритет над файлом. Локальный `.env` исключён из Git.

Django подключается как `abrau`. Эта роль владеет базой и выполняет миграции. Право `CREATEDB` ей нужно для тестов, при которых Django создаёт и удаляет отдельную БД `test_abrau`. Пароль администратора в настройках приложения не нужен. Пользователи API регистрируются в Django и не получают ролей PostgreSQL.

**SQLite без установки PostgreSQL.** Измени `DB_ENGINE` в подготовленном `.env` на `sqlite` и выполни команды ниже. При первом `migrate` Django создаст файл `db.sqlite3`. Переключение между БД не переносит данные. Изменения моделей и миграций проверяй также на PostgreSQL.

### Таблицы, тесты и сервер

```sh
python manage.py check --database default
python manage.py migrate
python manage.py test
python manage.py runserver
```

### Проверка входа

Отправь два POST-запроса с `Content-Type: application/json`. На чистой БД сначала зарегистрируй локального пользователя.

`POST http://127.0.0.1:8000/api/auth/register/` → `201`

```json
{"username":"alice","email":"alice@example.com","password":"Local-Example-9!xyz"}
```

`POST http://127.0.0.1:8000/api/auth/login/` → `200`

```json
{"username":"alice","password":"Local-Example-9!xyz"}
```

В ответе на вход придут `access` и `refresh`. Передай `Authorization: Bearer <access>` в `GET http://127.0.0.1:8000/api/auth/me/`. В ответе должен быть профиль `alice`. Остальные вызовы есть в [справке API](docs/api.md).

## Запуск через Docker Compose

Нужен Docker Engine с плагином Compose (в Windows — Docker Desktop). Сервисы `web` (Django под gunicorn) и `db` (PostgreSQL) описаны в [compose.yaml](compose.yaml), образ приложения собирается из [Dockerfile](Dockerfile).

В чистом клоне скопируй пример окружения в `.env` и заполни непустые `SECRET_KEY` и `DB_PASSWORD`:

```sh
cp .env.example .env
```

В PowerShell та же команда: `Copy-Item .env.example .env`. Случайную строку для ключа или пароля можно получить через `python -c "import secrets; print(secrets.token_urlsafe(48))"`. `SECRET_KEY` нужен Django, `DB_PASSWORD` становится паролем роли PostgreSQL внутри контейнера. Если локальный `.env` уже есть, добавь в него `API_PORT`, `GUNICORN_WORKERS` и непустой `DB_PASSWORD`; контейнерная база отдельная и локальные настройки PostgreSQL не меняет.

Собери и запусти сервисы в фоне:

```sh
docker compose up --build -d
docker compose ps
docker compose logs -f web
```

Сервис `web` дождётся готовности `db`, выполнит `python manage.py migrate --noinput`, соберёт статику `python manage.py collectstatic --noinput` и запустит gunicorn на порту `8000` внутри контейнера. Статику админки раздаёт WhiteNoise, поэтому страница `/admin/login/` открывается с оформлением. API будет доступен на хосте по `http://127.0.0.1:8000`; порт меняется переменной `API_PORT`. Зарегистрируй пользователя и войди теми же запросами из раздела [«Проверка входа»](#проверка-входа). Проверить приложение и применить миграции вручную можно командами:

```sh
docker compose exec web python manage.py check
docker compose exec web python manage.py migrate
```

Переменные Docker Compose из [.env.example](.env.example):

- `SECRET_KEY` (обязательно) — ключ Django; передаётся в окружение `web` во время запуска.
- `DB_PASSWORD` (обязательно) — пароль роли PostgreSQL; используется при первой инициализации `db` и при подключении `web`.
- `DB_NAME`, `DB_USER` — имя базы и роли, по умолчанию `abrau`.
- `API_PORT` — опубликованный порт API на хосте, по умолчанию `8000`.
- `GUNICORN_WORKERS` — число рабочих процессов gunicorn, по умолчанию `2`.
- `DEBUG`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS` — читаются из `.env` при запуске. Если `ALLOWED_HOSTS` не задан, Compose использует `localhost,127.0.0.1`.

Для контейнеров `DB_ENGINE=postgresql`, `DB_HOST=db` и `DB_PORT=5432` заданы в `compose.yaml` и переопределяют локальные значения из `.env`. В образ не попадают `.env`, `.venv`, `.git`, файлы SQLite и другие локальные данные — они перечислены в [.dockerignore](.dockerignore). Процесс приложения работает не от root.

Данные PostgreSQL хранятся в именованном томе `postgres_data`, подключённом к `/var/lib/postgresql/data`. Команды `docker compose stop` и `docker compose down` том не удаляют; повторный `docker compose up -d` сохраняет пользователей и данные. Команда `docker compose down -v` удаляет том вместе с базой. Учётные данные PostgreSQL применяются только при создании пустого тома: после первого запуска смена `DB_NAME`, `DB_USER` или `DB_PASSWORD` в `.env` не изменит существующую роль и базу.

## Работа с миграциями

- После обновления кода активируй окружение, установи зависимости из `requirements.txt` и выполни `python manage.py migrate`. Django применит только недостающие миграции.
- Автор изменения моделей запускает `python manage.py makemigrations`, проверяет миграции на PostgreSQL и коммитит их вместе с моделями. [SQL-снимок](docs/reference/schema.postgresql.sql) нужен для сверки полей и связей. Выполнять его в базе приложения не нужно.
- Для внешней PostgreSQL заранее подготовь отдельную БД и роль приложения, затем задай те же `DB_*` в окружении. На VPS для этого примера достаточно `CREATE ROLE abrau LOGIN;` без `CREATEDB`, пароль и владельца базы задай как при локальной настройке. Для TLS с проверкой сервера укажи `PGSSLMODE=verify-full`, имя хоста из сертификата в `DB_HOST` и путь к доверенному корневому сертификату в `PGSSLROOTCERT`.
- На VPS применяй `python manage.py migrate --noinput` один раз при обновлении перед запуском новой версии. Тесты запускай на своей БД.

## Настройки сервера

На сервере пропусти локальный `init_env.py`. Передай через окружение отдельный случайный `SECRET_KEY`, одинаковый для всех процессов этого экземпляра и постоянный между запусками. Без ключа Django остановится. Задай `DEBUG=False` (значение по умолчанию), `ALLOWED_HOSTS=api.example.com` и `CORS_ALLOWED_ORIGINS=https://app.example.com`, заменив примеры на свои адреса. В `ALLOWED_HOSTS` перечисляй имена хостов API без схемы и порта через запятую. При выключенной отладке доступ с других origin по умолчанию закрыт. Порядок развёртывания и обслуживания описывает задача [DEPLOY-02](docs/PROGRESS.md#контейнеризация-и-виртуальная-машина).
