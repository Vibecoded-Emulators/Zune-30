#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""zunemusic.py - manage music, photos and videos on a running emulated Zune 30.

  zunemusic.py add FILE_OR_FOLDER...   add them
  zunemusic.py list                    show what is on the Zune
  zunemusic.py remove ENTRY...         delete, by the names that list shows:
                                       12 is a song, p12 a photo, v12 a video,
                                       l12 a playlist (its songs stay)
  zunemusic.py playlist new NAME SONG...       make a playlist
  zunemusic.py playlist set l12 NAME SONG...   change its name and songs
  zunemusic.py wifi on|off|status      the Zune's Wi-Fi

The Zune app adds --json first, for one JSON object per line on standard
output, and also uses:

  zunemusic.py wait                    wait until the Zune has started
  zunemusic.py art ENTRY...            pictures: 12 of an album, p12, v12

Covers come from the files, or from cover.jpg or folder.jpg next to them.
MP3, AAC (.m4a) and WMA are copied as they are; Apple Lossless, FLAC, WAV and
AIFF are converted to AAC with macOS's afconvert.  Photos become JPEGs of at
most 1280 pixels, in a folder named after the one they come from.  Videos are
converted to WMV, all that the Zune 30 plays.  Copy-protected files are
refused.  The original files are never changed.
"""
import base64
import datetime
import json
import os
import re
import signal
import struct
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from zunelink import (A_ART_PATH, CLOSE_HANDLE, DATA, MUSIC,  # noqa: E402
                      PHOTO, PLAYLIST, VIDEO, Library, Zune, ZuneError, wait_until_ready)

SOCKET = os.environ.get('ZUNE_SOCKET') or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', 'disk', '.zune.sock')
HELPERS = os.environ.get('ZUNE_HELPERS') or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', 'dist', 'Zune.app',
    'Contents', 'Helpers')
PHOTOS = {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.tif', '.tiff', '.gif',
          '.bmp', '.webp'}
VIDEOS = {'.mp4', '.m4v', '.mov', '.wmv', '.avi', '.mkv', '.webm', '.mpg',
          '.mpeg', '.mts', '.m2ts', '.3gp', '.flv', '.asf'}
COVERS = ('cover', 'folder', 'front', 'album', 'albumart')
SLICE = 1 << 21         # of a video, before the Zune gets a turn
NATIVE = {'.mp3', '.m4a', '.wma'}
CONVERT = {'.flac', '.wav', '.aif', '.aiff', '.aifc', '.caf'}
GENRES = ('Blues,Classic Rock,Country,Dance,Disco,Funk,Grunge,Hip-Hop,Jazz,'
          'Metal,New Age,Oldies,Other,Pop,R&B,Rap,Reggae,Rock,Techno,'
          'Industrial,Alternative,Ska,Death Metal,Pranks,Soundtrack,'
          'Euro-Techno,Ambient,Trip-Hop,Vocal,Jazz+Funk,Fusion,Trance,'
          'Classical,Instrumental,Acid,House,Game,Sound Clip,Gospel,Noise,'
          'Alternative Rock,Bass,Soul,Punk,Space,Meditative,Instrumental Pop,'
          'Instrumental Rock,Ethnic,Gothic,Darkwave,Techno-Industrial,'
          'Electronic,Pop-Folk,Eurodance,Dream,Southern Rock,Comedy,Cult,'
          'Gangsta,Top 40,Christian Rap,Pop/Funk,Jungle,Native American,'
          'Cabaret,New Wave,Psychedelic,Rave,Showtunes,Trailer,Lo-Fi,Tribal,'
          'Acid Punk,Acid Jazz,Polka,Retro,Musical,Rock & Roll,Hard Rock'
          ).split(',')


class SongError(Exception):
    pass


class Stopped(Exception):
    pass


JSON = False
STOP = False            # asked to end: do so at the next safe moment


def emit(event, **more):
    if JSON:
        print(json.dumps(dict(event=event, **more)), flush=True)


def number(s):
    m = re.match(r'\s*(\d+)', str(s))
    return int(m[1]) if m else 0


def genre_name(s):
    m = re.match(r'^\(?(\d{1,3})\)?(.*)$', s)
    if not m:
        return s
    return m[2] or (GENRES[int(m[1])] if int(m[1]) < len(GENRES) else '')


# --- tags -----------------------------------------------------------------

def id3_picture(v, ver):
    """(kind, picture) of an APIC or PIC frame; a broken one is no picture."""
    q = 5 if ver == 2 else v.find(b'\0', 1) + 2
    if len(v) <= q or q < 2:
        return 0, None
    kind = v[q - 1]
    if v[0] in (1, 2):
        while v[q:q + 2] not in (b'\0\0', b''):
            q += 2
        return kind, v[q + 2:]
    end = v.find(b'\0', q)
    return kind, v[end + 1:] if end >= 0 else None


def tags_id3(d):
    if d[:3] != b'ID3' or len(d) < 10:
        t = d[-128:]
        if t[:3] != b'TAG':
            return {}
        f = [t[a:b].split(b'\0')[0].decode('latin-1').strip()
             for a, b in ((3, 33), (33, 63), (63, 93))]
        g = GENRES[t[127]] if t[127] < len(GENRES) else ''
        return dict(title=f[0], artist=f[1], album=f[2], genre=g)
    names = {'TIT2': 'title', 'TPE1': 'artist', 'TALB': 'album',
             'TCON': 'genre', 'TPE2': 'album_artist', 'TRCK': 'track',
             'TT2': 'title', 'TP1': 'artist', 'TAL': 'album', 'TCO': 'genre',
             'TP2': 'album_artist', 'TRK': 'track'}

    def sync(b):
        return b[0] << 21 | b[1] << 14 | b[2] << 7 | b[3]
    ver, flags, end = d[3], d[5], 10 + sync(d[6:10])
    body = d[10:end]
    if flags & 0x80 and ver < 4:
        body = body.replace(b'\xff\0', b'\xff')
    p = 0
    if flags & 0x40 and ver > 2 and len(body) >= 4:
        p = sync(body[:4]) if ver == 4 else 4 + struct.unpack('>I', body[:4])[0]
    out, idlen, head = {}, 3 if ver == 2 else 4, 6 if ver == 2 else 10
    while p + head <= len(body) and body[p]:
        key = body[p:p + idlen].decode('latin-1')
        if ver == 2:
            n = int.from_bytes(body[p + 3:p + 6], 'big')
        elif ver == 4:
            n = sync(body[p + 4:p + 8])
        else:
            n = struct.unpack('>I', body[p + 4:p + 8])[0]
        v = body[p + head:p + head + n]
        p += head + n
        if ver == 4 and body[p - n - 1] & 2:
            v = v.replace(b'\xff\0', b'\xff')
        if key in ('APIC', 'PIC'):
            kind, art = id3_picture(v, ver)
            if art and ('art' not in out or kind == 3):
                out['art'] = art
        elif key in names and len(v) > 1:
            enc = {0: 'latin-1', 1: 'utf-16', 2: 'utf-16-be',
                   3: 'utf-8'}.get(v[0], 'latin-1')
            s = v[1:].decode(enc, 'replace').lstrip('\ufeff')
            out[names[key]] = s.split('\0')[0].strip()
    return out


def tags_mp4(d):
    out = {}
    names = {b'\xa9nam': 'title', b'\xa9ART': 'artist', b'\xa9alb': 'album',
             b'\xa9gen': 'genre', b'aART': 'album_artist'}

    def atoms(p, end):
        while p + 8 <= end:
            n, k = struct.unpack('>I4s', d[p:p + 8])
            h = 8
            if n == 1 and p + 16 <= end:
                n, h = struct.unpack('>Q', d[p + 8:p + 16])[0], 16
            elif n == 0:
                n = end - p
            if n < h or p + n > end:
                return
            yield k, p + h, p + n
            p += n

    def find(path, p, end):
        for k, a, b in atoms(p, end):
            if k == path[0]:
                return (a, b) if len(path) == 1 else find(
                    path[1:], a + (4 if k == b'meta' else 0), b)
    r = find([b'moov', b'udta', b'meta', b'ilst'], 0, len(d))
    for k, a, b in atoms(*r) if r else ():
        for k2, a2, b2 in atoms(a, b):
            if k2 != b'data':
                continue
            v = d[a2 + 8:b2]
            if k in names:
                out[names[k]] = v.decode('utf-8', 'replace').strip()
            elif k == b'covr':
                out['art'] = v
            elif k == b'trkn' and len(v) >= 4:
                out['track'] = str(struct.unpack('>H', v[2:4])[0])
            elif k == b'gnre' and len(v) >= 2:
                g = struct.unpack('>H', v[:2])[0] - 1
                out.setdefault('genre', GENRES[g] if g < len(GENRES) else '')
            break
    return out


def asf_picture(b):
    if len(b) < 9:
        return None
    n, q = struct.unpack('<I', b[1:5])[0], 5
    for _ in range(2):                          # MIME type, description
        while b[q:q + 2] not in (b'\0\0', b''):
            q += 2
        q += 2
    return b[q:q + n]


def asf_library(v, out):
    """WM/Picture in the Metadata Library, where big pictures are kept."""
    p = 22
    while p + 24 <= len(v):
        n = struct.unpack('<Q', v[p + 16:p + 24])[0]
        if n < 24:
            break
        if v[p:p + 16].hex() == '941c23449894d149a1411d134e457054':
            b, q = v[p + 24:p + n], 2
            for _ in range(struct.unpack('<H', b[:2])[0]):
                k, m = struct.unpack('<HI', b[q + 4:q + 6] + b[q + 8:q + 12])
                name = b[q + 12:q + 12 + k].decode('utf-16-le', 'replace')
                if name.rstrip('\0') == 'WM/Picture':
                    out.setdefault('art', asf_picture(
                        b[q + 12 + k:q + 12 + k + m]))
                q += 12 + k + m
        p += n


def tags_asf(d):
    out, p = {}, 30
    end = min(len(d), struct.unpack('<Q', d[16:24])[0])
    names = {'WM/AlbumTitle': 'album', 'WM/Genre': 'genre',
             'WM/AlbumArtist': 'album_artist', 'WM/TrackNumber': 'track'}

    def text(b):
        return b.decode('utf-16-le', 'replace').split('\0')[0].strip()
    while p + 24 <= end:
        guid, n = d[p:p + 16].hex(), struct.unpack('<Q', d[p + 16:p + 24])[0]
        if n < 24:
            break
        v = d[p + 24:p + n]
        if guid == 'a1dcab8c47a9cf118ee400c00c205365':      # File Properties
            play, _, pre = struct.unpack('<QQQ', v[40:64])
            out['seconds'] = max(0, play / 1e7 - pre / 1e3)
        elif guid in ('fbb3112223bdd211b4b700a0c955fc6e',   # Encryption
                      '14e68a292226174cb935dae07ee9289c'):
            raise SongError('it is copy-protected')
        elif guid == '3326b2758e66cf11a6d900aa0062ce6c':    # Content Descr.
            a, b = struct.unpack('<HH', v[:4])
            out['title'], out['artist'] = text(v[10:10 + a]), text(
                v[10 + a:10 + a + b])
        elif guid == '40a4d0d207e3d21197f000a0c95ea850':    # Extended C.D.
            q = 2
            for _ in range(struct.unpack('<H', v[:2])[0]):
                k = struct.unpack('<H', v[q:q + 2])[0]
                name = text(v[q + 2:q + 2 + k])
                q += 2 + k
                t, k = struct.unpack('<HH', v[q:q + 4])
                x = v[q + 4:q + 4 + k]
                q += 4 + k
                if name == 'WM/Picture' and t == 1:
                    out.setdefault('art', asf_picture(x))
                elif name in names:
                    out[names[name]] = text(x) if t == 0 else str(
                        int.from_bytes(x, 'little'))
        elif guid == 'b503bf5f2ea9cf118ee300c00c205365':    # Header Ext.
            asf_library(v, out)
        p += n
    return out


def tags_flac(d):
    names = {'title': 'title', 'artist': 'artist', 'album': 'album',
             'genre': 'genre', 'albumartist': 'album_artist',
             'tracknumber': 'track'}
    out, p = {}, 4
    while d[:4] == b'fLaC' and p + 4 <= len(d):
        kind, n = d[p], int.from_bytes(d[p + 1:p + 4], 'big')
        v = d[p + 4:p + 4 + n]
        if kind & 0x7F == 4:
            q = 4 + struct.unpack('<I', v[:4])[0]
            count = struct.unpack('<I', v[q:q + 4])[0]
            q += 4
            for _ in range(count):
                k = struct.unpack('<I', v[q:q + 4])[0]
                key, _, val = v[q + 4:q + 4 + k].decode(
                    'utf-8', 'replace').partition('=')
                q += 4 + k
                if key.lower() in names:
                    out.setdefault(names[key.lower()], val.strip())
        elif kind & 0x7F == 6:
            q = 8 + int.from_bytes(v[4:8], 'big')
            q += 4 + int.from_bytes(v[q:q + 4], 'big') + 16
            pic = v[q + 4:q + 4 + int.from_bytes(v[q:q + 4], 'big')]
            if pic and ('art' not in out or v[:4] == b'\0\0\0\3'):
                out['art'] = pic
        p += 4 + n
        if kind & 0x80:
            break
    return out


# --- songs ----------------------------------------------------------------

def afinfo(path):
    r = subprocess.run(['/usr/bin/afinfo', path], capture_output=True,
                       text=True, errors='replace')
    dur = re.search(r'estimated duration: ([\d.]+)', r.stdout)
    fmt = re.search(r"Data format:.*?'(....)'|Data format:.*?Hz, (?:'?)"
                    r"([A-Za-z0-9 .]{3,8})", r.stdout)
    return (float(dur[1]) if dur else 0,
            ((fmt[1] or fmt[2]) if fmt else '').strip().lower())


def cover(path, art):
    """The picture as a JPEG of at most 480 pixels, or None."""
    if not art:
        folder = os.path.dirname(os.path.abspath(path))
        files = {f.lower(): f for f in os.listdir(folder)}
        for name in COVERS:
            for ext in ('.jpg', '.jpeg', '.png'):
                if name + ext in files and not art:
                    with open(os.path.join(folder, files[name + ext]),
                              'rb') as f:
                        art = f.read()
    if not art:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        a, b = os.path.join(tmp, 'in'), os.path.join(tmp, 'out.jpg')
        with open(a, 'wb') as f:
            f.write(art)
        r = subprocess.run(['/usr/bin/sips', '-s', 'format', 'jpeg', '-s',
                            'formatOptions', '85', '-Z', '480', a, '--out', b],
                           capture_output=True)
        if r.returncode or not os.path.exists(b):
            return None
        with open(b, 'rb') as f:
            return f.read()


def load(path):
    """Read one song: (details, bytes to store)."""
    ext = os.path.splitext(path)[1].lower()
    with open(path, 'rb') as f:
        data = f.read()
    try:
        t = {'.mp3': tags_id3, '.m4a': tags_mp4, '.wma': tags_asf,
             '.flac': tags_flac}.get(ext, lambda d: {})(data)
    except (struct.error, IndexError, ValueError):
        t = {}
    if ext == '.wma':
        if data[:4] != b'\x30\x26\xb2\x75':
            raise SongError('it is not a valid WMA file')
        secs = t.get('seconds', 0)
    else:
        if ext == '.m4a' and b'drms' in data[:1 << 20]:
            raise SongError('it is copy-protected')
        secs, fmt = afinfo(path)
        if not secs:
            raise SongError('macOS cannot read it')
        if ext in CONVERT or 'lossless' in fmt or fmt == 'alac':
            with tempfile.TemporaryDirectory() as tmp:
                out = os.path.join(tmp, 'song.m4a')
                r = subprocess.run(['/usr/bin/afconvert', '-f', 'm4af', '-d',
                                    'aac@44100', '-b', '256000', '-c', '2',
                                    path, out], capture_output=True, text=True)
                if r.returncode:
                    raise SongError('it could not be converted')
                with open(out, 'rb') as f:
                    data = f.read()
            ext = '.m4a'
    if ext == '.m4a':
        data = short_mdat(data)
    stem = os.path.splitext(os.path.basename(path))[0]
    artist = t.get('artist') or t.get('album_artist') or 'Unknown Artist'
    title = t.get('title') or stem
    name = f'{artist} - {title}' if t.get('title') else stem
    name = re.sub(r'[\x00-\x1f\\/:*?"<>|]', '_', name).strip(' .')[:100]
    return dict(title=title, artist=artist,
                album=t.get('album') or 'Unknown Album',
                album_artist=t.get('album_artist') or artist,
                genre=genre_name(t.get('genre') or '') or 'Unknown',
                seconds=round(secs), track=number(t.get('track', 0)),
                art=cover(path, t.get('art')),
                file=(name or 'song') + ext), data


def short_mdat(data):
    """The Zune can't read an MP4 file whose sound has a 64-bit size, as some
    converters write; put a 32-bit one there, without moving the sound."""
    at = 0
    while at + 16 <= len(data):
        size, kind = struct.unpack_from('>I4s', data, at)
        if size == 1:
            size, = struct.unpack_from('>Q', data, at + 8)
            if kind == b'mdat' and 16 <= size < 1 << 32:
                return (data[:at] + struct.pack('>I4sI4s', 8, b'free', size - 8,
                                                kind) + data[at + 16:])
        if size < 8:
            break
        at += size
    return data


def helper(name):
    path = os.path.join(HELPERS, name)
    if not os.path.exists(path):
        raise SongError(f'{name} is missing. Build the Zune app first')
    return path


def plain(name):
    """A name that the Zune's disk can store."""
    return re.sub(r'[\x00-\x1f\\/:*?"<>|]', '_', name).strip(' .')[:80] or '_'


