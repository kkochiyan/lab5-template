# Лабораторная работа #5

![GitHub Classroom Workflow](../../workflows/GitHub%20Classroom%20Workflow/badge.svg?branch=master)

## OAuth2 Authorization

Вариант 2 — система бронирования отелей. [Настройка Keycloak](keycloak/README.md)
и [запуск Gateway с проверкой JWT](gateway-service/README.md).

**Для сдачи** используй [инструкцию по развёртыванию в Yandex Managed Kubernetes](DEPLOY.md).
Команда `bash k8s/lab5.sh check` проверяет инструменты и Helm локально.
Платный стенд создаётся только при явном запуске `up` и подтверждении.

Gateway передаёт исходный Bearer-токен при каждом вызове
[Reservation](reservation-service/README.md), [Payment](payment-service/README.md)
и [Loyalty](loyalty-service/README.md). Каждый сервис проверяет подпись и владельца
запроса через [общий модуль](shared/rsoi_auth) с собственным кешем публичных ключей.
Без действительного токена методы `/api/v1` и `/internal/v1` возвращают `401`.
У каждого сервиса есть открытый `GET /manage/health`.

Для сборки Docker используй корень репозитория как контекст, например
`docker build -f payment-service/Dockerfile .`. Для запуска Python на хосте
устанавливай зависимости из папки соответствующего сервиса командой
`python -m pip install -r requirements.txt`. Она подключит пакет из `../shared`.
В Kubernetes передай каждому релизу Helm значение `env.JWT_ISSUER`, совпадающее
с полем `iss` в токенах, и доступный из подов адрес `env.JWKS_URL`.

### Интеграционные тесты варианта 2

Подготовь `.env` по [инструкции Keycloak](keycloak/README.md#первый-запуск).
Из корня репозитория запусти стенд и тесты с Node.js 22 и npm.

```bash
docker compose up -d --build gateway-service
npm ci --prefix v2/postman --ignore-scripts --no-audit --no-fund
for port in 8050 8060 8070 8080; do
  curl -fsS --retry 30 --retry-all-errors --retry-delay 2 --max-time 5 \
    "http://127.0.0.1:$port/manage/health" -o /dev/null
done
node --env-file=.env keycloak/check-token.mjs --services
npm test --prefix v2/postman
```

Скрипт `check-token.mjs` проверяет подпись JWT и доступ к каждому из четырёх
сервисов. Затем Newman выполняет все 16 запросов преподавателя, включая семь
проверок ответа `401`, создание и отмену брони. Пароль и секрет клиента
подставляются в память из `.env`. Первый запрос получает новый токен у Keycloak.

Для ручного запуска в Postman импортируй [коллекцию](v2/postman/collection.json)
и [окружение](v2/postman/environment.json). Выбери это окружение, задай локальные
значения `password` из `KEYCLOAK_TEST_PASSWORD` и `clientSecret` из
`KEYCLOAK_CLIENT_SECRET`. Запусти всю папку **Gateway API** по порядку.
Не сохраняй значения секретов в Git.

### GitHub Actions

[Workflow](.github/workflows/classroom.yml) запускается при push в `master`
и `dev`, при pull request в `master` и вручную через **Run workflow**.
После сборки, unit-тестов и проверки Helm задание **Autograding** запускает
Docker Compose на отдельной машине с временными паролями и чистой БД.
Оно ждёт готовности сервисов и проверяет JWT. Затем `education/autograding@v1`
по [autograding.json](.github/classroom/autograding.json) устанавливает Newman
и запускает коллекцию варианта 2. В **Actions → Autograding → Run Postman tests (v2)**
после успешного выполнения всех 16 запросов появятся единороги и `Points 10/10`.
При ошибке или неполном прогоне задание завершится с ошибкой. В конце workflow
удалит тестовый стенд вместе с данными.

Для самих тестов секреты репозитория не нужны. [Облачный деплой из Actions](DEPLOY.md#деплой-из-github-actions)
включается отдельно для push в `master`. Он обновляет приложения и проверяет
их через Ingress в уже существующем кластере. После успешных тестов при push
в `master` шаг из шаблона ставит отметку за ЛР 5 в Google Sheets, только если
настроен секрет `GOOGLE_API_KEY`. GitHub [закрыл Classroom](https://github.blog/changelog/2026-08-27-github-classroom-deprecated/),
поэтому результат смотри в Actions.

### Формулировка

На базе [Лабораторной работы #4](https://github.com/bmstu-rsoi/lab2-template) реализовать OAuth2 token-based
авторизацию.

* Для авторизации использовать OpenID Connect, в роли Identity Provider использовать стороннее решение.
* На Identity Provider настроить
  использование [Resource Owner Password flow](https://auth0.com/docs/authorization/flows/resource-owner-password-flow)
  (в одном запросе передается `clientId`, `clientSecret`, `username`, `password`).
* Все методы `/api/**` (кроме `/api/v1/authorize` и `/api/v1/callback`) на всех сервисах закрыть token-based
  авторизацией.
* В качестве токена использовать [JWT](https://jwt.io/introduction), для валидации токена
  использовать [JWKs](https://auth0.com/docs/security/tokens/json-web-tokens/json-web-key-sets), _запрос к Identity
  Provider делать не нужно_.
* JWT токен пробрасывать между сервисами, при получении запроса валидацию токена так же реализовать через JWKs.
* Убрать заголовок с именем пользователя и получать пользователя из JWT-токена.
* Если авторизация некорректная (отсутствие токена, ошибка валидации JWT токена, закончилось время жизни токена
  (поле `exp` в payload)), то отдавать 401 ошибку.
* В `scope` достаточно указывать `openid profile email`.

### Требования

1. Для автоматических прогонов тестов в файле [autograding.json](.github/classroom/autograding.json)
   и [classroom.yml](.github/workflows/classroom.yml) заменить `<variant>` на ваш вариант.
1. Код хранить на Github, для сборки использовать Github Actions.
1. Каждый сервис должен быть завернут в docker.
1. В classroom.yml дописать шаги на сборку, прогон unit-тестов.

### Пояснения

1. В роли Identity Provider можно использовать любое решение, вот несколько рабочих вариантов:
    1. [Okta](https://developer.okta.com/docs/guides/)
    2. [Auth0](https://auth0.com/developers)
2. Для получения metadata для OpenID Connect можно
   использовать [Well-Known URI](https://auth0.com/docs/security/tokens/json-web-tokens/locate-json-web-key-sets):
   `https://[base-server-url]/.well-known/openid-configuration`.
3. Из Well-Known metadata можно получить Issuer URI и JWKs URI.
4. Для реализации OAuth2 можно использовать сторонние библиотеки.

### Прием задания

1. При получении задания у вас создается fork этого репозитория для вашего пользователя.
2. После того как все тесты успешно завершатся, в Github Classroom на Dashboard будет отмечено успешное выполнение
   тестов.

### Варианты заданий

Распределение вариантов заданий аналогично [ЛР #2](https://github.com/bmstu-rsoi/lab2-template).
