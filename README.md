<div align="center">

# 🎵 DaZreX Music

**Музыкальный Discord-бот с красивой панелью плеера, очередью, избранным и радио**

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![discord.py](https://img.shields.io/badge/discord.py-2.7.1-5865F2?logo=discord&logoColor=white)
![yt-dlp](https://img.shields.io/badge/yt--dlp-powered-FF0000?logo=youtube&logoColor=white)
![Platform](https://img.shields.io/badge/Windows%20%7C%20Linux%20%7C%20Termux-lightgrey)

YouTube • YouTube Music • Spotify • SoundCloud

</div>

---

## ✨ Возможности

- **Много источников.** Название трека, ссылка на трек, плейлист или альбом: YouTube, YouTube Music, Spotify, SoundCloud
- **Панель плеера** с обложкой, живым прогресс-баром (обновляется сам) и кнопками: пауза, пропуск, повтор, перемешать, громкость, очередь, избранное
- **4 темы панели:** классика, ретро-терминал, неон, минимализм
- **Очередь:** показ по страницам, перемешивание, перестановка, удаление, повтор трека или всей очереди
- **Радио:** когда очередь кончилась, бот сам добавляет похожие треки
- **Избранное, история, топ** треков и слушателей сервера, личная статистика
- **Сохранение трека в личку** командой `save`
- **Слэш-команды и префикс** работают одновременно, у многих команд есть русские алиасы (`плей`, `скип`, `стоп`, `очередь`)
- **Свой префикс** на каждом сервере
- **Продолжает после перезапуска:** бот возвращается в канал и играет с того же места
- **Сам уходит** из пустого канала через минуту и после пяти минут простоя
- **Автообновление yt-dlp** раз в сутки, пока ничего не играет
- **Владельцу:** лог бота прямо в Discord, обновление и перезапуск командами

## 🎮 Команды

Префикс по умолчанию `!`, все команды работают и как `/слэш`.

| Команда | Что делает |
|---|---|
| `play <запрос или ссылка>` | включить трек, плейлист или альбом (`p`, `плей`) |
| `pause` / `resume` | пауза и продолжение |
| `skip` | пропустить трек (`s`, `скип`) |
| `stop` | остановить, очистить очередь и выйти (`стоп`) |
| `seek 1:30` | перемотать; `+15` и `-15` двигают от текущего места |
| `volume 80` | громкость от 1 до 200% (`vol`, `v`) |
| `nowplaying` | показать плеер ещё раз (`np`) |
| `again` | включить ещё раз предыдущий трек |
| `queue` | очередь по страницам (`q`, `очередь`) |
| `shuffle` | перемешать очередь |
| `remove N` | убрать трек номер N |
| `move A B` | переставить трек с позиции A на B |
| `clear` | очистить очередь, остаться в канале |
| `loop [off/track/queue]` | повтор |
| `radio` | автодобавление похожих треков |
| `fav [add/play/remove]` | избранное |
| `history` | последние 10 треков |
| `top` | топ треков и слушателей сервера |
| `stats` | сколько треков ты заказал |
| `save` | прислать текущий трек в личку |
| `theme` | тема панели (нужно право управлять сервером) |
| `prefix <символ>` | сменить префикс (нужно право управлять сервером) |
| `status` | пинг, аптайм, версии |
| `help` | меню со всеми командами |

**Только для владельца бота:** `debug [строк]` (лог в Discord), `update` (обновить yt-dlp и перезапуститься), `restart`, `sync` (обновить слэш-команды).

## 🚀 Установка

### Что нужно заранее

1. Приложение в [Discord Developer Portal](https://discord.com/developers/applications): создай бота и скопируй токен
2. На странице бота включи **Message Content Intent**
3. Пригласи бота на сервер с правами: видеть каналы, писать сообщения, встраивать ссылки, подключаться и говорить в голосовом канале, использовать слэш-команды

### Windows

1. Поставь [Python 3.10+](https://www.python.org/downloads/) (галочка *Add to PATH*)
2. Поставь [ffmpeg](https://ffmpeg.org/download.html): добавь в PATH или положи `ffmpeg.exe` рядом с `main.py`
3. Для YouTube желательно поставить [Node.js](https://nodejs.org/) или Deno, иначе часть видео может не открыться
4. Создай файл `token.txt` рядом с `main.py` и вставь в него токен бота
5. Запусти `start.bat`. Он сам поставит зависимости и запустит бота

### Linux

```bash
sudo apt install python3 python3-venv ffmpeg libopus0
python3 -m venv venv
source venv/bin/activate
pip install -U -r requirements.txt
echo "ТВОЙ_ТОКЕН" > token.txt
python main.py
```

Токен можно передать и переменной окружения `DISCORD_TOKEN`.

### Android (Termux)

Бот работает прямо на телефоне, внутри Debian через proot. С root-доступом скрипт ещё отключает ограничения Android на фоновые процессы.

1. Поставь Termux и Termux:Boot из F-Droid
2. Положи папку проекта в корень памяти телефона под именем `DaZreXPlay`
3. Положи туда же `token.txt` с токеном
4. В Termux выполни:

```bash
termux-setup-storage
bash /sdcard/DaZreXPlay/setup.sh
```

Установка долгая, это нормально. Дальше управление командой `dazrex`:

| Команда | Что делает |
|---|---|
| `dazrex start` | запустить бота |
| `dazrex stop` | остановить |
| `dazrex restart` | перезапустить |
| `dazrex log` | смотреть лог |
| `dazrex attach` | консоль (выйти: Ctrl+B, потом D) |
| `dazrex update` | обновить библиотеки |

Бот сам поднимается после перезагрузки телефона (через Termux:Boot).

## 🎧 Spotify

Ссылки Spotify работают, если задать ключи. Для обычных названий и YouTube они не нужны.

1. Создай приложение на [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard) (тип API: Web API)
2. Создай файл `spotify.json` рядом с `main.py`:

```json
{
  "id": "твой Client ID",
  "secret": "твой Client secret"
}
```

Можно вместо файла задать переменные `SPOTIFY_CLIENT_ID` и `SPOTIFY_CLIENT_SECRET`.

> Плейлисты, которые Spotify делает сам (Top 50, Daily Mix, «Для тебя»), он не отдаёт. Обычные плейлисты пользователей, альбомы и треки работают.

## 🍪 Если YouTube просит войти

Положи экспорт cookies в формате Netscape рядом с `main.py` под именем `cookies.txt`. Лучше брать их с отдельного аккаунта.

## 📁 Структура

```
DaZreXPlay/
├── main.py            # весь бот
├── requirements.txt   # зависимости
├── start.bat          # запуск на Windows
├── setup.sh           # установка на Termux
├── icons/             # иконки кнопок панели
├── token.txt          # токен бота (не коммитить!)
├── spotify.json       # ключи Spotify (не коммитить!)
├── dazrex_config.json # префиксы, избранное, статистика (создаётся сам)
└── dazrex_state.json  # состояние для продолжения после перезапуска
```

## ⚠️ Безопасность

Файлы `token.txt`, `spotify.json` и `cookies.txt` нельзя выкладывать в репозиторий, они закрыты в `.gitignore`. Если токен когда-то попал в публичный доступ, сбрось его в Developer Portal.

## 🛠 Стек

[discord.py](https://github.com/Rapptz/discord.py) • [yt-dlp](https://github.com/yt-dlp/yt-dlp) • [FFmpeg](https://ffmpeg.org/) • [Pillow](https://python-pillow.org/) • [aiohttp](https://github.com/aio-libs/aiohttp)

## 🌐 Ссылки

Сайт автора: [dazrex.pages.dev](https://dazrex.pages.dev)