def with_zune(job):
    """Run job(library); in between, the Zune carries on by itself."""
    with Zune(SOCKET) as z:
        lib = Library(z)
        try:
            return job(lib)
        finally:
            lib.close()


def add_song(path, progress):
    song, data = load(path)
    return with_zune(lambda lib: lib.add_song(song, data)), song['title']


def add_photo(path, progress):
    name = os.path.basename(path)
    stem, ext = os.path.splitext(name)
    folder = plain(os.path.basename(os.path.dirname(os.path.abspath(path))))
    file = plain(stem if ext.lower() in ('.jpg', '.jpeg') else
                 stem + '_' + ext[1:]) + '.jpg'
    target = f'{DATA}Pictures\\{folder}\\{file}'
    if with_zune(lambda lib: lib.exists(target)):
        return False, stem
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([helper('zunephoto'), path, tmp],
                           capture_output=True, text=True)
        if r.returncode:
            raise SongError('macOS cannot read it')
        with open(os.path.join(tmp, 'photo.jpg'), 'rb') as f:
            data = f.read()
        with open(os.path.join(tmp, 'small.jpg'), 'rb') as f:
            small = f.read()
    try:
        date = datetime.date.fromisoformat(r.stdout.strip())
    except ValueError:
        date = datetime.date.fromtimestamp(os.path.getmtime(path))
    photo = dict(title=stem, folder=folder, path=target, date=date,
                 small=small)
    with_zune(lambda lib: lib.add_photo(photo, data))
    return True, stem


