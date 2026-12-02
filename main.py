import asyncio
import json
import logging
import math
import os
import random
import re
import shutil
import signal
import sys
import time
from importlib.metadata import version
from typing import Literal, Optional
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import aiohttp
import discord
import yt_dlp
from discord import app_commands
from discord.ext import commands, tasks

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, 'dazrex_config.json')
STATE_FILE = os.path.join(BASE_DIR, 'dazrex_state.json')
LOG_FILE = os.path.join(BASE_DIR, 'bot_log.txt')
LAVALINK_DIR = os.path.join(BASE_DIR, 'lavalink')
APP_YML = os.path.join(LAVALINK_DIR, 'application.yml')
CACHE_DIR = os.path.join(BASE_DIR, 'cache')
SPOTIFY_FILE = os.path.join(BASE_DIR, 'spotify.json')
COOKIE_FILES = [os.path.join(BASE_DIR, 'cookies.txt'), os.path.join(BASE_DIR, 'www.youtube.com_cookies.txt')]

BOT_VERSION = '4.0'
STARTED_AT = time.time()
MAX_TRACK_SECONDS = 30 * 60
PLAYLIST_LIMIT = 200
QUEUE_LIMIT = 500
QUEUE_PAGE = 10
HISTORY_KEEP = 25
IDLE_LEAVE = 300
ALONE_LEAVE = 60
DEFAULT_VOLUME = 70
MAX_VOLUME = 200
PANEL_FAST = 5
PANEL_SLOW = 10
PANEL_FAST_LIMIT = 20
STATE_SAVE_EVERY = 15
FAIL_LIMIT = 4
TOP_KEEP = 400

COLORS = {
    'info': 0x7C5CFF,
    'ok': 0x2ECC71,
    'err': 0xE74C3C,
    'warn': 0xF1C40F,
}
ICONS = {'ok': '✅', 'err': '❌', 'warn': '⚠️', 'info': ''}

THEMES = {
    'classic': ('🎨', 'Классика', 'Обложка, поля и мягкий прогресс-бар'),
    'retro': ('🖥', 'Ретро-терминал', 'Зелёный текст как на старом мониторе'),
    'neon': ('💜', 'Неон', 'Яркие цвета и крупная обложка'),
    'minimal': ('◽', 'Минимализм', 'Одна строка и тонкая линия'),
}
THEME_ALIASES = {
    'классика': 'classic', 'классический': 'classic', 'default': 'classic',
    'ретро': 'retro', 'терминал': 'retro', 'retro-terminal': 'retro', 'terminal': 'retro',
    'неон': 'neon',
    'минимализм': 'minimal', 'минимал': 'minimal', 'minimalism': 'minimal',
}

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(name)s %(levelname)s %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE, 'a', encoding='utf-8'),
        logging.StreamHandler(),
    ],
)
logging.getLogger('discord.client').setLevel(logging.ERROR)
logging.getLogger('discord.voice_state').setLevel(logging.DEBUG)
logging.getLogger('discord.voice_client').setLevel(logging.DEBUG)


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        logging.exception('json load failed: %s', path)
        try:
            shutil.copy(path, path + '.bak')
        except OSError:
            pass
        return default


def write_json(path, data):
    tmp = path + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except OSError:
        logging.exception('json save failed: %s', path)


def load_config():
    data = load_json(CONFIG_FILE, {})
    if not isinstance(data, dict):
        data = {}
    for key in ('prefixes', 'favorites', 'stats', 'history', 'settings', 'top'):
        if not isinstance(data.get(key), dict):
            data[key] = {}
    data.pop('queues', None)
    data.setdefault('slash_version', '')
    return data


config = load_config()


def save_config():
    write_json(CONFIG_FILE, config)


def fmt_time(seconds):
    seconds = int(max(0, seconds or 0))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    if h:
        return f'{h}:{m:02d}:{s:02d}'
    return f'{m}:{s:02d}'


def parse_time(text):
    text = text.strip()
    sign = 0
    if text[:1] in '+-':
        sign = -1 if text[0] == '-' else 1
        text = text[1:]
    parts = text.split(':')
    if not parts or len(parts) > 3 or not all(p.isdigit() for p in parts):
        return None
    value = 0
    for p in parts:
        value = value * 60 + int(p)
    return sign, value


def fmt_uptime(seconds):
    seconds = int(seconds)
    d, rest = divmod(seconds, 86400)
    h, rest = divmod(rest, 3600)
    m = rest // 60
    if d:
        return f'{d} д {h} ч'
    if h:
        return f'{h} ч {m} мин'
    return f'{m} мин'


def truncate(text, limit):
    text = text or ''
    return text if len(text) <= limit else text[:limit - 1] + '…'


def link(title, url, limit=70):
    safe = truncate(title, limit).replace('[', '(').replace(']', ')')
    if not url:
        return safe
    return f'[{safe}]({url})'


def emb(text=None, kind='info', title=None):
    if text and ICONS.get(kind):
        text = f'{ICONS[kind]} {text}'
    return discord.Embed(title=title, description=text, color=COLORS[kind])


async def reply(ctx, text, kind='info', **kwargs):
    return await ctx.send(embed=emb(text, kind), **kwargs)


def prefix_for(guild):
    if guild is None:
        return '!'
    return config['prefixes'].get(str(guild.id), '!')


def get_prefix(bot_, message):
    return commands.when_mentioned_or(prefix_for(message.guild))(bot_, message)


def is_url(text):
    return text.startswith('http://') or text.startswith('https://')


def clean_title_for_search(title):
    cleaned = re.sub(r'\([^)]*\)', '', title)
    cleaned = re.sub(r'\[[^\]]*\]', '', cleaned)
    cleaned = cleaned.strip(' -–—').strip()
    return cleaned or title


def normalize_query(text):
    text = text.strip().strip('<>')
    m = re.match(r'^spotify:(track|album|playlist|artist):([A-Za-z0-9]+)$', text)
    if m:
        return f'https://open.spotify.com/{m.group(1)}/{m.group(2)}'
    if 'open.spotify.com' in text:
        text = re.sub(r'open\.spotify\.com/intl-[a-z]{2,3}(-[A-Za-z]+)?/', 'open.spotify.com/', text)
        return text.split('?')[0]
    if is_url(text) and ('youtube.com' in text or 'youtu.be' in text):
        try:
            parsed = urlparse(text)
            params = parse_qs(parsed.query, keep_blank_values=True)
            if 'v' in params and parsed.path.rstrip('/') != '/playlist':
                return urlunparse(parsed._replace(query=urlencode({'v': params['v'][0]})))
        except Exception:
            pass
    return text


def source_label(url):
    low = (url or '').lower()
    if 'spotify.com' in low:
        return '🟢 Spotify'
    if 'music.youtube.com' in low:
        return '🔴 YouTube Music'
    if 'youtube.com' in low or 'youtu.be' in low:
        return '▶️ YouTube'
    if 'soundcloud.com' in low:
        return '🟠 SoundCloud'
    return '🎵 Плейлист'


def find_ffmpeg():
    local = os.path.join(BASE_DIR, 'ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')
    if os.path.isfile(local) and os.path.getsize(local) > 1_000_000:
        return local
    return shutil.which('ffmpeg')


def find_node():
    found = shutil.which('node')
    if found:
        return found
    win = r'C:\Program Files\nodejs\node.exe'
    return win if os.path.isfile(win) else None


FFMPEG = find_ffmpeg()
if not FFMPEG:
    print('⚠️ ffmpeg не найден, звука не будет!')
    FFMPEG = 'ffmpeg'


def ensure_opus():
    if os.name == 'nt' or discord.opus.is_loaded():
        return
    for name in ('libopus.so.0', 'libopus.so', 'libopus.0.dylib'):
        try:
            discord.opus.load_opus(name)
            return
        except Exception:
            continue


def find_js():
    deno = shutil.which('deno')
    if deno:
        return 'deno', deno
    for path in ('/usr/local/bin/deno', os.path.expanduser('~/.deno/bin/deno')):
        if os.path.isfile(path):
            return 'deno', path
    node = find_node()
    return ('node', node) if node else (None, None)


JS_NAME, JS_PATH = find_js()


os.makedirs(CACHE_DIR, exist_ok=True)
for _f in os.listdir(CACHE_DIR):
    try:
        os.remove(os.path.join(CACHE_DIR, _f))
    except OSError:
        pass


def remove_file(path):
    if path:
        try:
            os.remove(path)
        except OSError:
            pass


def clean_track(track):
    return {k: v for k, v in track.items() if not k.startswith('_')}


last_stream_error = ''


def is_youtube(url):
    return 'youtube.com' in url or 'youtu.be' in url


def is_playlist_url(url):
    low = url.lower()
    if 'youtube.com/playlist' in low:
        return True
    if '/sets/' in low and 'soundcloud.com' in low:
        return True
    return False


def clean_youtube_url(url):
    if not is_youtube(url):
        return url
    try:
        parsed = urlparse(url)
        params = parse_qs(parsed.query, keep_blank_values=True)
        if 'list' in params and parsed.path.rstrip('/') == '/playlist':
            return url
        clean = {}
        if 'v' in params:
            clean['v'] = params['v']
        return urlunparse(parsed._replace(query=urlencode(clean, doseq=True)))
    except Exception:
        return url


def youtube_id(url):
    try:
        parsed = urlparse(url)
        if 'youtu.be' in parsed.netloc:
            return parsed.path.strip('/') or None
        return parse_qs(parsed.query).get('v', [None])[0]
    except Exception:
        return None


def title_similarity(a, b):
    def words(s):
        return set(re.sub(r'[^\w\s]', '', s.lower()).split())
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / max(len(wa), len(wb))


class QuietLogger:
    def debug(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


def base_opts():
    opts = {
        'quiet': True,
        'no_warnings': True,
        'nocheckcertificate': True,
        'noplaylist': True,
        'source_address': '0.0.0.0',
        'logger': QuietLogger(),
        'ignoreconfig': True,
    }
    if JS_NAME:
        opts['js_runtimes'] = {JS_NAME: {'path': JS_PATH}}
    for cf in COOKIE_FILES:
        if os.path.exists(cf):
            opts['cookiefile'] = cf
            break
    return opts


def entry_to_meta(e):
    if not e:
        return None
    if e.get('is_live') or e.get('live_status') in ('is_live', 'is_upcoming'):
        return None
    url = e.get('webpage_url') or e.get('url')
    vid = e.get('id')
    if (not url or not is_url(url)) and vid and (e.get('ie_key') or '').lower().startswith('youtube'):
        url = f'https://www.youtube.com/watch?v={vid}'
    title = e.get('title')
    if not url or not is_url(url) or not title or title.startswith('http'):
        return None
    if title in ('[Private video]', '[Deleted video]'):
        return None
    thumb = e.get('thumbnail')
    if not thumb and e.get('thumbnails'):
        thumb = e['thumbnails'][-1].get('url')
    if not thumb and vid and 'youtube.com/watch' in url:
        thumb = f'https://i.ytimg.com/vi/{vid}/hqdefault.jpg'
    return {
        'url': url,
        'title': title,
        'uploader': e.get('uploader') or e.get('channel') or '',
        'duration': int(e.get('duration') or 0),
        'thumb': thumb,
        'id': vid,
    }


async def fetch_metadata(url):
    opts = base_opts()
    opts.update({'ignoreerrors': True, 'skip_download': True, 'ignore_no_formats_error': True})

    def job():
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=False)

    try:
        info = await asyncio.to_thread(job)
        if not info:
            return None
        if info.get('entries'):
            entries = [x for x in info['entries'] if x]
            if not entries:
                return None
            info = entries[0]
        meta = entry_to_meta(info)
        if meta:
            meta['url'] = info.get('webpage_url') or info.get('original_url') or url
        return meta
    except Exception:
        return None


async def search_flat(prefix, query, count=1):
    opts = base_opts()
    opts.update({'ignoreerrors': True, 'extract_flat': True, 'skip_download': True})

    def job():
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(f'{prefix}{count}:{query}', download=False)

    try:
        info = await asyncio.to_thread(job)
    except Exception:
        return []
    if not info:
        return []
    return [m for m in (entry_to_meta(e) for e in info.get('entries') or []) if m]


async def fetch_playlist(url, limit=PLAYLIST_LIMIT):
    opts = base_opts()
    opts.update({
        'noplaylist': False,
        'ignoreerrors': True,
        'extract_flat': 'in_playlist',
        'skip_download': True,
        'playlistend': limit,
    })

    def job():
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=False)

    try:
        info = await asyncio.to_thread(job)
    except Exception:
        return None, []
    if not info:
        return None, []
    items = [m for m in (entry_to_meta(e) for e in info.get('entries') or []) if m]
    return info.get('title'), items[:limit]


