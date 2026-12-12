# BionicPRO Architecture - Задание 1

Реализация безопасной аутентификации с использованием Keycloak, PKCE flow и session-based архитектуры.

## Архитектура

```
┌──────────────┐
│   Frontend   │ (React, NO tokens)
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
      └──────► Keycloak (Identity Provider)
```

## Компоненты

1. **Frontend** (React) - порт 3000
   - PKCE flow без прямой работы с токенами
   - Session cookie для аутентификации

2. **bionicpro-auth** (FastAPI) - порт 8000
   - Обмен PKCE code на токены
   - Хранение токенов в Redis
   - Автоматический refresh токенов
   - Session rotation

3. **Keycloak** - порт 8080
   - Identity Provider
   - PKCE validation
   - User management

4. **Redis** - порт 6390
   - Session storage
   - Token storage

5. **PostgreSQL** - порт 5433
   - Keycloak database

## Быстрый старт

### 1. Запуск всех сервисов:

```bash
docker-compose up -d
```

Это запустит:
- Keycloak (http://localhost:8080)
- bionicpro-auth (http://localhost:8000)
- Redis (localhost:6390)
- Frontend (http://localhost:3000)

### 2. Проверка статуса:

```bash
docker-compose ps
```

Все сервисы должны быть в состоянии "Up".

### 3. Первый вход:

1. Откройте http://localhost:3000
2. Нажмите "Login"
3. Войдите с тестовым пользователем:
   - Username: `testuser`
   - Password: `testpassword`

## Тестирование

### Проверка PKCE flow:

1. Откройте DevTools → Network
2. Нажмите "Login"
3. Найдите запрос к Keycloak `/auth`:
   ```
   code_challenge: <base64url encoded>
   code_challenge_method: S256
   state: <random string>
   ```
4. После логина найдите POST `/auth/callback`:
   ```json
   {
     "code": "...",
     "code_verifier": "...",
     "redirect_uri": "http://localhost:3000/callback"
   }
   ```
5. Проверьте cookie в DevTools → Application → Cookies:
   - `bionicpro_session` должна быть HttpOnly

### Проверка безопасности токенов:

```javascript
// Откройте DevTools → Console
document.cookie
// НЕ должен показывать bionicpro_session (HttpOnly)

localStorage.getItem('access_token')  // null
sessionStorage.getItem('access_token') // null
```

**Токены нигде не доступны во фронтенде! ✅**

### Проверка Redis сессий:

```bash
# Подключиться к Redis
docker-compose exec redis redis-cli

# Показать все сессии
KEYS session:*

# Показать конкретную сессию
GET session:<session_id>

# Проверить TTL
TTL session:<session_id>
```

## API Documentation

После запуска bionicpro-auth доступна интерактивная документация:
- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc

### Основные endpoints:

- `POST /auth/callback` - Обмен code на сессию (PKCE)
- `GET /auth/session` - Информация о сессии
- `GET /auth/me` - Информация о пользователе
- `GET /auth/token` - Валидный access_token (для других сервисов)
- `POST /auth/logout` - Выход

## Keycloak Admin

- URL: http://localhost:8080/admin
- Username: `admin`
- Password: `admin`

### Настройки токенов:

Realm Settings → Tokens:
- Access Token Lifespan: **2 minutes**
- SSO Session Idle: **1 hour**
- SSO Session Max: **10 hours**

## Переменные окружения

### Frontend (.env):
```env
REACT_APP_AUTH_URL=http://localhost:8000
REACT_APP_API_URL=http://localhost:8000
REACT_APP_KEYCLOAK_URL=http://localhost:8080
REACT_APP_KEYCLOAK_REALM=reports-realm
REACT_APP_KEYCLOAK_CLIENT_ID=reports-frontend
```

### bionicpro-auth (.env):
```env
KEYCLOAK_SERVER_URL=http://keycloak:8080
KEYCLOAK_REALM=reports-realm
KEYCLOAK_CLIENT_ID=reports-frontend
REDIS_HOST=redis
REDIS_PORT=6379
FRONTEND_URL=http://localhost:3000
SESSION_SECRET_KEY=your-secret-key-change-in-production
SESSION_MAX_AGE=3600
ACCESS_TOKEN_MAX_AGE=120
SECURE_COOKIES=false
```

## Остановка и очистка

```bash
# Остановить все сервисы
docker-compose down

# Остановить и удалить volumes (очистка данных)
docker-compose down -v
```

## Troubleshooting

### Frontend не подключается к bionicpro-auth:
- Проверьте `REACT_APP_AUTH_URL` в переменных окружения
- Убедитесь что bionicpro-auth запущен: `docker-compose ps`

### Keycloak возвращает ошибку redirect_uri:
- Проверьте что в Keycloak настроен `http://localhost:3000/callback` в Valid Redirect URIs
- Пересоздайте контейнер: `docker-compose up -d --force-recreate keycloak`

### Redis connection refused:
- Проверьте что Redis запущен: `docker-compose ps redis`
- Проверьте что порт 6390 не занят: `lsof -i :6390`

### Session cookie не устанавливается:
- Проверьте что frontend и bionicpro-auth на одном домене (оба localhost)
- Проверьте CORS настройки в bionicpro-auth

## Задачи

- [x] Задача 1: Настройка Keycloak
- [x] Задача 2: PKCE реализация
- [x] Задача 3: Сервис bionicpro-auth + обновление фронтенда

Подробная документация по каждой задаче в директории `Task1/`.

## Security Features

✅ **PKCE** - Защита от перехвата authorization code  
✅ **HTTP-only Cookies** - Защита от XSS  
✅ **SameSite=Lax** - Защита от CSRF  
✅ **Session Rotation** - Защита от session fixation  
✅ **State Parameter** - CSRF защита при auth flow  
✅ **Secure Cookies** - HTTPS only в production  
✅ **Auto Token Refresh** - Прозрачное обновление токенов  
✅ **Redis TTL** - Автоматическое удаление истекших сессий  

## Следующие шаги

Для production deployment:
1. Измените `SESSION_SECRET_KEY` на случайную строку
2. Установите `SECURE_COOKIES=true`
3. Настройте `REDIS_PASSWORD`
4. Используйте Redis Cluster для HA
5. Настройте HTTPS
6. Добавьте rate limiting
7. Настройте мониторинг и логирование
