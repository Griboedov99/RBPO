# RepairTrack

![CI](https://github.com/Griboedov99/RBPO/actions/workflows/ci.yml/badge.svg)

Учёт техники на ремонте — серверное API сервисного центра. Описание продукта: [PROJECT.md](../PROJECT.md).

## Что реализовано сейчас

Рабочее минимальное ядро: приём устройства, вход сотрудников, роли и контроль доступа.

| Метод | Путь | Доступ | Назначение |
| --- | --- | --- | --- |
| `GET` | `/health` | без входа | Проверка работоспособности |
| `POST` | `/auth/login` | без входа | Вход сотрудника: непрозрачная серверная сессия |
| `POST` | `/orders` | приёмщик | Приём устройства: заказ, номер квитанции, код получения |
| `GET` | `/orders/{id}` | сотрудник; инженер — только назначенный заказ | Карточка заказа с журналом статусов |
| `POST` | `/orders/{id}/assign` | руководитель | Назначение инженера |
| `POST` | `/public/status` | без входа | Статус для клиента по номеру квитанции и коду |

Пароли хранятся как Argon2id-хеши, в базе — только SHA-256 токена сессии (D-04, D-01). Отказ входа одинаков при неизвестном логине и неверном пароле. Отсутствие или недействительность токена — `401`, действие другой роли — `403`, чужой или неназначенный заказ для инженера — единый `404` (SR-01–SR-03).

Код получения генерируется случайно (128 бит), в базе хранится только его SHA-256 (D-02). Публичный статус отвечает одинаково на неверный код и несуществующую квитанцию (SR-08).

**Ещё не реализовано:** смена статусов и выдача устройства (D-02, D-03).

## Запуск

Требования: Python 3.11+.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m app.seed                 # создаёт учебные учётные записи, пароли печатаются один раз
uvicorn app.main:app --reload
```

База SQLite создаётся автоматически в файле `repairtrack.db`. Другой путь задаётся переменной `REPAIRTRACK_DATABASE_URL`. При обновлении с версии EK1 удалите локальный `repairtrack.db`: схема изменилась (сотрудники, сессии, назначение инженера).

## Проверка

```bash
curl http://127.0.0.1:8000/health
```

Ожидаемый ответ: `{"status":"ok"}`.

Вход сотрудника (пароль из вывода `python -m app.seed`):

```bash
curl -s -X POST http://127.0.0.1:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"reception","password":"<пароль>"}'
```

Полученный `token` передаётся в заголовке `Authorization: Bearer <token>`.

Интерактивная документация API: <http://127.0.0.1:8000/docs>.

## Тесты

```bash
pytest
```

Ожидаемый результат: все тесты проходят (`10 passed`).

## CI

GitHub Actions (`.github/workflows/ci.yml`) на каждый push в `main` и pull request устанавливает зависимости, компилирует `app`, запускает `pytest -q`, затем собирает образ и проверяет `/health` в контейнере.

## Контейнер и стенд

Из каталога `repairtrack/`:

```bash
docker compose up --build
```

Стенд доступен на <http://127.0.0.1:8000>. Учебные учётные записи создаются при старте, пароли печатаются один раз: `docker compose logs api`. База хранится в томе `repairtrack-data`, `docker compose down -v` сбрасывает стенд вместе с данными.

Без Compose:

```bash
docker build -t repairtrack:local .
docker run --rm -p 8000:8000 -v repairtrack-data:/data repairtrack:local
```

Контейнер работает от непривилегированного пользователя, база — в `/data`.

## Проверки безопасности

Статический анализ и поиск секретов для версии `183dd10`. Из каталога `repairtrack/`:

```bash
bandit -r app tests -f json -o ../artifacts/s09/bandit.json
semgrep --config p/python . --json -o ../artifacts/s09/semgrep-all.json
```

Из корня репозитория:

```bash
gitleaks dir . --redact --report-format json --report-path artifacts/s09/gitleaks-files.json
gitleaks detect --source . --log-opts="--all" --redact --report-format json --report-path artifacts/s09/gitleaks-history.json
```

Инструменты: bandit 1.9.4, semgrep 1.189.0 (`p/python`), gitleaks 8.30.1. По коду приложения находок нет; сигналы только в тестах (`B101`, `B105`) разобраны в реестре: [findings-repairtrack.md](../findings-repairtrack.md). Сырые отчёты — [artifacts/s09/](../artifacts/s09/), цепочки — [evidence-repairtrack.md](../evidence-repairtrack.md) (`AVC-02`, `AVC-03`).
