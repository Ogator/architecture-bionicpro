# BionicPRO Architecture

Микросервисная архитектура для системы управления протезированием с безопасной аутентификацией через Keycloak.

## Архитектура

```
┌──────────────┐
│   Frontend   │ (React)
│              │
│  Session     │
│  Cookie Only │
└──────┬───────┘
       │ credentials: 'include'
       │
       ▼
┌──────────────────┐
│ bionicpro-auth   │ (FastAPI)
│                  │
│ - Session Mgmt   │
│ - Token Storage  │
│ - Auto Refresh   │
└─────┬──────┬─────┘
      │      │
      │      └──────► Redis (Sessions)
      │
      ▼
┌──────────────┐
│   Keycloak   │ (Identity Provider)
│              │
│ - OIDC/OAuth │
│ - PKCE       │
└──────────────┘
```

## Компоненты

### 1. Keycloak
Identity Provider с поддержкой OpenID Connect и OAuth 2.0.

- **Image**: `playaru/keycloak-russian:21.1.2` (кастомный образ с российскими OAuth провайдерами)
- **URL**: http://localhost:8080
- **Admin Console**: http://localhost:8080/admin
  - Username: `admin`
  - Password: `admin`
- **Realm**: `reports-realm`
- **Client**: `reports-frontend` (Public, PKCE enabled)
- **User Federation**: LDAP integration для внешних пользователей
- **MFA**: OTP (TOTP) обязателен для всех пользователей
- **Identity Brokering**: Яндекс ID OAuth 2.0 интеграция