def probe(path):
    """(seconds, what ffmpeg says about the file)"""
    r = subprocess.run([helper('ffmpeg'), '-hide_banner', '-nostdin', '-i',
                        path], capture_output=True, text=True,
                       errors='replace')
    m = re.search(r'Duration: (\d+):(\d+):([\d.]+)', r.stderr)
    if not re.search(r'Stream #.*Video: ', r.stderr):
        raise SongError('there is no video in it that can be read')
    if re.search(r'\((drmi|encv|drms|enca)\b', r.stderr):
        raise SongError('it is copy-protected')
    return (int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0,
            r.stderr)


def convert_video(path, out, seconds, about, progress):
    """Fit it into 320 by 240, as WMV 8 with WMA sound."""
    video = re.search(r'Stream #.*Video: .*', about)[0]
    hdr = re.search(r'arib-std-b67|smpte2084', video)
    size = ('scale=320:240:force_original_aspect_ratio=decrease:'
            'force_divisible_by=2:out_color_matrix=bt601:out_range=tv')
    if hdr:
        size += ':out_primaries=bt709:out_transfer=bt709'
    chain = (f'yadif=deint=interlaced,{size},format=yuv420p,'
             'pad=320:240:-1:-1,setsar=1')
    p = subprocess.Popen(
        [helper('ffmpeg'), '-hide_banner', '-nostdin', '-loglevel', 'error',
         '-progress', 'pipe:1', '-y', '-i', path, '-map', '0:v:0', '-map',
         '0:a:0?', '-vf', chain, '-fpsmax', '30', '-c:v', 'wmv2', '-b:v',
         '800k', '-maxrate', '1200k', '-bufsize', '1600k', '-g', '60',
         '-c:a', 'wmav2', '-b:a', '128k', '-ar', '44100', '-ac', '2',
         '-map_metadata', '-1', '-f', 'asf', out],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        for line in p.stdout:
            m = re.match(r'out_time_us=(\d+)', line)
            if m:
                progress(min(1, int(m[1]) / 1e6 / (seconds or 1e9)) * 0.9)
    except BaseException:
        p.kill()
        p.wait()
        raise
    if p.wait() or not os.path.getsize(out):
        raise SongError('it could not be converted')


def still(path, seconds, tmp):
    """A picture from the video, for the lists."""
    out = os.path.join(tmp, 'still.jpg')
    subprocess.run([helper('ffmpeg'), '-loglevel', 'error', '-nostdin', '-y',
                    '-ss', str(min(seconds * 0.1, 30)), '-i', path,
                    '-frames:v', '1', '-vf',
                    'crop=min(iw\\,ih*4/3):min(ih\\,iw*3/4),scale=320:240',
                    out], capture_output=True)
    if not os.path.exists(out):
        return None
    with open(out, 'rb') as f:
        return f.read()


def add_video(path, progress):
    title = os.path.splitext(os.path.basename(path))[0]
    seconds, about = probe(path)
    stem = f'{DATA}Videos\\{plain(title)}'

    def place(lib):
        """A free name; None if this very video is there already."""
        lib.make_folders(stem)
        there = {v['title']: v['seconds'] for v in lib.videos()}
        if title in there and abs(there[title] - seconds) < 2:
            return None
        n, target = 1, stem + '.wmv'
        while lib.exists(target):
            n += 1
            target = f'{stem} {n}.wmv'
        return target
    target = with_zune(place)
    if not target:
        return False, title
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, 'video.wmv')
        convert_video(path, out, seconds, about, progress)
        seconds = probe(out)[0] or seconds
        art = still(out, seconds, tmp)
        part = target + '.part'
        size, sent = os.path.getsize(out), 0
        if size > with_zune(lambda lib: lib.space())[0]:
            raise ZuneError('the Zune is full')
        handle = with_zune(lambda lib: lib.create(part))
        try:
            with open(out, 'rb') as f:
                while True:
                    data = f.read(SLICE)
                    if not data:
                        break
                    with_zune(lambda lib: lib.write(handle, data))
                    sent += len(data)
                    progress(0.9 + 0.1 * sent / size)
                    time.sleep(0.05)
        except BaseException:
            def undo(lib):
                lib.z.call(CLOSE_HANDLE, handle)
                lib.delete_file(part)
            with_zune(undo)
            raise
        video = dict(title=title, path=target, art=art,
                     milliseconds=round(seconds * 1000))

        def finish(lib):
            lib.z.call(CLOSE_HANDLE, handle)
            lib.add_video(video, part)
        with_zune(finish)
    return True, title


