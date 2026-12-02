#!/data/data/com.termux/files/usr/bin/bash
set -e

PLAY=/sdcard/DaZreXPlay
DISTRO=debian

if ! ls /sdcard >/dev/null 2>&1; then
    termux-setup-storage
    for i in $(seq 1 30); do
        ls /sdcard >/dev/null 2>&1 && break
        sleep 2
    done
fi

if [ ! -f "$PLAY/main.py" ]; then
    echo "Нет файла $PLAY/main.py"
    echo "Положи файлы бота в папку DaZreXPlay в корне памяти телефона."
    exit 1
fi

if [ ! -f "$PLAY/token.txt" ]; then
    echo "Нет файла $PLAY/token.txt (в нём токен бота)"
    exit 1
fi

command -v dazrex >/dev/null 2>&1 && dazrex stop || true

PLAY_REAL=$(readlink -f "$PLAY")
DZ="$PLAY_REAL/dz"
mkdir -p "$DZ"

echo "[1/4] Пакеты Termux"
pkg update -y
pkg install -y proot-distro tmux

echo "[2/4] Debian внутри Termux"
if ! proot-distro login $DISTRO -- true >/dev/null 2>&1; then
    proot-distro install $DISTRO
fi

echo "[3/4] Служебные файлы"
cat > "$DZ/run_inner.sh" <<'EOF'
export DAZREX_MANAGED=1
for f in /root/play/bot_log.txt; do
    if [ -f "$f" ] && [ "$(stat -c%s "$f")" -gt 5000000 ]; then
        mv -f "$f" "$f.old"
    fi
done
cd /root/play
while true; do
    /root/venv/bin/python main.py
    sleep 3
done
EOF

cat > "$DZ/install_inner.sh" <<'EOF'
set -e
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y python3 python3-venv python3-pip ca-certificates curl procps unzip ffmpeg libopus0
python3 -m venv /root/venv
/root/venv/bin/pip install -U pip
/root/venv/bin/pip install -U -r /root/play/requirements.txt
if ! command -v deno >/dev/null 2>&1; then
    curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh < /dev/null || echo "deno не поставился, часть YouTube-видео может не открыться"
fi
ffmpeg -version | head -1
/root/venv/bin/python -c "import discord, yt_dlp, nacl, davey; print('Модули: ок')" || echo "Модули: ОШИБКА, смотри вывод выше"
EOF

cat > "$PREFIX/bin/dazrex" <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
PLAY=/sdcard/DaZreXPlay
PLAY_REAL=$(readlink -f "$PLAY")

case "$1" in
    run)
        termux-wake-lock
        while true; do
            proot-distro login debian --bind "$PLAY_REAL:/root/play" -- bash /root/play/dz/run_inner.sh
            sleep 5
        done
        ;;
    start)
        if tmux has-session -t dazrex 2>/dev/null; then
            echo "Бот уже запущен. Логи: dazrex log"
            exit 0
        fi
        tmux new-session -d -s dazrex "dazrex run"
        echo "Запущено. Логи бота: dazrex log, консоль: dazrex attach"
        ;;
    stop)
        tmux kill-session -t dazrex 2>/dev/null
        pkill -f "proot-distro login" 2>/dev/null
        pkill -f "venv/bin/python main.py" 2>/dev/null
        pkill -f "Lavalink.jar" 2>/dev/null
        termux-wake-unlock
        echo "Бот остановлен"
        ;;
    restart)
        dazrex stop
        sleep 2
        dazrex start
        ;;
    attach)
        tmux attach -t dazrex
        ;;
    log)
        tail -n 40 -f "$PLAY/bot_log.txt"
        ;;
    update)
        dazrex stop
        proot-distro login debian --bind "$PLAY_REAL:/root/play" -- /root/venv/bin/pip install -U -r /root/play/requirements.txt
        dazrex start
        ;;
    *)
        echo "dazrex start | stop | restart | attach | log | update"
        ;;
esac
EOF
chmod +x "$PREFIX/bin/dazrex"

mkdir -p "$HOME/.termux/boot"
cat > "$HOME/.termux/boot/dazrex.sh" <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock
dazrex start
EOF
chmod +x "$HOME/.termux/boot/dazrex.sh"

echo "[4/4] Python, ffmpeg, yt-dlp, deno (долго, это нормально)"
proot-distro login $DISTRO --bind "$PLAY_REAL:/root/play" -- bash /root/play/dz/install_inner.sh

if command -v su >/dev/null 2>&1; then
    timeout 40 su -c "dumpsys deviceidle whitelist +com.termux" >/dev/null 2>&1 && echo "Termux исключён из режима Doze"
    timeout 40 su -c "settings put global settings_enable_monitor_phantom_procs false" >/dev/null 2>&1 && echo "Отключён лимит фоновых процессов Android 12+"
    timeout 40 su -c "device_config put activity_manager max_phantom_processes 2147483647" >/dev/null 2>&1 || true
fi

echo
echo "Готово. Запуск: dazrex start"