**Примечание**: Стандартный Keycloak OIDC провайдер не подходит для Яндекс OAuth, т.к. принудительно добавляет `openid` scope, который Яндекс не поддерживает. Используется кастомный образ [keycloak-russian-providers](https://github.com/playa-ru/keycloak-russian-providers) с нативным провайдером для Яндекса.

### 2. OpenLDAP
LDAP сервер для хранения пользователей и групп представительства.

- **Port**: 389 (LDAP), 636 (LDAPS)
- **Base DN**: `dc=example,dc=com`
- **Admin DN**: `cn=admin,dc=example,dc=com`
- **Admin Password**: `admin`
- **Structure**:
  - `ou=People` - пользователи
  - `ou=Groups` - группы/роли

### 3. bionicpro-auth
FastAPI сервис для управления аутентификацией и сессиями.

- **URL**: http://localhost:8000
- **Endpoints**:
  - `GET /auth/health` - health check
  - `POST /auth/callback` - OAuth callback (PKCE)
  - `GET /auth/me` - текущий пользователь
  - `POST /auth/logout` - выход

### 4. Redis
Хранилище для сессий с автоматическим TTL.

- **Port**: 6390 (внешний)
- **TTL**: session = 1 час, access_token = 2 мин

### 5. Frontend
React приложение с TypeScript.

- **URL**: http://localhost:3000
- **Аутентификация**: PKCE flow через bionicpro-auth
- **Tokens**: НЕ хранятся во фронтенде

## Быстрый старт

### Требования

- Docker
- Docker Compose

### Запуск

```bash
# Клонировать репозиторий
git clone <repository-url>
cd architecture-bionicpro
```

Чтобы запустить весь проект одной командой, включите профиль `reports`. Вместе с фронтендом и сервисами аутентификации запустятся API отчётов, Airflow, его база метаданных, CRM DB, ClickHouse, MinIO и Nginx для скачивания PDF.

```bash
docker compose --profile reports up -d --build
```

Для запуска фронтенда и сервисов аутентификации используйте базовую команду Compose.

```bash
docker compose up -d --build
```

Для работы только с DAG укажите Airflow как целевой сервис. Compose поднимет и его зависимости.

```bash
docker compose up -d --build airflow
```

Интерфейс Airflow доступен на `http://localhost:8081`. Загрузка учебной телеметрии и проверка витрины описаны в [инструкции по подготовке отчётов](airflow/README.md).

API отчётов доступен на `http://localhost:8001/reports`, OpenAPI — на `http://localhost:8001/docs`. API возвращает ссылку на PDF в Nginx (`http://localhost:8082`). MinIO хранит файлы во внутренней сети Compose. При запуске профиля `reports` сервис `reports-demo-setup` автоматически связывает учебные аккаунты Keycloak и LDAP с данными CRM. [Инструкция по API отчётов и кешированию](bionicpro-reports/README.md).

Консоль MinIO доступна на `http://localhost:9001`. Для входа используйте `MINIO_ROOT_USER` и `MINIO_ROOT_PASSWORD`. Значения для учебного стенда по умолчанию заданы в `docker-compose.yaml`.

Чтобы скачать PDF, откройте `http://localhost:3000`, войдите под учебным аккаунтом и нажмите **Download PDF**. Без дат запрашивается отчёт за последний опубликованный день. Для проверки с учебными сигналами опубликуйте 24 февраля 2025 года через Airflow и укажите эту дату в обоих полях. [Другие даты с учебной телеметрией](#даты-отчётов-с-учебной-телеметрией).

### Проверка работоспособности

```bash
docker compose ps

# Keycloak
curl http://localhost:8080

# bionicpro-auth
curl http://localhost:8000/auth/health

# Frontend
open http://localhost:3000
```

## Переменные окружения

### bionicpro-auth (.env)

```env
# Keycloak
KEYCLOAK_SERVER_URL=http://keycloak:8080
KEYCLOAK_REALM=reports-realm
KEYCLOAK_CLIENT_ID=reports-frontend

# Redis
REDIS_HOST=redis
REDIS_PORT=6379

# Session
SESSION_SECRET_KEY=your-secret-key-change-in-production
SESSION_MAX_AGE=3600
ACCESS_TOKEN_MAX_AGE=120

# Security
SECURE_COOKIES=false  # true в production (HTTPS only)
FRONTEND_URL=http://localhost:3000
```

### Frontend (.env)

```env
REACT_APP_AUTH_URL=http://localhost:8000
REACT_APP_API_URL=http://localhost:8001
REACT_APP_KEYCLOAK_URL=http://localhost:8080
REACT_APP_KEYCLOAK_REALM=reports-realm
REACT_APP_KEYCLOAK_CLIENT_ID=reports-frontend
```

Compose передаёт адреса сервисов при сборке фронтенда. Если меняете порт API через `BIONICPRO_REPORTS_PORT`, пересоберите фронтенд с тем же значением. Порт Nginx задаётся через `BIONICPRO_REPORTS_CDN_PORT`. URL для скачивания определяет API.

## Тестовые пользователи

### Локальные пользователи (Keycloak)

| Username    | Password      | Role           |
|-------------|---------------|----------------|
| user1       | password123   | user           |
| user2       | password123   | user           |
| admin1      | admin123      | administrator  |
| prothetic1  | prothetic123  | prothetic_user |
| prothetic2  | prothetic123  | prothetic_user |
| prothetic3  | prothetic123  | prothetic_user |

### LDAP пользователи (OpenLDAP)

| Username     | Password | Group          |
|--------------|----------|----------------|
| john.doe     | password | prothetic_user |
| jane.smith   | password | user           |
| alex.johnson | password | prothetic_user |

### Даты отчётов с телеметрией

Даты получены из исходного [olap.csv](olap-db/olap.csv) по привязкам из [demo_accounts.json](bionicpro-reports/demo_accounts.json). Чтобы воспроизвести отчёты на новом стенде, выполните [backfill Airflow за весь учебный период](airflow/README.md#загрузка-учебных-данных-за-прошлые-дни).

За 24 февраля 2025 года сигналы есть у всех девяти аккаунтов. Остальные даты с сигналами перечислены в таблице.

| Аккаунт | Февраль 2025 | Март 2025 |
| --- | --- | --- |
| `user1` | 26 | 4, 5, 8, 10, 14, 15, 24 |
| `user2` | — | 3, 7, 8, 10, 14, 17, 20, 21, 22 |
| `admin1` | 23, 26 | 1, 2, 4, 5, 6, 9, 11, 16, 19, 21 |
| `prothetic1` | 26 | 1, 2, 3, 10, 20, 23 |
| `prothetic2` | — | 15, 16, 17, 18, 22, 24, 25 |
| `prothetic3` | — | 5, 7, 11, 14, 18, 22, 24 |
| `john.doe` | 25, 27, 28 | 6, 7, 9, 12, 16, 17, 20, 21 |
| `jane.smith` | 25, 28 | 2, 4, 5, 7, 10, 11, 12, 13, 22 |
| `alex.johnson` | 25 | 3, 4, 5, 6, 8, 9, 11, 12, 17, 21, 24 |

После backfill можно запросить отчёт за любой день с 23 февраля по 25 марта 2025 года включительно. За период с сигналами скачивается PDF. Если сигналов за весь выбранный период нет, страница покажет сообщение об этом.

## Настройка Keycloak

### Доступ к Admin Console
1. Открыть http://localhost:8080/admin
2. Логин: `admin` / `admin`
3. Выбрать realm: `reports-realm`

### Настройки токенов
Realm Settings → Tokens:
- **Access Token Lifespan**: 2 minutes
- **SSO Session Idle**: 1 hour
- **SSO Session Max**: 10 hours

### Client настройки
Clients → `reports-frontend`:
- **Access Type**: public
- **Valid Redirect URIs**: `http://localhost:3000/*`
- **Web Origins**: `http://localhost:3000`
- **PKCE Code Challenge Method**: S256

## Остановка и очистка

```bash
# Остановить проект, включая сервисы отчётности
docker compose --profile reports down

# Остановить и удалить volumes (очистка данных)
docker compose --profile reports down -v

# Пересоздать конкретный сервис
docker compose up -d --force-recreate <service-name>
```

## Troubleshooting

### Frontend не подключается к bionicpro-auth
- Проверьте `REACT_APP_AUTH_URL` в `.env`
- Убедитесь что bionicpro-auth запущен: `docker-compose ps bionicpro-auth`
- Проверьте логи: `docker-compose logs bionicpro-auth`

### Keycloak возвращает ошибку redirect_uri
- Проверьте Valid Redirect URIs в Keycloak client settings
- Должно быть: `http://localhost:3000/*` и `http://localhost:3000/callback`

### Redis connection refused
- Проверьте статус: `docker-compose ps redis`
- Проверьте порт: `lsof -i :6390`

### Session cookie не устанавливается
- Проверьте что frontend и bionicpro-auth на одном домене (оба localhost)
- Проверьте CORS настройки в bionicpro-auth
- В DevTools → Application → Cookies проверьте наличие `bionicpro_session`

## Security Features

- **PKCE (Proof Key for Code Exchange)** - защита от перехвата authorization code
- **HTTP-only Cookies** - защита от XSS атак
- **SameSite=Lax** - защита от CSRF атак
- **Session Rotation** - защита от session fixation
- **State Parameter** - дополнительная CSRF защита
- **Auto Token Refresh** - прозрачное обновление токенов
- **Redis TTL** - автоматическое удаление истекших сессий
- **Secure Cookies** - HTTPS only в production
- **MFA (OTP)** - обязательная двухфакторная аутентификация через TOTP
- **LDAP Integration** - централизованное управление пользователями
- **Identity Brokering** - федерация с внешними IdP (Яндекс ID)

## Production Checklist

Перед развертыванием в production:

- [ ] Измените `SESSION_SECRET_KEY` на случайную строку
- [ ] Установите `SECURE_COOKIES=true`
- [ ] Настройте `REDIS_PASSWORD`
- [ ] Используйте Redis Cluster для высокой доступности
- [ ] Настройте HTTPS для всех сервисов
- [ ] Добавьте rate limiting
- [ ] Настройте мониторинг (Prometheus, Grafana)
- [ ] Настройте централизованное логирование
- [ ] Включите JWT signature verification
- [ ] Настройте backup для Redis
- [ ] Измените Keycloak admin credentials

## Технологии

- **Keycloak 21.1** - Identity Provider
- **FastAPI 0.104** - Python web framework
- **Redis 7** - In-memory data store
- **React 18** - Frontend framework
- **TypeScript** - Type-safe JavaScript
- **PostgreSQL 14** - Keycloak database
- **Docker** - Containerization
