# API для фронтенда

Через API можно войти в систему, получить [справочники, партии и акты передачи](#справочники-партии-и-акты-передачи), пройти [переработку винограда и брожение](#карта-переработки-и-брожение-p1-01), оформить [лабораторный протокол](#лабораторный-контроль-партии), [решение ОТК](#удержание-и-выпуск-партии), [приёмку с размещением](#приёмка-и-размещение-партии) и [контроль хранения с движением партии](#контроль-хранения-перемещение-и-выдача-партии). [Контракты П1–П5](README.md#где-искать-информацию) описывают операции отдельных процессов.

## Аутентификация

API принимает JSON. Для защищённых запросов передавай `Authorization: Bearer <access>`. Пара токенов содержит `access` для запросов и `refresh` для обновления. Имена полей ниже взяты из текущего кода.

| Метод и путь | Тело запроса | Успешный ответ |
| --- | --- | --- |
| `POST /api/auth/register/` | `username`, `password`, необязательный `email` | `201`, объект с `user` и `tokens` |
| `POST /api/auth/login/` | `username`, `password` | `200`, пара токенов |
| `POST /api/auth/token/refresh/` | `refresh` | `200`, новая пара токенов. Сохрани оба значения |
| `POST /api/auth/token/verify/` | `token` | `200` при действительном токене |
| `GET /api/auth/me/` | — | `200`, профиль текущего пользователя |
| `POST /api/auth/logout/` | `refresh` | `204`, refresh-токен отозван. Клиент удаляет сохранённые токены |

Для регистрации без почты достаточно `{"username":"alice","password":"Local-Example-9!xyz"}`. Поле `email` можно пропустить или передать пустой строкой. Для заполненного адреса регистрация проверяет уникальность без учёта регистра. Проверка выполняется в приложении, одновременные запросы могут пройти её до сохранения. Вход выполняется по `username`. Пробелы по краям пароля значимы и при регистрации, и при входе.

Маршруты профиля и выхода требуют access-токен. При `DEBUG=True` CORS по умолчанию разрешает фронтенд с `localhost` и `127.0.0.1` на портах 3000 и 5173. Другие адреса задаются через `CORS_ALLOWED_ORIGINS`. См. [маршруты аутентификации](../accounts/urls.py) и [настройки Django](../config/settings.py).

## Доступ к бизнес-API

Регистрация не выдаёт бизнес-прав. Для каждого метода нового представления DRF укажи право Django в `required_permissions`, например `{'GET': 'core.view_batch', 'POST': 'core.add_batch'}` для списка и создания партий. [Общая проверка](../accounts/permissions.py) требует входа и соответствующего права. Для `HEAD` используется право `GET`. Если для метода право не указано, доступ закрыт и при локальной отладке.

Назначь пользователю [группу Django](roles.md) или отдельное право модели через админку. Без токена получаем `401`, без права — `403`, с правом — ожидаемый результат. Для разных бизнес-действий с одним HTTP-методом используй отдельные представления или проверку по действию.

## Ошибки API

Клиент читает HTTP-статус и стабильный `code`, показывает `message` пользователю и привязывает элементы массива `details` к полям формы. Поле может иметь несколько ошибок. Вложенное поле записываем как `items[0].quantity`. Для общей ошибки возвращаем пустой массив. Запрашивай JSON через `Accept: application/json`.

Например, при `POST /api/auth/login/` с телом `{"username":"alice"}` сервер вернёт HTTP `400`.

```json
{
  "code": "VALIDATION_ERROR",
  "message": "Проверьте заполнение полей.",
  "details": [
    {"field": "password", "message": "Обязательное поле."}
  ]
}
```

Для будущей операции выдачи удержанной партии ответ будет иметь статус `409`.

```json
{
  "code": "BATCH_ON_HOLD",
  "message": "Выдача партии запрещена до снятия удержания.",
  "details": []
}
```

| HTTP | Код | Когда возвращаем |
| --- | --- | --- |
| 400 | `BAD_REQUEST`, `VALIDATION_ERROR` | Невозможно разобрать запрос либо не прошла проверка полей |
| 401 | `NOT_AUTHENTICATED`, `AUTHENTICATION_FAILED`, `INVALID_TOKEN` | Нужен вход, неверные учётные данные либо токен недействителен, просрочен или отозван |
| 403 | `PERMISSION_DENIED` | Нет права на действие |
| 404 | `NOT_FOUND` | Нет объекта или маршрута |
| 405 | `METHOD_NOT_ALLOWED` | Метод недоступен. Допустимые методы перечислены в `Allow` |
| 409 | `CONFLICT`, `DUPLICATE_KEY` или код бизнес-правила | Дубликат, недопустимый переход, нехватка остатка или другая блокировка текущим состоянием |
| 429 | `THROTTLED` | Превышен лимит запросов. Учитывай `Retry-After`, если он задан |
| 500 | `INTERNAL_ERROR` | Внутренняя ошибка без технических подробностей |
| 503 | `SERVICE_UNAVAILABLE` | Сервис или необходимая интеграция временно недоступны |

Ошибки форматов HTTP сохраняют `406 NOT_ACCEPTABLE` и `415 UNSUPPORTED_MEDIA_TYPE`. Успешные операции возвращают `200` с результатом, `201` при создании и `204` без тела. Для фоновых операций предусмотрен `202`, для неизменённого кэша — `304`.

**Изменения для клиента.** Ошибки авторизации теперь используют ту же структуру вместо `detail` или словаря полей. Занятые username и email при регистрации дают `409 DUPLICATE_KEY`. При выходе отсутствие `refresh` даёт `400`, недействительный токен — `401`. В контрактах убрали `422`, ошибки полей отнесли к `400`, конфликты с сохранёнными данными — к `409`. Временная недоступность 1С в П4 даёт `503`.

В Django ошибки полей передавай через `serializers.ValidationError`, конфликты состояния — через `BusinessError(code="BATCH_ON_HOLD", message="Выдача партии запрещена до снятия удержания.")` из [общего обработчика](../config/api_errors.py). Не включай в ответы значения паролей, токенов и текст системных исключений.

## Идентификаторы

Для новых бизнес-моделей используем стандартный `BigAutoField` Django 6.1. В [PostgreSQL](reference/schema.postgresql.sql) первичный ключ — `bigint GENERATED BY DEFAULT AS IDENTITY`, ссылки — `bigint`. В OpenAPI это `integer` с `format: int64`, в JSON — положительное число. Пример ссылки — `{"equipment_id":42}`. Номер партии `batch_no` и инвентарный номер `inventory_no` остаются строками для поиска. Для ID выше `Number.MAX_SAFE_INTEGER` клиенту потребуется разбор JSON без потери точности.

В П2 UUID оборудования и работ заменены числами. В П3 запись `INT UNSIGNED` заменена на `int64`. Для технического `event_id` события П2 и заголовков `X-Request-ID` и `Idempotency-Key` используем UUID там, где они предусмотрены контрактом. Повторная отправка с тем же ключом и содержимым не создаёт вторую запись, с другим содержимым даёт `409`.

## Карта переработки и брожение (P1-01)

Все пути указаны относительно `/api/v1/`. Для чтения и записи назначай дополнительные группы [П1](roles.md#переработка-и-брожение-п1). Для каждого POST нужен активный сотрудник и `Idempotency-Key` в формате UUID. Повтор того же пользователя, пути и тела в течение 24 часов возвращает исходную запись; другой запрос с тем же ключом даёт `409 IDEMPOTENCY_CONFLICT`.

| Метод и путь | Право | Результат |
| --- | --- | --- |
| `GET accepted-batches/` | `production.view_processingcard` | `200`, принятые партии винограда, номенклатура и лабораторные протоколы |
| `GET tech-cards/?item_id=1` | `production.view_techcard` | `200`, техкарты с действующими нормативными документами для номенклатуры и общие техкарты |
| `GET tech-cards/{id}/` | `production.view_techcard` | `200`, техкарта, нормы материалов и нормативный документ |
| `GET operators/` | `production.add_processingcard` | `200`, активные сотрудники с действующей учётной записью |
| `GET materials/?item_id=1` | `production.view_processingcard` | `200`, доступные партии материалов и вычисленный остаток |
| `GET processing-cards/?status=prepared&grape_batch_id=1` | `production.view_processingcard` | `200`, список карт с необязательными фильтрами |
| `POST processing-cards/` | `production.add_processingcard` | `201`, карта переработки, исходная партия, техкарта и ёмкость |
| `GET processing-cards/{id}/` | `production.view_processingcard` | `200`, карточка переработки и связанные справочные записи |
| `GET equipment/{id}/readiness/` | `production.view_processingcard` | `200`, оборудование, последняя санитарная запись, работы ТОиР, `ready` и причины |
| `POST processing-cards/{id}/crushing/` | `production.register_crushing` | `201`, операция дробления, партия мезги, связь с виноградом и карта |
| `GET processing-cards/{id}/fermentation/context/` | `production.view_processingcard` | `200`, мезга, дробление, техкарта и план контроля |
| `GET processing-cards/{id}/fermentation/control-plan/` | `production.view_processingcard` | `200`, нормативы контрольных точек процесса `1.3` |
| `POST processing-cards/{id}/fermentation/` | `production.start_fermentation` | `201`, операция брожения, партия мезги и начальный расход материалов |
| `POST processing-cards/{id}/fermentation/materials/` | `production.add_materialusage` | `201`, дополнительный расход по техкарте и доступной партии материала |
| `GET processing-cards/{id}/fermentation/nonconformities/` | `production.view_processingcard` | `200`, сигналы П3 по партии мезги |
| `POST processing-cards/{id}/fermentation/measurements/` | `production.register_fermentationmeasurement` | `201`, замер и созданные при отклонении сигналы П3 |
| `GET processing-cards/{id}/fermentation/journal/` | `production.view_processingcard` | `200`, операция, материалы, замеры, пробы, протоколы и несоответствия |
| `POST processing-cards/{id}/fermentation/finish/` | `production.finish_fermentation` | `200`, завершённая операция, партия мезги и карта |

Создай карту переработки. `technologist_id` сервер определяет по текущему сотруднику; оператор должен быть активным сотрудником с учётной записью. Исходная партия должна иметь статус `accepted`, техкарта — соответствовать её номенклатуре, документ техкарты должен быть `active`, ёмкость — типа `tank`. Для одной исходной партии создаётся одна карта. Журнал по партии находится через `GET processing-cards/?grape_batch_id={batch_id}`, после чего вызывается маршрут журнала по ID карты.

```json
{"grape_batch_id":1,"tech_card_id":2,"tank_id":3,"operator_id":4}
```

Запиши дробление. Операцию выполняет назначенный оператор; оборудование должно быть типа `crusher`. Перед дроблением сервер проверяет готовность и дробилки, и ёмкости по общему расчёту П2/П3. Время не может быть будущим или предшествовать созданию карты.

```json
{"equipment_id":5,"started_at":"2026-12-25T10:00:00Z","finished_at":"2026-12-25T10:30:00Z","mash_item_id":6,"mash_quantity":"995.000"}
```

Сервер создаёт партию мезги со статусом `mash`, `process_operation` и `batch_link` от винограда. В `batch_link.quantity` хранится масса исходного винограда, фактическое количество мезги — в новой партии. Исходная партия получает статус `processed`.

Запусти брожение и укажи фактический расход. Каждая позиция должна ссылаться на материал техкарты и партию той же номенклатуры. Суммарный расход не превышает суммарную норму техкарты на тонну винограда и доступный остаток партии.

```json
{"mash_batch_id":7,"started_at":"2026-12-25T10:35:00Z","materials":[{"item_id":8,"material_batch_id":9,"quantity":"1.500"}]}
```

Дополнительный расход во время брожения регистрируется отдельно тем же составом полей `item_id`, `material_batch_id`, `quantity`; суммарная норма техкарты и остаток партии пересчитываются с учётом уже записанного расхода. Например: `{"item_id":8,"material_batch_id":9,"quantity":"0.500"}`.

Для замера выбери показатель и точку контроля с `process_code="1.3"`. Сервер связывает замер с партией мезги и ёмкостью, выбирает ровно одну норму по номенклатуре мезги, точке и показателю. Без однозначной числовой нормы `is_compliant=null`. Отрицательный результат автоматически создаёт сигнал П3 с `source="production"`.

```json
{"indicator_id":1,"control_point_id":2,"measured_at":"2026-12-25T12:00:00Z","value_num":"1.2500"}
```

Завершение возможно после хотя бы одного контрольного замера; время завершения не раньше запуска и последнего замера. Статус карты и партии мезги становится `fermented`. Само завершение не разрешает прессование. Для проб и протоколов используй общие [лабораторные маршруты П3](#лабораторный-контроль-партии) с `batch_id` мезги; журнал П1 показывает эти записи. Разрешение технолога, прессование и передача выжимки относятся к P1-02.

## Плановые работы (П2-02)

Все пути указаны относительно `/api/v1/`. Для записи нужна активная карточка сотрудника и дополнительная группа П2 из [матрицы ролей](roles.md#дополнительные-права-тоир-п2). Каждый `POST` требует `Idempotency-Key` с UUID; повтор в течение 24 часов с тем же пользователем и содержимым возвращает исходную запись, а другое содержимое с тем же ключом даёт `409 IDEMPOTENCY_CONFLICT`.

| Метод и путь | Право | Результат |
| --- | --- | --- |
| `GET maintenance-norms/?equipment_id=1` | `maintenance.view_maintenancenorm` | `200`, нормы ТОиР. Без фильтра возвращаются все нормы |
| `POST maintenance-norms/` | `maintenance.add_maintenancenorm` | `201`, созданная норма с оборудованием, видом работ, периодичностью и/или трудоёмкостью/простоем, необязательным нормативным документом |
| `GET pm-schedules/` | `maintenance.view_pmschedule` | `200`, графики ППР; необязательный фильтр `status=draft\|approved` |
| `POST pm-schedules/` | `maintenance.add_pmschedule` | `201`, черновик графика; сервер назначает плановика |
| `GET pm-schedules/{id}/` | `maintenance.view_pmschedule` | `200`, карточка графика |
| `GET pm-schedules/{id}/items/` | `maintenance.view_pmscheduleitem` | `200`, позиции графика в плановом порядке |
| `POST pm-schedules/{id}/items/` | `maintenance.add_pmscheduleitem` | `201`, плановая позиция черновика |
| `POST pm-schedules/{id}/approve/` | `maintenance.approve_pmschedule` | `200`, утверждённый график с автором и датой утверждения |

В запросах `GET maintenance-norms/` и `GET downtime/` передавай `equipment_id` как положительное целое `int64` или опускай параметр. Пустое или некорректное значение даёт `400 VALIDATION_ERROR` по полю `equipment_id`.

В примере норма калибровки относится к оборудованию с `is_measuring=true`.

```json
{"equipment_id":1,"work_type":"calibration","interval_days":365,"labor_hours":"1.50","doc_id":2}
```

Пример создания графика и позиции:

```json
{"period_start":"2026-12-01","period_end":"2026-12-31","version":1}
```

```json
{"equipment_id":1,"norm_id":1,"planned_date":"2026-12-20","planned_labor_hours":"1.50","window_agreed":true}
```

График создаётся в статусе `draft`; плановик может добавлять позиции только в черновик. Норма должна относиться к тому же оборудованию, что и позиция, а плановая дата — попадать в период графика. Если плановая трудоёмкость позиции не передана, используется значение из нормы. Для утверждения нужен хотя бы один элемент, и у каждой позиции должно быть `window_agreed=true`. Утверждение фиксирует главного механика и дату, переводит график в `approved`. После этого позиции доступны для назначения через `POST maintenance-works/` с `schedule_item_id`; существующие правила П2-01 проверяют вид работ, оборудование, дату и статус позиции. После приёмки связанная позиция получает статус `done`.

## Ремонт, калибровка и простои (П2-01)

Все пути указаны относительно `/api/v1/`. Для записи нужна активная карточка сотрудника и дополнительная группа П2 из [матрицы ролей](roles.md#дополнительные-права-тоир-п2). Каждый `POST` требует `Idempotency-Key` с UUID. В течение 24 часов повтор того же пользователя, метода, пути и тела возвращает исходную запись; повтор ключа с другим методом, адресом или содержимым даёт `409 IDEMPOTENCY_CONFLICT`. Для `PATCH` ключ не требуется.

| Метод и путь | Право | Результат |
| --- | --- | --- |
| `POST repair-requests/` | `maintenance.add_repairrequest` | `201`, зарегистрированная заявка; сервер задаёт номер, время и автора |
| `POST maintenance-works/` | `maintenance.add_maintenancework` | `201`, назначенная работа по заявке или позиции утверждённого графика |
| `GET maintenance-works/{id}/` | `maintenance.view_maintenancework` | `200`, карточка работы |
| `POST maintenance-works/{id}/complete/` | `maintenance.complete_maintenancework` | `200`, работа со статусом `completed`; только назначенный исполнитель |
| `POST maintenance-works/{id}/calibration-reports/` | `maintenance.add_calibrationreport` | `201`, протокол калибровки для назначенной работы |
| `POST maintenance-works/{id}/acceptance/` | `maintenance.accept_maintenancework` | `200`, работа принята (`accepted`) или возвращена (`returned`) |
| `GET downtime/?equipment_id=1` | `maintenance.view_downtime` | `200`, журнал простоев; фильтр по оборудованию необязателен |
| `POST downtime/` | `maintenance.add_downtime` | `201`, зарегистрированный простой; `finished_at` можно не передавать |
| `PATCH downtime/{id}/` | `maintenance.change_downtime` | `200`, закрытый простой с рассчитанной длительностью в полных минутах |
| `GET equipment/{id}/maintenance-history/` | `maintenance.view_maintenancework` и `maintenance.view_downtime` | `200`, история работ, простоев и текущая готовность оборудования |

Заявка проходит `registered → assigned → closed`. Работа проходит `assigned → completed → accepted`; при возврате — `completed → returned → completed`. Причина возврата обязательна и сохраняется в `AuditLog`. Для первого сценария одна заявка связывается с одной работой. Исполнитель должен быть активным сотрудником с действующей учётной записью. Работа по заявке имеет тип `repair`; работа по позиции графика должна соответствовать типу норматива, а позиция должна относиться к утверждённому графику, иметь статус `planned` и находиться внутри периода графика. Позиция становится `done` после приёмки.

При создании нормы и назначении работы типа `calibration` сервер проверяет `equipment.is_measuring`. Для неизмерительного оборудования вернётся `409 INVALID_STATE`. Работа типа `calibration` требует протокол до завершения. Протокол должен относиться к измерительному оборудованию и назначенному исполнителю; дата калибровки должна попадать в период выполнения работы. Для приёмки требуется последний протокол со значением `pass`. Следующая дата калибровки может быть передана явно; если она не указана, готовность рассчитывается по `equipment.calibration_interval_m`.

Связанные заявка, работа и оборудование должны совпадать. На одном оборудовании допускается только один незакрытый простой. Для закрытого простоя длительность вычисляется сервером, отдельное поле в БД не добавляется. В истории готовность блокируют незакрытая заявка, незавершённая работа, открытый простой, просроченная или неуспешная калибровка, обязательная незавершённая санитарная проверка и состояние оборудования, отличное от `in_operation` или `в работе`. Санитарная проверка после принятого ремонта требуется, если для оборудования или его подразделения задан план; П2 читает последнюю связанную с этой работой запись П3 и не подменяет её результат.

При приёмке работы событие `maintenance.work_accepted` с UUID `event_id`, `schema_version=1`, ID работы и оборудования, номером работы и временем завершения сохраняется в общей таблице `AuditLog` в той же транзакции. Это внутренняя запись события для стыка с П3; отдельный внешний интеграционный endpoint в этой реализации не создаётся.

## Санитарная готовность оборудования (P3-03)

Все маршруты используют общий JWT и проверку бизнес-прав. Графики доступны только для чтения; их создание и утверждение выполняются через админку. Записи санитарной обработки доступны по оборудованию или участку, новая обработка всегда создаёт отдельную запись истории.

| Метод и путь | Право | Результат |
| --- | --- | --- |
| `GET /api/v1/sanitation-plans/?equipment_id=1` | `quality.view_sanitationplan` | Графики оборудования и его участка |
| `GET /api/v1/sanitations/?equipment_id=1` | `quality.view_sanitation` | История санитарных обработок оборудования |
| `GET /api/v1/sanitations/?department_id=1` | `quality.view_sanitation` | История обработок участка |
| `POST /api/v1/sanitations/` | `quality.add_sanitation` | `201`, новая запись обработки; обязателен `Idempotency-Key` |
| `PATCH /api/v1/sanitations/{id}/check/` | `quality.change_sanitation` | `200`, проверка с серверным автором и результатом |

Для `POST` передай `plan_id` (если обработка по утверждённому графику) и/или `equipment_id` либо `department_id`, `performed_at`; при необходимости — `maintenance_work_id`, `detergent`, `concentration`, `temperature`, `duration_min`. Исполнитель определяется по активной карточке сотрудника текущего пользователя. При обработке после ремонта укажи принятую работу типа `repair`, относящуюся к тому же оборудованию; время обработки не может быть раньше окончания ремонта. Сервер выставляет `ready_status=запрещено` до проверки и создаёт связанный простой либо присоединяет запись к уже открытому простою оборудования.

Проверка принимает `check_result=удовлетворительно` или `неудовлетворительно`. Сервер сам записывает проверяющего и меняет готовность на `допущено` или `запрещено`. Отрицательная и незавершённая проверки блокируют оборудование. Для повторной обработки создай новую запись через `POST /sanitations/`, передав `previous_sanitation_id` предыдущей отрицательной проверки; прежняя запись остаётся в истории. Положительная проверка снимает только санитарное ограничение. Открытый ремонт, простой, незавершённая работа, просроченная/неуспешная калибровка и другие запреты П2 продолжают действовать.

## Справочники, партии и акты передачи

Передай `Authorization: Bearer <access>`. Успешный `GET` возвращает `200` и массив объектов, для отдельной партии — один объект. Десятичные значения приходят строками, время — в UTC. Примеры ID условные.

| Метод и путь | Право | Поля ответа |
| --- | --- | --- |
| `GET /api/v1/departments/` | `core.view_department` | `id`, `code`, `name`, `dept_type`, `parent_id` |
| `GET /api/v1/employees/` | `core.view_employee` | `id`, `personnel_no`, `full_name`, `position`, `department_id`, `is_active` |
| `GET /api/v1/items/` | `core.view_item` | `id`, `code`, `name`, `item_type`, `unit`, `shelf_life_days`, `is_active` |
| `GET /api/v1/equipment/` | `core.view_equipment` | `id`, `inventory_no`, `name`, `equipment_type`, `model`, `manufacturer`, `serial_no`, `commissioned_on`, `department_id`, `capacity`, `capacity_unit`, `is_measuring`, `calibration_interval_m`, `status` |
| `GET /api/v1/normative-docs/` | `core.view_normativedocument` | `id`, `doc_type`, `doc_number`, `title`, `version`, `approved_on`, `approved_by_id`, `status`, `file_ref` |
| `GET /api/v1/batches/`, `GET /api/v1/batches/{id}/` | `core.view_batch` | Партия и её прямые связи, см. пример ниже |
| `GET /api/v1/batch-transfers/` | `core.view_batchtransfer` | Акты передачи, см. пример ниже |

Для списка партий можно указать точный номер `batch_no`, статус `status` или оба фильтра. Например, `GET /api/v1/batches/?status=accepted` выбирает принятые партии. Если совпадений нет, приходит `[]`. Запрос отдельной партии с несуществующим ID даёт `404 NOT_FOUND`.

Пример ответа на `GET /api/v1/batches/?batch_no=CORE-OIL-01`

```json
[{
  "id": 3, "batch_no": "CORE-OIL-01", "item_id": 3, "quantity": "12.000",
  "harvest_year": 2026, "created_at": "2026-09-10T09:00:00Z",
  "equipment_id": null, "department_id": 4, "expiry_date": null, "status": "transferred",
  "incoming_links": [{"id": 2, "batch_no": "CORE-SEED-01"}],
  "outgoing_links": []
}]
```

В `incoming_links` указаны исходные партии, в `outgoing_links` — полученные. Значение `id` относится к соседней партии. Открой `GET /api/v1/batches/2/`, чтобы увидеть косточки и ссылку на масло в `outgoing_links`.

Пример ответа на `GET /api/v1/batch-transfers/`. Сопоставь `batch_id` с `id` партии. До подтверждения приёмки поля `received_by_id` и `received_at` пусты (`null`).

```json
[{
  "id": 1, "act_no": "CORE-ACT-01", "batch_id": 3, "quantity": "12.000",
  "from_department_id": 1, "to_department_id": 4,
  "transferred_at": "2026-09-10T10:00:00Z", "transferred_by_id": 1,
  "received_at": "2026-09-10T11:00:00Z", "received_by_id": 2
}]
```

## Лабораторный контроль партии

Все пути ниже начинаются с `/api/v1/`. Отправляй JWT. Для записи нужна привязка к работающему сотруднику. [Группы лаборатории](roles.md#лабораторные-права) назначаются дополнительно к основным. Справочники заполняются через админку. Пример настройки приведён в [описании П3](processes/p3-quality.md#проверка-на-партии-масла).

| Путь | GET, право и результат | POST, право и действие |
| --- | --- | --- |
| `control-points/` | `quality.view_controlpoint` — точки с `id`, `code`, `name`, `process_code` | — |
| `indicators/` | `quality.view_indicator` — показатели с `id`, `code`, `name`, `indicator_type`, `unit`, `method_doc_id` | — |
| `indicator-norms/` | `quality.view_indicatornorm` — нормы. Фильтры по `item_id`, `control_point_id`, `indicator_id` | — |
| `measurements/` | `quality.view_measurement` — замеры по `batch_id` | `quality.add_measurement` — записать замер |
| `samples/`, `samples/{id}/` | `quality.view_sample` — пробы по `batch_id` или одна проба | `quality.add_sample` — создать по адресу `samples/` |
| `test-reports/`, `test-reports/{id}/` | `quality.view_testreport` — протоколы с результатами. Фильтры списка по `batch_id` и `status` (`draft`, `signed`) | `quality.add_testreport` — создать черновик по адресу `test-reports/` |
| `test-reports/{id}/results/` | — | `quality.add_testresult` — внести один показатель |
| `test-reports/{id}/sign/` | — | `quality.sign_testreport` — подписать и получить протокол |

Фильтры необязательны. Списки возвращают массивы, в том числе `[]`. Права на чтение протокола достаточно для просмотра вложенных результатов. Все ID в примере условные.

1. Найди партию через `GET /api/v1/batches/?batch_no=CORE-OIL-01`. Из ответа возьми `id` партии и `item_id` продукции. Выбери точку и показатель из справочников. Запрос `GET /api/v1/indicator-norms/?item_id=3&control_point_id=1&indicator_id=1` вернёт границы `min_value` и `max_value` вместе с полями `id`, `item_id`, `control_point_id`, `indicator_id`, `requirement_text`, `frequency`, `basis_doc_id`.
2. Для отдельного замера отправь `POST /api/v1/measurements/`. Поле `control_point_id` обязательно только на входе для выбора нормы. Ответ `201` содержит `id`, `batch_id`, `indicator_id`, `measured_at`, `measured_by_id`, `value_num`, `unit` и `is_compliant`. Значение `null` в последнем поле означает отсутствие однозначной числовой нормы. Замер не обязателен для регистрации пробы.

```json
{"batch_id":3,"control_point_id":1,"indicator_id":1,"measured_at":"2026-09-10T11:55:00Z","value_num":"19.5000"}
```

3. Зарегистрируй пробу и подставь полученные ID в следующие запросы. Каждый запрос создания возвращает `201`. Сервер определяет автора, статус, пределы, соответствие и заключение. В результатах `unit` и `method_doc_id` берутся из текущего справочника показателей, а границы нормы сохраняются на момент испытания.

| Запрос | Тело JSON | Ответ |
| --- | --- | --- |
| `POST /api/v1/samples/` | `{"sample_no":"S-1","batch_id":3,"control_point_id":1,"sampled_at":"2026-09-10T12:00:00Z","amount":"50 мл"}` | Поля пробы, `id` и `sampled_by_id`. Объём необязателен |
| `POST /api/v1/test-reports/` | `{"sample_id":1,"report_no":"TR-1","report_type":"laboratory","tested_on":"2026-09-10"}` | Протокол с `status="draft"`, `results=[]` и пустыми полями подписи и заключения |
| `POST /api/v1/test-reports/1/results/` | `{"indicator_id":1,"value_num":"20.0000"}` | Один результат, как в массиве ниже |
| `POST /api/v1/test-reports/1/sign/` | `{}` | `200`, подписанный протокол с результатами |

4. Открой `GET /api/v1/test-reports/?batch_id=3&status=signed`. Пример ответа `200` для одной партии с одним подписанным протоколом

```json
[{
  "id": 1, "report_no": "TR-1", "sample_id": 1, "batch_id": 3, "control_point_id": 1,
  "report_type": "laboratory", "tested_on": "2026-09-10", "tester_id": 1,
  "status": "signed", "conclusion": "соответствует", "checked_by_id": 4,
  "results": [{
    "id": 1, "report_id": 1, "indicator_id": 1, "value_num": "20.0000", "unit": "°C",
    "method_doc_id": 1, "min_value": "0.0000", "max_value": "20.0000", "is_compliant": true
  }]
}]
```

Проверяй и `status`, и `conclusion`. У подписанного протокола возможно заключение `не соответствует`. Подпись не меняет статус партии. Отсутствие основания пробы даёт `400 VALIDATION_ERROR`. При конфликте сервер возвращает `409` с кодом `DUPLICATE_KEY` для повторного номера или показателя в протоколе, `NORM_REQUIRED` для результата без однозначной нормы, `UNIT_REQUIRED` для отсутствующей единицы, `INVALID_NORM` для перепутанных границ, `REPORT_INCOMPLETE` для подписи без оценённых результатов и `REPORT_NOT_DRAFT` для попытки изменить или повторно подписать готовый протокол.

## Удержание и выпуск партии

Все пути указаны относительно `/api/v1/`. Для записи нужна активная карточка сотрудника. Автора, время и статус определяет сервер. Назначение групп описано в [правах П3](roles.md#несоответствия-и-решения-отк).

| Метод и путь | Право | Результат |
| --- | --- | --- |
| `POST nonconformities/` | `quality.add_nonconformity` | `201`, сигнал с привязкой к партии |
| `GET nonconformities/?batch_id=3&status=open` | `quality.view_nonconformity` | `200`, массив сигналов партии. Без фильтра статуса видны также закрытые случаи |
| `POST nonconformities/1/close/` | `quality.change_nonconformity` | `200`, проверенный случай со статусом `closed` |
| `GET batches/3/release-check/` | `core.view_batch`, `quality.view_testreport`, `quality.view_nonconformity` | `200`, сверка комплекта и причины запрета |
| `POST batch-releases/` | `quality.add_batchrelease` | `201`, решение ОТК |
| `GET batches/3/release-decision/` | `quality.view_batchrelease` | `200`, последнее решение по партии или `404`, если решений нет |

Для `POST batch-releases/` можно передать заголовок `Idempotency-Key` с UUID. В течение 24 часов тот же пользователь с тем же ключом и содержимым получит исходное решение без повторного изменения партии. Другое содержимое даст `409 IDEMPOTENCY_CONFLICT`. Для каждого нового действия используй новый ключ.

1. Зарегистрируй отклонение через `POST nonconformities/`. Можно дополнительно указать `measurement_id` и `test_report_id` для замера и подписанного протокола этой партии.

```json
{"batch_id":3,"nc_no":"NC-1","source":"storage","description":"Превышена температура хранения"}
```

В ответе к этим полям добавляются `id`, `detected_at`, `detected_by_id`, `status="signal"` и ссылки на замер и протокол (`null`, если их не указали). Для выборки незакрытых случаев подходят `status=open` и `status=открыто`. Для точного поиска используй `signal` или `closed`.

2. Оформи удержание через `POST batch-releases/`. Причина обязательна, ссылка на открытый случай этой партии необязательна. Здесь и далее ID условные.

```json
{"batch_id":3,"decision":"hold","reason":"Проверить температуру масла","nonconformity_id":1}
```

3. Проверь `GET batches/3/release-check/`. При открытом сигнале попытка оформить выпуск даёт `409 NONCONFORMITY_OPEN`. После устранения причины создай и подпиши новый протокол, используя [лабораторный API](#лабораторный-контроль-партии). Используй текущую дату испытания и новый номер протокола. Введи заново все обязательные результаты по каждой точке. Результаты и подпись должны быть позже последнего сигнала и удержания. При вводе замера или проверки задним числом учитывается и время регистрации. Попытка закрыть случай по прежнему, ещё не просроченному протоколу даёт `409 RECHECK_REQUIRED`. При `lift_hold` сначала проверяются открытые случаи (`409 NONCONFORMITY_OPEN`), затем повторный контроль.

4. Под учётной записью ОКК отправь `POST nonconformities/1/close/` с телом `{"done_note":"Восстановлен температурный режим, масло проверено"}`. Поле обязательно, до 500 символов. Под учётной записью ОТК отправь `POST batch-releases/` с телом `{"batch_id":3,"decision":"lift_hold"}`. Пример ответа `GET batches/3/release-check/` после снятия удержания

```json
{
  "batch":{"id":3,"batch_no":"CORE-OIL-01","status":"on_control"},
  "samples":[{"id":1,"sample_no":"S-1"}],
  "test_reports":[{"id":2,"report_no":"TR-2","sample_id":1,"control_point_id":1,
    "tested_on":"2026-12-14","signed_at":"2026-12-14T11:00:00Z","status":"signed","conclusion":"соответствует"}],
  "open_nonconformities":[],"can_release":true,"blocking_reasons":[]
}
```

5. `can_release=true` позволяет ОТК принять решение. До его оформления склад видит `decision="lift_hold"`, `is_released=false` и `blocking_reasons=["RELEASE_REQUIRED"]`. Отправь `POST batch-releases/` с телом `{"batch_id":3,"decision":"release"}`. Склад читает `GET batches/3/release-decision/`. Ответ содержит поля созданного решения и два вычисляемых поля `is_released` и `blocking_reasons`.

```json
{
  "id":3,"batch_id":3,"decision":"release","reason":null,"nonconformity_id":null,
  "decided_by_id":4,"decided_at":"2026-12-14T11:20:00Z",
  "is_released":true,"blocking_reasons":[]
}
```

Для смежных модулей проверяй `is_released` при каждой операции. Новый сигнал, смена проверенного протокола или истечение его срока могут сделать прошлое разрешение недействующим. Общий API различает все три действия П3. В черновике П5 перечислены только `hold` и `release`.

Коды из `blocking_reasons` объясняют запрет. При попытке выполнить недоступное действие сервер возвращает `409` с кодом первого препятствия.

| Код | Причина |
| --- | --- |
| `NONCONFORMITY_OPEN`, `BATCH_ON_HOLD` | Есть незакрытый случай или действует удержание |
| `NORM_REQUIRED`, `REPORT_REQUIRED`, `REPORT_INCOMPLETE` | Не определены нормы, нет подписанного протокола или в нём не хватает показателей |
| `REPORT_EXPIRED`, `REPORT_FAILED` | Недопустимая дата испытания или отрицательный результат |
| `RECHECK_REQUIRED`, `RELEASE_REQUIRED` | Требуется повторный контроль или новое разрешение ОТК |
| `INVALID_STATUS_TRANSITION`, `HOLD_HISTORY_REQUIRED` | Недоступен переход или невозможно установить исходное состояние партии по журналу |

## Приёмка и размещение партии

Все пути указаны относительно `/api/v1/`. Для записи нужна активная карточка сотрудника и [дополнительная группа склада](roles.md#приёмка-и-размещение-склада). Справочник мест хранения заполняется через админку. Сервер определяет сотрудника, номер операции, статусы и срок годности; клиент передаёт только поля из тела запроса.

| Метод и путь | Право | Результат |
| --- | --- | --- |
| `GET incoming-transfers/?received=&item_id=` | `core.view_batchtransfer` | `200`, массив входящих актов с партией, номенклатурой и связями. `received=true` — принятые, `false` — ожидающие приёмки |
| `GET incoming-transfers/{id}/` | `core.view_batchtransfer` | `200`, один акт в формате `{batch_transfer, batch, item, batch_links}` |
| `POST incoming-transfers/{id}/receive/` | `core.change_batchtransfer` | `200`, акт после приёмки. Тело `{"received_at":"..."}`. `received_by_id` берётся из токена, партия переходит в `on_control` |
| `POST batches/{id}/admission-checks/` | `storage.add_storagecheck` | `201`, `{storage_check, batch}` с допуском или отказом |
| `POST batches/{id}/receipt/` | `storage.add_stockoperation` | `201`, `{stock_operation, batch, item}` с поступлением |
| `POST batches/{id}/placements/` | `storage.add_stockoperation` | `201`, `{stock_operation, storage_location, batch}` с размещением |
| `GET storage-locations/?status=&department_id=&location_type=` | `storage.view_storagelocation` | `200`, массив мест хранения. `status` — `free` или `occupied` |
| `GET storage-locations/{id}/` | `storage.view_storagelocation` | `200`, `{storage_location, balances, batches}`: место, остатки партий и сами партии |

Для `POST` можно передать заголовок `Idempotency-Key` с UUID. В течение 24 часов тот же пользователь с тем же ключом, путём и телом получит исходный результат без новой записи; другое содержимое или адрес даст `409 IDEMPOTENCY_CONFLICT`. Для каждого нового действия используй новый ключ. Как и в П3, без заголовка запрос выполняется один раз.

1. Получи ожидающие акты: `GET incoming-transfers/?received=false&item_id=3`. У каждого элемента есть `batch_transfer` (акт), `batch` (партия), `item` (номенклатура) и `batch_links` (происхождение). Приёмка выполняется сотрудником подразделения, на которое оформлен акт: чужой склад даёт `409 TRANSFER_WRONG_DEPARTMENT`, повторная приёмка — `409 TRANSFER_ALREADY_RECEIVED`, время раньше `transferred_at` — `409 CHRONOLOGY_ERROR`. Принять можно только партию в `transferred`.

```json
{"received_at":"2026-12-02T10:00:00+03:00"}
```

2. Зарегистрируй допуск по подписанному итоговому протоколу П3. Партия должна быть в `on_control`; протокол должен относиться к пробе этой партии, иметь `status="signed"` и положительное заключение `соответствует` со всеми соответствующими результатами. Без протокола или с неподходящим протоколом допуск даёт `409 REPORT_REQUIRED`, `REPORT_NOT_SIGNED`, `REPORT_FAILED`, `REPORT_MISMATCH`. При `decision="rejected"` партия переходит в `rejected`; для отказа протокол можно не указывать. Тело запроса `{"test_report_id":3601,"checked_at":"2026-12-02T10:10:00+03:00","decision":"admitted","note":null}`. Ответ `201` содержит `storage_check` с `check_type="admission"`, `checked_by_id` текущего сотрудника, `conditions_ok=null` и `expiry_ok=null`, а также `batch`; после допуска статус партии остаётся `on_control`.

3. Учти поступление по принятому акту: `POST batches/{id}/receipt/` с телом `{"transfer_id":3412,"quantity":"12.000","op_at":"..."}`. Нужны допуск `admitted`, принятый акт и партия в `on_control`; количество не больше количества в акте, по одному акту можно провести одно поступление. Сервер присваивает `op_no` с префиксом `ПП-`, `op_type="receipt"`, `employee_id`, переводит партию в `in_storage`, ставит `department_id` склада из акта и вычисляет `expiry_date` как дату поступления по Москве плюс `item.shelf_life_days`. Если срок хранения номенклатуры не задан — `409 SHELF_LIFE_REQUIRED`. Повторное поступление по акту — `409 ALREADY_RECEIVED`, превышение количества — `409 QUANTITY_EXCEEDS_ACT`, несоответствующий акт — `409 TRANSFER_MISMATCH`, отсутствие допуска — `409 ADMISSION_REQUIRED`.

4. Размести поступившую партию: `POST batches/{id}/placements/` с телом `{"to_location_id":811,"quantity":"12.000","op_at":"..."}`. Доступны только партии в `in_storage` с допуском и неразмещённым остатком; размещать можно частями. Количество ограничено неразмещённым остатком (сумма поступлений минус сумма размещений): превышение даёт `409 QUANTITY_EXCEEDS_REMAINDER`, отсутствие остатка — `409 NO_UNPLACED_STOCK`. Место должно относиться к складу партии, при наличии остатка — содержать только эту номенклатуру, иметь ту же единицу вместимости и достаточную вместимость: иначе `409 LOCATION_DEPARTMENT_MISMATCH`, `LOCATION_ITEM_MISMATCH`, `LOCATION_UNIT_MISMATCH`, `CAPACITY_EXCEEDED`. Сервер присваивает `op_no` с префиксом `РЗМ-`, `op_type="placement"`, `employee_id` и пересчитывает статус места на `occupied`.

5. Проверь результат: `GET storage-locations/?status=occupied&department_id=4` и `GET storage-locations/811/`. В карточке места `balances` содержит остатки по операциям (`batch_id`, `location_id`, `quantity`), а `batches` — партии с номером, количеством, сроком годности `expiry_date`, подразделением и статусом `in_storage`.

```json
{
  "storage_location": {"id": 811, "code": "СС-А-04", "name": "Склад масла, ячейка 04",
    "location_type": "ячейка", "department_id": 4, "equipment_id": null,
    "capacity": "100.000", "capacity_unit": "л", "status": "occupied"},
  "balances": [{"batch_id": 3, "location_id": 811, "quantity": "12.000"}],
  "batches": [{"id": 3, "batch_no": "CORE-OIL-01", "item_id": 3, "quantity": "12.000",
    "created_at": "2026-09-10T09:00:00Z", "expiry_date": "2027-09-10",
    "department_id": 4, "status": "in_storage"}]
}
```

## Контроль хранения, перемещение и выдача партии

Все пути указаны относительно `/api/v1/`. Для записи нужна активная карточка сотрудника. Чтение и действия разделены [дополнительными группами склада](roles.md#приёмка-и-размещение-склада): сотрудник склада ведёт замеры, перемещения и выдачу, технолог фиксирует проверку хранения, руководитель смотрит готовность и журнал. Десятичные значения приходят строками, время — в UTC.

| Метод и путь | Право | Результат |
| --- | --- | --- |
| `GET storage-norms/?item_id=3` | `storage.view_storagelocation` | `200`, нормы точки контроля «хранение»: `{indicator_norm, indicator, control_point}` |
| `GET storage-locations/{id}/measurements/?date_from=&date_to=` | `storage.view_storagelocation` | `200`, журнал замеров места в хронологическом порядке |
| `POST storage-locations/{id}/measurements/` | `storage.add_stockoperation` | `201`, `{measurement, nonconformity}`; нарушение нормы создаёт сигнал П3 |
| `GET batches/{id}/storage-checks/?check_type=` | `storage.view_storagecheck` | `200`, проверки допуска и контроля хранения в хронологическом порядке |
| `POST batches/{id}/storage-checks/` | `storage.control_storagecheck` | `201`, `{storage_check, batch, nonconformity}` |
| `GET batches/{id}/movement-readiness/` | `storage.view_storagelocation` | `200`, остатки, последняя проверка, решение П3, разрешённые операции и причины запрета |
| `POST batches/{id}/relocations/` | `storage.add_stockoperation` | `201`, `{stock_operation, batch, storage_locations, audit_log}` |
| `POST batches/{id}/issues/` | `storage.add_stockoperation` | `201`, `{stock_operation, batch, storage_locations, audit_log}` |
| `GET stock-operations/?op_type=&batch_id=&location_id=&date_from=&date_to=` | `storage.view_stockoperation` | `200`, журнал складских операций по времени |
| `GET stock-operations/{id}/` | `storage.view_stockoperation` | `200`, `{stock_operation, audit_log}` |

Для `POST` можно передать заголовок `Idempotency-Key` с UUID. В течение 24 часов тот же пользователь с тем же ключом, путём и телом получит исходный результат без новой записи; другое содержимое или адрес даст `409 IDEMPOTENCY_CONFLICT`.

1. **Замер условий.** Создай точку контроля с кодом `STORAGE` и именем «Хранение», показатели и [нормы](#лабораторный-контроль-партии). Пример ответа `GET storage-norms/?item_id=3`

```json
[{
  "indicator_norm": {"indicator_id": 1, "control_point_id": 1, "item_id": 3,
    "min_value": null, "max_value": "70.0000", "basis_doc_id": null},
  "indicator": {"id": 1, "code": "RH_AIR", "name": "Относительная влажность воздуха", "unit": "%"},
  "control_point": {"id": 1, "code": "STORAGE", "name": "Хранение"}
}]
```

Зарегистрируй замер: `POST storage-locations/811/measurements/` с телом `{"indicator_id":1,"control_point_id":1,"measured_at":"2026-12-05T16:00:00+03:00","value_num":"78","note":"Включён осушитель"}`. Норматив подбирается по показателю, точке контроля и номенклатуре партий, которые сейчас лежат в месте. Если в месте нет партий или нет однозначной нормы, `is_compliant=null`. При нарушении создаётся `nonconformity` с `source="storage"`, `status="signal"` и связями со всеми партиями места; в ответе `201` есть `measurement` с `location_id` и `measured_by_id` и `nonconformity` либо `null`. Время замера не может быть в будущем (`409 CHRONOLOGY_ERROR`). Журнал места фильтруется по `date_from` и `date_to` включительно по Москве.

Если в ячейке несколько партий масла, П5 создаёт один сигнал. Поле `batch_ids` в ответах П5 и П3 по сигналу перечисляет затронутые партии. В `GET nonconformities/?batch_id=3` поле `batch_id` по-прежнему указывает запрошенную партию.

ОКК закрывает сигнал одним `POST nonconformities/1/close/` с `{"done_note":"Влажность восстановлена, обе партии проверены"}`. Сервер сам выбирает все связанные партии. Если хотя бы одной не хватает повторного контроля, вернётся `409` с причиной, а сигнал останется открытым для всех. При успехе ответ `200` содержит `status="closed"`, `batch_ids=[3,4]` и `batch_id=null`. Для одной партии `batch_id` остаётся числом. Снятие удержания и выпуск ОТК оформляет отдельно по каждой партии.

2. **Проверка хранения.** Технолог отправляет `POST batches/3/storage-checks/` с телом `{"checked_at":"2026-12-05T16:30:00+03:00","decision":"fit","note":"Переместить в зону Б"}`. Сервер вычисляет `conditions_ok` по последним замерам каждого показателя в местах хранения партии не позже `checked_at` и `expiry_ok` по `expiry_date` на дату проверки по Москве. Если один из флагов `false`, проверка связывается с открытым несоответствием партии, а при его отсутствии создаётся новый сигнал. `decision="fit"` оставляет статус партии, `hold` переводит в `on_hold`, `unfit` — в `unfit`. Проверка доступна для партии в `in_storage` или `on_hold`; время не раньше предыдущей проверки и последней складской операции (`409 CHRONOLOGY_ERROR`). Повторная проверка `fit` на удержании статус не меняет.

3. **Удержание и решение ОТК.** Удержание, установленное проверкой хранения П5, сохраняет исходный этап партии в журнале. ОТК снимает его обычным `POST batch-releases/` с `decision="lift_hold"` после закрытия несоответствий и повторного контроля П3, затем отдельным решением `release` возвращает партию в `in_storage`. Пока последняя складская проверка имеет решение `hold` или `unfit`, выдача и перемещение запрещены; после устранения причин технолог фиксирует новую проверку `fit`. Для масла дополнительно требуются решение `release` и действующий признак `is_released` из П3. Модуль проверяет его при каждой операции: новый сигнал, новый протокол или истёкший срок отменяют прежнее разрешение.

4. **Допуск к перемещению и выдаче.** Ответ `GET batches/3/movement-readiness/`:

```json
{
  "batch": {"id": 3, "batch_no": "CORE-OIL-01", "item_id": 3, "quantity": "12.000",
    "created_at": "2026-09-10T09:00:00Z", "expiry_date": "2027-09-10",
    "department_id": 4, "status": "in_storage"},
  "last_storage_check": {"id": 5101, "batch_id": 3, "check_type": "storage_control",
    "checked_at": "2026-12-05T16:30:00Z", "checked_by_id": 1, "test_report_id": null,
    "conditions_ok": true, "expiry_ok": true, "decision": "fit",
    "nonconformity_id": null, "note": null},
  "batch_release": {"id": 3, "batch_id": 3, "decision": "release",
    "decided_at": "2026-12-05T17:00:00Z"},
  "balances": [{"batch_id": 3, "location_id": 811, "quantity": "12.000"}],
  "allowed_operations": ["relocation", "issue"],
  "reasons": []
}
```

Если операция запрещена, `allowed_operations=[]`, а `reasons` содержит коды препятствий: `INVALID_STATUS_TRANSITION`, `BATCH_ON_HOLD`, `BATCH_UNFIT`, `BATCH_EXPIRED`, `RELEASE_REQUIRED` и коды проверки П3 (`NONCONFORMITY_OPEN`, `REPORT_REQUIRED`, `REPORT_EXPIRED`, `RECHECK_REQUIRED` и другие). При попытке операции сервер возвращает `409` с кодом первого препятствия.

5. **Перемещение.** `POST batches/3/relocations/` с телом `{"order_ref":"ЗД-0091","from_location_id":811,"to_location_id":812,"quantity":"5.000","op_at":"..."}`. Количество не больше остатка партии в месте-источнике (`409 QUANTITY_EXCEEDS_BALANCE`), места должны различаться (`409 SAME_LOCATION`), место-получатель — принадлежать складу партии, вмещать количество и при наличии остатка содержать ту же номенклатуру и единицу (`LOCATION_DEPARTMENT_MISMATCH`, `LOCATION_ITEM_MISMATCH`, `LOCATION_UNIT_MISMATCH`, `CAPACITY_EXCEEDED`). Сервер сам ставит `op_type="relocation"`, номер `ПРМ-…`, сотрудника из токена, пересчитывает статусы обоих мест и пишет `audit_log` с `action="create"`.

6. **Выдача.** `POST batches/3/issues/` с телом `{"order_ref":"ЗД-0092","from_location_id":813,"to_department_id":2,"quantity":"5.000","op_at":"..."}`. Списывается остаток места-источника; номер операции — `ВП-…`. Партия остаётся `in_storage` при частичной выдаче и переходит в `issued`, когда не осталось ни размещённого, ни неразмещённого количества. Статус места пересчитывается на `free`, если в нём не осталось партий. Ответ и журнал операций:

```json
{
  "stock_operation": {"id": 6633, "op_no": "ВП-000233", "op_type": "issue",
    "op_at": "2026-12-08T06:30:00Z", "batch_id": 3, "quantity": "5.000",
    "from_location_id": 811, "to_location_id": null, "to_department_id": 2,
    "transfer_id": null, "order_ref": "ЗД-0092", "employee_id": 2},
  "batch": {"id": 3, "batch_no": "CORE-OIL-01", "item_id": 3, "quantity": "12.000",
    "created_at": "2026-09-10T09:00:00Z", "expiry_date": "2027-09-10",
    "department_id": 4, "status": "in_storage"},
  "storage_locations": [{"id": 811, "code": "СС-А-04", "name": "Склад масла, ячейка 04",
    "location_type": "ячейка", "department_id": 4, "equipment_id": null,
    "capacity": "100.000", "capacity_unit": "л", "status": "occupied"}],
  "audit_log": {"id": 99233, "logged_at": "2026-12-08T06:30:04Z", "user_id": 2,
    "object_type": "stock_operation", "object_id": 6633, "action": "create",
    "changes": {"op_type": "issue", "from_location_id": 811,
      "to_department_id": 2, "quantity": "5.000"}}
}
```

Журнал `GET stock-operations/` и карточка `GET stock-operations/{id}/` возвращают операции и связанные записи `audit_log`. Отчёты форм ХР-5–ХР-7 и расширенная карточка партии из черновика контракта П5 в P5-02 не входят; для истории используй журнал операций, остатки места и [решения П3](#удержание-и-выпуск-партии).

## Общие ресурсы бизнес-модулей

Общие справочники, партии и акты доступны для чтения. Для новых вызовов используем префикс `/api/v1/`, завершающий слеш и поля в `snake_case`. В таблице приведены пути относительно префикса. Вход остаётся на `/api/auth/`, включая обновление через `token/refresh/`. Вариант П3 с базой `/v1` и отдельными вызовами входа в прототипе не используем.

| Кто отвечает за данные | Общие маршруты | Как используют другие модули |
| --- | --- | --- |
| Общие данные (`core`) | `departments/`, `employees/`, `items/`, `equipment/`, `normative-docs/` | Один справочник для всех процессов. Для П4 отдельные копии под `ref/` не создаём |
| Общие данные (`core`) | `batches/?batch_no=...`, `batches/{id}/`, `batch-transfers/` | П1 и П5 выбирают партии фильтрами, в том числе `batches/?status=accepted` вместо `accepted-batches`. Происхождение фиксирует связь партий, передачу той же партии — акт |
| П2 | `equipment/{id}/maintenance-history/`, `downtime/` | П1 проверяет готовность, П3 передаёт санитарный результат. Журнал простоев общий для П2 и П3 |
| П3 | `samples/`, `test-reports/`, `test-reports/{id}/results/`, `measurements/` | П4 ссылается на образец через `prototype_id`, П1 и П5 на партию через `batch_id`. Протокол создаём с `sample_id` |
| П3 | `nonconformities/`, `batch-releases/`, `batches/{id}/release-decision/` | П1 и П5 передают сигналы с указанием источника. П5 читает действующее решение ОТК |

### Правила переходов для показа

- **Партия.** П1 принимает в работу `accepted`. Полученные партии имеют собственные ID. Передача `transfer_pending → transferred` завершается подтверждением получателя. На складе `transferred → on_control → in_storage` требует положительного протокола, отказ даёт `rejected`. Удержание `on_hold` блокирует выдачу. После повторной проверки и разрешения ОТК партию на складе возвращаем в `in_storage`. При частичной выдаче статус сохраняется, при нулевом остатке становится `issued`.
- **Оборудование.** Готовность `readiness.is_ready` вычисляется по данным П2 и П3. Открытая работа, непроведённая обязательная калибровка или отсутствие успешной обязательной санпроверки дают `readiness.is_ready=false`. Приёмка ремонта снимает только препятствие со стороны ремонта. Неподтверждённая готовность блокирует запуск.
- **Испытание.** Проба имеет хотя бы одно основание. Результаты вносят в `draft`, проверенный и подписанный протокол получает `signed`. В П4 `completed` до подписи остаётся черновиком, `approved` соответствует `signed` при наличии подписи. Заключение хранится отдельно от статуса. Повторную проверку оформляют новым протоколом.
- **Контроль качества.** Сигнал П5 `signal` соответствует «сигналу» П3. Открытое несоответствие или отсутствие обязательного подписанного протокола блокирует выпуск. Снятие удержания и разрешение выпуска — отдельные решения ОТК.

Реализованные вызовы по процессам добавляй по мере выполнения [плана](PROGRESS.md). Указывай метод, путь, необходимые права, поля и ожидаемый ответ.