ADD = {**dict.fromkeys(NATIVE | CONVERT, add_song),
       **dict.fromkeys(PHOTOS, add_photo), **dict.fromkeys(VIDEOS, add_video)}


def kind(name):
    return ADD.get(os.path.splitext(name)[1].lower())


def find(paths):
    for p in paths:
        if os.path.isdir(p):
            for d, dirs, files in os.walk(p):
                dirs[:] = sorted(n for n in dirs if not n.startswith('.'))
                files = [f for f in sorted(files)
                         if kind(f) and not f.startswith('.')]
                # Pictures that lie next to songs are covers and booklets.
                songs = any(kind(f) == add_song for f in files)
                for f in files:
                    if not (songs and kind(f) == add_photo):
                        yield os.path.join(d, f)
        else:
            yield p


def add(paths):
    added, there, failed = [], [], []
    files = list(find(paths))
    for n, path in enumerate(files):
        if STOP:
            break
        name = os.path.basename(path)
        shown = [0]

        def progress(part, n=n, name=name, shown=shown):
            if STOP:
                raise Stopped
            if part - shown[0] >= 0.01:
                shown[0] = part
                emit('progress', done=n, total=len(files), name=name,
                     part=round(part, 3))
        emit('progress', done=n, total=len(files), name=name)
        try:
            if not kind(name):
                raise SongError('the Zune cannot use this kind of file')
            new, title = kind(name)(path, progress)
            (added if new else there).append(title)
            emit('added' if new else 'exists', title=title)
        except Stopped:
            break
        except (SongError, ZuneError, OSError) as e:
            failed.append(f'{name}: {e}')
            emit('failed', name=name, reason=str(e))
            if isinstance(e, ZuneError) and not added:
                break                        # no point in trying the others
    if JSON:
        emit('done', added=len(added), exists=len(there), failed=len(failed))
        return 0
    if added:
        print(f'Added {added[0]}' if len(added) == 1 else
              f'Added {len(added)} items')
    if there:
        print(f'Already on the Zune: {there[0]}' if len(there) == 1 else
              f'{len(there)} items were already on the Zune')
    if not (added or there or failed):
        failed.append('No music, photos or videos found')
    if failed:
        print('\n'.join(failed[:8]), file=sys.stderr)
        if len(failed) > 8:
            print(f'... and {len(failed) - 8} more', file=sys.stderr)
    return 1 if failed else 0


