# Бронирование номеров в отелях

Курсовой проект по базам данных. Система предназначена для сотрудника отеля. Он ищет свободный номер, оформляет бронь со списком гостей, фиксирует оплату при заселении и закрывает проживание при выезде.

## Модель данных

- [ER-диаграмма в PNG](docs/er-diagram.png)
- [Модель данных, функциональные зависимости и правила целостности](docs/data-model.md)

## Материалы для сдачи

| Материал | Где находится |
|---|---|
| Исходный код и шаблоны | [hotel_app](hotel_app) |
| SQL-схема, миграции и генераторы данных | [db](db) |
| Восемь отчётов и сравнительные замеры | [Запросы](docs/reports.md), [производительность](docs/report-performance.md) |
| Автоматические проверки | [tests](tests) |
| Сценарий показа и зоны ответственности | [Демонстрация и подготовка к защите](docs/defense.md) |

## Запуск через Docker Compose

В PowerShell открой папку проекта. При первом запуске создай локальный файл окружения.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Заполни в `.env` три независимых значения. `HOTEL_DB_ADMIN_PASSWORD` задаёт пароль PostgreSQL для инициализации, `HOTEL_DB_APP_PASSWORD` — пароль пользователя приложения, а `HOTEL_SECRET_KEY` — ключ подписи сессий Flask. Файл `.env` исключён из Git и контекста сборки. `HOTEL_HTTP_PORT` можно поменять, если порт 5000 занят.

Если Docker Engine установлен в Ubuntu в WSL, перейди из PowerShell в ту же папку внутри WSL командой `wsl --cd (Get-Location).Path`. Команды Docker выполняй в открывшемся терминале Ubuntu. В PowerShell команды Docker работают при наличии Docker CLI для Windows.

```powershell
docker compose config --quiet
docker compose up --build --wait
docker compose ps -a
```

Открой `http://localhost:5000`. Для проверки из Ubuntu используй `curl --fail http://127.0.0.1:5000/health`, а из PowerShell — `Invoke-RestMethod http://127.0.0.1:5000/health`. Успешный ответ содержит `{"status":"ok"}`. PostgreSQL принимает подключения внутри сети Compose, а порт приложения открыт на локальном компьютере.

Сервис `db-init` ждёт готовности PostgreSQL, применяет миграции 001–006, настраивает пользователя `hotel_local`, заполняет пустую базу 800 бронями и пересчитывает сводку выручки. После его успешного завершения запускается Flask. Состояние `Exited (0)` для `db-init` означает, что одноразовая инициализация завершилась успешно. Административный пароль задаётся при создании тома, поэтому для следующих запусков используй тот же `.env`.

### Проверка перед защитой

1. Выполни первый запуск с отдельным именем проекта, например `docker compose -p hotel-defense up --build --wait`. Compose создаст том для этого запуска. Убедись, что стартовая страница открывается и видны демонстрационные брони.
2. Найди свободный номер и создай бронь на две ночи. Запиши её номер. В карточке укажи время заселения в пределах дат брони, сохрани оплату, затем укажи время выезда позже заселения. В карточке должен появиться статус **«Завершена»**.
3. Выполни `docker compose -p hotel-defense down`, затем `docker compose -p hotel-defense up --wait` и открой ту же бронь по её номеру. Бронь и оплата должны сохраниться благодаря тому PostgreSQL.

## Как создать демонстрационную базу в Windows

Открой PowerShell в папке проекта. Ключ `-W` запрашивает в терминале пароль пользователя `postgres`, заданный при установке PostgreSQL.

```powershell
$pgBin = Join-Path $env:ProgramFiles 'PostgreSQL\17\bin'
& (Join-Path $pgBin 'createdb.exe') -h 127.0.0.1 -p 5432 -U postgres -W hotel_course
foreach ($file in '001_schema.sql', '002_operations.sql', '003_booking_requests.sql', '004_report_views.sql', 'seed_demo.sql', 'refresh_monthly_revenue.sql') {
    & (Join-Path $pgBin 'psql.exe') -X -h 127.0.0.1 -p 5432 -U postgres -W -d hotel_course -v ON_ERROR_STOP=1 -f ".\db\$file"
    if ($LASTEXITCODE -ne 0) { break }
}
```

Миграция 001 создаёт восемь предметных таблиц и расширение `btree_gist`. Миграция 002 добавляет функции, триггеры и аудит. Миграция 003 добавляет поле `special_requests` к существующим броням, а 004 создаёт представления для отчётов. Для существующей базы начни с первой ещё не применённой миграции. Генератор демонстрационных данных запускай на пустых предметных таблицах.

Демонстрационное заполнение создаёт 800 броней с позициями гостей, оплатами и проживанием. Для замеров создай отдельную базу, например `hotel_benchmark`, примени миграции 001–004 и запусти `db/seed_benchmark.sql` вместо `db/seed_demo.sql`. По умолчанию он создаёт 100 000 броней. Параметр `psql -v booking_count=200000` меняет размер набора. Оба генератора используют дату отсчёта `2026-12-01`, которую можно изменить параметром `-v seed_date=2026-12-05`.

## Отчёты и индексы

