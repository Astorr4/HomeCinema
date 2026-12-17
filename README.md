# HomeCinema

HomeCinema объединяет веб-интерфейс Lampa, TorrServer и Android-клиент для телефона и телевизора. Сервер разворачивается на своей машине. JacRed используется для поиска раздач. Установив Android-приложение, укажите HTTPS-адрес своего HomeCinema на первом экране.

## Android

Понадобятся JDK 17, Gradle 8.11.1 и Android SDK Platform 36 с Build Tools 35.0.0 или новее. Укажите путь к SDK через `ANDROID_HOME` или `android-tv/local.properties`.

```sh
gradle -p android-tv testDebugUnitTest assembleDebug
```

Файл для локальной установки появится в `android-tv/build/outputs/apk/debug/HomeCinemaTV-debug.apk`. Откройте в браузере Android адрес, который напечатал установщик, нажмите «Подключить приложение» на странице входа и подтвердите адрес в APK. В приложении его также можно ввести через «Адрес сервера» или удержанием кнопки меню пульта. APK подключается по HTTPS на порту 443 к домену или локальному IP этой установки.

Публичная сборка имеет идентификатор `org.homecinema.tv` и устанавливается отдельно от прежней частной сборки. Для обновлений публичной версии используйте один и тот же ключ подписи и повышайте `versionCode` в `android-tv/build.gradle`.

## Сервер

### Быстрая установка на виртуалку

На чистой ВМ с **Ubuntu Server 24.04 LTS** (amd64 или arm64) откройте интерактивный SSH-терминал. Выполните команду от root, при необходимости сначала войдите в root-оболочку через `sudo -i`.

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Astorr4/HomeCinema/main/install.sh)
```

Установщик предложит режим доступа и запросит пароль HomeCinema. Имя пользователя не требуется. Он разворачивает сборку Lampa с меню и стилями HomeCinema, TorrServer, локальный JacRed, прокси каталога TMDB и постеров, службу скачивания и подписанный APK. Настройки браузера и секреты входа создаются автоматически. Пока в локальном JacRed мало раздач, поиск обращается к публичному JacRed и Knaben. Для своего резервного JacRed задайте HTTPS-адрес в `JACRED_URL` в `/etc/homecinema/server.env` и перезапустите `homecinema-search`. Служебные порты слушают только loopback.

Чтобы обновить уже установленный HomeCinema, выполните от root:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Astorr4/HomeCinema/main/install.sh) --update
```

Обновление использует сохранённый адрес, пароль и сертификат. В LAN-режиме закрепите IP ВМ в DHCP, чтобы адрес и сертификат оставались действительными после перезагрузки.

Установщик выпускает `HomeCinema-server.apk` с адресом этой установки. Приложение при первом запуске сразу открывает её страницу входа. Скачайте APK по ссылке, которую напечатает установщик. В локальной сети для сертификата от установщика добавьте его CA в доверенные сертификаты Android. Серверный APK имеет идентификатор `org.homecinema.tv.server` и устанавливается рядом с универсальным. Ключ в `/etc/homecinema/android-signing` нужен для обновления этого APK, поэтому сохраните его вместе с резервной копией сервера.

При первом открытии новой установки существующие настройки Lampa заполняются адресами TorrServer, поиска и TMDB. То же происходит в APK после подключения к адресу HomeCinema и входа. На следующих запусках сохраняются ручные изменения.

