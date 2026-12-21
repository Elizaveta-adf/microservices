# Маркетплейс новогодних игрушек и украшений

Учебный проект по дисциплине «Архитектура информационных систем».

## Описание проекта

Покупатель регистрируется, выбирает товары из каталога и оформляет заказ.
Система имитирует оплату, сохраняет уведомления и считает сумму продаж.
В начальном каталоге шесть товаров, включая ёлочные шары, гирлянды и мишуру.

## Используемые технологии

- Python, FastAPI
- Node.js, Express
- Docker Compose
- Nginx
- PostgreSQL
- Kafka, RabbitMQ
- Consul
- gRPC, GraphQL
- JWT, RBAC, Rate Limiting
- Prometheus, Grafana
- OpenTelemetry, Jaeger
- Loki, Promtail
- k6

## Требования для запуска

- Git
- Docker Desktop с Docker Compose
- Python 3.11 или совместимая версия для запуска тестов

## Первый запуск

```powershell
git clone --branch feature/course-postgresql https://github.com/Elizaveta-adf/microservices.git
Set-Location microservices
Copy-Item .env.example .env
```

Задайте собственные значения `JWT_SECRET` и `POSTGRES_PASSWORD` в `.env`.
Для существующего тома сохраните прежние параметры PostgreSQL.

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps -a
docker compose logs db-init
```

Контейнер `db-init` выполняет SQL из [database/init](database/init) и завершается
с кодом 0. Он создаёт недостающие базы и таблицы. Начальные товары добавляются
только при создании таблицы. Оба экземпляра каталога используют `catalog_db`.

## Обновление существующего проекта

Если в рабочей папке остались локальные правки, откройте ветку в отдельной
папке. Следующие команды рассчитаны на проект Compose с именем
`microservices`, работающий из `C:\microservices`. Они обновляют контейнеры этого
проекта с прежним томом PostgreSQL. Перед обновлением остановите нагрузочный тест.

```powershell
Set-Location C:\microservices
git fetch origin
git worktree add -b course-pg C:\microservices-pg origin/feature/course-postgresql
Copy-Item .env C:\microservices-pg\.env
Set-Location C:\microservices-pg
$env:COMPOSE_PROJECT_NAME = "microservices"
docker compose config --quiet
docker compose up -d --build
docker compose ps -a
docker compose logs db-init
```

В новом окне PowerShell снова задайте `$env:COMPOSE_PROJECT_NAME = "microservices"`
при работе из `C:\microservices-pg`. Используйте одну папку для управления контейнерами.

До первого запуска этой версии сохраните работающий контейнер Kafka.
При пустом журнале PostgreSQL сервис Orders импортирует доступную историю
`orders-events`. Старые события повторно на оплату не отправляются.
Восстановить удалённые из Kafka события или данные, существовавшие только в памяти
остановленного процесса, автоматически нельзя. Не удаляйте том `postgres_data`.

## Интерфейсы системы

| Компонент | Адрес |
|---|---|
| API Gateway | http://localhost:8081 |
| Auth Swagger | http://localhost:8081/auth/docs |
| Order Swagger | http://localhost:8081/orders/docs |
| GraphiQL | http://localhost:8081/graphql |
| Consul | http://localhost:8500/ui/ |
| RabbitMQ | http://localhost:15672 |
| Kafka UI | http://localhost:8082 |
| Grafana | http://localhost:3000 |
| Prometheus | http://localhost:9090 |
| Jaeger | http://localhost:16686 |
| Loki API | http://localhost:3100 |

## Заказы покупателя в GraphiQL

В Auth Swagger выполните `POST /api/auth/login`. Откройте
[GraphiQL](http://localhost:8081/graphql) без параметров в адресе.
Во вкладке **Headers** замените `TOKEN` значением `access_token`.

```json
{"Authorization": "Bearer TOKEN"}
```

В левом редакторе замените `UUID` идентификатором покупателя из заказа.
Выполните запрос сочетанием Ctrl+Enter.

```graphql
{
  orders(userId: "UUID") {
    id
    items {
      quantity
      product { name price }
    }
  }
}
```

Страница редактора открывается без входа. Для загрузки схемы и выполнения
запросов шлюз проверяет JWT. После проверки очистите **Headers**.

## Проверка PostgreSQL и GraphQL

После запуска сервисов выполните из корня проекта в том же окне PowerShell

```powershell
python tests/check_postgres.py
docker compose run --rm -T --no-deps -v ./tests:/checks:ro graphql python /checks/check_graphql.py
```

Первая команда проверяет шесть баз в отдельных временных схемах. Тесты создают
таблицы дважды, проверяют регистрацию, операции с товарами, восстановление
заказов, обработку дублей и расчёт выручки. После теста временная схема удаляется.
Для проверки одного сервиса укажите, например, `--service orders`.
Вторая команда проверяет GraphQL с UUID и числовым идентификатором.

## Сквозной тест

```powershell
python -m pip install -r tests/requirements.txt
python tests/e2e.py
```

Запускайте тест без параллельной нагрузки. Он регистрирует покупателя и создаёт
два заказа на товар с положительной ценой. По условиям учебной оплаты нечётный
номер даёт `CONFIRMED`, чётный — `CANCELLED`. Скрипт проверяет владельца,
состав и сумму заказов, данные GraphQL и статистику. Записи остаются в БД.
При успехе выводится `E2E TEST PASSED: 7/7`. По Trace ID можно открыть трейс в Jaeger.

Проверка сохранности данных после перезапуска

```powershell
docker compose restart auth catalog-1 catalog-2 orders payment notification analytics
docker compose ps
docker compose exec -T postgres psql -U microservices -d orders_db -c "SELECT id, amount, status FROM orders ORDER BY id DESC LIMIT 5;"
python tests/e2e.py
```

Дождитесь `healthy` у перезапущенных сервисов. Замените `microservices` в аргументе
`-U`, если в `.env` указан другой пользователь. Новые номера заказов должны
отличаться от сохранённых ранее.

## Нагрузочное тестирование

Перед тестированием временно установите в .env:

```dotenv
RATE_LIMIT_MAX=1000000
LOGIN_RATE_LIMIT_MAX=1000000
```

Примените настройки:

```powershell
docker compose up -d --no-deps gateway
```

Запустите k6:

```powershell
docker run --rm --network microservices-network --mount "type=bind,source=$($PWD.Path)\\tests,target=/tests" grafana/k6:2.4.0 run --out json=/tests/load-results.json /tests/load.js
```

k6 проверяет статус ответа, номер заказа, идентификатор покупателя и сумму.
Невыполненная проверка или ошибка HTTP приводит к ненулевому коду выхода.

Параметры нагрузки:

- 30 секунд: увеличение до 20 VUs;
- 60 секунд: увеличение до 50 VUs;
- 30 секунд: снижение до 0 VUs.

Построение графиков:

```powershell
python -m pip install matplotlib
python tests/plot_results.py
```

## Проверка отказоустойчивости

```powershell
docker stop catalog-1
python tests/e2e.py
```

Повторите нагрузочный тест при работающем catalog-2.

Восстановите первый экземпляр:

```powershell
docker start catalog-1
```

После тестирования восстановите ограничения в .env:

```dotenv
RATE_LIMIT_MAX=100
LOGIN_RATE_LIMIT_MAX=5
```

```powershell
docker compose up -d --no-deps gateway
```

## Остановка системы

```powershell
docker compose stop
```

## Архитектура и результаты тестирования

Описание архитектуры, API и результаты предыдущих испытаний приведены в
[ARCHITECTURE.md](ARCHITECTURE.md).

## Автор

Бондарева Е. В., группа 8И41, ТПУ.
