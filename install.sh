#!/usr/bin/env bash
set -Eeuo pipefail
umask 022

repo=https://github.com/Astorr4/HomeCinema.git
lampa_commit=a299315ae0c738e86c22c4b394dbddd7418cc699
jacred_repo=https://github.com/jacred-fdb/jacred.git
jacred_commit=80929edc2749da67e997e06e6680c5dd3ae3ca42
torr_release=MatriX.152
apk_release=v1.20
apk_code=21
apk_sha=8d007f44a931e742eaa2abef0010c9fe69af3a39386365a3f29eced5cabbc859
server_apk_sha=48edc2dd6657bbee2fb5ea2013b205d845baea7e04694a6da86a04978cc476b4
config=/etc/homecinema
state=$config/installer-state
app=/opt/homecinema
web=/var/www/lampa
acme=/var/lib/homecinema-acme
site=/etc/nginx/sites-available/homecinema.conf
enabled_site=/etc/nginx/sites-enabled/homecinema.conf
units=(homecinema-torrserver homecinema-password homecinema-download homecinema-search homecinema-tmdb homecinema-catalog homecinema-aio-lampa)
snippets=(homecinema-auth-locations homecinema-download homecinema-lampa homecinema-aiostreams-proxy)

fail() { printf 'Ошибка: %s\n' "$*" >&2; exit 1; }
say() { printf '\n%s\n' "$*"; }

if [[ ${1:-} == --help ]]; then
    printf '%s\n' 'Установка HomeCinema на Ubuntu Server 24.04 LTS (amd64/arm64).' \
        'Запустите от root в интерактивном терминале. Для обновления используйте --update.'
    exit 0
fi
update=no
case "$#:${1:-}" in
    0:) ;;
    1:--update) update=yes ;;
    *) fail 'Допустимы параметры --help и --update.' ;;
esac
[[ $EUID == 0 ]] || fail 'Откройте root-оболочку (sudo -i) и повторите команду.'
[[ -r /etc/os-release ]] || fail 'Не удалось определить дистрибутив.'
# shellcheck source=/dev/null
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 && -d /run/systemd/system ]] ||
    fail 'Нужна виртуальная машина с Ubuntu Server 24.04 LTS и systemd.'
case $(uname -m) in
    x86_64) arch=amd64; torr_sha=0bb8209079ce8a4babe0ff07f3b92cea01bfe93c8741ecdc1b62d6e250e457bb ;;
    aarch64) arch=arm64; torr_sha=4c4de4e0a3f3ecf7ad1efe233cf0287043e35381f1caa8a225dfa89a46c4b7d9 ;;
    *) fail 'Поддерживаются только amd64 и arm64.' ;;
esac
[[ -t 1 ]] || fail 'Запустите установщик в интерактивном SSH-терминале.'
exec 3<>/dev/tty
exec 9>/run/lock/homecinema-installer.lock
flock -n 9 || fail 'Уже запущен другой экземпляр установщика.'

ask() {
    local answer
    printf '%s' "$1" >&3
    IFS= read -r answer <&3 || fail 'Ввод прерван.'
    printf '%s' "$answer"
}

