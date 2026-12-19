# PostgreSQL для системы бронирования отелей

Разворачивать как релиз `postgres` в одном namespace с приложениями:
они подключаются к `postgres:5432`. До установки в этом namespace должен
существовать Secret `postgres-admin` с ключом `password`. Для диска нужен
доступный StorageClass: по умолчанию используется класс кластера, другой можно
указать в `storage.className`.

Чарт запускает PostgreSQL с постоянным диском и создаёт базы приложений
до выполнения их миграций.

## Порядок запуска

Из корня проекта, после создания namespace и подключения kubectl к кластеру:

```bash
bash helm/postgres/create-secrets.sh test
helm upgrade --install postgres helm/postgres -n test --wait --timeout 5m
```

Скрипт создаёт только отсутствующие Secret; повторный запуск оставляет их
пароли неизменными. После запуска PostgreSQL чарт создаёт три базы и их
пользователей. Затем устанавливаются чарты приложений с опубликованными
образами: для Reservation, Payment и Loyalty Helm сначала выполняет Alembic,
а для Reservation и Loyalty ещё загружает начальные данные из `seed.sql`.
Повторное заполнение не перезаписывает существующие записи.