async def related_metas(seed, avoid, count=5):
    found = []
    vid = youtube_id(seed['url']) if is_youtube(seed['url']) else None
    if vid:
        _, found = await fetch_playlist(f'https://www.youtube.com/watch?v={vid}&list=RD{vid}', limit=15)
    if not found:
        found = await search_flat('ytsearch', clean_title_for_search(seed['title']), 10)
    result = []
    for item in found:
        if item['url'] in avoid or (item['duration'] and item['duration'] > MAX_TRACK_SECONDS):
            continue
        if any(item['url'] == r['url'] for r in result):
            continue
        result.append(item)
        if len(result) >= count:
            break
    return result


async def get_stream(url):
    global last_stream_error
    last_stream_error = ''
    clients = ['mweb', None, 'tv', 'web_safari'] if (is_youtube(url) or url.startswith('ytsearch')) else [None]
    for client in clients:
        try:
            opts = base_opts()
            opts.update({
                'format': 'bestaudio[ext=m4a]/bestaudio/best',
                'max_filesize': 70 * 1024 * 1024,
                'socket_timeout': 15,
                'ignoreerrors': False,
                'outtmpl': os.path.join(CACHE_DIR, '%(id)s.%(ext)s'),
                'quiet': True,
            })
            if client:
                opts['extractor_args'] = {'youtube': {'player_client': [client]}}

            def job():
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(url, download=True)
                    if not info:
                        return None, None
                    if info.get('entries'):
                        info = info['entries'][0]
                    path = None
                    rd = info.get('requested_downloads')
                    if rd:
                        path = rd[0].get('filepath')
                    if not path:
                        path = ydl.prepare_filename(info)
                    return path, info

            path, info = await asyncio.to_thread(job)
            if path and os.path.exists(path):
                return path, info
        except Exception as e:
            last_stream_error = re.sub(r'\x1b\[[0-9;]*m', '', str(e)).replace('ERROR: ', '')[:250]
            logging.error('get_stream %s: %s', client or 'default', last_stream_error)
    return None, None


async def soundcloud_alternative(track):
    query = clean_title_for_search(track['title'])
    if is_url(query):
        return None
    found = await search_flat('scsearch', query, 1)
    if not found or title_similarity(track['title'], found[0]['title']) < 0.15:
        return None
    path, info = await get_stream(found[0]['url'])
    if not path:
        return None
    return path, info, found[0]


async def wait_dave(vc, timeout=20):
    conn = getattr(vc, '_connection', None)
    if conn is None:
        return
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not getattr(conn, 'dave_protocol_version', 0) or getattr(conn, 'can_encrypt', True):
            logging.info('dave ready: protocol=%s', getattr(conn, 'dave_protocol_version', 0))
            return
        await asyncio.sleep(0.25)
    logging.warning('dave not ready after %ss', timeout)


class PrefetchedAudio:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.first_frame = b''

    def read(self):
        if self.first_frame:
            frame, self.first_frame = self.first_frame, b''
            return frame
        frame = super().read()
        if not frame:
            error = getattr(getattr(self, 'original', self), '_current_error', None)
            if error:
                raise error
        return frame


class CheckedPCMSource(PrefetchedAudio, discord.PCMVolumeTransformer):
    pass




def source_name(url):
    low = (url or '').lower()
    if 'spotify.com' in low:
        return 'spotify'
    if 'soundcloud.com' in low:
        return 'soundcloud'
    if 'youtube.com' in low or 'youtu.be' in low:
        return 'youtube'
    return 'web'


def to_track(meta, user='', uid=None):
    return {
        'id': meta.get('id'),
        'url': meta.get('url') or '',
        'title': meta.get('title') or 'Без названия',
        'uploader': meta.get('uploader') or '',
        'duration': int(meta.get('duration') or 0),
        'live': False,
        'thumb': meta.get('thumb'),
        'src': meta.get('src') or source_name(meta.get('url')),
        'user': user,
        'uid': uid,
    }


def stream_target(track):
    url = track.get('url') or ''
    if url.startswith('http') and 'spotify.com' not in url:
        return url
    return 'ytsearch1:' + clean_title_for_search(track['title'])


players = {}


def get_player(guild):
    p = players.get(guild.id)
    if p is None:
        p = GuildPlayer(guild)
        players[guild.id] = p
    return p


def tail_lines(path, count):
    try:
        with open(path, 'rb') as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 200_000))
            data = f.read().decode('utf-8', errors='replace')
    except OSError:
        return None
    return '\n'.join(data.splitlines()[-count:])


async def fetch_text(url, headers=None):
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, headers=headers) as resp:
            resp.raise_for_status()
            return await resp.text()


class Resolved:
    def __init__(self, tracks=None, title=None, error=None, is_list=False, truncated=0):
        self.tracks = tracks or []
        self.title = title
        self.error = error
        self.is_list = is_list
        self.truncated = truncated


def explain_error(query, cause=''):
    low = (query or '').lower()
    if 'spotify.com' in low or low.startswith('spotify:'):
        if cause == 'nokeys':
            return ('Для ссылок Spotify нужны ключи. Впиши Client ID и Client secret в файл `spotify.json` рядом с ботом (шаги в гайде).')
        return ('Не удалось открыть ссылку Spotify. Это может быть плейлист, который создал сам Spotify (Top 50, Daily Mix), '
                'закрытый плейлист или неверные ключи. Обычные публичные плейлисты, альбомы и треки работают.')
    if 'music.youtube.com' in low or 'youtube.com' in low or 'youtu.be' in low:
        return 'Не удалось открыть ссылку YouTube: видео закрыто, недоступно в регионе или YouTube блокирует запрос.'
    if 'soundcloud.com' in low:
        if 'personalized' in low or '/discover/' in low:
            return 'Это персональная подборка SoundCloud, её не отдают никому, кроме владельца аккаунта. Сохрани её как свой плейлист и кинь ссылку на него.'
        return 'Не удалось открыть ссылку SoundCloud: она закрыта или пустая.'
    return 'Не удалось открыть ссылку: она закрыта или не поддерживается.'


SHORT_HOSTS = ('on.soundcloud.com', 'spotify.link', 'soundcloud.app.goo.gl', 'spoti.fi')


async def expand_short(url):
    try:
        host = urlparse(url).netloc.lower()
    except Exception:
        return url
    if host not in SHORT_HOSTS:
        return url
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        headers = {'User-Agent': 'Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36'}
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            async with session.get(url, allow_redirects=True) as resp:
                final = str(resp.url)
    except Exception:
        logging.exception('short link expand failed: %s', url)
        return url
    if 'soundcloud.com' in final:
        final = final.split('?')[0]
    return final


async def soundcloud_fallback(url):
    if 'soundcloud.com' not in url or '/sets/' in url or '/discover' in url:
        return None
    try:
        text = await fetch_text('https://soundcloud.com/oembed?format=json&url=' + url)
        title = json.loads(text).get('title')
    except Exception:
        return None
    if not title:
        return None
    found = await search_flat('ytsearch', title.replace(' by ', ' ', 1), 1)
    if found:
        return Resolved(tracks=[to_track(found[0])])
    return None


spotify_state = {'token': None, 'until': 0.0}


def spotify_keys():
    cid = os.environ.get('SPOTIFY_CLIENT_ID')
    sec = os.environ.get('SPOTIFY_CLIENT_SECRET')
    if not (cid and sec):
        data = load_json(SPOTIFY_FILE, {})
        cid, sec = data.get('id') or data.get('clientId'), data.get('secret') or data.get('clientSecret')
    if not (cid and sec) and os.path.exists(APP_YML):
        try:
            with open(APP_YML, 'r', encoding='utf-8') as f:
                text = f.read()
            a = re.search(r'clientId:\s*"([^"]+)"', text)
            b = re.search(r'clientSecret:\s*"([^"]+)"', text)
            if a and b:
                cid, sec = a.group(1), b.group(1)
        except OSError:
            pass
    if not cid or not sec or 'YOUR_SPOTIFY' in cid or 'YOUR_SPOTIFY' in sec:
        return None, None
    return cid.strip(), sec.strip()


async def spotify_token(session, cid, sec):
    if spotify_state['token'] and time.time() < spotify_state['until']:
        return spotify_state['token']
    async with session.post('https://accounts.spotify.com/api/token', data={'grant_type': 'client_credentials'},
                            auth=aiohttp.BasicAuth(cid, sec)) as r:
        data = await r.json()
        if r.status != 200 or 'access_token' not in data:
            raise RuntimeError(f'token {r.status}')
    spotify_state['token'] = data['access_token']
    spotify_state['until'] = time.time() + int(data.get('expires_in', 3600)) - 60
    return spotify_state['token']


async def spotify_json(session, token, url, params=None):
    async with session.get(url, params=params, headers={'Authorization': f'Bearer {token}'}) as r:
        if r.status != 200:
            raise RuntimeError(f'http {r.status}')
        return await r.json()


