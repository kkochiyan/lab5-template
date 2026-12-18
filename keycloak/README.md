# Keycloak для варианта 2

Выполняй команды из корня `lab5-template`. Для запуска нужны Docker Compose,
для проверки токена нужен Node.js 22 или новее. Дополнительные пакеты не требуются.

## Первый запуск

Если файла `.env` ещё нет, создай его один раз. Команда генерирует три независимых
секрета и отказывается перезаписывать существующий файл.

```bash
(
  set -euC
  umask 077
  for key in KEYCLOAK_ADMIN_PASSWORD KEYCLOAK_CLIENT_SECRET KEYCLOAK_TEST_PASSWORD; do
    value=$(openssl rand -hex 24)
    printf '%s=%s\n' "$key" "$value"
  done > .env
)
```

Файл `.env` исключён из Git. [GitHub Actions](../.github/workflows/classroom.yml)
создаёт отдельный `.env` со случайными значениями на каждый прогон.

```bash
docker compose up -d --wait keycloak
node --env-file=.env keycloak/check-token.mjs
```

Keycloak импортирует [rsoi-realm.json](rsoi-realm.json) при первом запуске.
В [консоль администратора](http://localhost:8090/admin/) можно войти как
`admin` с паролем из `KEYCLOAK_ADMIN_PASSWORD`. Для проверки выбери realm `rsoi`.

## Получение токена

Скрипт загружает [конфигурацию OpenID Connect](http://localhost:8090/realms/rsoi/.well-known/openid-configuration)
и отправляет форму на `POST http://localhost:8090/realms/rsoi/protocol/openid-connect/token`.
Для ручного запроса в Postman выбери `Body → x-www-form-urlencoded`.

| Поле | Значение |
| --- | --- |
| `grant_type` | `password` |
| `client_id` | `hotel-booking` |
| `client_secret` | значение `KEYCLOAK_CLIENT_SECRET` |
| `username` | `testuser` |
| `password` | значение `KEYCLOAK_TEST_PASSWORD` |
| `scope` | `openid profile email` |

Для вызовов API нужен `access_token`. Скрипт проверяет подпись RS256 по
[JWKS](http://localhost:8090/realms/rsoi/protocol/openid-connect/certs),
издателя, аудиторию, пользователя и срок действия. Токен действует 5 минут.
Скрипт выводит результат проверки без самого токена.

## Проверка четырёх сервисов

После запуска всех контейнеров проверь обработку запросов напрямую.

```bash
node --env-file=.env keycloak/check-token.mjs --services
```

Скрипт делает только запросы на чтение к API. Без токена все четыре сервиса
должны вернуть `401`. С токеном Gateway, Reservation и Loyalty возвращают `200`.
Для Payment скрипт запрашивает случайный UUID, поэтому ожидается `404`.

## Повторный импорт

Это учебный стенд в режиме `start-dev`. Данные хранятся внутри контейнера.
Обычный перезапуск сохраняет существующий realm. Для повторного импорта файла
с пересозданием локальных данных Keycloak используй следующую команду.
Ручные изменения в консоли и активные сессии будут потеряны.

```bash
docker compose up -d --force-recreate --wait keycloak
```
