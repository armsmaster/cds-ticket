# CDS Desk · развёртывание

Ветка `prod` содержит конфигурацию запуска. Образы приложения версии 1.0.1 рассчитаны на Linux x86-64. Нужны Docker Engine и Docker Compose v2. Исходный код, тесты и описание полей доступны в [main](https://github.com/armsmaster/cds-ticket/tree/main).

## Первый запуск

```sh
git clone --branch prod --single-branch https://github.com/armsmaster/cds-ticket.git
cd cds-ticket
cp .env.example .env
chmod 600 .env
```

В `.env` задайте длинный уникальный `POSTGRES_PASSWORD`. Сгенерировать его можно командой `openssl rand -hex 32`. Для автоматического заполнения реквизитов задайте `PORTFOLIO` и `DEALER`. Альтернативно их можно ввести при выпуске.

По умолчанию Compose использует Docker Hub. Если у Nexus отдельный Docker-коннектор, задайте его адрес в `.env`. Например, для порта 5000 подойдёт такая настройка.

```dotenv
DOCKER_REGISTRY=nexus.example.org:5000
```

Указывайте адрес Docker Registry, без схемы и завершающего слеша. При маршрутизации по пути включите путь в префикс, например `nexus.example.org/repository/docker-hub`, только если такой маршрут настроен администратором. Если в Docker Engine уже настроен прозрачный registry mirror, можно оставить `docker.io`. При необходимости выполните `docker login nexus.example.org:5000`. Корневой сертификат внутреннего центра сертификации должен быть доверенным для Docker Engine.

```sh
docker compose config --images
docker compose pull
docker compose up -d --no-build --wait
docker compose ps
curl -fsS http://127.0.0.1:8080/api/health
```

В списке образов проверьте префикс у всех трёх записей.

- `edwardgordin/cds-ticket-api:1.0.1`
- `edwardgordin/cds-ticket-web:1.0.1`
- `library/postgres:17-alpine`

Откройте [интерфейс](http://127.0.0.1:8080) на хосте. При смене `WEB_PORT` замените 8080 в адресах. Для удалённого доступа используйте SSH-туннель или внутренний HTTPS reverse proxy с контролем доступа. По умолчанию опубликован только веб-порт на 127.0.0.1. У API и PostgreSQL нет прямых портов на хосте.

## Настройки

| Переменная | Назначение |
| --- | --- |
| `APP_USER`, `APP_PASSWORD` | Общая учётная запись Basic Auth для API и документов. При пустом пароле доступ открыт любому, кто может подключиться к веб-порту. Для сетевого доступа настройте авторизацию и HTTPS. |
| `BIND_ADDRESS`, `WEB_PORT` | Адрес и порт веб-интерфейса. По умолчанию 127.0.0.1 и 8080. |
| `BANK_NAME` | Владелец при отсутствии поля в отчёте. Для нескольких владельцев лучше оставить пустым. |
| `BANK_FORMS` | Для владельца из BANK_NAME можно задать имена через вертикальную черту. Например, `Банк\|Банка\|Банку\|Bank` задаёт именительный, родительный, дательный падежи и часть имени файла. В остальных случаях используется «участник». |
| `CLOSED_DAYS`, `OPEN_DAYS` | Дополнительно нерасчётные и рабочие даты через запятую в формате ГГГГ-ММ-ДД. Сверяйте график с [календарём НКЦ](https://www.nationalclearingcentre.ru/rates/settleDates). Без исключений переносятся только субботы и воскресенья. |
| `XML_ALIASES` | Дополнительные имена полей через запятую, например `DealNum=clearing,PricePUF=puf`. См. [описание XML](https://github.com/armsmaster/cds-ticket/tree/main#xml). |
| `CDS_VERSION` | Единый тег API и веб-интерфейса. При обновлении проверьте значение в действующем .env. |
| `PG_TAG` | Версия PostgreSQL. Для существующего тома используйте ту же основную версию. |

После изменения настроек выполните `docker compose up -d --no-build --wait`. Пароль роли PostgreSQL задаётся только при инициализации пустого тома. Изменение одной переменной в существующей установке пароль в базе не меняет.

## Обновление и резервные копии

Данные сделок и сами DOCX находятся в одном именованном томе `pgdata`. Сохраняйте имя Compose-проекта между обновлениями. Обычная остановка `docker compose down` сохраняет том. Опция `-v` удаляет его.

Пример резервного копирования для Linux. Храните дамп и .env в защищённом месте отдельно от репозитория.

```sh
umask 077
docker compose exec -T db pg_dump -U cds -d cds -Fc > ../cds-backup.dump
docker compose exec -T db pg_restore --list < ../cds-backup.dump
git pull --ff-only
# Сверьте CDS_VERSION в .env с новой .env.example
docker compose pull
docker compose up -d --no-build --wait
```

Для восстановления в новую пустую базу сначала запустите только PostgreSQL, затем восстановите дамп и запустите приложение.

```sh
docker compose up -d --no-build --wait db
docker compose exec -T db pg_restore --exit-on-error --no-owner -U cds -d cds < ../cds-backup.dump
docker compose up -d --no-build --wait
```