[Параметры всех восьми запросов](docs/reports.md) и [результаты замеров](docs/report-performance.md) собраны отдельно. Для рабочей базы примени индексы после загрузки данных.

```powershell
& (Join-Path $pgBin 'psql.exe') -X -1 -h 127.0.0.1 -p 5432 -U postgres -W -d hotel_course -v ON_ERROR_STOP=1 -f .\db\005_report_indexes.sql
```

Для консольного отчёта укажи параметры подключения через `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE` и `PGPASSWORD` или локальный файл паролей PostgreSQL.

```powershell
.\.venv\Scripts\python.exe -m scripts.run_report 01_available_rooms city=Москва guests=2 check_in=2026-12-06 check_out=2026-12-08
```

После добавления оплат обнови сводку выручки командой `REFRESH MATERIALIZED VIEW hotel_booking.mv_monthly_revenue` или выполни [скрипт обновления](db/refresh_monthly_revenue.sql).

## Запуск приложения Flask

Примени миграцию 006 из PowerShell. Продолжай работу под учётной записью `postgres` только для настройки базы и пользователей.

```powershell
& (Join-Path $pgBin 'psql.exe') -X -h 127.0.0.1 -p 5432 -U postgres -W -d hotel_course -v ON_ERROR_STOP=1 -f .\db\006_app_permissions.sql
& (Join-Path $pgBin 'psql.exe') -X -h 127.0.0.1 -p 5432 -U postgres -W -d hotel_course
```

В открывшемся `psql` один раз создай пользователя приложения. Команда `\password` запрашивает пароль отдельно от SQL.

```sql
CREATE ROLE hotel_local LOGIN IN ROLE hotel_staff;
\password hotel_local
\q
```

Установи зависимости в виртуальном окружении при первом запуске на новом компьютере. В PowerShell укажи параметры подключения и введи пароль `hotel_local` в окне запроса учётных данных.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGDATABASE = 'hotel_course'
$env:PGUSER = 'hotel_local'
$databaseCredential = Get-Credential -UserName $env:PGUSER -Message 'Пароль пользователя PostgreSQL для приложения'
$env:PGPASSWORD = $databaseCredential.GetNetworkCredential().Password
try {
    .\.venv\Scripts\python.exe -m flask --app hotel_app run
} finally {
    Remove-Item Env:\PGPASSWORD
}
```

Открой `http://127.0.0.1:5000`. Экран **«Поиск номера»** ведёт к созданию брони. В карточке подтверждённой брони есть форма заселения и оплаты, затем появляется форма выезда. В **«Справочниках»** доступны отели, категории, номера и гости. В отчёте выручки кнопка **«Обновить сводку выручки»** пересчитывает материализованное представление.

Роль `hotel_staff` читает данные отчётов и меняет основные справочники. Подтверждение, отмена и оплата идут через функции базы. Отель и категория существующего номера, а также вместимость существующей категории задаются при создании. Это сохраняет принадлежность исторических броней и правила вместимости. Пароль передаётся через окружение. Для постоянного ключа Flask можно задать `HOTEL_SECRET_KEY` через окружение.

## Операции и проверка

| Операция | Функция | Результат |
|---|---|---|
| Подтверждение черновика | `hotel_booking.confirm_booking(booking_id, guest_ids)` | Записывает гостей, фиксирует текущий тариф и подтверждает бронь одной транзакцией |
| Заселение | `hotel_booking.check_in_booking(booking_id, amount, checked_in_at)` | Создаёт проживание и оплату, затем обновляет статус брони |
| Выезд | `hotel_booking.check_out_booking(booking_id, checked_out_at)` | Записывает время выезда и завершает бронь |
| Отмена | `hotel_booking.cancel_booking(booking_id)` | Освобождает даты черновика или подтверждённой брони |

Код `23P01` означает пересечение броней одного номера. При конфликте двух подключений вторая транзакция ждёт. После фиксации первой вторая получает `23P01`, а при откате первой вторая может подтвердить свою бронь. Автотесты проверяют оба исхода, откат заселения при неверной сумме, сохранение данных при миграции и результаты восьми отчётов на контрольных данных.

Для тестов укажи параметры подключения к PostgreSQL в стандартных переменных `PGHOST`, `PGPORT`, `PGUSER` и `PGPASSWORD` или через локальный файл паролей PostgreSQL. Используй тестовую административную учётную запись с правом создавать базы и роли. Тесты создают и удаляют собственную базу и тестового пользователя со случайными именами.

```powershell
python -m venv .venv    # На новом компьютере
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:HOTEL_TEST_DSN = 'dbname=postgres'
.\.venv\Scripts\python.exe -m pytest -q
```

## Пакетный импорт номеров

Используй [пример CSV](db/samples/rooms.csv) в демонстрационной базе. Для своих данных замени идентификаторы отеля и категории на существующие в базе, сохрани порядок полей и кодировку UTF-8.

Для импорта укажи `PGDATABASE=hotel_course` в параметрах подключения и запусти команду. Если хотя бы одна строка ошибочна, импорт отменяет всю партию.

```powershell
$env:PGDATABASE = 'hotel_course'
.\.venv\Scripts\python.exe .\scripts\import_rooms.py .\db\samples\rooms.csv
```
