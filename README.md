# Arc Community Bot (HTTP)

Автоматизация [community.arc.io](https://community.arc.io) **без браузера** — только HTTP-запросы, как в DevTools (Fetch/XHR).

Платформа построена на **Gradual** (GraphQL + CDP analytics). По перехваченным HAR:

| Действие | Эндпоинт |
|----------|----------|
| API | `POST https://community.arc.io/api/graphql` |
| Keep-alive | `GET https://community.arc.io/api/user/ping?t=...` |
| Просмотр видео | `POST https://cdp.gradual-api.com/capture` (`Video Viewed`) |
| Вход | `mutation tenantUserSignIn` + magic link на email |

**Важно:** на сайте **passwordless** (ссылка в письме), не логин/пароль формы.  
Поле `email_password` в конфиге — **пароль приложения IMAP** для чтения письма.

## Установка

```bash
cd d:\arc_community
py -3 -m pip install -r requirements.txt
copy .env.example .env
copy config.yaml.example config.yaml
copy data\mail.txt.example data\mail.txt
copy data\proxies.txt.example data\proxies.txt
```

Либо JSON: `copy data\accounts.json.example data\accounts.json`

**mail.txt** — одна строка = один аккаунт (`email:password`).  
**proxies.txt** — та же нумерация строк: 1-я почта получает 1-й прокси.

Сгенерируйте ключ шифрования и вставьте в `.env`:

```bash
py -3 -c "from crypto import generate_key; print(generate_key())"
# → DB_ENCRYPTION_KEY=...
```

Отредактируйте `data/mail.txt` (и при необходимости `data/proxies.txt`) — **одна строка = один email = один профиль в БД**.

При первом запуске данные импортируются в `data/arc.db`. После логина **cookies сохраняются** (опционально зашифрованы) в БД и подставляются при следующем запуске (без повторного письма).

## HTTP: curl_cffi + Сербия (RS)

Запросы идут через **curl_cffi** (TLS fingerprint Chrome), не через `requests`.

В логах при первом запросе аккаунта видно сербский контекст:

```
RS fingerprint → Accept-Language=sr-RS,sr;q=0.9,... | x-locale=sr | tz=Europe/Belgrade | country=RS | proxy=gate...:10000
```

| Где | Что |
|-----|-----|
| Заголовки | `Accept-Language: sr-RS,...`, `x-locale: sr` |
| Login/signup | `userTrafficData.locale/timezone/country` = RS |
| CDP video | `context.browser_language`, `timezone`, `country` = RS |

### Резидентный прокси Сербия

**Вариант A** — готовая строка в `.env`:

```env
SERBIA_PROXY_URL=http://USER-country-rs-session-{session}:PASS@gate.provider.com:10000
```

`{session}` подставляется стабильно на профиль (`sticky_per_profile`).

**Вариант B** — шаблон в `config.yaml` → `proxy` + `PROXY_PASSWORD` в `.env`.

Прокси на конкретном аккаунте в БД имеет приоритет (хранится зашифрованным при `DB_ENCRYPTION_KEY`).

## База данных

| Таблица | Содержимое |
|---------|------------|
| `profiles` | email (unique), IMAP-пароль, поля профиля, proxy |
| `sessions` | cookies + session context, **1:1** с `profile_id` |

Шифруются (Fernet, `DB_ENCRYPTION_KEY`): `email_password`, `proxy`, при `encrypt_sessions: true` — JSON cookies.

Путь: `DATABASE_PATH` в `.env` (по умолчанию `data/arc.db`).

Добавление аккаунта: допишите объект в `data/accounts.json` и удалите `data/arc.db` **или** вызовите из Python:

```python
from database import get_store, ProfileRecord
store = get_store("data/arc.db")
store.upsert_profile(ProfileRecord(email="...", email_password="..."))
```

## Письмо Sign in (из HAR)

| Поле | Значение |
|------|----------|
| Тема | `Sign in to Arc House` |
| От | `Arc Community <noreply@arc.network>` |
| Кнопка | `<a class="link-button" href="https://community.arc.io/l/...">Sign in</a>` |

Бот извлекает `href` кнопки и делает GET (редирект на callback, cookies в БД).  
Эталон: `captured/signin_email.json`.

## Настройка почты (IMAP)

| Провайдер | Действие |
|-----------|----------|
| Gmail | [Пароли приложений](https://myaccount.google.com/apppasswords) |
| Mail.ru | Настройки → Пароли для внешних приложений |
| Yandex | Почта → Пароли приложений |

## Запуск (без CLI-флагов)

Все режимы — в `config.yaml` → `bot.run`:

```yaml
bot:
  run:
    register: true          # регистрация с рандомным сербским профилем
    fill_profile: false
    daily: true
    engage: true
  registration:
    randomize_profile: true   # имя, фамилия, должность, компания
    female_name_chance: 0.45
    save_to_database: true    # сохранить в data/arc.db
```

```bash
py -3 main.py
```

## Перехват запросов (DevTools)

1. Откройте Chrome → `https://community.arc.io`
2. **F12** → вкладка **Network**
3. Фильтр: `Fetch/XHR` или поиск `graphql`
4. Выполните действие (комментарий, Save профиля, лайк)
5. ПКМ на запрос → **Copy** → **Copy as cURL (bash)**

### Обновление GraphQL

```python
from utils.curl import export_curl_to_python
print(export_curl_to_python(open("request.curl").read()))
```

Скопируйте `query` и `variables` в `graphql_operations.py` → `OPERATIONS`.

Или экспортируйте HAR (как ваши файлы) и запустите:

```bash
py -3 tools/extract_graphql.py path/to/file.har
```

Готовые операции из ваших HAR лежат в `captured/operations.json`.

### Заголовки из HAR

Обязательные для GraphQL:

- `x-client` — `Gradual - v3.94.0`
- `x-tenant-id` — `688b1c42d1f8bff20fcac7a4`
- `x-session-id`, `x-request-id`, `x-nonce` — генерируются в `ArcAPIClient`

**CapSolver:** задайте `CAPSOLVER_API_KEY` в `.env` — бот сам решает Turnstile (`AntiTurnstileTaskProxyLess`) и CF Challenge (`AntiCloudflareTask` + ваш RS-прокси). Токен уходит в заголовок `x-captcha-token`, cookies `cf_clearance` — в сессию.

## Структура проекта

```
config.py           # Config, .env + yaml + загрузка из БД
database.py         # SQLite: profiles + sessions (cookies)
data/accounts.json  # источник профилей (email 1:1)
email_verifier.py   # IMAP → magic link / OTP
api_client.py       # ArcAPIClient, cookies persist
bot.py              # Bot, рандомизация
main.py             # запуск без CLI
graphql_operations.py
captured/operations.json
utils/curl.py       # export_curl_to_python()
```

## Что ещё перехватить

В ваших HAR **нет** (нужен новый экспорт при действии в UI):

- сохранение профиля (`profilesave` — только SearchLocation)
- лайк / комментарий / ответ
- друзья / личные сообщения
- `verifyPasswordlessToken` (если callback по ссылке не ставит cookie)

## Капча

При капче: сначала CapSolver (до 2 попыток на запрос). Если ключ не задан или решение не удалось — остановка при `CAPTCHA_STOP=true`.

Опционально в `config.yaml` → `captcha.turnstile_site_key` (sitekey из DevTools, если не парсится из HTML).

## Прокси

```yaml
accounts:
  - email: ...
    email_password: ...
    proxy: http://user:pass@host:8080
```

или `GLOBAL_PROXY` в `.env`.

## Лицензия / ответственность

Используйте только в рамках правил платформы и законодательства. Скрипт предназначен для своих аккаунтов и отладки API.