def spotify_meta(tr, thumb=None):
    if not tr or not tr.get('name') or tr.get('type') not in (None, 'track'):
        return None
    artists = ', '.join(a['name'] for a in tr.get('artists', []) if a.get('name'))
    images = (tr.get('album') or {}).get('images') or []
    return {
        'id': tr.get('id'),
        'url': (tr.get('external_urls') or {}).get('spotify') or '',
        'title': f'{artists} - {tr["name"]}' if artists else tr['name'],
        'uploader': artists,
        'duration': int((tr.get('duration_ms') or 0) // 1000),
        'thumb': images[0]['url'] if images else thumb,
        'src': 'spotify',
    }


async def spotify_resolve(q):
    cid, sec = spotify_keys()
    if not cid:
        return Resolved(error=explain_error(q, 'nokeys'))
    m = re.search(r'(track|album|playlist|artist)[/:]([A-Za-z0-9]+)', q)
    if not m:
        return Resolved(error=explain_error(q))
    kind, sid = m.group(1), m.group(2)
    api = 'https://api.spotify.com/v1'
    metas = []
    title = None
    try:
        timeout = aiohttp.ClientTimeout(total=20)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            token = await spotify_token(session, cid, sec)
            if kind == 'track':
                one = spotify_meta(await spotify_json(session, token, f'{api}/tracks/{sid}'))
                if one:
                    metas.append(one)
            elif kind == 'artist':
                data = await spotify_json(session, token, f'{api}/artists/{sid}/top-tracks', {'market': 'UA'})
                title = 'Топ исполнителя'
                metas = [x for x in (spotify_meta(t) for t in data.get('tracks', [])) if x]
            elif kind == 'album':
                data = await spotify_json(session, token, f'{api}/albums/{sid}')
                title = data.get('name')
                thumb = (data.get('images') or [{}])[0].get('url')
                page = data.get('tracks') or {}
                while page and len(metas) < PLAYLIST_LIMIT:
                    metas += [x for x in (spotify_meta(t, thumb) for t in page.get('items', [])) if x]
                    nxt = page.get('next')
                    page = await spotify_json(session, token, nxt) if nxt else None
            else:
                info = await spotify_json(session, token, f'{api}/playlists/{sid}', {'fields': 'name'})
                title = info.get('name')
                url = f'{api}/playlists/{sid}/items'
                params = {'limit': 100}
                while url and len(metas) < PLAYLIST_LIMIT:
                    try:
                        page = await spotify_json(session, token, url, params)
                    except RuntimeError:
                        if url.endswith('/items'):
                            url = f'{api}/playlists/{sid}/tracks'
                            continue
                        raise
                    for it in page.get('items', []):
                        x = spotify_meta(it.get('track') or it.get('item'))
                        if x:
                            metas.append(x)
                    url, params = page.get('next'), None
    except Exception as e:
        logging.error('spotify failed: %s', e)
        return Resolved(error=explain_error(q))
    if not metas:
        return Resolved(error=explain_error(q))
    cut_n = max(0, len(metas) - PLAYLIST_LIMIT)
    tracks = [to_track(x) for x in metas[:PLAYLIST_LIMIT]]
    if kind == 'track':
        return Resolved(tracks=tracks[:1])
    return Resolved(tracks=tracks, title=title or 'Плейлист', is_list=True, truncated=cut_n)


def to_music_host(url):
    return url.replace('://music.youtube.com', '://www.youtube.com')


async def resolve(query):
    found = re.search(r'https?://\S+', query)
    raw = found.group(0) if found else query.strip()
    q = normalize_query(await expand_short(raw))
    low = q.lower()
    if low.startswith('spotify:') or 'open.spotify.com' in low:
        return await spotify_resolve(q)
    if is_url(q):
        url = to_music_host(clean_youtube_url(q))
        if is_playlist_url(url):
            title, items = await fetch_playlist(url, PLAYLIST_LIMIT)
            if not items:
                return Resolved(error=explain_error(q))
            return Resolved(tracks=[to_track(m) for m in items], title=title or 'Плейлист', is_list=True)
        meta = await fetch_metadata(url)
        if not meta:
            alt = await soundcloud_fallback(url)
            if alt:
                return alt
            return Resolved(error=explain_error(q))
        return Resolved(tracks=[to_track(meta)])
    for prefix in ('ytsearch', 'scsearch'):
        items = await search_flat(prefix, q, 1)
        if items:
            return Resolved(tracks=[to_track(items[0])])
    return Resolved(error='Ничего не нашёл по этому запросу.')


async def related_tracks(seed, avoid, count=5):
    seed_meta = {'url': seed.get('url') or '', 'title': seed['title']}
    if 'spotify.com' in seed_meta['url']:
        seed_meta['url'] = ''
    items = await related_metas(seed_meta, avoid, count)
    return [to_track(m) for m in items]


def voice_block_reason(guild, channel):
    if not channel.permissions_for(guild.me).speak:
        return 'У бота нет права «Говорить» в этом канале.'
    state = guild.me.voice
    if state and (state.mute or state.suppress):
        return 'Бот заглушён на сервере или находится в слушателях трибуны.'
    return None


def theme_of(guild_id):
    name = config['settings'].get(str(guild_id), {}).get('theme', 'classic')
    return name if name in THEMES else 'classic'


def bar_chars(pos, total, width, full, empty):
    if not total:
        return empty * width
    filled = max(0, min(width, int(pos / total * width)))
    return full * filled + empty * (width - filled)


def progress_line(pos, total, theme):
    if not total:
        return '🔴 LIVE'
    if theme == 'retro':
        return f'[{bar_chars(pos, total, 18, "█", "░")}] {fmt_time(pos)} / {fmt_time(total)}'
    if theme == 'neon':
        return f'`{fmt_time(pos)}` {bar_chars(pos, total, 14, "▰", "▱")} `{fmt_time(total)}`'
    if theme == 'minimal':
        idx = min(11, int(pos / total * 12))
        return f'`{fmt_time(pos)}` ' + '─' * idx + '●' + '─' * (11 - idx) + f' `{fmt_time(total)}`'
    idx = min(15, int(pos / total * 16))
    return f'`{fmt_time(pos)}` ' + '▬' * idx + '🔘' + '▬' * (15 - idx) + f' `{fmt_time(total)}`'


async def update_presence():
    active = [p for p in players.values() if p.current]
    if active:
        activity = discord.Activity(type=discord.ActivityType.listening, name=truncate(active[-1].current['title'], 120))
    else:
        activity = discord.Streaming(name='DaZreX Music', url='https://dazrex.pages.dev')
    try:
        await bot.change_presence(activity=activity)
    except Exception:
        pass


class GuildPlayer:
    def __init__(self, guild):
        self.guild = guild
        self.gid = str(guild.id)
        self.settings = config['settings'].setdefault(self.gid, {})
        self.channel = None
        self.queue = []
        self.current = None
        self.last = None
        self.loop = 'off'
        self.lock = asyncio.Lock()
        self.voice_lock = asyncio.Lock()
        self.gen = 0
        self.force_next = False
        self.skip_loading = False
        self.panel = None
        self.view = None
        self.panel_edit_at = 0.0
        self.accent = 'blue'
        self.icon_color = 'blue'
        self.prefetch = None
        self.started_at = 0.0
        self.paused_at = None
        self.paused_total = 0.0
        self.offset = 0
        self.idle_since = time.monotonic()
        self.alone_since = None
        self.played_any = False

    @property
    def vc(self):
        return self.guild.voice_client

    @property
    def connected(self):
        vc = self.vc
        return bool(vc and vc.is_connected())

    @property
    def volume_pct(self):
        return int(self.settings.get('volume', DEFAULT_VOLUME))

    @property
    def radio(self):
        return bool(self.settings.get('radio', False))

    @property
    def theme(self):
        return theme_of(self.guild.id)

    def is_paused(self):
        return self.paused_at is not None

    def position(self):
        if not self.current:
            return 0
        end = self.paused_at if self.paused_at is not None else time.monotonic()
        return self.offset + max(0.0, end - self.started_at - self.paused_total)

    async def say(self, text, kind='info'):
        if not self.channel:
            return
        try:
            await self.channel.send(embed=emb(text, kind))
        except discord.HTTPException:
            pass

    async def connect(self, channel):
        async with self.voice_lock:
            vc = self.guild.voice_client
            if vc and vc.is_connected():
                if vc.channel != channel:
                    await vc.move_to(channel)
                return vc
            if vc:
                try:
                    await vc.disconnect(force=True)
                except Exception:
                    pass
            return await channel.connect(self_deaf=True)

    def remember(self, track):
        hist = config['history'].setdefault(self.gid, [])
        if hist and hist[-1]['url'] == track['url']:
            return
        hist.append({'title': track['title'], 'url': track['url'], 'user': track.get('user', '')})
        del hist[:-HISTORY_KEEP]

    def count_top(self, track):
        data = config['top'].setdefault(self.gid, {'tracks': {}, 'users': {}})
        key = track.get('url') or track['title']
        entry = data['tracks'].setdefault(key, {'t': track['title'], 'u': track.get('url', ''), 'n': 0})
        entry['n'] += 1
        if len(data['tracks']) > TOP_KEEP:
            weakest = sorted(data['tracks'].items(), key=lambda kv: kv[1]['n'])[:len(data['tracks']) - TOP_KEEP]
            for k, _ in weakest:
                data['tracks'].pop(k, None)
        uid = track.get('uid')
        if uid:
            data['users'][str(uid)] = data['users'].get(str(uid), 0) + 1

    def protected_paths(self):
        keep = {t.get('_path') for t in self.queue}
        if self.current:
            keep.add(self.current.get('_path'))
        pf = self.prefetch
        if pf and pf['task'].done() and not pf['task'].cancelled():
            try:
                keep.add(pf['task'].result()[0])
            except Exception:
                pass
        keep.discard(None)
        return keep

    def release(self, path):
        if path and path not in self.protected_paths():
            remove_file(path)

    def drop_prefetch(self):
        pf, self.prefetch = self.prefetch, None
        if not pf:
            return
        pf['discard'] = True
        task = pf['task']
        if task.done():
            if not task.cancelled():
                try:
                    self.release(task.result()[0])
                except Exception:
                    pass

    def prefetch_done(self, pf, task):
        if pf['discard'] and not task.cancelled():
            try:
                self.release(task.result()[0])
            except Exception:
                pass

    def schedule_prefetch(self):
        if not self.current or not self.queue or self.loop == 'track':
            if not self.queue:
                self.drop_prefetch()
            return
        nxt = self.queue[0]
        pf = self.prefetch
        key = nxt.get('url') or nxt['title']
        if pf and pf['key'] == key:
            return
        self.drop_prefetch()
        pf = {'key': key, 'discard': False}
        pf['task'] = asyncio.create_task(get_stream(stream_target(nxt)))
        pf['task'].add_done_callback(lambda t, pf=pf: self.prefetch_done(pf, t))
        self.prefetch = pf

    def queue_changed(self):
        self.schedule_prefetch()

    async def refresh_panel(self):
        if self.panel and self.view and self.current:
            self.view.sync()
            self.panel_edit_at = time.monotonic()
            try:
                await self.panel.edit(embed=self.now_embed(), view=self.view)
            except discord.NotFound:
                self.panel = None
                self.view = None
            except discord.HTTPException:
                pass

    async def tick_panel(self):
        if not (self.panel and self.current) or self.is_paused():
            return
        self.panel_edit_at = time.monotonic()
        try:
            await self.panel.edit(embed=self.now_embed())
        except discord.NotFound:
            self.panel = None
            self.view = None
        except discord.HTTPException:
            pass

    async def clear_panel(self):
        panel, self.panel, self.view = self.panel, None, None
        if panel:
            try:
                await panel.delete()
            except discord.HTTPException:
                pass

    async def send_panel(self):
        await self.clear_panel()
        if not self.channel or not self.current:
            return
        self.accent = await accent_for(self.current)
        self.icon_color = self.accent if self.accent in PANEL_ICONS else 'blue'
        self.view = PlayerView(self)
        self.panel_edit_at = time.monotonic()
        if self.icon_color != self.accent:
            asyncio.create_task(self.upgrade_icons(self.accent, self.current))
        try:
            self.panel = await self.channel.send(embed=self.now_embed(), view=self.view)
        except discord.HTTPException:
            self.panel = None
            self.view = None

    async def upgrade_icons(self, color, track):
        try:
            if not await ensure_color(color):
                return
        except Exception:
            logging.exception('icon color upload failed: %s', color)
            return
        if self.current is track and self.accent == color:
            self.icon_color = color
            await self.refresh_panel()

    def now_embed(self):
        t = self.current
        paused = self.is_paused()
        theme = self.theme
        pos = self.position()
        dur = t.get('duration') or 0
        loop_text = {'off': 'выкл', 'track': 'трек', 'queue': 'очередь'}[self.loop]
        nxt = self.queue[0]['title'] if self.queue else '-'
        url = t.get('url') or None
        if theme == 'retro':
            e = discord.Embed(color=0x00FF66)
            lines = [
                '\u001b[1;32m> NOW PLAYING\u001b[0m' if not paused else '\u001b[1;33m> PAUSED\u001b[0m',
                f'\u001b[0;32mTITLE  : {truncate(t["title"], 48)}',
                f'ARTIST : {truncate(t.get("uploader") or "-", 48)}',
                f'{progress_line(pos, dur, theme)}',
                f'VOL {self.volume_pct}%  LOOP {loop_text}  RADIO {"ON" if self.radio else "OFF"}  QUEUE {len(self.queue)}',
                f'NEXT   : {truncate(nxt, 48)}\u001b[0m',
            ]
            e.description = '```ansi\n' + '\n'.join(lines) + '\n```' + (f'\n{link("Открыть источник", url)}' if url else '')
            e.set_footer(text=f'DaZreX Music • заказал {truncate(t.get("user") or "-", 30)}')
            return e
        if theme == 'minimal':
            e = discord.Embed(color=0x2B2D31)
            who = f' — {truncate(t["uploader"], 40)}' if t.get('uploader') else ''
            head = f'{"⏸" if paused else "▶"} **{link(t["title"], url, 80)}**{who}'
            e.description = f'{head}\n{progress_line(pos, dur, theme)}'
            e.set_footer(text=f'{self.volume_pct}% • повтор: {loop_text} • в очереди: {len(self.queue)}')
            return e
        if theme == 'neon':
            e = discord.Embed(title=truncate(t['title'], 250), url=url, color=0xFF2BD6 if not paused else 0x00E5FF)
            e.set_author(name='⏸ PAUSED' if paused else '💜 NOW PLAYING')
            if t.get('thumb'):
                e.set_image(url=t['thumb'])
            desc = f'👤 {truncate(t["uploader"], 80)}\n' if t.get('uploader') else ''
            e.description = desc + progress_line(pos, dur, theme)
            e.add_field(name='🔊', value=f'{self.volume_pct}%', inline=True)
            e.add_field(name='🔁', value=loop_text, inline=True)
            e.add_field(name='📻', value='вкл' if self.radio else 'выкл', inline=True)
            e.add_field(name='⏭ Далее', value=link(self.queue[0]['title'], self.queue[0].get('url'), 45) if self.queue else '-', inline=False)
            e.set_footer(text=f'DaZreX Music • {truncate(t.get("user") or "-", 30)} • в очереди: {len(self.queue)}')
            return e
        e = discord.Embed(title=truncate(t['title'], 250), url=url, color=COLORS['warn'] if paused else accent_int(self.accent))
        e.set_author(name='Пауза' if paused else 'Сейчас играет')
        if t.get('thumb'):
            e.set_thumbnail(url=t['thumb'])
        desc = f'{truncate(t["uploader"], 80)}\n' if t.get('uploader') else ''
        desc += f'Запросил: **{truncate(t.get("user") or "-", 40)}**\n\n'
        e.description = desc + progress_line(pos, dur, theme)
        e.set_footer(text=f'DaZreX Music • в очереди: {len(self.queue)}')
        return e

    async def kick(self):
        await self.play_next()

    async def play_next(self):
        async with self.lock:
            if self.current is not None:
                return
            while True:
                if not self.connected:
                    return
                if not self.queue:
                    if await self.fill_radio():
                        continue
                    await self.on_idle()
                    return
                track = self.queue.pop(0)
                if await self.start_track(track):
                    return

    async def on_idle(self):
        self.current = None
        self.idle_since = time.monotonic()
        self.drop_prefetch()
        await self.clear_panel()
        if self.played_any:
            self.played_any = False
            await self.say('Очередь закончилась. Добавь ещё треков командой `play`.', 'info')
        await update_presence()

    async def fill_radio(self):
        if not self.radio or not self.last:
            return False
        avoid = {h['url'] for h in config['history'].get(self.gid, [])}
        avoid.add(self.last.get('url') or '')
        try:
            items = await related_tracks(self.last, avoid)
        except Exception:
            logging.exception('radio failed')
            return False
        if not items:
            return False
        for item in items:
            item['user'] = 'Радио 📻'
            item['uid'] = None
            self.queue.append(item)
        return True

    async def resolve_path(self, track):
        path = track.get('_path')
        if path and os.path.exists(path):
            return path, None, None
        track.pop('_path', None)
        info = None
        pf = self.prefetch
        key = track.get('url') or track['title']
        if pf and pf['key'] == key:
            self.prefetch = None
            try:
                path, info = await pf['task']
            except asyncio.CancelledError:
                path, info = None, None
        if not path:
            path, info = await get_stream(stream_target(track))
        if path:
            return path, info, None
        alt = await soundcloud_alternative(track)
        if alt:
            return alt[0], alt[1], alt[2]
        return None, None, None

    async def make_source(self, track, path, start=0):
        before = '-loglevel warning'
        if start:
            before += f' -ss {int(start)}'
        vol = self.volume_pct / 100
        source = CheckedPCMSource(discord.FFmpegPCMAudio(
            path, executable=FFMPEG, before_options=before,
            options='-map 0:a:0 -vn', stderr=sys.stderr,
        ), volume=vol)
        try:
            source.first_frame = await asyncio.to_thread(source.read)
            if not source.first_frame:
                raise RuntimeError('FFmpeg не вернул ни одного аудиокадра')
        except BaseException:
            source.cleanup()
            raise
        return source

    async def launch(self, track, path, start=0):
        source = await self.make_source(track, path, start)
        vc = self.vc
        if not vc or not vc.is_connected():
            source.cleanup()
            return False
        await wait_dave(vc)
        if not vc.is_connected():
            source.cleanup()
            return False
        self.gen += 1
        gen = self.gen
        loop = asyncio.get_running_loop()
        self.current = track
        self.offset = start
        self.started_at = time.monotonic()
        self.paused_at = None
        self.paused_total = 0.0
        try:
            vc.play(source, after=lambda e: asyncio.run_coroutine_threadsafe(self.on_end(gen, e), loop))
        except Exception:
            self.current = None
            source.cleanup()
            raise
        return True

    async def start_track(self, track, start=0):
        self.skip_loading = False
        try:
            path, info, alt = await self.resolve_path(track)
        except Exception:
            logging.exception('resolve failed')
            path, info, alt = None, None, None
        if self.skip_loading:
            self.skip_loading = False
            remove_file(path)
            return False
        if not path:
            why = f'\n`{truncate(last_stream_error, 200)}`' if last_stream_error else ''
            await self.say(f"Не удалось воспроизвести **{truncate(track['title'], 100)}**, пропускаю.{why}", 'warn')
            return False
        track['_path'] = path
        if info:
            track['duration'] = int(info.get('duration') or track.get('duration') or 0)
            if not track.get('thumb'):
                track['thumb'] = info.get('thumbnail')
            if not track.get('uploader'):
                track['uploader'] = info.get('uploader') or info.get('channel') or ''
            if not track.get('url'):
                track['url'] = info.get('webpage_url') or ''
        if alt:
            track['title'] = alt['title']
            track['url'] = alt['url']
        try:
            ok = await self.launch(track, path, start)
        except Exception as e:
            logging.exception('playback error')
            remove_file(path)
            await self.say(f'Ошибка воспроизведения: `{type(e).__name__}: {truncate(str(e), 200)}`', 'err')
            return False
        if not ok:
            remove_file(path)
            return False
        logging.info('track start: %s dur=%s start=%s', track['title'], track.get('duration'), start)
        self.last = track
        self.played_any = True
        self.idle_since = None
        if not start:
            self.remember(track)
            self.count_top(track)
            save_config()
        await self.send_panel()
        self.schedule_prefetch()
        await update_presence()
        return True

    async def on_end(self, gen, error):
        if gen != self.gen:
            return
        track = self.current
        self.current = None
        force, self.force_next = self.force_next, False
        if error:
            logging.error('player error: %s', error)
            await self.say('Воспроизведение прервано. Подробности: `debug` (для владельца).', 'warn')
        keep = False
        if track and not error:
            if self.loop == 'track' and not force:
                self.queue.insert(0, track)
                keep = True
            elif self.loop == 'queue':
                self.queue.append(clean_track(track))
        if track and not keep:
            self.release(track.get('_path'))
        await self.play_next()

    async def skip(self):
        vc = self.vc
        if self.current and vc:
            self.force_next = True
            vc.stop()
            return True
        if self.lock.locked():
            self.skip_loading = True
            return True
        return False

    async def pause(self):
        vc = self.vc
        if vc and self.current and not self.is_paused():
            vc.pause()
            self.paused_at = time.monotonic()
            return True
        return False

    async def resume(self):
        vc = self.vc
        if vc and self.current and self.is_paused():
            vc.resume()
            self.paused_total += time.monotonic() - self.paused_at
            self.paused_at = None
            return True
        return False

    async def set_volume(self, pct):
        pct = max(1, min(MAX_VOLUME, int(pct)))
        self.settings['volume'] = pct
        save_config()
        vc = self.vc
        src = vc.source if vc else None
        if isinstance(src, discord.PCMVolumeTransformer):
            src.volume = pct / 100
        return pct

    def set_loop(self, mode):
        self.loop = mode
        self.schedule_prefetch()

    def cycle_loop(self):
        order = ['off', 'track', 'queue']
        self.set_loop(order[(order.index(self.loop) + 1) % 3])
        return self.loop

    def toggle_radio(self):
        self.settings['radio'] = not self.radio
        save_config()
        return self.radio

    def shuffle(self):
        random.shuffle(self.queue)
        self.queue_changed()

    def remove(self, number):
        if not 1 <= number <= len(self.queue):
            return None
        track = self.queue.pop(number - 1)
        self.release(track.get('_path'))
        self.queue_changed()
        return track

    def move(self, src, dst):
        n = len(self.queue)
        if not (1 <= src <= n and 1 <= dst <= n):
            return None
        track = self.queue.pop(src - 1)
        self.queue.insert(dst - 1, track)
        self.queue_changed()
        return track

    def clear(self):
        count = len(self.queue)
        for t in self.queue:
            self.release(t.get('_path'))
        self.queue.clear()
        self.drop_prefetch()
        return count

    async def seek(self, seconds):
        track = self.current
        vc = self.vc
        if not track or not vc or track.get('live'):
            return False
        path = track.get('_path')
        if not path or not os.path.exists(path):
            return False
        was_paused = self.is_paused()
        self.gen += 1
        vc.stop()
        try:
            await self.launch(track, path, seconds)
        except Exception:
            logging.exception('seek failed')
            self.current = None
            await self.play_next()
            return False
        if was_paused:
            await self.pause()
        return True

    async def again(self):
        hist = config['history'].get(self.gid, [])
        prev = None
        if self.current and len(hist) >= 2:
            prev = hist[-2]
        elif not self.current and hist:
            prev = hist[-1]
        if not prev:
            return None
        track = to_track({'url': prev['url'], 'title': prev['title']}, prev.get('user', ''))
        self.queue.insert(0, track)
        self.queue_changed()
        if self.current:
            await self.skip()
        else:
            await self.play_next()
        return track

    async def cleanup(self):
        self.gen += 1
        self.force_next = False
        self.queue.clear()
        self.drop_prefetch()
        if self.current:
            remove_file(self.current.get('_path'))
        self.current = None
        await self.clear_panel()
        await update_presence()

    async def destroy(self):
        logging.info('destroy player: guild %s', self.guild.id)
        players.pop(self.guild.id, None)
        self.gen += 1
        vc = self.vc
        if vc:
            try:
                if vc.is_playing() or vc.is_paused():
                    vc.stop()
                await vc.disconnect(force=True)
            except Exception:
                logging.exception('disconnect failed')
        await self.cleanup()
        save_state()


def snapshot_state():
    out = {}
    for gid, p in players.items():
        if not p.connected or not (p.current or p.queue):
            continue
        out[str(gid)] = {
            'voice': p.vc.channel.id,
            'text': p.channel.id if p.channel else None,
            'current': clean_track(p.current) if p.current else None,
            'pos': int(p.position()),
            'queue': [clean_track(t) for t in p.queue[:QUEUE_LIMIT]],
            'loop': p.loop,
            'paused': p.is_paused(),
        }
    return out


def save_state():
    write_json(STATE_FILE, snapshot_state())


async def restore_state():
    data = load_json(STATE_FILE, {})
    if not isinstance(data, dict) or not data:
        return
    restored = 0
    for gid, st in data.items():
        try:
            guild = bot.get_guild(int(gid))
            channel = guild.get_channel(int(st['voice'])) if guild else None
            if not channel or not [m for m in channel.members if not m.bot]:
                continue
            p = get_player(guild)
            p.channel = guild.get_channel(int(st['text'])) if st.get('text') else None
            p.loop = st.get('loop', 'off')
            p.queue = [t for t in st.get('queue', []) if t.get('url') or t.get('title')]
            await p.connect(channel)
            cur = st.get('current')
            async with p.lock:
                if cur and (cur.get('url') or cur.get('title')):
                    await p.start_track(cur, start=int(st.get('pos', 0)))
                    if st.get('paused'):
                        await p.pause()
            if not p.current:
                await p.play_next()
            await p.say('♻️ Я перезапускался и вернул музыку на место.', 'ok')
            restored += 1
        except Exception:
            logging.exception('restore failed for %s', gid)
            players.pop(int(gid), None)
    logging.info('restored players: %s', restored)


ICON_NAMES = ['prev', 'play', 'pause', 'next', 'stop', 'loop', 'loop1', 'shuffle', 'voldown', 'volup', 'star', 'queue']
ICON_FALLBACK = {'prev': '⏮️', 'play': '▶️', 'pause': '⏸️', 'next': '⏭️', 'stop': '⏹️', 'loop': '🔁', 'loop1': '🔂', 'shuffle': '🔀', 'voldown': '🔉', 'volup': '🔊', 'star': '⭐', 'queue': '📋'}
ACCENTS = {
    'blue': (59, 155, 255), 'red': (255, 82, 82), 'orange': (255, 159, 67), 'yellow': (255, 214, 10),
    'green': (48, 209, 88), 'teal': (64, 224, 208), 'purple': (175, 110, 255), 'pink': (255, 105, 180), 'white': (235, 235, 235),
}
HUE_BUCKETS = [(15, 'red'), (40, 'orange'), (70, 'yellow'), (165, 'green'), (200, 'teal'), (255, 'blue'), (300, 'purple'), (345, 'pink'), (361, 'red')]
PANEL_ICONS = {}
APP_EMOJIS = {}
ACCENT_CACHE = {}
ICON_LOCKS = {}
ICON_CLIENT = None
try:
    from PIL import Image
except Exception:
    Image = None


def panel_icon(color, name):
    return PANEL_ICONS.get(color, {}).get(name) or PANEL_ICONS.get('blue', {}).get(name) or ICON_FALLBACK[name]


def accent_int(color):
    r, g, b = ACCENTS.get(color, ACCENTS['blue'])
    return (r << 16) | (g << 8) | b


async def load_icons(client):
    global ICON_CLIENT
    ICON_CLIENT = client
    if not os.path.isdir(os.path.join(BASE_DIR, 'icons')):
        return
    try:
        for e in await client.fetch_application_emojis():
            APP_EMOJIS[e.name] = e
        await ensure_color('blue')
        logging.info('icons ready: blue=%s pillow=%s', 'blue' in PANEL_ICONS, Image is not None)
    except Exception:
        logging.exception('icons failed, using standard emoji')


def recolor_png(path, color):
    import io
    img = Image.open(path).convert('RGBA')
    alpha = img.getchannel('A')
    out = Image.new('RGBA', img.size, ACCENTS[color] + (255,))
    out.putalpha(alpha)
    buf = io.BytesIO()
    out.save(buf, 'PNG')
    return buf.getvalue()


async def ensure_color(color):
    if color in PANEL_ICONS or ICON_CLIENT is None:
        return color in PANEL_ICONS
    if color != 'blue' and Image is None:
        return False
    lock = ICON_LOCKS.setdefault(color, asyncio.Lock())
    async with lock:
        if color in PANEL_ICONS:
            return True
        folder = os.path.join(BASE_DIR, 'icons')
        found = {}
        for name in ICON_NAMES:
            key = 'dz_' + name if color == 'blue' else f'dz_{color}_{name}'
            emoji = APP_EMOJIS.get(key)
            if emoji is None:
                path = os.path.join(folder, name + '.png')
                if not os.path.isfile(path):
                    return False
                if color == 'blue':
                    with open(path, 'rb') as f:
                        data = f.read()
                else:
                    data = await asyncio.to_thread(recolor_png, path, color)
                emoji = await ICON_CLIENT.create_application_emoji(name=key, image=data)
                APP_EMOJIS[key] = emoji
            found[name] = emoji
        PANEL_ICONS[color] = found
        return True


def hue_color_name(img):
    import colorsys
    small = img.convert('RGB').resize((32, 32))
    weights = {}
    total = 0.0
    for r, g, b in small.getdata():
        h, sat, val = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if sat < 0.25 or val < 0.25:
            continue
        deg = h * 360
        name = next(n for lim, n in HUE_BUCKETS if deg < lim)
        w = sat * val
        weights[name] = weights.get(name, 0) + w
        total += w
    if not weights or total < 1024 * 0.08:
        return 'white'
    return max(weights, key=weights.get)


async def accent_for(track):
    url = track.get('thumb')
    if not url or Image is None:
        return 'blue'
    if url in ACCENT_CACHE:
        return ACCENT_CACHE[url]
    color = 'blue'
    try:
        import io
        timeout = aiohttp.ClientTimeout(total=6)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                data = await resp.read()
        img = await asyncio.to_thread(lambda: Image.open(io.BytesIO(data)))
        color = await asyncio.to_thread(hue_color_name, img)
    except Exception:
        logging.info('accent color failed for %s', url)
    if len(ACCENT_CACHE) > 300:
        ACCENT_CACHE.clear()
    ACCENT_CACHE[url] = color
    return color


class PlayerView(discord.ui.View):
    def __init__(self, p):
        super().__init__(timeout=None)
        self.p = p
        self.sync()

    def sync(self):
        p = self.p
        paused = p.is_paused()
        c = p.icon_color
        self.again_btn.emoji = panel_icon(c, 'prev')
        self.pause_btn.emoji = panel_icon(c, 'play' if paused else 'pause')
        self.skip_btn.emoji = panel_icon(c, 'next')
        self.stop_btn.emoji = panel_icon(c, 'stop')
        self.loop_btn.emoji = panel_icon(c, 'loop1' if p.loop == 'track' else 'loop')
        self.vol_down_btn.emoji = panel_icon(c, 'voldown')
        self.vol_up_btn.emoji = panel_icon(c, 'volup')
        self.shuffle_btn.emoji = panel_icon(c, 'shuffle')
        self.fav_btn.emoji = panel_icon(c, 'star')
        self.queue_btn.emoji = panel_icon(c, 'queue')
        self.loop_btn.style = discord.ButtonStyle.secondary if p.loop == 'off' else discord.ButtonStyle.primary

    async def interaction_check(self, interaction):
        vc = self.p.vc
        voice = getattr(interaction.user, 'voice', None)
        if vc and voice and voice.channel == vc.channel:
            return True
        await interaction.response.send_message(embed=emb('Зайди в голосовой канал с ботом.', 'err'), ephemeral=True)
        return False

    async def refresh(self, interaction):
        if not self.p.current:
            return await interaction.response.send_message(embed=emb('Сейчас ничего не играет.', 'warn'), ephemeral=True)
        self.sync()
        self.p.panel_edit_at = time.monotonic()
        await interaction.response.edit_message(embed=self.p.now_embed(), view=self)

    @discord.ui.button(emoji='▶️', style=discord.ButtonStyle.secondary, row=0)
    async def again_btn(self, interaction, button):
        await interaction.response.defer()
        track = await self.p.again()
        if not track:
            await interaction.followup.send(embed=emb('Нет предыдущего трека.', 'warn'), ephemeral=True)

    @discord.ui.button(emoji='▶️', style=discord.ButtonStyle.secondary, row=0)
    async def pause_btn(self, interaction, button):
        if self.p.is_paused():
            await self.p.resume()
        else:
            await self.p.pause()
        await self.refresh(interaction)

    @discord.ui.button(emoji='▶️', style=discord.ButtonStyle.secondary, row=0)
    async def skip_btn(self, interaction, button):
        await interaction.response.defer()
        await self.p.skip()

    @discord.ui.button(emoji='▶️', style=discord.ButtonStyle.secondary, row=0)
    async def stop_btn(self, interaction, button):
        await interaction.response.defer()
        await self.p.destroy()
        await interaction.followup.send(embed=emb('Остановил и вышел.', 'ok'), ephemeral=True)

    @discord.ui.button(emoji='▶️', style=discord.ButtonStyle.secondary, row=0)
    async def loop_btn(self, interaction, button):
        self.p.cycle_loop()
        await self.refresh(interaction)

    @discord.ui.button(emoji='▶️', style=discord.ButtonStyle.secondary, row=1)
    async def vol_down_btn(self, interaction, button):
        await self.p.set_volume(self.p.volume_pct - 10)
        await self.refresh(interaction)

    @discord.ui.button(emoji='▶️', style=discord.ButtonStyle.secondary, row=1)
    async def vol_up_btn(self, interaction, button):
        await self.p.set_volume(self.p.volume_pct + 10)
        await self.refresh(interaction)

    @discord.ui.button(emoji='▶️', style=discord.ButtonStyle.secondary, row=1)
    async def shuffle_btn(self, interaction, button):
        if len(self.p.queue) < 2:
            return await interaction.response.send_message(embed=emb('В очереди меньше двух треков.', 'warn'), ephemeral=True)
        self.p.shuffle()
        await self.refresh(interaction)

    @discord.ui.button(emoji='▶️', style=discord.ButtonStyle.secondary, row=1)
    async def fav_btn(self, interaction, button):
        t = self.p.current
        if not t:
            return await interaction.response.send_message(embed=emb('Сейчас ничего не играет.', 'warn'), ephemeral=True)
        text = add_favorite(interaction.user.id, t)
        await interaction.response.send_message(embed=emb(text, 'ok'), ephemeral=True)

    @discord.ui.button(emoji='▶️', style=discord.ButtonStyle.secondary, row=1)
    async def queue_btn(self, interaction, button):
        await interaction.response.send_message(embed=queue_embed(self.p, 0), ephemeral=True)


def add_favorite(uid, track):
    favs = config['favorites'].setdefault(str(uid), [])
    url = track.get('url')
    if any(f['url'] == url for f in favs):
        return 'Уже в избранном ⭐'
    favs.append({'title': track['title'], 'url': url})
    save_config()
    return 'Добавлено в избранное ⭐'


def queue_embed(p, page):
    pages = max(1, math.ceil(len(p.queue) / QUEUE_PAGE))
    page = max(0, min(page, pages - 1))
    chunk = p.queue[page * QUEUE_PAGE:(page + 1) * QUEUE_PAGE]
    lines = []
    if p.current:
        lines.append(f"**Сейчас:** {link(p.current['title'], p.current.get('url'))}")
        lines.append('')
    if not chunk:
        lines.append('Очередь пуста.')
    for i, t in enumerate(chunk, start=page * QUEUE_PAGE + 1):
        dur = f" `{fmt_time(t['duration'])}`" if t.get('duration') else ''
        lines.append(f"`{i}.` {link(t['title'], t.get('url'))}{dur} · {truncate(t.get('user') or '', 20)}")
    total = sum(t.get('duration') or 0 for t in p.queue)
    e = discord.Embed(title='📋 Очередь', description='\n'.join(lines), color=COLORS['info'])
    flags = []
    if p.loop != 'off':
        flags.append('повтор: ' + ('трек' if p.loop == 'track' else 'очередь'))
    if p.radio:
        flags.append('радио')
    foot = f'Стр. {page + 1}/{pages} • треков: {len(p.queue)}'
    if total:
        foot += f' • {fmt_time(total)}'
    if flags:
        foot += ' • ' + ', '.join(flags)
    e.set_footer(text=foot)
    return e


class QueueView(discord.ui.View):
    def __init__(self, p, page=0):
        super().__init__(timeout=120)
        self.p = p
        self.page = page
        self.sync()

    def sync(self):
        pages = max(1, math.ceil(len(self.p.queue) / QUEUE_PAGE))
        self.page = max(0, min(self.page, pages - 1))
        self.prev_btn.disabled = self.page <= 0
        self.next_btn.disabled = self.page >= pages - 1

    @discord.ui.button(emoji='◀️', style=discord.ButtonStyle.secondary)
    async def prev_btn(self, interaction, button):
        self.page -= 1
        self.sync()
        await interaction.response.edit_message(embed=queue_embed(self.p, self.page), view=self)

    @discord.ui.button(emoji='▶️', style=discord.ButtonStyle.secondary)
    async def next_btn(self, interaction, button):
        self.page += 1
        self.sync()
        await interaction.response.edit_message(embed=queue_embed(self.p, self.page), view=self)

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True


HELP_SECTIONS = {
    'home': ('🏠', 'Главная', 'Что умеет бот'),
    'music': ('🎶', 'Музыка', 'Включить, пауза, перемотка, громкость'),
    'queue': ('📋', 'Очередь', 'Порядок, повтор, радио'),
    'fav': ('⭐', 'Избранное и топ', 'Любимые треки, история, топ сервера'),
    'look': ('🎨', 'Оформление', 'Темы панели плеера'),
    'owner': ('🛠', 'Для владельца', 'Лог, обновление, перезапуск'),
    'other': ('⚙️', 'Прочее', 'Префикс, статус, автовыход'),
}


def help_embed(prefix, key):
    P = prefix
    e = discord.Embed(color=COLORS['info'])
    e.set_author(name='DaZreX Music')
    if key == 'home':
        e.title = '🎵 Все команды бота'
        e.description = (
            'Музыка из YouTube, YouTube Music, Spotify и SoundCloud: треки, плейлисты, очередь, повтор и радио.\n\n'
            '**Быстрый старт**\n'
            f'`{P}play <название или ссылка>` - включить музыку\n'
            f'`{P}queue` - посмотреть очередь\n'
            f'`{P}help` - открыть это меню\n\n'
            'Можно кидать ссылки на плейлисты, альбомы и треки Spotify и YouTube Music.\n'
            'Все команды работают и как слэш-команды: `/play`, `/skip` и так далее.\n'
            'Управлять можно и кнопками под плеером.'
        )
        e.add_field(name='Разделы', value='\n'.join(f'{v[0]} **{v[1]}** - {v[2]}' for k, v in HELP_SECTIONS.items() if k not in ('home', 'owner')), inline=False)
    elif key == 'music':
        e.title = '🎶 Музыка'
        e.description = '\n'.join([
            f'`{P}play <запрос или ссылка>` - трек, плейлист или альбом: YouTube, YouTube Music, Spotify, SoundCloud (`p`, `плей`)',
            f'`{P}pause` - поставить на паузу',
            f'`{P}resume` - продолжить (`r`)',
            f'`{P}skip` - пропустить текущий трек (`s`, `скип`)',
            f'`{P}stop` - остановить музыку, очистить очередь и выйти (`стоп`)',
            f'`{P}seek 1:30` - перемотать на время; `+15` и `-15` двигают от текущего места',
            f'`{P}nowplaying` - показать плеер ещё раз (`np`, `щас`)',
            f'`{P}again` - включить ещё раз предыдущий трек',
            f'`{P}volume 80` - громкость от 1 до {MAX_VOLUME}% (`vol`, `v`)',
            f'`{P}save` - прислать текущий трек тебе в личку',
        ])
    elif key == 'queue':
        e.title = '📋 Очередь'
        e.description = '\n'.join([
            f'`{P}queue` - показать очередь по страницам (`q`, `очередь`)',
            f'`{P}shuffle` - перемешать очередь',
            f'`{P}remove N` - убрать трек номер N (`rm`)',
            f'`{P}move A B` - переставить трек с позиции A на позицию B (`mv`)',
            f'`{P}clear` - очистить очередь, но остаться в канале',
            f'`{P}loop` - переключить повтор; можно `{P}loop off`, `{P}loop track`, `{P}loop queue`',
            f'`{P}radio` - когда очередь кончилась, бот сам добавляет похожие треки',
        ])
    elif key == 'fav':
        e.title = '⭐ Избранное и топ'
        e.description = '\n'.join([
            f'`{P}fav` - показать твоё избранное',
            f'`{P}fav add` - добавить в избранное текущий трек',
            f'`{P}fav play` - поставить всё избранное в очередь; `{P}fav play 3` - только трек №3',
            f'`{P}fav remove N` - убрать трек №N из избранного',
            f'`{P}history` - последние 10 треков',
            f'`{P}top` - топ треков и слушателей этого сервера',
            f'`{P}stats` - сколько треков ты заказал',
            '',
            'Кнопка ⭐ под плеером тоже добавляет трек в избранное.',
        ])
    elif key == 'look':
        e.title = '🎨 Оформление'
        lines = [f'`{P}theme` - выбрать тему панели плеера (нужно право управлять сервером)', '']
        for k, v in THEMES.items():
            lines.append(f'{v[0]} `{k}` - **{v[1]}**: {v[2]}')
        lines += ['', 'Прогресс-бар в панели обновляется сам, пока трек играет.']
        e.description = '\n'.join(lines)
    elif key == 'owner':
        e.title = '🛠 Для владельца'
        e.description = '\n'.join([
            f'`{P}debug` - последние строки лога бота прямо в Discord (`{P}debug 80` - больше строк)',
            f'`{P}update` - обновить yt-dlp и перезапустить бота',
            f'`{P}restart` - перезапустить бота, музыка продолжится сама',
            f'`{P}sync` - обновить слэш-команды',
            '',
            'Раз в сутки бот сам обновляет yt-dlp, пока ничего не играет.',
        ])
    else:
        e.title = '⚙️ Прочее'
        e.description = '\n'.join([
            f'`{P}prefix <символ>` - сменить префикс на сервере (нужно право управлять сервером)',
            f'`{P}status` - пинг, аптайм и версии (`ping`)',
            f'`{P}help` - это меню (`хелп`, `помощь`)',
            '',
            '**Автоматически**',
            'Бот выходит из канала, если в нём никого нет минуту, или если пять минут ничего не играет.',
            'После перезапуска бот возвращается в канал и продолжает с того же места.',
            'Упомяни бота (`@бот`), чтобы узнать префикс.',
        ])
    e.set_footer(text=f'Префикс: {P} • слэш-команды тоже работают')
    return e


class HelpView(discord.ui.View):
    def __init__(self, prefix, owner=False):
        super().__init__(timeout=180)
        self.prefix = prefix
        keys = [k for k in HELP_SECTIONS if owner or k != 'owner']
        self.select = discord.ui.Select(
            placeholder='Выбери раздел',
            options=[discord.SelectOption(label=HELP_SECTIONS[k][1], value=k, emoji=HELP_SECTIONS[k][0], description=HELP_SECTIONS[k][2]) for k in keys],
        )
        self.select.callback = self.on_select
        self.add_item(self.select)

    async def on_select(self, interaction):
        await interaction.response.edit_message(embed=help_embed(self.prefix, self.select.values[0]), view=self)

    async def on_timeout(self):
        self.select.disabled = True


class ThemeView(discord.ui.View):
    def __init__(self, guild_id, author_id):
        super().__init__(timeout=90)
        self.guild_id = guild_id
        self.author_id = author_id
        current = theme_of(guild_id)
        self.select = discord.ui.Select(
            placeholder='Выбери тему',
            options=[discord.SelectOption(label=v[1], value=k, emoji=v[0], description=v[2], default=(k == current)) for k, v in THEMES.items()],
        )
        self.select.callback = self.on_select
        self.add_item(self.select)

    async def interaction_check(self, interaction):
        if interaction.user.id == self.author_id:
            return True
        await interaction.response.send_message(embed=emb('Это меню открыл другой человек.', 'warn'), ephemeral=True)
        return False

    async def on_select(self, interaction):
        name = self.select.values[0]
        config['settings'].setdefault(str(self.guild_id), {})['theme'] = name
        save_config()
        p = players.get(self.guild_id)
        await interaction.response.edit_message(embed=emb(f'Тема: {THEMES[name][0]} **{THEMES[name][1]}**', 'ok'), view=None)
        if p:
            await p.refresh_panel()

    async def on_timeout(self):
        self.select.disabled = True


class DazrexBot(commands.Bot):
    async def setup_hook(self):
        await load_icons(self)
        idle_watcher.start()
        panel_ticker.start()
        state_saver.start()
        ytdlp_updater.start()
        if config.get('slash_version') != BOT_VERSION:
            try:
                synced = await self.tree.sync()
                config['slash_version'] = BOT_VERSION
                save_config()
                logging.info('slash commands synced: %s', len(synced))
            except Exception:
                logging.exception('slash sync failed')

    async def close(self):
        try:
            save_state()
        except Exception:
            pass
        await super().close()

    async def on_message(self, message):
        if message.author.bot:
            return
        if self.user and message.content.strip() in (f'<@{self.user.id}>', f'<@!{self.user.id}>'):
            p = prefix_for(message.guild)
            await message.channel.send(embed=emb(f'Мой префикс: `{p}`\nНапиши `{p}help`, чтобы увидеть все команды.'))
            return
        await self.process_commands(message)


intents = discord.Intents.default()
intents.message_content = True
bot = DazrexBot(command_prefix=get_prefix, intents=intents, case_insensitive=True, help_command=None)


@bot.check
async def guild_only_check(ctx):
    if ctx.guild is None:
        raise commands.NoPrivateMessage()
    return True


@tasks.loop(seconds=20)
async def idle_watcher():
    now = time.monotonic()
    for p in list(players.values()):
        try:
            if not p.connected:
                continue
            humans = [m for m in p.vc.channel.members if not m.bot]
            if humans:
                p.alone_since = None
            elif p.alone_since is None:
                p.alone_since = now
            elif now - p.alone_since >= ALONE_LEAVE:
                await p.say('В канале никого нет, выхожу. Пока!')
                await p.destroy()
                continue
            busy = p.current is not None or bool(p.queue) or p.lock.locked()
            if busy:
                p.idle_since = None
            elif p.idle_since is None:
                p.idle_since = now
            elif now - p.idle_since >= IDLE_LEAVE:
                await p.say('Долго ничего не играет, выхожу. Зови, когда понадоблюсь.')
                await p.destroy()
        except Exception:
            logging.exception('idle watcher')


@idle_watcher.before_loop
async def idle_watcher_ready():
    await bot.wait_until_ready()


@tasks.loop(seconds=PANEL_FAST)
async def panel_ticker():
    active = [p for p in players.values() if p.panel and p.current and not p.is_paused() and p.connected]
    gap = PANEL_FAST if len(active) <= PANEL_FAST_LIMIT else PANEL_SLOW
    now = time.monotonic()
    for p in active:
        if now - p.panel_edit_at >= gap - 0.5:
            try:
                await p.tick_panel()
            except Exception:
                logging.exception('panel tick')


@panel_ticker.before_loop
async def panel_ticker_ready():
    await bot.wait_until_ready()


@tasks.loop(seconds=STATE_SAVE_EVERY)
async def state_saver():
    if getattr(bot, 'booted', False):
        save_state()


@state_saver.before_loop
async def state_saver_ready():
    await bot.wait_until_ready()


def ytdlp_version():
    try:
        return version('yt-dlp')
    except Exception:
        return '?'


async def pip_upgrade_ytdlp():
    before = ytdlp_version()
    proc = await asyncio.create_subprocess_exec(
        sys.executable, '-m', 'pip', 'install', '-U', '-q', 'yt-dlp[default]',
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        await asyncio.wait_for(proc.wait(), timeout=300)
    except asyncio.TimeoutError:
        proc.kill()
        return before, before
    import importlib
    importlib.invalidate_caches()
    try:
        after = await asyncio.to_thread(lambda: __import__('importlib.metadata', fromlist=['version']).version('yt-dlp'))
    except Exception:
        after = before
    return before, after


async def restart_bot():
    save_state()
    logging.info('restarting bot process')
    for h in logging.getLogger().handlers:
        try:
            h.flush()
        except Exception:
            pass
    os.execv(sys.executable, [sys.executable] + sys.argv)


@tasks.loop(hours=24)
async def ytdlp_updater():
    if ytdlp_updater.current_loop == 0:
        return
    try:
        busy = any(p.current for p in players.values())
        if busy:
            return
        before, after = await pip_upgrade_ytdlp()
        if after != before:
            logging.info('yt-dlp updated %s -> %s', before, after)
            await restart_bot()
    except Exception:
        logging.exception('yt-dlp updater')


@ytdlp_updater.before_loop
async def ytdlp_updater_ready():
    await bot.wait_until_ready()
    await asyncio.sleep(600)


@bot.event
async def on_ready():
    try:
        import davey
        dv = version('davey')
    except Exception:
        dv = 'нет'
    try:
        nv = version('PyNaCl')
    except Exception:
        nv = 'нет'
    logging.info('discord.py %s | davey %s | PyNaCl %s | opus %s | yt-dlp %s | js %s | ffmpeg %s', discord.__version__, dv, nv,
                 discord.opus.is_loaded(), ytdlp_version(), JS_NAME or 'нет', FFMPEG)
    await update_presence()
    print(f'✅ DaZreX готов. Бот: {bot.user}')
    if not getattr(bot, 'booted', False):
        try:
            await restore_state()
        except Exception:
            logging.exception('restore')
        bot.booted = True


@bot.event
async def on_voice_state_update(member, before, after):
    if bot.user and member.id == bot.user.id and before.channel and not after.channel:
        logging.info('bot left voice: guild %s', member.guild.id)
        p = players.pop(member.guild.id, None)
        if p:
            await p.cleanup()


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound):
        return
    error = getattr(error, 'original', error)
    prefix = prefix_for(ctx.guild)
    if isinstance(error, commands.MissingRequiredArgument):
        usage = f'{prefix}{ctx.command.qualified_name} {ctx.command.signature}'.strip()
        text, kind = f'Не хватает аргумента `{error.param.name}`.\nПример: `{usage}`', 'warn'
    elif isinstance(error, (commands.BadArgument, commands.BadLiteralArgument, commands.BadUnionArgument, commands.TooManyArguments)):
        usage = f'{prefix}{ctx.command.qualified_name} {ctx.command.signature}'.strip()
        text, kind = f'Неверный аргумент.\nПример: `{usage}`', 'warn'
    elif isinstance(error, commands.NoPrivateMessage):
        text, kind = 'Эта команда работает только на сервере.', 'warn'
    elif isinstance(error, commands.MissingPermissions):
        text, kind = 'У тебя нет прав на эту команду.', 'err'
    elif isinstance(error, commands.NotOwner):
        text, kind = 'Эта команда только для владельца бота.', 'err'
    elif isinstance(error, commands.CommandOnCooldown):
        text, kind = f'Подожди {error.retry_after:.0f} с.', 'warn'
    elif isinstance(error, commands.CheckFailure):
        text, kind = 'Эта команда тебе недоступна.', 'err'
    else:
        logging.error('command error in %s', ctx.command, exc_info=error)
        text, kind = f'Что-то пошло не так: `{type(error).__name__}: {truncate(str(error), 150)}`', 'err'
    try:
        await ctx.send(embed=emb(text, kind), ephemeral=True)
    except discord.HTTPException:
        pass


@bot.tree.error
async def on_tree_error(interaction, error):
    logging.error('slash error', exc_info=error)
    text = emb('Что-то пошло не так. Попробуй ещё раз.', 'err')
    try:
        if interaction.response.is_done():
            await interaction.followup.send(embed=text, ephemeral=True)
        else:
            await interaction.response.send_message(embed=text, ephemeral=True)
    except discord.HTTPException:
        pass


async def control_player(ctx, need_current=True):
    p = players.get(ctx.guild.id)
    if not p or not p.connected:
        await reply(ctx, 'Бот сейчас не в канале.', 'err')
        return None
    voice = ctx.author.voice
    if not voice or voice.channel != p.vc.channel:
        await reply(ctx, 'Зайди в голосовой канал с ботом.', 'err')
        return None
    if need_current and not p.current:
        await reply(ctx, 'Сейчас ничего не играет.', 'warn')
        return None
    return p


async def prepare(ctx):
    if ctx.interaction and not ctx.interaction.response.is_done():
        await ctx.defer()
    voice = ctx.author.voice
    if not voice or not voice.channel:
        await reply(ctx, 'Зайди в голосовой канал!', 'err')
        return None
    p = get_player(ctx.guild)
    channel = voice.channel
    if p.connected and p.vc.channel != channel and (p.current or p.queue):
        await reply(ctx, f'Бот уже играет в канале **{p.vc.channel.name}**.', 'warn')
        return None
    perms = channel.permissions_for(ctx.guild.me)
    if not perms.connect:
        await reply(ctx, 'У бота нет права «Подключаться» к этому каналу.', 'err')
        return None
    reason = voice_block_reason(ctx.guild, channel)
    if reason:
        await reply(ctx, reason, 'warn')
        return None
    try:
        await p.connect(channel)
    except Exception as e:
        logging.exception('voice connect failed')
        await reply(ctx, f'Не удалось подключиться к каналу: `{type(e).__name__}`', 'err')
        return None
    p.channel = ctx.channel
    return p


async def commit(ctx, p, tracks, playlist_title=None, source=None, truncated=0):
    room = QUEUE_LIMIT - len(p.queue)
    if room <= 0:
        return await reply(ctx, f'Очередь переполнена (максимум {QUEUE_LIMIT} треков).', 'warn')
    tracks = tracks[:room]
    for t in tracks:
        t['user'] = ctx.author.display_name
        t['uid'] = ctx.author.id
    first = tracks[0]
    p.queue.extend(tracks)
    p.queue_changed()
    stats = config['stats'].setdefault(str(ctx.author.id), {'played': 0})
    stats['played'] = stats.get('played', 0) + len(tracks)
    save_config()
    batch = playlist_title is not None or len(tracks) > 1
    if batch:
        total = sum(t.get('duration') or 0 for t in tracks)
        text = f'**{truncate(playlist_title or "Подборка", 100)}**\nДобавлено треков: **{len(tracks)}**'
        if total:
            text += f' • {fmt_time(total)}'
        if truncated:
            text += f'\nЛишнее обрезано: {truncated}'
        e = emb(text, 'ok', title='📃 В очередь')
        if source:
            e.set_footer(text=source)
        await ctx.send(embed=e)
    await p.kick()
    if batch:
        return
    pos = next((i + 1 for i, t in enumerate(p.queue) if t is first), None)
    if pos:
        e = discord.Embed(color=COLORS['ok'], description=f'➕ {link(first["title"], first.get("url"), 90)}')
        foot = f'Позиция в очереди: {pos}'
        if first.get('duration'):
            foot += f' • {fmt_time(first["duration"])}'
        e.set_footer(text=foot)
        if first.get('thumb'):
            e.set_thumbnail(url=first['thumb'])
        await ctx.send(embed=e)
    elif ctx.interaction:
        await ctx.send(embed=emb(f'Включаю: {link(first["title"], first.get("url"), 90)}', 'ok'), ephemeral=True)


async def enqueue(ctx, search):
    p = await prepare(ctx)
    if not p:
        return
    async with ctx.typing():
        res = await resolve(search)
    if not res.tracks:
        return await reply(ctx, res.error or 'Ничего не нашёл.', 'err')
    tracks = []
    long_skipped = 0
    for t in res.tracks:
        if t['duration'] and t['duration'] > MAX_TRACK_SECONDS:
            long_skipped += 1
            continue
        tracks.append(t)
    if not tracks:
        return await reply(ctx, f'Трек длиннее {MAX_TRACK_SECONDS // 60} минут, такое не включаю.', 'err')
    if long_skipped:
        await reply(ctx, f'Пропущено слишком длинных треков: {long_skipped}', 'warn')
    source = source_label(normalize_query(search)) if res.is_list else None
    await commit(ctx, p, tracks, res.title if res.is_list else None, source, res.truncated)


@bot.hybrid_command(name='help', aliases=['хелп', 'помощь', 'команды', 'h'], description='Список команд')
async def cmd_help(ctx):
    prefix = prefix_for(ctx.guild)
    owner = await bot.is_owner(ctx.author)
    await ctx.send(embed=help_embed(prefix, 'home'), view=HelpView(prefix, owner))


@bot.hybrid_command(name='play', aliases=['p', 'п', 'плей', 'играть', 'вкл', 'пл'], description='Включить трек, плейлист или альбом')
@app_commands.describe(search='Название или ссылка: YouTube, YouTube Music, Spotify, SoundCloud')
async def cmd_play(ctx, *, search: str):
    await enqueue(ctx, search)


@cmd_play.autocomplete('search')
async def play_autocomplete(interaction, current):
    if len(current) < 3 or is_url(current) or current.startswith('spotify:'):
        return []
    try:
        items = await asyncio.wait_for(search_flat('ytsearch', current, 8), 2.5)
    except Exception:
        return []
    out = []
    for m in items[:8]:
        name = truncate(f"{m['uploader']} - {m['title']}" if m['uploader'] else m['title'], 100)
        value = m['url'] if len(m['url']) <= 100 else truncate(m['title'], 100)
        out.append(app_commands.Choice(name=name, value=value))
    return out


@bot.hybrid_command(name='pause', aliases=['пауза'], description='Поставить на паузу')
async def cmd_pause(ctx):
    p = await control_player(ctx)
    if not p:
        return
    if await p.pause():
        await reply(ctx, '⏸ Пауза', 'ok')
        await p.refresh_panel()
    else:
        await reply(ctx, 'Уже на паузе. Продолжить: `resume`.', 'warn')


@bot.hybrid_command(name='resume', aliases=['r', 'продолжить'], description='Продолжить воспроизведение')
async def cmd_resume(ctx):
    p = await control_player(ctx)
    if not p:
        return
    if await p.resume():
        await reply(ctx, '▶️ Играем дальше', 'ok')
        await p.refresh_panel()
    else:
        await reply(ctx, 'Пауза не включена.', 'warn')


@bot.hybrid_command(name='skip', aliases=['s', 'скип', 'с', 'след'], description='Пропустить текущий трек')
async def cmd_skip(ctx):
    p = await control_player(ctx, need_current=False)
    if not p:
        return
    title = p.current['title'] if p.current else None
    if await p.skip():
        await reply(ctx, f'⏭ Пропущено: **{truncate(title, 100)}**' if title else '⏭ Пропускаю загрузку', 'ok')
    else:
        await reply(ctx, 'Сейчас ничего не играет.', 'warn')


@bot.hybrid_command(name='stop', aliases=['стоп', 'стп', 'leave', 'dc', 'выйти'], description='Остановить музыку и выйти')
async def cmd_stop(ctx):
    p = await control_player(ctx, need_current=False)
    if not p:
        return
    await p.destroy()
    await reply(ctx, 'Остановил и вышел.', 'ok')


@bot.hybrid_command(name='nowplaying', aliases=['np', 'сейчас', 'щас'], description='Показать плеер ещё раз')
async def cmd_np(ctx):
    p = players.get(ctx.guild.id)
    if not p or not p.current:
        return await reply(ctx, 'Сейчас ничего не играет.', 'warn')
    p.channel = ctx.channel
    if ctx.interaction:
        await ctx.send(embed=emb('Показываю плеер ниже.', 'ok'), ephemeral=True)
    await p.send_panel()


@bot.hybrid_command(name='seek', aliases=['перемотка'], description='Перемотать на время (1:30, +15, -15)')
@app_commands.describe(position='Время: 1:30, 90, +15 или -15')
async def cmd_seek(ctx, position: str):
    p = await control_player(ctx)
    if not p:
        return
    parsed = parse_time(position)
    if parsed is None:
        return await reply(ctx, 'Не понял время. Примеры: `1:30`, `90`, `+15`, `-15`.', 'warn')
    sign, value = parsed
    target = p.position() + sign * value if sign else value
    target = max(0, int(target))
    dur = p.current.get('duration') or 0
    if p.current.get('live'):
        return await reply(ctx, 'Прямой эфир перематывать нельзя.', 'warn')
    if dur and target >= dur - 1:
        return await reply(ctx, f'Трек длится {fmt_time(dur)}. Выбери время раньше.', 'warn')
    if await p.seek(target):
        await reply(ctx, f'⏩ Перемотал на **{fmt_time(target)}**', 'ok')
        await p.refresh_panel()
    else:
        await reply(ctx, 'Не получилось перемотать.', 'err')


@bot.hybrid_command(name='volume', aliases=['vol', 'v', 'громкость', 'гр'], description=f'Громкость от 1 до {MAX_VOLUME}%')
@app_commands.describe(level=f'Число от 1 до {MAX_VOLUME}')
async def cmd_volume(ctx, level: Optional[int] = None):
    p = get_player(ctx.guild)
    if level is None:
        return await reply(ctx, f'🔊 Громкость: **{p.volume_pct}%**')
    pct = await p.set_volume(level)
    await reply(ctx, f'🔊 Громкость: **{pct}%**', 'ok')
    await p.refresh_panel()


@bot.hybrid_command(name='again', aliases=['еще', 'ещё', 'prev', 'назад'], description='Включить ещё раз предыдущий трек')
async def cmd_again(ctx):
    p = await prepare(ctx)
    if not p:
        return
    track = await p.again()
    if not track:
        return await reply(ctx, 'В истории пока нет треков.', 'warn')
    await reply(ctx, f'⏮ Ещё раз: **{truncate(track["title"], 100)}**', 'ok')


@bot.hybrid_command(name='queue', aliases=['q', 'очередь', 'оч'], description='Показать очередь')
async def cmd_queue(ctx):
    p = players.get(ctx.guild.id)
    if not p or (not p.queue and not p.current):
        return await reply(ctx, 'Очередь пуста.', 'info')
    view = QueueView(p) if len(p.queue) > QUEUE_PAGE else None
    await ctx.send(embed=queue_embed(p, 0), view=view)


@bot.hybrid_command(name='shuffle', aliases=['mix', 'перемешать'], description='Перемешать очередь')
async def cmd_shuffle(ctx):
    p = await control_player(ctx, need_current=False)
    if not p:
        return
    if len(p.queue) < 2:
        return await reply(ctx, 'В очереди меньше двух треков.', 'warn')
    p.shuffle()
    await reply(ctx, f'🔀 Перемешал треков: **{len(p.queue)}**', 'ok')
    await p.refresh_panel()


@bot.hybrid_command(name='remove', aliases=['rm', 'удалить'], description='Убрать трек из очереди')
@app_commands.describe(number='Номер трека в очереди')
async def cmd_remove(ctx, number: int):
    p = await control_player(ctx, need_current=False)
    if not p:
        return
    track = p.remove(number)
    if not track:
        return await reply(ctx, f'Нет трека с номером {number}. Посмотри очередь: `queue`.', 'warn')
    await reply(ctx, f'🗑 Убрал: **{truncate(track["title"], 100)}**', 'ok')
    await p.refresh_panel()


@bot.hybrid_command(name='move', aliases=['mv'], description='Переставить трек в очереди')
@app_commands.describe(source='Откуда (номер)', target='Куда (номер)')
async def cmd_move(ctx, source: int, target: int):
    p = await control_player(ctx, need_current=False)
    if not p:
        return
    track = p.move(source, target)
    if not track:
        return await reply(ctx, 'Проверь номера, они должны быть в пределах очереди.', 'warn')
    await reply(ctx, f'↕️ **{truncate(track["title"], 100)}** теперь на позиции {target}', 'ok')
    await p.refresh_panel()


@bot.hybrid_command(name='clear', aliases=['cl', 'очистить'], description='Очистить очередь')
async def cmd_clear(ctx):
    p = await control_player(ctx, need_current=False)
    if not p:
        return
    count = p.clear()
    await reply(ctx, f'🗑 Очередь очищена, убрано треков: **{count}**', 'ok')
    await p.refresh_panel()


@bot.hybrid_command(name='loop', aliases=['l', 'повтор'], description='Повтор: выкл, трек или очередь')
@app_commands.describe(mode='off, track или queue. Без значения переключает по кругу')
async def cmd_loop(ctx, mode: Optional[Literal['off', 'track', 'queue']] = None):
    p = await control_player(ctx, need_current=False)
    if not p:
        return
    if mode is None:
        mode = p.cycle_loop()
    else:
        p.set_loop(mode)
    names = {'off': '➡️ Повтор выключен', 'track': '🔂 Повторяю текущий трек', 'queue': '🔁 Повторяю всю очередь'}
    await reply(ctx, names[mode], 'ok')
    await p.refresh_panel()


@bot.hybrid_command(name='radio', aliases=['радио'], description='Радио: сам добавляет похожие треки')
async def cmd_radio(ctx):
    p = get_player(ctx.guild)
    if p.toggle_radio():
        await reply(ctx, '📻 Радио включено. Когда очередь кончится, добавлю похожие треки.', 'ok')
    else:
        await reply(ctx, '📻 Радио выключено.', 'ok')
    await p.refresh_panel()


@bot.hybrid_command(name='history', aliases=['hist', 'история'], description='Последние 10 треков')
async def cmd_history(ctx):
    hist = config['history'].get(str(ctx.guild.id), [])
    if not hist:
        return await reply(ctx, 'История пока пуста.', 'info')
    lines = [f'`{i}.` {link(h["title"], h["url"], 70)}' for i, h in enumerate(reversed(hist[-10:]), start=1)]
    e = discord.Embed(title='🕘 История', description='\n'.join(lines), color=COLORS['info'])
    e.set_footer(text='Включить предыдущий ещё раз: again')
    await ctx.send(embed=e)


@bot.hybrid_command(name='fav', aliases=['favorites', 'избранное', 'лайки'], description='Избранное: список, add, play, remove')
@app_commands.describe(action='list, add, play или remove', number='Номер трека (для play и remove)')
async def cmd_fav(ctx, action: Optional[Literal['list', 'add', 'play', 'remove']] = 'list', number: Optional[int] = None):
    uid = str(ctx.author.id)
    favs = config['favorites'].setdefault(uid, [])
    if action == 'add':
        p = players.get(ctx.guild.id)
        if not p or not p.current:
            return await reply(ctx, 'Сейчас ничего не играет, нечего добавлять.', 'warn')
        return await reply(ctx, add_favorite(ctx.author.id, p.current), 'ok')
    if action == 'remove':
        if not number or not 1 <= number <= len(favs):
            return await reply(ctx, 'Укажи номер трека из списка: `fav remove 2`.', 'warn')
        removed = favs.pop(number - 1)
        save_config()
        return await reply(ctx, f'Убрал из избранного: **{truncate(removed["title"], 100)}**', 'ok')
    if action == 'play':
        if not favs:
            return await reply(ctx, 'В избранном пока пусто.', 'warn')
        if number is not None:
            if not 1 <= number <= len(favs):
                return await reply(ctx, 'Нет трека с таким номером.', 'warn')
            chosen = [favs[number - 1]]
        else:
            chosen = list(favs)[:PLAYLIST_LIMIT]
        p = await prepare(ctx)
        if not p:
            return
        tracks = []
        async with ctx.typing():
            for f in chosen:
                res = await resolve(f['url'] or f['title'])
                if res.tracks:
                    tracks.append(res.tracks[0])
        if not tracks:
            return await reply(ctx, 'Не удалось загрузить избранное.', 'err')
        return await commit(ctx, p, tracks, 'Избранное' if number is None else None)
    if not favs:
        return await reply(ctx, 'В избранном пока пусто. Жми ⭐ под плеером или `fav add`.', 'info')
    lines = [f'`{i}.` {link(f["title"], f["url"], 70)}' for i, f in enumerate(favs[:20], start=1)]
    if len(favs) > 20:
        lines.append(f'...и ещё {len(favs) - 20}')
    e = discord.Embed(title='⭐ Твоё избранное', description='\n'.join(lines), color=COLORS['info'])
    e.set_footer(text='Включить всё: fav play • один трек: fav play N')
    await ctx.send(embed=e)


@bot.hybrid_command(name='top', aliases=['топ', 'chart'], description='Топ треков и слушателей сервера')
async def cmd_top(ctx):
    data = config['top'].get(str(ctx.guild.id))
    if not data or not data.get('tracks'):
        return await reply(ctx, 'Пока нечего показывать. Включи пару треков, и топ появится.', 'info')
    medals = ['🥇', '🥈', '🥉']
    tracks = sorted(data['tracks'].values(), key=lambda x: x['n'], reverse=True)[:10]
    lines = []
    for i, t in enumerate(tracks):
        mark = medals[i] if i < 3 else f'`{i + 1}.`'
        lines.append(f'{mark} {link(t["t"], t["u"], 55)} · **{t["n"]}**')
    e = discord.Embed(title=f'🏆 Топ сервера {truncate(ctx.guild.name, 40)}', color=COLORS['info'])
    e.add_field(name='🎵 Треки', value='\n'.join(lines), inline=False)
    users = sorted(data.get('users', {}).items(), key=lambda kv: kv[1], reverse=True)[:5]
    if users:
        ulines = []
        for i, (uid, n) in enumerate(users):
            mark = medals[i] if i < 3 else f'`{i + 1}.`'
            ulines.append(f'{mark} <@{uid}> · **{n}**')
        e.add_field(name='🎧 Слушатели', value='\n'.join(ulines), inline=False)
    if ctx.guild.icon:
        e.set_thumbnail(url=ctx.guild.icon.url)
    e.set_footer(text='Считаются проигранные треки')
    await ctx.send(embed=e, allowed_mentions=discord.AllowedMentions.none())


@bot.hybrid_command(name='save', aliases=['сохранить', 'dm'], description='Прислать текущий трек в личку')
async def cmd_save(ctx):
    p = players.get(ctx.guild.id)
    if not p or not p.current:
        return await reply(ctx, 'Сейчас ничего не играет.', 'warn')
    t = p.current
    e = discord.Embed(title=truncate(t['title'], 250), url=t.get('url') or None, color=COLORS['info'])
    e.set_author(name=f'Трек с сервера {truncate(ctx.guild.name, 60)}')
    if t.get('uploader'):
        e.description = f'👤 {truncate(t["uploader"], 80)}'
    e.add_field(name='⏱ Длина', value=fmt_time(t['duration']) if t.get('duration') else 'LIVE', inline=True)
    if t.get('thumb'):
        e.set_thumbnail(url=t['thumb'])
    try:
        await ctx.author.send(embed=e)
    except discord.HTTPException:
        return await reply(ctx, 'Не могу написать тебе в личку. Открой личные сообщения от участников сервера.', 'warn')
    await reply(ctx, '📩 Отправил трек тебе в личку.', 'ok', ephemeral=True)


@bot.hybrid_command(name='theme', aliases=['тема'], description='Тема панели плеера')
@app_commands.describe(name='classic, retro, neon или minimal')
@commands.has_permissions(manage_guild=True)
async def cmd_theme(ctx, name: Optional[str] = None):
    if name is None:
        e = discord.Embed(title='🎨 Тема панели', color=COLORS['info'])
        e.description = '\n'.join(f'{v[0]} `{k}` - **{v[1]}**: {v[2]}' for k, v in THEMES.items())
        e.set_footer(text=f'Сейчас: {THEMES[theme_of(ctx.guild.id)][1]}')
        return await ctx.send(embed=e, view=ThemeView(ctx.guild.id, ctx.author.id))
    key = THEME_ALIASES.get(name.lower(), name.lower())
    if key not in THEMES:
        return await reply(ctx, 'Такой темы нет. Доступны: `classic`, `retro`, `neon`, `minimal`.', 'warn')
    config['settings'].setdefault(str(ctx.guild.id), {})['theme'] = key
    save_config()
    await reply(ctx, f'Тема: {THEMES[key][0]} **{THEMES[key][1]}**', 'ok')
    p = players.get(ctx.guild.id)
    if p:
        await p.refresh_panel()


@cmd_theme.autocomplete('name')
async def theme_autocomplete(interaction, current):
    return [app_commands.Choice(name=f'{v[0]} {v[1]}', value=k) for k, v in THEMES.items()]


@bot.hybrid_command(name='stats', aliases=['статс', 'стат'], description='Твоя статистика заказов')
async def cmd_stats(ctx):
    uid = str(ctx.author.id)
    played = config['stats'].get(uid, {}).get('played', 0)
    favs = len(config['favorites'].get(uid, []))
    e = discord.Embed(title=f'📊 {ctx.author.display_name}', color=COLORS['info'])
    e.add_field(name='Заказано треков', value=str(played), inline=True)
    e.add_field(name='В избранном', value=str(favs), inline=True)
    e.set_thumbnail(url=ctx.author.display_avatar.url)
    await ctx.send(embed=e)


@bot.hybrid_command(name='prefix', description='Сменить префикс команд на сервере')
@app_commands.describe(new_prefix='Новый префикс, например ! или .')
@commands.has_permissions(manage_guild=True)
async def cmd_prefix(ctx, new_prefix: Optional[str] = None):
    if new_prefix is None:
        return await reply(ctx, f'Текущий префикс: `{prefix_for(ctx.guild)}`')
    if len(new_prefix) > 3 or any(c.isspace() for c in new_prefix):
        return await reply(ctx, 'Префикс: от 1 до 3 символов, без пробелов.', 'warn')
    config['prefixes'][str(ctx.guild.id)] = new_prefix
    save_config()
    await reply(ctx, f'Новый префикс: `{new_prefix}`', 'ok')


@bot.hybrid_command(name='status', aliases=['ping', 'пинг'], description='Пинг, аптайм и версии')
async def cmd_status(ctx):
    e = discord.Embed(title='🛰 Статус', color=COLORS['ok'])
    e.add_field(name='Пинг Discord', value=f'{round(bot.latency * 1000)} мс', inline=True)
    e.add_field(name='Аптайм', value=fmt_uptime(time.time() - STARTED_AT), inline=True)
    e.add_field(name='Серверов', value=str(len(bot.guilds)), inline=True)
    e.add_field(name='Плееров', value=str(len(players)), inline=True)
    e.add_field(name='Версии', value=f'бот {BOT_VERSION}\ndiscord.py {discord.__version__}\nyt-dlp {ytdlp_version()}', inline=True)
    e.add_field(name='Звук', value=f'ffmpeg: {"есть" if shutil.which(FFMPEG) or os.path.isfile(FFMPEG) else "нет"}\nJS: {JS_NAME or "нет"}', inline=True)
    await ctx.send(embed=e)


@bot.hybrid_command(name='debug', description='Лог бота (только владелец)')
@app_commands.describe(lines='Сколько строк (до 200)')
@commands.is_owner()
async def cmd_debug(ctx, lines: Optional[int] = 30):
    lines = max(5, min(200, lines or 30))
    text = tail_lines(LOG_FILE, lines)
    if text is None:
        return await reply(ctx, 'Файл лога не найден.', 'warn', ephemeral=True)
    if not text.strip():
        return await reply(ctx, 'Лог пока пуст.', 'info', ephemeral=True)
    if len(text) <= 1850:
        return await ctx.send(f'```\n{text}\n```', ephemeral=True)
    tmp = os.path.join(BASE_DIR, 'debug_bot.txt')
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    try:
        await ctx.send(content=f'Последние {lines} строк:', file=discord.File(tmp), ephemeral=True)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


@bot.hybrid_command(name='update', description='Обновить yt-dlp (только владелец)')
@commands.is_owner()
async def cmd_update(ctx):
    if ctx.interaction and not ctx.interaction.response.is_done():
        await ctx.defer(ephemeral=True)
    before, after = await pip_upgrade_ytdlp()
    if before == after:
        return await reply(ctx, f'yt-dlp уже последней версии ({after}).', 'ok', ephemeral=True)
    await reply(ctx, f'yt-dlp обновлён: {before} → {after}. Перезапускаюсь, музыка продолжится сама.', 'ok', ephemeral=True)
    await asyncio.sleep(1)
    await restart_bot()


@bot.hybrid_command(name='restart', description='Перезапустить бота (только владелец)')
@commands.is_owner()
async def cmd_restart(ctx):
    await reply(ctx, '🔄 Перезапускаюсь. Музыка продолжится сама.', 'ok', ephemeral=True)
    await asyncio.sleep(1)
    await restart_bot()


@bot.command(name='beep', aliases=['тест'], hidden=True)
async def cmd_beep(ctx):
    p = await prepare(ctx)
    if not p:
        return
    vc = ctx.guild.voice_client
    if p.current or vc.is_playing() or vc.is_paused():
        return await reply(ctx, 'Сначала останови музыку командой stop.', 'warn')
    await wait_dave(vc)
    src = discord.FFmpegOpusAudio(
        'sine=frequency=440:duration=5', executable=FFMPEG,
        before_options='-f lavfi', options='-af volume=0.5 -frame_duration 20',
        stderr=sys.stderr,
    )
    try:
        vc.play(src)
    except Exception:
        src.cleanup()
        raise
    await reply(ctx, '🔔 Играю тон 5 секунд. Слышно?')


@bot.command(name='sync', hidden=True)
@commands.is_owner()
async def cmd_sync(ctx):
    synced = await bot.tree.sync()
    config['slash_version'] = BOT_VERSION
    save_config()
    await reply(ctx, f'Слэш-команды обновлены: {len(synced)}', 'ok')


def read_token():
    token = os.environ.get('DISCORD_TOKEN')
    if token:
        return token.strip()
    with open(os.path.join(BASE_DIR, 'token.txt'), 'r', encoding='utf-8-sig') as f:
        return f.read().strip()


if __name__ == '__main__':
    ensure_opus()
    bot.run(read_token(), log_handler=None)