def show(lib):
    songs = list(lib.details()) if JSON else list(lib.songs())
    photos, videos = list(lib.photos()), list(lib.videos())
    playlists = list(lib.playlists())
    if JSON:
        free, total = lib.space()
        emit('library', songs=songs, photos=photos, videos=videos,
             playlists=playlists, free=free, total=total)
        return
    for i, t, p in songs:
        print(f'{i & 0xFFFFFF:6}  {t}  ({p})')
    for v in photos:
        print(f'{"p%d" % v["id"]:>6}  {v["title"]}  ({v["folder"]}, '
              f'{v["date"]})')
    for v in videos:
        print(f'{"v%d" % v["id"]:>6}  {v["title"]}  ({v["seconds"]} s)')
    for v in playlists:
        print(f'{"l%d" % v["id"]:>6}  {v["title"]}  (playlist: '
              f'{" ".join(map(str, v["songs"])) or "empty"})')
    print(f'{len(songs)} songs, {len(photos)} photos, {len(videos)} videos, '
          f'{len(playlists)} playlists')


def entry(name, plain_kind):
    """The library's name for 12, p12, v12 or l12."""
    of = {'p': PHOTO, 'v': VIDEO, 'l': PLAYLIST}.get(name[:1])
    return (of or plain_kind) << 24 | number(name[1:] if of else name)


