# Демонстрация и подготовка к защите

## Запуск и основной сценарий

1. Выполни [настройку Compose](../README.md#запуск-через-docker-compose). Для репетиции используй отдельное имя проекта `hotel-defense`, чтобы вести демонстрацию в своём томе PostgreSQL.
2. Запусти `docker compose -p hotel-defense up --build --wait` и проверь `docker compose -p hotel-defense ps -a`. PostgreSQL и Flask должны перейти в состояние `healthy`, сервис инициализации должен завершиться с кодом 0.
3. Открой `http://localhost:5000` или порт, указанный в `.env`. В разделе **Поиск номера** выбери город и период на две ночи. Оформи бронь на найденный номер и запомни её номер.
4. В карточке брони намеренно укажи меньшую сумму и дату заезда внутри выбранного периода. Приложение покажет ошибку, бронь останется подтверждённой. Затем введи точную сумму из карточки, оформи заселение и укажи время выезда позже заезда.
5. Открой отчёты **История гостя** и **Рейтинг по выручке**. Для рейтинга нажми **Обновить сводку выручки** и выбери месяц оплаты.
6. Выполни `docker compose -p hotel-defense down` и `docker compose -p hotel-defense up --wait`. Открой созданную бронь по её номеру и покажи сохранённую оплату.

Если основной проект уже занимает порт 5000, перед запуском репетиции задай другой `HOTEL_HTTP_PORT` в отдельном файле окружения и передавай его во все команды через `docker compose --env-file путь_к_файлу -p hotel-defense`.

## Конфликт двух бронирований

Открой два независимых сеанса PostgreSQL одной и той же командой.

```sh
docker compose -p hotel-defense exec db psql -X -U postgres -d hotel_course
```

В сеансе A подготовь два черновика для одного номера на период сразу после остальных броней этого номера. Команда `\echo` напечатает идентификатор второго черновика и идентификатор гостя для сеанса B.

```sql
SELECT min(room_id) AS room FROM hotel_booking.rooms \gset
SELECT min(guest_id) AS guest FROM hotel_booking.guests \gset
SELECT greatest(CURRENT_DATE, max(check_out_date)) + 1 AS start_date,
       greatest(CURRENT_DATE, max(check_out_date)) + 3 AS end_date
FROM hotel_booking.bookings WHERE room_id = :room \gset

SELECT hotel_booking.save_draft(
    NULL, :room, :'start_date'::date, :'end_date'::date, ARRAY[:guest], 'Защита — сеанс A'
) AS draft_a \gset
SELECT hotel_booking.save_draft(
    NULL, :room, :'start_date'::date, :'end_date'::date, ARRAY[:guest], 'Защита — сеанс B'
) AS draft_b \gset
\echo Сеанс B, бронь :draft_b и гость :guest

BEGIN;
SELECT hotel_booking.confirm_booking(:draft_a, ARRAY[:guest]);
```

Оставь транзакцию A открытой. В сеансе B замени числа в первых двух строках значениями из `\echo`.

```sql
\set draft_b 802
\set guest 1
BEGIN;
SELECT hotel_booking.confirm_booking(:draft_b, ARRAY[:guest]);
```

Сеанс B ждёт. В сеансе A выполни `COMMIT;`. Сеанс B получит конфликт `bookings_no_room_overlap`. Команда `\errverbose` показывает SQLSTATE `23P01`. В сеансе B выполни `ROLLBACK;`, а в сеансе A проверь состояние обоих черновиков.

```sql
SELECT booking_id, status FROM hotel_booking.bookings
WHERE booking_id IN (:draft_a, :draft_b) ORDER BY booking_id;
```

Ожидаемый результат — бронь A подтверждена, бронь B осталась черновиком. Для демонстрации второго исхода подготовь новую пару черновиков и выполни `ROLLBACK;` в сеансе A. Тогда сеанс B сможет завершиться командой `COMMIT;`. Оба исхода проверяются автотестами.

## Распределение материала

| Участник | Зона ответственности | Что показывает |
|---|---|---|
| Георгий | Схема, ER-диаграмма, нормализация, миграция и данные | [Модель](data-model.md), добавление поля к существующей брони, пакетный импорт CSV |
| Дима | Бизнес-операции PostgreSQL, триггеры, аудит и транзакции | Два сеанса из примера выше, откат при неверной сумме и записи аудита |
| Лия | Интерфейс Flask, роль приложения, отчёты и запуск через Compose | Холодный запуск, действия сотрудника в браузере и чтение [результатов замеров](report-performance.md) |

Таблица фиксирует зоны ответственности для репетиции. В индивидуальной записке каждый участник перечисляет свои фактические изменения и проверки. На защите каждому нужно уметь объяснить общую схему, правила целостности и путь запроса от формы до PostgreSQL.