Чтобы получать рейтинги Кинопоиска и IMDb для карточек TMDB, получите ключ в [личном кабинете PoiskKino](https://dashboard.poiskkino.dev/). При первой установке скрипт запросит его со скрытым вводом. Для автоматической установки передайте ключ через переменную окружения `POISKKINO_API_KEY`. Установщик сохранит его в `/etc/homecinema/server.env` и подключит службу рейтингов. Сохранённый ключ используется и при обновлении. На установленном сервере ключ можно также добавить в тот же файл и перезапустить `homecinema-tmdb`. Без ключа плагин показывает рейтинги из данных самой карточки.

- **С доменом.** Направьте A-запись на публичный IPv4 виртуалки. Если опубликована AAAA-запись, она тоже должна вести на эту виртуалку. Откройте входящие TCP-порты **80 и 443** для HTTPS и обновления сертификата. Установщик запросит домен и email для Let’s Encrypt.
- **В локальной сети.** Выберите частный IPv4 виртуалки и при желании укажите локальное DNS-имя, например `cinema.home.arpa`. Вариант с IP работает без DNS. Порт **443** нужен только клиентам вашей сети. Установщик либо создаст локальный CA и сертификат, либо применит ваш PEM-сертификат и ключ. Публичный сертификат созданного CA появится по пути `/etc/homecinema/tls/homecinema-lan-ca.crt`. Добавьте его в доверенное хранилище браузера или системы на клиенте. APK v1.17 принимает локальный CA, добавленный в доверенные сертификаты Android. Если телевизор не доверяет локальному CA, для приложения используйте локальное DNS-имя и сертификат, который Android уже считает доверенным, например сертификат для вашего домена, полученный через DNS-01.

Для доступа по SSH оставьте TCP **22** в пределах вашей сети администрирования. Виртуалке нужен исходящий доступ для загрузки пакетов, JacRed, каталога и пиров TorrServer.

| Нагрузка | vCPU | RAM | SSD | Канал до клиентов |
|---|---:|---:|---:|---:|
| Проверка установки, один поток до 1080p | 2 | 4 ГБ | 25 ГБ | от 30 Мбит/с |
| Домашнее использование, 1–2 потока 1080p | 2 | 4 ГБ | 25 ГБ | от 100 Мбит/с |
| 4K с высоким битрейтом или несколько зрителей | 4 | 8 ГБ | от 40 ГБ | 300 Мбит/с – 1 Гбит/с |

Это стартовые оценки для прямого воспроизведения. Запас зависит от битрейта и одновременно подключённых зрителей. Если скачиваете медиа или увеличиваете дисковый кеш TorrServer, выделите место отдельно. Поток 20 Мбит/с расходует около 9 ГБ исходящего трафика в час.

### Ручная установка

На Linux понадобятся Python 3.11+, NGINX с модулем `auth_request`, systemd, FFmpeg с `ffprobe`, Node.js 18+ и TorrServer. Для базовой конфигурации нужен один экземпляр TorrServer на `127.0.0.1:8090`. Адрес для клиентов принимает HTTPS через NGINX.

### Сборка веб-интерфейса

Из корня HomeCinema соберите браузерный декодер и подготовьте статические файлы. В примере указан коммит Lampa, на котором проверялась подготовка.

```sh
npm --prefix server/web/browser-audio ci
npm --prefix server/web/browser-audio run build
git clone https://github.com/yumata/lampa.git ../lampa-upstream
git -C ../lampa-upstream checkout a299315ae0c738e86c22c4b394dbddd7418cc699
python3 -B server/web/prepare_lampa.py ../lampa-upstream ../lampa-site
```

Скрипт подготовит новый каталог. Передайте его содержимое в `/var/www/lampa`. Публичный сборщик подключает библиотеку, голосовой поиск Android, меню скачивания, главы и браузерный декодер. Расширенные патчи каталога из прежнего развёртывания остаются в `server/web`. Для них нужна совместимая базовая сборка Lampa с дополнительными точками интеграции.

### Настройка

1. Создайте `/etc/homecinema`. Скопируйте `server/server.env.example` в `/etc/homecinema/server.env` и задайте `HOMECINEMA_ORIGIN`, например `https://cinema.example.test`. Укажите свой адрес JacRed через `JACRED_URL`, если используете собственный экземпляр.
2. Создайте пароль входа командой `sudo python3 server/create_login.py /etc/homecinema/password-login.json`. Она запросит пароль и сохранит только соль, хеш и ключ сессий в файле с правами `0600`.
3. Поместите Python-файлы из `server/` в `/opt/homecinema/`, а `server/aiostreams/lampa.py` в `/opt/homecinema/aiostreams/`. Установите в `/etc/systemd/system/` файлы `homecinema-password.service`, `homecinema-download.service`, `homecinema-catalog.service` из `server/` и `homecinema-aio-lampa.service` из `server/aiostreams/`. Выполните `sudo systemctl daemon-reload` и `sudo systemctl enable --now homecinema-password homecinema-download homecinema-catalog homecinema-aio-lampa`.
4. Скопируйте конфиги NGINX в `/etc/nginx/snippets/` под именами из таблицы. Создайте HTTPS-сайт на основе `server/nginx-site.conf.example` и укажите свой домен и сертификат. Проверьте конфигурацию командой `sudo nginx -t`, затем выполните `sudo systemctl reload nginx`.

| Файл в проекте | Имя в `/etc/nginx/snippets/` |
|---|---|
| `server/homecinema-password.conf` | `homecinema-auth-locations.conf` |
| `server/homecinema-download.conf` | `homecinema-download.conf` |
| `server/aiostreams/nginx-lampa.conf` | `homecinema-lampa.conf` |
| `server/aiostreams/nginx-proxy.conf` | `homecinema-aiostreams-proxy.conf` |

Откройте корневой адрес в браузере, войдите с созданным паролем и проверьте поиск в Lampa. Приложение Android использует тот же адрес и пароль. Python-сервисы, TorrServer и дополнительные индексаторы слушают локальные порты.

### Дополнительные интеграции

- **Jackett и Prowlarr.** Задайте их адреса в `server.env`. Через `systemctl edit homecinema-catalog` добавьте в секцию `[Service]` строки `LoadCredential=jackett-api-key:/etc/homecinema/jackett-api-key` и `LoadCredential=prowlarr-api-key:/etc/homecinema/prowlarr-api-key` для подключаемых индексаторов. Сами файлы ключей храните на сервере с правами `0600`.
- **AIOStreams.** Каталог работает без профиля AIOStreams. Для дополнительного поиска разверните `server/aiostreams/compose.yaml`. Скопируйте `server/aiostreams/.env.example` в `.env` в той же папке, укажите свой адрес и создайте секрет по документации AIOStreams. Передайте профиль через `LoadCredential=aiostreams-profile:/etc/homecinema/aiostreams-profile.json` в настройках `homecinema-aio-lampa`. Профиль содержит `uuid`, `password` и `encryptedPassword`. [AIOStreams](https://github.com/Viren070/AIOStreams)
- **Отдельный экземпляр TorrServer для анализа.** При необходимости задайте `HOMECINEMA_PROBE_URL=http://127.0.0.1:18091` в `server.env`. На выделенном экземпляре анализатор удаляет временные записи после проверки. Основной экземпляр используется для воспроизведения.

## Подписанный релиз

Соберите `gradle -p android-tv assembleRelease` и подпишите результат своим ключом. Скрипт PowerShell `android-tv/package-release.ps1` принимает пути к Java, Android Build Tools, хранилищу ключа и файлу пароля. Для следующей версии передайте ему предыдущий подписанный APK через `-PreviousApk`, если его нет в `android-tv/build/release`.

В GitHub Releases добавляются подписанный APK и примечания к выпуску. Для обновлений прямо из приложения используйте `server/publish_android_tv.py --root /var/www/lampa APK latest.json` на HTTPS-сервере. Скрипт проверяет контрольную сумму перед размещением.

## Проверки и лицензии

```sh
PYTHONPATH=server python3 -B -m unittest discover -s server/aiostreams
node --test server/web/homecinema-catalog.test.cjs
```

Условия сторонних компонентов и ссылки на исходники перечислены в [THIRD-PARTY.md](THIRD-PARTY.md). Перед выпуском модифицированной Lampa или APK сохраните уведомления соответствующих компонентов и выполните их условия распространения.