def send_art(lib, args):
    for a in args:
        item = entry(a, 6)
        if item >> 24 == PHOTO:
            path = lib.string(item, A_ART_PATH)
            pic = lib.read_file(path) if path else None
        else:
            pic = lib.art(item)
        emit('art', entry=a, jpeg=base64.b64encode(pic).decode() if pic
             else None)


def remove(lib, args):
    there = {i: t for k in (MUSIC, PHOTO, VIDEO, PLAYLIST)
             for i, t in lib.items(k)}
    links, photos = set(), []
    for a in args:
        item = entry(a, 1)
        if item not in there:
            if not JSON:
                print(f'There is no {a} on the Zune', file=sys.stderr)
            continue
        if item >> 24 == PHOTO:
            photos.append(item)
        elif item >> 24 == VIDEO:
            lib.remove_video(item)
        elif item >> 24 == PLAYLIST:
            lib.drop(item)
        else:
            links |= lib.links(item)
            lib.remove_song(item)
        if not JSON:
            print(f'Removed {there[item]}')
        emit('removed', entry=a)
    if links:
        lib.tidy(links)
    if photos:
        lib.remove_photos(photos)


def set_playlist(lib, which, name, songs):
    there = {i for i, _ in lib.items(MUSIC)}
    item = entry(which, PLAYLIST) if which else 0
    if item and item not in [i for i, _ in lib.items(PLAYLIST)]:
        raise ZuneError('that playlist is not on the Zune any more')
    songs = [entry(s, MUSIC) for s in songs]
    item = lib.set_playlist(item, name, [s for s in songs if s in there])
    emit('playlist', id=item & 0xFFFFFF, title=name)
    if not JSON:
        print(f'Saved {name} (l{item & 0xFFFFFF})')