valid_hostname() {
    local name=$1
    [[ ${#name} -le 253 && $name =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]([a-z0-9-]{0,61}[a-z0-9])?$ ]]
}

local_addresses() {
    ip -o -4 addr show scope global | awk '{split($4, a, "/"); split(a[1], o, ".");
        if (o[1] == 10 || (o[1] == 172 && o[2] >= 16 && o[2] <= 31) ||
            (o[1] == 192 && o[2] == 168)) print a[1]}'
}

cert_kind=acme
bind_ip=-
source_ref=main
if [[ -f $state ]]; then
    [[ ! -L $state ]] || fail 'Файл состояния установки является ссылкой.'
    IFS=' ' read -r mode host bind_ip cert_kind source_ref <"$state"
    [[ $source_ref =~ ^[0-9a-f]{40}$ || $source_ref =~ ^[0-9a-f]{64}$ ]] ||
        fail 'Не удалось прочитать сохранённую версию исходников.'
    [[ $update == no ]] || source_ref=main
    say "Продолжаю установку для https://$host с существующими настройками."
else
    [[ $update == no ]] || fail 'Обновление доступно после первой установки.'
    occupied=("$config" "$app" "$web" "$site" "$enabled_site" "$acme")
    for service in "${units[@]}"; do occupied+=("/etc/systemd/system/$service.service"); done
    for snippet in "${snippets[@]}"; do occupied+=("/etc/nginx/snippets/$snippet.conf"); done
    for path in "${occupied[@]}"; do
        [[ ! -e $path && ! -L $path ]] || fail "Уже существует $path. Используйте чистую ВМ или настройте сервер вручную."
    done
    case $(ask "Доступ [1 — домен с Let's Encrypt, 2 — локальная сеть]: ") in
        1|'') mode=public; host=$(ask 'Домен HomeCinema, например cinema.example.org: '); host=${host,,} ;;
        2)
            mode=lan
            addresses=$(local_addresses)
            [[ -n $addresses ]] || fail 'У виртуалки нет частного IPv4 из диапазонов 10/8, 172.16/12 или 192.168/16.'
            default_ip=${addresses%%$'\n'*}
            bind_ip=$(ask "Частный IPv4 этой ВМ [$default_ip]: ")
            bind_ip=${bind_ip:-$default_ip}
            say 'DNS-имя задаёт адрес HomeCinema для браузера и серверного APK.'
            printf '  Только по IP → нажмите Enter. Адрес будет https://%s.\n' "$bind_ip"
            printf '%s\n' \
                '  По имени в домашней сети → введите имя, которое указывает на IP этой ВМ, например cinema.home.arpa.' \
                '  Через Nginx Proxy Manager → введите публичный домен, который укажете в Proxy Host, например cinema.example.org.' \
                'Введите только имя, без https://, порта и пути. Установщик сохранит этот выбор для следующих запусков.'
            host=$(ask 'DNS-имя (Enter для доступа по IP): ')
            host=${host:-$bind_ip}; host=${host,,}
            case $(ask 'Сертификат [1 — создать локальный CA, 2 — использовать свой PEM]: ') in
                1|'') cert_kind=local ;;
                2) cert_kind=provided ;;
                *) fail 'Выберите 1 или 2.' ;;
            esac ;;
        *) fail 'Выберите 1 или 2.' ;;
    esac
fi
case "$mode:$cert_kind" in
    public:acme)
        if ! valid_hostname "$host" || [[ $bind_ip != - ]]; then
            fail 'Введите корректный домен без https:// и пути.'
        fi
        ;;
    lan:local|lan:provided)
        local_addresses | grep -Fxq -- "$bind_ip" || fail 'Указанный частный IPv4 не назначен этой ВМ.'
        [[ $host == "$bind_ip" ]] || valid_hostname "$host" || fail 'Введите корректное DNS-имя без https://, порта и пути.'
        ;;
    *) fail 'Неверный сохранённый режим установки.' ;;
esac

jacred=https://jacred.su
poiskkino_key=${POISKKINO_API_KEY:-}
unset POISKKINO_API_KEY
if [[ -f $config/server.env ]]; then
    grep -Fxq "HOMECINEMA_ORIGIN=https://$host" "$config/server.env" ||
        fail 'Адрес в server.env отличается от сохранённого адреса установки.'
    if grep -Eq '^[[:space:]]*POISKKINO_API_KEY[[:space:]]*=' "$config/server.env"; then
        poiskkino_key=
    fi
elif [[ -z $poiskkino_key ]]; then
    say 'PoiskKino выдаёт ключ для рейтингов в личном кабинете https://dashboard.poiskkino.dev/.'
    printf '%s' 'Ключ PoiskKino (Enter — продолжить без ключа): ' >&3
    IFS= read -rs poiskkino_key <&3 || fail 'Ввод прерван.'
    printf '\n' >&3
fi
if [[ -n $poiskkino_key && ( ${#poiskkino_key} -gt 512 || ! $poiskkino_key =~ ^[A-Za-z0-9._~+/-]+=*$ ) ]]; then
    fail 'В ключе PoiskKino есть недопустимые символы.'
fi
if [[ $mode == public && ( ! -s /etc/letsencrypt/live/$host/fullchain.pem ||
                          ! -s /etc/letsencrypt/live/$host/privkey.pem ) ]]; then
    email=$(ask "Email для уведомлений Let's Encrypt: ")
    [[ $email =~ ^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$ ]] || fail 'Введите корректный email.'
fi

packages=(apksigner ca-certificates curl docker.io docker-buildx docker-compose-v2 ffmpeg git iproute2 nginx nodejs npm openssl python3 util-linux zipalign)
[[ $mode != public ]] || packages+=(certbot)
say 'Устанавливаю пакеты Ubuntu.'
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=180 install -y --no-install-recommends "${packages[@]}"
if [[ ! -f $state ]]; then
    for port in 8090 9117 19091 19092 19094 19095 19096 19097; do
        [[ -z $(ss -H -ltn "sport = :$port") ]] || fail "Порт $port уже занят."
    done
    nginx -t
    if nginx -T 2>/dev/null | awk -v host="$host" '
        $1 == "server_name" {
            sub(/;.*/, "")
            for (i = 2; i <= NF; i++) if ($i == host) used = 1
        }
        END { exit !used }'; then
        fail "В NGINX уже есть виртуальный хост $host."
    fi
fi
work=$(mktemp -d /var/www/.homecinema-build.XXXXXXXX)
chmod 0711 "$work"
rollback=no
web_switched=no
jacred_changed=no
previous_web=
new_units=()
active_units=()
paths=()

cleanup() {
    local status=$? path unit
    trap - EXIT
    set +e
    if [[ $rollback == yes ]]; then
        say 'Восстанавливаю предыдущую версию HomeCinema.'
        local restore_failed=no
        if [[ $web_switched == yes ]]; then
            mv -T -- "$web" "$work/rejected-web" || restore_failed=yes
        fi
        if [[ -n $previous_web && -d $previous_web/site ]]; then
            mv -T -- "$previous_web/site" "$web" || restore_failed=yes
        fi
        for unit in "${new_units[@]}"; do
            if [[ -f /etc/systemd/system/$unit.service ]]; then
                systemctl disable --now "$unit" || restore_failed=yes
            fi
        done
        if [[ $jacred_changed == yes && ! -f $work/backup$app/jacred-compose.yaml ]]; then
            docker compose --project-name homecinema-jacred --file "$app/jacred-compose.yaml" down || restore_failed=yes
        fi
        for path in "${paths[@]}"; do
            if [[ -e $work/backup$path || -L $work/backup$path ]]; then
                cp -aT -- "$work/backup$path" "$path" || restore_failed=yes
            else
                rm -f -- "$path" || restore_failed=yes
            fi
        done
        systemctl daemon-reload || restore_failed=yes
        if [[ $jacred_changed == yes && -f $work/backup$app/jacred-compose.yaml ]]; then
            docker compose --project-name homecinema-jacred --file "$app/jacred-compose.yaml" up -d || restore_failed=yes
        fi
        if (( ${#active_units[@]} )); then
            systemctl restart "${active_units[@]}" || restore_failed=yes
        fi
        nginx -t && systemctl reload nginx || restore_failed=yes
        if [[ $restore_failed == yes ]]; then
            printf 'Откат завершился с ошибкой. Резервные файлы: %s и %s\n' "$work" "$previous_web" >&2
            exit "$status"
        fi
    fi
    [[ -z $previous_web ]] || rm -rf -- "$previous_web"
    rm -rf -- "$work"
    exit "$status"
}
trap cleanup EXIT

checkout() {
    local url=$1 ref=$2 dir=$3
    git clone -q --depth 1 --no-tags --no-checkout "$url" "$dir"
    git -C "$dir" fetch -q --depth 1 origin "$ref"
    git -C "$dir" checkout -q --detach FETCH_HEAD
}

download() { curl --fail --silent --show-error --location --retry 3 --connect-timeout 15 --max-time 180 --output "$2" "$1"; }
verify_sha() { printf '%s  %s\n' "$1" "$2" | sha256sum --check --status || fail "Не совпала контрольная сумма $2."; }

say 'Подготавливаю HomeCinema и веб-интерфейс Lampa.'
checkout "$repo" "$source_ref" "$work/source"
revision=$(git -C "$work/source" rev-parse HEAD)
server=$work/source/server
jacred_image=$(docker compose --file "$server/jacred-compose.yaml" config --images)
systemctl enable --now docker
if ! docker image inspect "$jacred_image" >/dev/null 2>&1; then
    say 'Собираю образ JacRed из исходников официального релиза.'
    checkout "$jacred_repo" "$jacred_commit" "$work/jacred-source"
    docker build --build-arg "JACRED_VERSION=${jacred_image##*:}" --tag "$jacred_image" "$work/jacred-source"
fi
apk_version() {
    PYTHONPATH="$server" python3 -B -c \
        'from pathlib import Path; import sys; from publish_android_tv import release_info; print(release_info(Path(sys.argv[1]))["versionCode"])' "$1"
}
if [[ -f $config/installation-id ]]; then
    IFS= read -r installation_id <"$config/installation-id"
    [[ $installation_id =~ ^[0-9a-f]{32}$ ]] || fail 'Не удалось прочитать идентификатор установки.'
else
    installation_id=$(openssl rand -hex 16)
fi
if [[ ! -d $web || $update == yes ]]; then
    checkout https://github.com/yumata/lampa.git "$lampa_commit" "$work/lampa"
    audio=$server/web/browser-audio
    install -d -o nobody "$work/npm-home"
    chown -R nobody "$audio"
    runuser -u nobody -- env HOME="$work/npm-home" npm --prefix "$audio" ci --ignore-scripts --no-fund --no-audit
    runuser -u nobody -- env HOME="$work/npm-home" npm --prefix "$audio" run build
    python3 -B "$server/web/prepare_lampa.py" "$work/lampa" "$work/web" \
        --origin "https://$host" --installation-id "$installation_id"
    existing_apk_code=0
    if [[ -f $web/HomeCinema.apk && -f $web/homecinema-updates/latest.json ]]; then
        cp -a -- "$web/HomeCinema.apk" "$web/homecinema-updates" "$work/web/"
        existing_apk_code=$(apk_version "$work/web/homecinema-updates/latest.json")
    fi
    if (( existing_apk_code < apk_code )); then
        release_url=https://github.com/Astorr4/HomeCinema/releases/download/$apk_release
        download "$release_url/HomeCinema.apk" "$work/HomeCinema.apk"
        verify_sha "$apk_sha" "$work/HomeCinema.apk"
        download "$release_url/latest.json" "$work/latest.json"
        python3 -B "$server/publish_android_tv.py" --root "$work/web" "$work/HomeCinema.apk" "$work/latest.json"
    fi
fi
if [[ ! -x $app/bin/TorrServer ]]; then
    download "https://github.com/YouROK/TorrServer/releases/download/$torr_release/TorrServer-linux-$arch" "$work/TorrServer"
    verify_sha "$torr_sha" "$work/TorrServer"
fi

install -d -m 0700 "$config"
if [[ ! -f $config/installation-id ]]; then
    printf '%s\n' "$installation_id" >"$work/installation-id"
    install -m 0600 "$work/installation-id" "$config/installation-id"
fi
if [[ ! -f $state ]]; then
    printf '%s %s %s %s %s\n' "$mode" "$host" "$bind_ip" "$cert_kind" "$revision" >"$work/state"
    install -m 0600 "$work/state" "$state"
fi
if [[ ! -f $config/server.env ]]; then
    printf 'HOMECINEMA_ORIGIN=https://%s\nJACRED_URL=%s\n' "$host" "$jacred" >"$work/server.env"
    if [[ -n $poiskkino_key ]]; then
        printf 'POISKKINO_API_KEY=%s\n' "$poiskkino_key" >>"$work/server.env"
    fi
    install -m 0600 "$work/server.env" "$config/server.env"
elif [[ -n $poiskkino_key ]]; then
    chmod 0600 "$config/server.env"
    printf '\nPOISKKINO_API_KEY=%s\n' "$poiskkino_key" >>"$config/server.env"
fi
unset poiskkino_key
while [[ ! -f $config/password-login.json ]]; do
    say 'Задайте пароль HomeCinema (от 8 символов). Имя пользователя не требуется.'
    if python3 -B "$server/create_login.py" "$config/password-login.json" <&3; then
        break
    else
        [[ $? == 2 && ! -e $config/password-login.json ]] || fail 'Не удалось завершить создание файла пароля.'
    fi
done

if [[ -d $work/web ]]; then
    server_apk_code=0
    if [[ -f $web/HomeCinema-server.apk && -f $web/homecinema-server-updates/latest.json ]]; then
        [[ -s $config/android-signing/signing.pk8 && -s $config/android-signing/certificate.pem ]] ||
            fail 'Для обновления APK восстановите ключ из резервной копии /etc/homecinema/android-signing.'
        cp -a -- "$web/HomeCinema-server.apk" "$web/homecinema-server-updates" "$work/web/"
        server_apk_code=$(apk_version "$work/web/homecinema-server-updates/latest.json")
    fi
fi

if [[ $update == yes ]]; then
    install -d -m 0700 "$work/backup"
    paths=("$site" "$enabled_site" "$app/aiostreams/lampa.py" "$app/jacred-compose.yaml")
    if [[ -f $work/TorrServer ]]; then paths+=("$app/bin/TorrServer"); fi
    for source_file in "$server"/*.py; do paths+=("$app/${source_file##*/}"); done
    for snippet in "${snippets[@]}"; do paths+=("/etc/nginx/snippets/$snippet.conf"); done
    for unit in "${units[@]}"; do
        unit_file=/etc/systemd/system/$unit.service
        paths+=("$unit_file")
        if [[ ! -e $unit_file ]]; then new_units+=("$unit"); fi
        if systemctl is-active --quiet "$unit"; then active_units+=("$unit"); fi
    done
    for path in "${paths[@]}"; do
        if [[ -e $path || -L $path ]]; then cp -a --parents -- "$path" "$work/backup"; fi
    done
    rollback=yes
fi

install -d -m 0755 "$app" "$app/bin" "$app/aiostreams"
install -m 0644 "$server"/*.py "$app/"
install -m 0644 "$server/aiostreams/lampa.py" "$app/aiostreams/lampa.py"
[[ ! -f $work/TorrServer ]] || install -m 0755 "$work/TorrServer" "$app/bin/TorrServer"
install -d -m 0755 "$app/jacred-config"
# JacRed runs as UID/GID 1000 and writes to /app/Data.
install -d -o 1000 -g 1000 -m 0750 "$app/jacred-data"
install -m 0644 "$server/jacred-compose.yaml" "$app/jacred-compose.yaml"
if [[ ! -f $app/jacred-config/init.yaml ]]; then
    install -m 0644 "$server/jacred-init.yaml" "$app/jacred-config/init.yaml"
fi
jacred_changed=yes
docker compose --project-name homecinema-jacred --file "$app/jacred-compose.yaml" up -d
for unit in "${units[@]}"; do
    unit_source=$server/$unit.service
    [[ -f $unit_source ]] || unit_source=$server/aiostreams/$unit.service
    install -m 0644 "$unit_source" "/etc/systemd/system/$unit.service"
done
install -m 0644 "$server/homecinema-password.conf" "/etc/nginx/snippets/${snippets[0]}.conf"
install -m 0644 "$server/homecinema-download.conf" "/etc/nginx/snippets/${snippets[1]}.conf"
install -m 0644 "$server/aiostreams/nginx-lampa.conf" "/etc/nginx/snippets/${snippets[2]}.conf"
install -m 0644 "$server/aiostreams/nginx-proxy.conf" "/etc/nginx/snippets/${snippets[3]}.conf"
systemctl daemon-reload
systemctl enable --now "${units[@]}"
if [[ $update == yes ]]; then
    systemctl restart "${units[@]}"
fi

write_site() {
    local previous=$work/previous-site fresh_link=no
    [[ ! -f $site ]] || cp -- "$site" "$previous"
    install -m 0644 "$work/site.conf" "$site"
    if [[ ! -e $enabled_site ]]; then
        ln -s "$site" "$enabled_site"
        fresh_link=yes
    fi
    if ! nginx -t; then
        [[ $fresh_link != yes ]] || unlink "$enabled_site"
        if [[ -f $previous ]]; then mv -f -- "$previous" "$site"; else unlink "$site"; fi
        fail 'NGINX не принял конфигурацию HomeCinema.'
    fi
    [[ ! -f $previous ]] || unlink "$previous"
    systemctl enable --now nginx
    systemctl reload nginx
}

http_site() {
    cat <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name $host;
    location ^~ /.well-known/acme-challenge/ { root $acme; }
    location / { return $1; }
}
EOF
}

if [[ $mode == public ]]; then
    cert=/etc/letsencrypt/live/$host/fullchain.pem
    key=/etc/letsencrypt/live/$host/privkey.pem
    install -d -m 0755 "$acme"
    if [[ ! -s $cert || ! -s $key ]]; then
        http_site '503' >"$work/site.conf"
        write_site
        certbot certonly --webroot -w "$acme" -d "$host" --cert-name "$host" --email "$email" \
            --agree-tos --non-interactive --keep-until-expiring --deploy-hook 'systemctl reload nginx'
    fi
    systemctl enable --now certbot.timer
    http_site "308 https://\$server_name\$request_uri" >"$work/site.conf"
    tls_listen=$'    listen 443 ssl;\n    listen [::]:443 ssl;'
    check_ip=127.0.0.1
else
    tls=$config/tls
    install -d -m 0700 "$tls"
    cert=$tls/server.crt
    key=$tls/server.key
    if [[ $host == "$bind_ip" ]]; then san=IP:$host; verify_name=-verify_ip
    else san=DNS:$host; verify_name=-verify_hostname; fi
    if [[ $cert_kind == provided ]]; then
        if [[ ! -s $cert || ! -s $key ]]; then
            supplied_cert=$(ask 'Абсолютный путь к PEM-сертификату и цепочке: ')
            supplied_key=$(ask 'Абсолютный путь к приватному PEM-ключу без пароля: ')
            [[ $supplied_cert == /* && $supplied_key == /* && -f $supplied_cert && -f $supplied_key ]] ||
                fail 'Оба PEM-файла должны существовать на этой ВМ.'
            openssl verify -partial_chain -trusted "$supplied_cert" "$verify_name" "$host" "$supplied_cert"
            cert_pub=$(openssl x509 -in "$supplied_cert" -pubkey -noout)
            key_pub=$(openssl pkey -in "$supplied_key" -passin pass: -pubout)
            [[ $cert_pub == "$key_pub" ]] || fail 'Сертификат и приватный ключ не образуют пару.'
            install -m 0644 "$supplied_cert" "$cert"
            install -m 0600 "$supplied_key" "$key"
        fi
        trust_cert=$cert
    else
        trust_cert=$tls/homecinema-lan-ca.crt
        [[ ! -e $tls/ca.key && ! -e $trust_cert ]] || [[ -s $tls/ca.key && -s $trust_cert ]] ||
            fail 'Неполная пара локального CA. Восстановите её из резервной копии.'
        if [[ ! -s $trust_cert ]]; then
            (umask 077; openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -sha256 \
                -subj '/CN=HomeCinema LAN CA' -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' \
                -addext 'keyUsage=critical,keyCertSign,cRLSign' -keyout "$work/ca.key" -out "$work/ca.crt")
            install -m 0600 "$work/ca.key" "$tls/ca.key"
            install -m 0644 "$work/ca.crt" "$trust_cert"
        fi
        if [[ ! -s $key ]] || ! openssl x509 -checkend 2592000 -noout -in "$cert" >/dev/null 2>&1; then
            (umask 077; openssl req -new -newkey rsa:2048 -nodes -subj "/CN=$host" \
                -keyout "$work/server.key" -out "$work/server.csr")
            printf 'subjectAltName=%s\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n' "$san" >"$work/tls.ext"
            openssl x509 -req -in "$work/server.csr" -CA "$trust_cert" -CAkey "$tls/ca.key" \
                -set_serial "0x$(openssl rand -hex 16)" -days 397 -sha256 -extfile "$work/tls.ext" -out "$work/server.crt"
            install -m 0600 "$work/server.key" "$key"
            install -m 0644 "$work/server.crt" "$cert"
        fi
    fi
    : >"$work/site.conf"
    tls_listen="    listen $bind_ip:443 ssl;"
    check_ip=$bind_ip
fi

if [[ -d $work/web ]] && (( server_apk_code < apk_code )); then
    say 'Собираю APK с адресом и настройками HTTPS этой установки.'
    download "https://github.com/Astorr4/HomeCinema/releases/download/$apk_release/HomeCinema-server-template.apk" "$work/server-template.apk"
    verify_sha "$server_apk_sha" "$work/server-template.apk"
    ca_options=()
    if [[ $mode == lan ]]; then ca_options=(--ca-cert "$trust_cert"); fi
    python3 -B "$server/build_server_apk.py" "$work/server-template.apk" "https://$host" \
        "$config/android-signing" "$work/web" "$apk_code" "${apk_release#v}" "${ca_options[@]}"
fi

cat >>"$work/site.conf" <<EOF
server {
$tls_listen
    server_name $host;
    ssl_certificate $cert;
    ssl_certificate_key $key;
    ssl_protocols TLSv1.2 TLSv1.3;
    include /etc/nginx/snippets/homecinema-lampa.conf;
}
EOF
write_site

if [[ -d $work/web ]]; then
    if [[ -d $web ]]; then
        previous_web=$(mktemp -d /var/www/.homecinema-previous.XXXXXXXX)
        mv -T -- "$web" "$previous_web/site"
        if ! mv -T -- "$work/web" "$web"; then
            mv -T -- "$previous_web/site" "$web"
            fail 'Не удалось переключить каталог сайта.'
        fi
    else
        mv -T -- "$work/web" "$web"
    fi
    web_switched=yes
fi

check_site=(--fail --silent --show-error --max-time 5 --noproxy '*' --resolve "$host:443:$check_ip")
if [[ $mode == lan ]]; then check_site+=(--cacert "$trust_cert"); fi
ready=no
for (( attempt=0; attempt<45; attempt++ )); do
    if curl -fsS --max-time 3 --noproxy '*' http://127.0.0.1:8090/echo >/dev/null &&
       curl -fsS --max-time 3 --noproxy '*' http://127.0.0.1:9117/api/v2.0/indexers/all/results >/dev/null &&
       curl "${check_site[@]}" "https://$host/" >"$work/login.html" &&
       grep -q 'name="password"' "$work/login.html" &&
       curl -fsS --max-time 3 --noproxy '*' http://127.0.0.1:19091/parser/catalog/anilist >/dev/null &&
       curl -fsS --max-time 3 --noproxy '*' http://127.0.0.1:19095/parser/catalog/anilist >/dev/null &&
       [[ $(curl -sS --max-time 3 --noproxy '*' -o /dev/null -w '%{http_code}' \
            http://127.0.0.1:19096/) == 404 ]] &&
       curl -fsS --max-time 5 --noproxy '*' http://127.0.0.1:19092/api/v2.0/indexers/all/results >"$work/search.json" &&
       python3 -c 'import json,sys; sys.exit(not isinstance(json.load(sys.stdin).get("Results"), list))' <"$work/search.json" &&
       [[ $(curl -sS --max-time 3 --noproxy '*' -o /dev/null -w '%{http_code}' \
            http://127.0.0.1:19097/homecinema-tmdb/movie/popular) == 400 ]]; then
        ready=yes
        break
    fi
    sleep 1
done
[[ $ready == yes ]] || fail 'Не прошла проверка готовности. Проверьте systemctl --failed и журналы служб HomeCinema.'
if [[ $update == yes ]]; then
    printf '%s %s %s %s %s\n' "$mode" "$host" "$bind_ip" "$cert_kind" "$revision" >"$work/state"
    install -m 0600 "$work/state" "$state"
fi
rollback=no

say "HomeCinema готов: https://$host/"
if [[ -f $web/HomeCinema-server.apk ]]; then
    printf 'Android APK с адресом сервера: https://%s/HomeCinema-server.apk\n' "$host"
    printf 'Файл для передачи на Android: %s/HomeCinema-server.apk\n' "$web"
fi
printf 'Универсальный Android APK: https://%s/HomeCinema.apk\n' "$host"
if [[ $cert_kind == local ]]; then
    printf 'Публичный сертификат локального CA: %s\n' "$trust_cert"
    printf '%s\n' 'Этот .crt пригодится для браузера. Серверный APK уже содержит сертификат для своего адреса.'
fi