def stop(*_):
    global STOP
    STOP = True


def main():
    global JSON
    argv = sys.argv[1:]
    if 'wait' not in argv:
        signal.signal(signal.SIGTERM, stop)
    if argv[:1] == ['--json']:
        JSON = True
        del argv[0]
    cmd, args = (argv[0] if argv else ''), argv[1:]
    if cmd == 'wait':
        wait_until_ready(SOCKET, 180)
        emit('ready')
        return 0
    if cmd == 'add' and args:
        return add(args)
    if cmd == 'list':
        with_zune(show)
        return 0
    if cmd == 'art' and args:
        with_zune(lambda lib: send_art(lib, args))
        return 0
    if cmd == 'playlist' and args[:1] == ['new'] and len(args) > 1:
        with_zune(lambda lib: set_playlist(lib, None, args[1], args[2:]))
        return 0
    if cmd == 'playlist' and args[:1] == ['set'] and len(args) > 2:
        with_zune(lambda lib: set_playlist(lib, args[1], args[2], args[3:]))
        return 0
    if cmd == 'wifi' and args and args[0] in ('on', 'off', 'status'):
        if args[0] != 'status':
            with_zune(lambda lib: lib.wifi(args[0] == 'on'))
        state = with_zune(lambda lib: lib.wifi_state())
        emit('wifi', state=state)
        if not JSON:
            print(f'Wi-Fi is {state}')
        return 0
    if cmd == 'remove' and args:
        with_zune(lambda lib: remove(lib, args))
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    try:
        sys.exit(main())
    except ZuneError as e:
        emit('error', reason=str(e))
        if not JSON:
            print(e, file=sys.stderr)
        sys.exit(1)
