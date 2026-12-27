# SPDX-License-Identifier: GPL-2.0-only
"""zunelink.py - use the library of a running emulated Zune 30.

Connects to QEMU's gdb stub, waits until the Zune's own user interface thread
is idle in its message loop, and has that thread call the firmware's functions
(CreateFile, ZMediaLib_AddItem, ...).  The firmware itself is not modified, and
the thread carries on where it was afterwards.  Addresses are for firmware 3.3.
"""
import datetime
import socket
import struct
import time

# Where we borrow a thread
UI_WAIT, UI_WAIT_LR = 0x03F8B8CC, 0x20158   # MsgWaitForMultipleObjectsEx, from
                                            # the message loop of gemstone.exe
ANY_WAIT = 0x03F8F61C                       # WaitForSingleObject
TRAP = 0x03241B9C                           # never runs: our return address
CUR_THREAD = 0xFFFFC808

# coredll
CREATE_FILE, WRITE_FILE, CLOSE_HANDLE = 0x03F9753C, 0x03F9774C, 0x03F8F3E0
DELETE_FILE, GET_LAST_ERROR = 0x03F94144, 0x03F8F99C
CREATE_DIRECTORY = 0x03F940E4
MOVE_FILE, GET_ATTRIBUTES = 0x03F94114, 0x03F9750C
READ_FILE, DISK_FREE = 0x03F9769C, 0x03F9415C
MEMSET, MEMCPY = 0x03FC7A4C, 0x03FC5AC4
LOCAL_ALLOC, LOCAL_FREE, POST_MESSAGE = 0x03F97C5C, 0x03F97CEC, 0x03F8C414
# zmedia: ZMediaLib_*
ADD_ITEM, REMOVE_ITEM, VALIDATE, FLUSH = (0x034029D4, 0x03401DB4, 0x03401DCC,
                                          0x03401E08)
SET_STRING, GET_STRING = 0x03402E64, 0x0340314C
SET_INT, GET_INT = 0x034027F4, 0x034027C4
SET_RELATED, GET_RELATED = 0x034029EC, 0x03402A1C
SET_NAMED, ART_PRESENT = 0x03402EB8, 0x03401D9C
UPDATE_THUMBNAIL = 0x034031F0
GET_DATE, SET_DATE = 0x034028A4, 0x034028D4                 # a FILETIME
CREATE_LIST, RELEASE_LIST = 0x03402E34, 0x03401E5C
LIST_COUNT, LIST_ITEM = 0x03401E70, 0x03402AC4

# Kinds of entries.  Their numbers are only unique within a kind.
MUSIC, VIDEO, PHOTO, ALBUM, PLAYLIST, ARTIST, GENRE = 1, 2, 3, 6, 7, 8, 9
SHOW = 10               # what the videos screen lists; a video belongs to one
MONTH, FOLDER = 11, 12  # of photos
LISTS = {MUSIC: 1, ALBUM: 2, ARTIST: 3, GENRE: 4, VIDEO: 6, PHOTO: 7,
         FOLDER: 10, MONTH: 11, SHOW: 14,                   # everything of a kind
         PLAYLIST: 0xE0}                                    # (not "now playing")
PLAYLIST_SONGS = 0x30           # the list of a playlist's songs, in order
ADD_TO_PLAYLIST, CLEAR_PLAYLIST = 0x03401D58, 0x03401D88
A_TITLE, A_PATH, A_ART_PATH = 0x20001, 0x2000A, 0x2000B
A_DURATION, A_TRACK = 0x10003, 0x10001
A_ARTIST, A_ALBUM, A_GENRE = 0x20002, 0x20003, 0x20004  # of the links
R_ARTIST, R_ALBUM, R_GENRE = 0x100001, 0x100002, 0x100003   # of a song
R_ALBUM_ARTIST = 0x100001                                   # of an album
A_VIDEO_KIND, A_DATE = 0x1000C, 0x30001
OTHER_VIDEO = 1                 # 2 movie, 3 podcast, 4 TV, 5 music video
R_MONTH, R_FOLDER, R_SHOW = 0x100004, 0x100005, 0x100006
TOP_FOLDER = 0xCFFFFFF

CHUNK = 0x10000
DATA = '\\Hard Disk2\\'
ERROR_DISK_FULL = 112
EPOCH, TICKS = datetime.date(1601, 1, 1), 864000000000      # of a FILETIME


SET_WIFI = 0x03481888           # zam: ZAMSetWifi
# znet: ZNet*
NET_MODE, NET_STATE = 0x033226B0, 0x03321330
NET_SET_PROFILE = 0x0332238C
NET_PROFILES = 1000             # the networks that online mode joins
NET_STATES = {1: 'off', 2: 'off', 11: 'online'}
WIFI_NAME = 'Zune'              # the emulator's access point; no password


class ZuneError(Exception):
    pass


class Gdb:
    """The few gdb remote protocol packets that are needed."""

    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX)
        self.buf = b''
        self.page_in = None
        self.sock.connect(path)
        self.ask('?')

    def send(self, p):
        p = p.encode()
        self.sock.sendall(b'$' + p + b'#%02x' % (sum(p) & 255))

    def recv(self, timeout=20):
        end = time.time() + timeout
        while True:
            i = self.buf.find(b'$')
            j = self.buf.find(b'#', i)
            if i >= 0 and j >= 0 and len(self.buf) >= j + 3:
                r, self.buf = self.buf[i + 1:j], self.buf[j + 3:]
                self.sock.sendall(b'+')
                return r.decode()
            left = end - time.time()
            if left <= 0:
                raise TimeoutError
            self.sock.settimeout(left)
            d = self.sock.recv(65536)
            if not d:
                raise ZuneError('the emulator closed the connection')
            self.buf += d

    def ask(self, p):
        self.send(p)
        while True:
            r = self.recv()
            # A late notice that the Zune stopped is not the answer.
            if p == '?' or p[:1] == 's' or r[:3] not in ('T02', 'T05'):
                return r

    def ok(self, p):
        r = self.ask(p)
        if r != 'OK':
            raise ZuneError(f'debugger refused {p[:24]}: {r}')

    def reg(self, n):
        return struct.unpack('<I', bytes.fromhex(self.ask(f'p{n:x}'))[:4])[0]

    def set_reg(self, n, v):
        self.ok(f'P{n:x}={struct.pack("<I", v & 0xFFFFFFFF).hex()}')

    def read(self, a, n):
        r = self.ask(f'm{a:x},{n:x}')
        if r.startswith('E') and self.page_in:
            self.page_in(a, n, False)
            r = self.ask(f'm{a:x},{n:x}')
        if r.startswith('E'):
            raise ZuneError(f'cannot read Zune memory at {a:#x}')
        return bytes.fromhex(r)

    def write(self, a, d):
        for i in range(0, len(d), 1500):
            c = d[i:i + 1500]
            m = f'M{a + i:x},{len(c):x}:{c.hex()}'
            if self.ask(m) != 'OK':
                if self.page_in:
                    self.page_in(a + i, len(c), True)
                if self.ask(m) != 'OK':
                    raise ZuneError("the Zune's memory could not be reached "
                                    f'({a + i:#x})')

    def breakpoint(self, a, on):
        self.ok(f'{"Z" if on else "z"}0,{a:x},4')

    def run(self, timeout=20):
        self.send('c')
        return self.recv(timeout)

    def interrupt(self):
        self.sock.sendall(b'\x03')
        self.recv(5)

    def step_over(self, a):
        self.breakpoint(a, False)
        self.ask('s')
        self.breakpoint(a, True)


class Zune:
    """with Zune(socket) as z: ... - everything inside runs on the Zune."""

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        try:
            self.g = g = Gdb(self.path)
        except OSError:
            raise ZuneError('the Zune emulator is not running')
        self.bps = set()
        self.own = []
        self.saved = None
        try:
            self._borrow()
        except TimeoutError:
            g.interrupt()
            self._leave()
            raise ZuneError('the Zune is not responding. Is it still starting,'
                            ' or asleep? Wake it and try again')
        except BaseException:
            self._leave()
            raise
        return self

    def _bp(self, a, on):
        if on != (a in self.bps):
            self.g.breakpoint(a, on)
            (self.bps.add if on else self.bps.discard)(a)

    def _save(self, room):
        g = self.g
        self.saved = [g.reg(n) for n in range(16)]
        self.cpsr = g.reg(25)
        self.thread = g.read(CUR_THREAD, 4)
        self.sp = (self.saved[13] - room) & ~7

    def _restore(self):
        for n, v in enumerate(self.saved):
            self.g.set_reg(n, v)
        self.g.set_reg(25, self.cpsr)
        self.saved = None

    def _borrow(self):
        g = self.g
        # Any thread about to wait: let it post an empty message to all
        # windows, so the UI's loop comes round now, not at its next timeout.
        self._bp(ANY_WAIT, True)
        g.run()
        self._bp(ANY_WAIT, False)
        self._save(0x100)
        self._bp(UI_WAIT, True)
        self.call(POST_MESSAGE, 0xFFFF, 0, 0, 0)
        self._bp(TRAP, False)
        self._restore()
        end = time.time() + 20
        while True:
            g.run(max(0.1, end - time.time()))
            pc = g.reg(15)
            if pc == UI_WAIT and g.reg(14) == UI_WAIT_LR:
                break
            if pc in self.bps:
                g.step_over(pc)
        self._bp(UI_WAIT, False)
        self._save(0xC00)
        g.page_in = self._page_in

    def _page_in(self, a, n, write):
        """Windows CE enters memory in the page tables only when a program
        touches it, and may drop it from there at any time; so have the
        borrowed thread touch what we could not reach.  Only our own memory:
        its stack, and the buffers in self.own."""
        top = self.saved[13] if self.saved else 0
        if not (top - 0x8000 <= a and a + n <= top or
                any(b <= a and a + n <= b + size for b, size in self.own)):
            return
        self.g.page_in = None               # no second try within this one
        try:
            for page in range(a & ~0xFFF, a + n, 0x1000):
                at = max(a, page)
                if write:                   # about to be overwritten
                    self.call(MEMSET, at, 0, 1)
                else:
                    self.call(MEMCPY, at, at, 1)
        finally:
            self.g.page_in = self._page_in

    def _leave(self):
        g = self.g
        try:
            for a in list(self.bps):
                self._bp(a, False)
            if self.saved:
                self._restore()
            g.ask('D')
        except (OSError, ZuneError, TimeoutError):
            pass
        g.sock.close()

    def __exit__(self, *exc):
        self._leave()

    def call(self, f, *args, timeout=60):
        g = self.g
        sp = (self.sp - 4 * max(0, len(args) - 4)) & ~7
        for n in range(4, 13):
            g.set_reg(n, self.saved[n])
        if len(args) > 4:
            g.write(sp, b''.join(struct.pack('<I', a & 0xFFFFFFFF)
                                 for a in args[4:]))
        for n, v in enumerate(args[:4]):
            g.set_reg(n, v)
        g.set_reg(13, sp)
        g.set_reg(14, TRAP)
        g.set_reg(25, self.cpsr & ~0x20)
        g.set_reg(15, f)
        self._bp(TRAP, True)
        while True:
            try:
                g.run(timeout)
            except TimeoutError:
                g.interrupt()
                raise ZuneError('the Zune took too long') from None
            pc = g.reg(15)
            if pc == TRAP and g.read(CUR_THREAD, 4) == self.thread:
                return g.reg(0)
            if pc in self.bps:
                g.step_over(pc)


def wait_until_ready(path, timeout):
    """Wait for the Zune to start: until its UI first waits for input."""
    end = time.time() + timeout
    while True:
        try:
            g = Gdb(path)
            break
        except OSError:
            if time.time() > end:
                raise ZuneError('the Zune emulator is not running')
            time.sleep(0.3)
    try:
        g.breakpoint(UI_WAIT, True)
        while True:
            g.run(max(0.1, end - time.time()))
            if g.reg(15) == UI_WAIT and g.reg(14) == UI_WAIT_LR:
                break
            g.step_over(UI_WAIT)
    except TimeoutError:
        g.interrupt()
        raise ZuneError('the Zune did not start')
    finally:
        try:
            g.breakpoint(UI_WAIT, False)
            g.ask('D')
        except (OSError, ZuneError, TimeoutError):
            pass
        g.sock.close()


class Library:
    """The Zune's media library, inside a `with Zune(...)` block."""

    def __init__(self, z):
        self.z, self.g = z, z.g
        self.buf = z.call(LOCAL_ALLOC, 0x40, CHUNK + 64)
        if not self.buf:
            raise ZuneError('the Zune is out of memory')
        z.own.append((self.buf, CHUNK + 64))
        self.names = {}

    def close(self):
        self.z.call(FLUSH)
        self.z.call(LOCAL_FREE, self.buf)

    def check(self, r, what):
        if r & 0x80000000:
            raise ZuneError(f'the Zune could not {what} ({r:#x})')

    def new(self, kind):
        self.g.write(self.buf, bytes(4))
        self.check(self.z.call(ADD_ITEM, kind, self.buf), 'add an entry')
        return struct.unpack('<I', self.g.read(self.buf, 4))[0]

    def string(self, item, attr):
        self.g.write(self.buf + 1024, struct.pack('<I', 260))
        if self.z.call(GET_STRING, item, attr, self.buf, 260,
                       self.buf + 1024) & 0x80000000:
            return None
        s = self.g.read(self.buf, 522).decode('utf-16-le', 'replace')
        return s.split('\0')[0]

    def set_string(self, item, attr, s):
        self.g.write(self.buf, s[:250].encode('utf-16-le') + b'\0\0')
        self.check(self.z.call(SET_STRING, item, attr, self.buf),
                   f'store "{s[:40]}"')

    def items(self, kind, of=0, which=None):
        """[(item, title)] of every entry of a kind, or of that kind in the
        list `which` of the entry `of`."""
        self.g.write(self.buf, bytes(4))
        self.check(self.z.call(CREATE_LIST, which or LISTS[kind], of,
                               self.buf), 'list its library')
        handle, = struct.unpack('<I', self.g.read(self.buf, 4))
        self.g.write(self.buf, bytes(4))
        self.z.call(LIST_COUNT, handle, self.buf)
        found = []
        for n in range(struct.unpack('<I', self.g.read(self.buf, 4))[0]):
            self.g.write(self.buf, bytes(4))
            self.z.call(LIST_ITEM, handle, n, self.buf)
            item, = struct.unpack('<I', self.g.read(self.buf, 4))
            if item >> 24 == kind:
                found.append((item, self.string(item, A_TITLE) or ''))
        self.z.call(RELEASE_LIST, handle)
        return found

    def named(self, kind, name, artist=0):
        """The artist, album, genre or folder with this name, made if
        missing."""
        key = (kind, name.casefold(), artist)
        if kind not in self.names:
            self.names[kind] = True
            for item, s in self.items(kind):
                a = self.related(item, R_ALBUM_ARTIST) if kind == ALBUM else 0
                self.names.setdefault((kind, s.casefold(), a), item)
        if key not in self.names:
            item = self.new(kind)
            self.set_string(item, A_TITLE, name)
            if artist:
                self.link(item, R_ALBUM_ARTIST, artist)
            if kind == FOLDER:
                self.link(item, R_FOLDER, TOP_FOLDER)
            self.check(self.z.call(VALIDATE, item), 'save the entry')
            self.names[key] = item
        return self.names[key]

    def link(self, item, rel, to):
        self.check(self.z.call(SET_RELATED, item, rel, to), 'link the entry')

    def date(self, item):
        self.g.write(self.buf, bytes(8))
        if self.z.call(GET_DATE, item, A_DATE, self.buf) & 0x80000000:
            return None
        t, = struct.unpack('<Q', self.g.read(self.buf, 8))
        return EPOCH + datetime.timedelta(days=t // TICKS) if t else None

    def set_date(self, item, date):
        self.g.write(self.buf, struct.pack('<Q', (date - EPOCH).days * TICKS))
        self.check(self.z.call(SET_DATE, item, A_DATE, self.buf),
                   'store the date')

    def month(self, date):
        """The month a photo is shown under.  The Zune makes up its title."""
        if MONTH not in self.names:
            self.names[MONTH] = {}
            for item, _ in self.items(MONTH):
                d = self.date(item)
                if d:
                    self.names[MONTH].setdefault((d.year, d.month), item)
        key = date.year, date.month
        if key not in self.names[MONTH]:
            item = self.new(MONTH)
            self.set_string(item, A_TITLE, '%04d_%02d' % key)
            self.set_date(item, date)
            self.check(self.z.call(VALIDATE, item), 'save the entry')
            self.names[MONTH][key] = item
        return self.names[MONTH][key]

    def related(self, item, rel):
        self.g.write(self.buf, bytes(4))
        if self.z.call(GET_RELATED, item, rel, self.buf) & 0x80000000:
            return 0
        return struct.unpack('<I', self.g.read(self.buf, 4))[0]

    def path(self, path, at=0):
        self.g.write(self.buf + at, path.encode('utf-16-le') + b'\0\0')
        return self.buf + at

    def exists(self, path):
        return self.z.call(GET_ATTRIBUTES, self.path(path)) != 0xFFFFFFFF

    def make_folders(self, path):
        parts = path.split('\\')
        for i in range(3, len(parts)):
            self.z.call(CREATE_DIRECTORY, self.path('\\'.join(parts[:i])), 0)

    def create(self, path):
        h = self.z.call(CREATE_FILE, self.path(path), 0x40000000, 0, 0, 2,
                        0x80, 0)
        if h == 0xFFFFFFFF:
            raise ZuneError('the Zune could not create the file (error '
                            f'{self.z.call(GET_LAST_ERROR)})')
        return h

    def write(self, h, data):
        z, g, buf = self.z, self.g, self.buf
        for i in range(0, len(data), CHUNK):
            c = data[i:i + CHUNK]
            g.write(buf, c)
            g.write(buf + CHUNK, bytes(4))
            if (not z.call(WRITE_FILE, h, buf, len(c), buf + CHUNK, 0) or
                    struct.unpack('<I', g.read(buf + CHUNK, 4))[0] != len(c)):
                err = z.call(GET_LAST_ERROR) or ERROR_DISK_FULL
                raise ZuneError(
                    'the Zune is full' if err == ERROR_DISK_FULL else
                    f'the Zune could not write the file (error {err})')

    def put_file(self, path, data):
        h = self.create(path)
        try:
            self.write(h, data)
        except ZuneError:
            self.z.call(CLOSE_HANDLE, h)
            self.delete_file(path)
            raise
        self.z.call(CLOSE_HANDLE, h)

    def rename(self, old, new):
        if not self.z.call(MOVE_FILE, self.path(old), self.path(new, 1024)):
            raise ZuneError('the Zune could not rename the file')

    def read_file(self, path, limit=1 << 22):
        z, g, buf = self.z, self.g, self.buf
        g.write(buf, path.encode('utf-16-le') + b'\0\0')
        h = z.call(CREATE_FILE, buf, 0x80000000, 1, 0, 3, 0x80, 0)
        if h == 0xFFFFFFFF:
            return None
        data = b''
        while len(data) < limit:
            if not z.call(READ_FILE, h, buf, CHUNK, buf + CHUNK, 0):
                break
            n = struct.unpack('<I', g.read(buf + CHUNK, 4))[0]
            if not n:
                break
            for i in range(0, n, 1024):
                data += g.read(buf + i, min(1024, n - i))
        z.call(CLOSE_HANDLE, h)
        return data

    def space(self):
        """(free, total) bytes for music."""
        b = self.buf
        self.g.write(b + 64, DATA.encode('utf-16-le') + b'\0\0')
        if not self.z.call(DISK_FREE, b + 64, b, b + 8, b + 16):
            return 0, 0
        return struct.unpack('<QQ', self.g.read(b, 16))

    def integer(self, item, attr):
        self.g.write(self.buf, bytes(4))
        if self.z.call(GET_INT, item, attr, self.buf) & 0x80000000:
            return 0
        return struct.unpack('<I', self.g.read(self.buf, 4))[0]

    def details(self):
        """Everything the media manager shows, for every song."""
        for item, title, path in self.songs():
            yield dict(id=item & 0xFFFFFF, title=title, path=path,
                       artist=self.string(item, A_ARTIST) or '',
                       album=self.string(item, A_ALBUM) or '',
                       genre=self.string(item, A_GENRE) or '',
                       seconds=self.integer(item, A_DURATION),
                       track=self.integer(item, A_TRACK),
                       album_id=self.related(item, R_ALBUM) & 0xFFFFFF)

    def art(self, album):
        self.g.write(self.buf, bytes(4))
        self.z.call(ART_PRESENT, album, self.buf)
        if self.g.read(self.buf, 4) == bytes(4):
            return None
        path = self.string(album, A_ART_PATH)
        return self.read_file(path) if path else None

    def delete_file(self, path):
        self.g.write(self.buf, path.encode('utf-16-le') + b'\0\0')
        return self.z.call(DELETE_FILE, self.buf)

    def set_art(self, album, jpeg):
        """Give an album its cover, unless it has one.  The Zune says where
        the picture goes and makes the small versions itself."""
        self.g.write(self.buf, bytes(4))
        self.z.call(ART_PRESENT, album, self.buf)
        path = self.string(album, A_ART_PATH) if self.g.read(
            self.buf, 4) == bytes(4) else None
        if not path:
            return False
        self.make_folders(path)
        self.put_file(path, jpeg)
        for present in (1, 0):
            self.g.write(self.buf, 'mtp:ItemArtPresent'.encode('utf-16-le') +
                         b'\0\0')
            self.g.write(self.buf + 256, struct.pack('<I', 1))
            self.z.call(SET_NAMED, album, self.buf,
                        self.buf + 256 if present else 0, 4 if present else 0)
            if present and not self.z.call(UPDATE_THUMBNAIL,
                                           album) & 0x80000000:
                return True
        self.delete_file(path)
        return False

    def songs(self):
        for item, title in self.items(MUSIC):
            yield item, title, self.string(item, A_PATH) or ''

    def add_song(self, song, data):
        """song: title, artist, album, album_artist, genre, seconds, track,
        file, art (JPEG or None).  Returns False if that file is already on
        the Zune; its album still gets the art if it had none."""
        path = DATA + song['file']
        for item, _, p in self.songs():
            if p.casefold() == path.casefold():
                album = self.related(item, R_ALBUM)
                if song['art'] and album:
                    self.set_art(album, song['art'])
                return False
        self.put_file(path, data)
        item = 0
        try:
            artist = self.named(ARTIST, song['artist'])
            owner = self.named(ARTIST, song['album_artist'])
            album = self.named(ALBUM, song['album'], owner)
            genre = self.named(GENRE, song['genre'])
            item = self.new(MUSIC)
            self.set_string(item, A_TITLE, song['title'])
            self.set_string(item, A_PATH, path)
            for a, v in ((A_DURATION, song['seconds']),
                         (A_TRACK, song['track'])):
                if v:
                    self.check(self.z.call(SET_INT, item, a, v), 'set a detail')
            for r, v in ((R_ALBUM, album), (R_ARTIST, artist),
                         (R_GENRE, genre)):
                self.check(self.z.call(SET_RELATED, item, r, v), 'link the song')
            self.check(self.z.call(VALIDATE, item), 'save the song')
        except ZuneError:
            if item:
                self.z.call(REMOVE_ITEM, item)
            self.delete_file(path)
            raise
        if song['art']:
            self.set_art(album, song['art'])
        return True

    def remove_song(self, item):
        path = self.string(item, A_PATH)
        self.check(self.z.call(REMOVE_ITEM, item), 'remove the song')
        if path and path.startswith(DATA):
            self.delete_file(path)

    def links(self, item):
        return {self.related(item, r) for r in (R_ARTIST, R_ALBUM, R_GENRE)}

    def tidy(self, entries):
        """Remove those of these albums, artists and genres that no song uses
        any more.  entries: what links() gave for the songs removed."""
        used = set()
        for item, _ in self.items(MUSIC):
            used |= self.links(item)
        for item in [e for e in entries - used if e >> 24 == ALBUM]:
            entries = entries | {self.related(item, R_ALBUM_ARTIST)}
            path = self.string(item, A_ART_PATH)
            self.z.call(REMOVE_ITEM, item)
            if path:
                self.delete_file(path)
        for item, _ in self.items(ALBUM):
            used.add(self.related(item, R_ALBUM_ARTIST))
        for item in entries - used:
            if item >> 24 in (ARTIST, GENRE) and item & 0xFFFFFF != 0xFFFFFF:
                self.z.call(REMOVE_ITEM, item)

    # Photos and videos

    def add_photo(self, photo, data):
        """photo: title, folder, path, date, small (JPEG, for the app)."""
        self.make_folders(photo['path'])
        folder = self.named(FOLDER, photo['folder'])
        month = self.month(photo['date'])
        self.put_file(photo['path'], data)
        item = 0
        try:
            item = self.new(PHOTO)
            self.set_string(item, A_TITLE, photo['title'])
            self.set_string(item, A_PATH, photo['path'])
            self.set_date(item, photo['date'])
            self.link(item, R_FOLDER, folder)
            self.link(item, R_MONTH, month)
            self.check(self.z.call(VALIDATE, item), 'save the photo')
        except ZuneError:
            self.drop(item, photo['path'])
            raise
        self.z.call(UPDATE_THUMBNAIL, item)
        art = self.string(item, A_ART_PATH)
        if art:
            self.make_folders(art)
            self.put_file(art, photo['small'])

    def add_video(self, video, temporary):
        """video: title, path, milliseconds, art (JPEG or None); its file is
        already on the Zune, under a temporary name."""
        self.rename(temporary, video['path'])
        item = show = 0
        try:
            show, item = self.new(SHOW), self.new(VIDEO)
            for i in (show, item):
                self.set_string(i, A_TITLE, video['title'])
                self.check(self.z.call(SET_INT, i, A_VIDEO_KIND, OTHER_VIDEO),
                           'set a detail')
            self.set_string(item, A_PATH, video['path'])
            self.check(self.z.call(SET_INT, item, A_DURATION,
                                   video['milliseconds']), 'set a detail')
            self.link(item, R_SHOW, show)
            self.check(self.z.call(VALIDATE, show), 'save the video')
            self.check(self.z.call(VALIDATE, item), 'save the video')
        except ZuneError:
            self.drop(show)
            self.drop(item, video['path'])
            raise
        if video['art']:
            self.set_art(item, video['art'])

    def drop(self, item, path=None):
        """Remove an entry with its picture and file."""
        if item:
            art = self.string(item, A_ART_PATH)
            self.check(self.z.call(REMOVE_ITEM, item), 'remove the entry')
            if art:
                self.delete_file(art)
        if path and path.startswith(DATA):
            self.delete_file(path)

    def photos(self):
        folders = {i: t for i, t in self.items(FOLDER)}
        for item, title in self.items(PHOTO):
            date = self.date(item)
            yield dict(id=item & 0xFFFFFF, title=title,
                       folder=folders.get(self.related(item, R_FOLDER), ''),
                       date=date.isoformat() if date else '')

    def videos(self):
        for item, title in self.items(VIDEO):
            yield dict(id=item & 0xFFFFFF, title=title,
                       seconds=self.integer(item, A_DURATION) // 1000)

    def remove_photos(self, items):
        groups = set()
        for item in items:
            groups |= {self.related(item, R_FOLDER),
                       self.related(item, R_MONTH)}
            self.drop(item, self.string(item, A_PATH))
        if not groups:
            return
        for item, _ in self.items(PHOTO):
            groups -= {self.related(item, R_FOLDER),
                       self.related(item, R_MONTH)}
        for item in groups:
            if item >> 24 in (FOLDER, MONTH) and item != TOP_FOLDER:
                self.z.call(REMOVE_ITEM, item)

    def remove_video(self, item):
        show = self.related(item, R_SHOW)
        self.drop(item, self.string(item, A_PATH))
        if show >> 24 == SHOW and show & 0xFFFFFF != 0xFFFFFF:
            for other, _ in self.items(VIDEO):
                if self.related(other, R_SHOW) == show:
                    return
            self.drop(show)

    # Playlists

    def playlists(self):
        for item, title in self.items(PLAYLIST):
            songs = self.items(MUSIC, item, PLAYLIST_SONGS)
            yield dict(id=item & 0xFFFFFF, title=title,
                       songs=[i & 0xFFFFFF for i, _ in songs])

    def set_playlist(self, item, title, songs):
        """Give a playlist this title and these songs; item 0 makes one."""
        new = not item
        if new:
            item = self.new(PLAYLIST)
        try:
            self.set_string(item, A_TITLE, title)
            self.check(self.z.call(VALIDATE, item), 'save the playlist')
            self.check(self.z.call(CLEAR_PLAYLIST, item), 'change the playlist')
            for song in songs:
                self.check(self.z.call(ADD_TO_PLAYLIST, item, song),
                           'add to the playlist')
            self.check(self.z.call(VALIDATE, item), 'save the playlist')
        except ZuneError:
            if new:
                self.drop(item)
            raise
        return item

    # Wi-Fi, set up as the Zune software on a PC would

    def wifi(self, on):
        if not on:
            self.net(NET_MODE, 0, 0)
            self.net(SET_WIFI, 0)
            return
        name = WIFI_NAME.encode()
        # One profile: name; infrastructure, open, no encryption; no key
        profile = struct.pack('<II32s5I', 1, len(name), name, 1, 1, 0, 0, 1)
        self.net(SET_WIFI, 1)
        self.g.write(self.buf, profile.ljust(324, b'\0'))
        self.net(NET_SET_PROFILE, NET_PROFILES, self.buf, 324)
        self.net(NET_MODE, 2, 5)

    def net(self, f, *args):
        r = self.z.call(f, *args)
        if r not in (0, 85):            # 85: that is so already
            raise ZuneError(f'the Zune could not change its Wi-Fi ({r})')

    def wifi_state(self):
        self.g.write(self.buf, bytes(4))
        self.net(NET_STATE, self.buf)
        n, = struct.unpack('<I', self.g.read(self.buf, 4))
        return NET_STATES.get(n, 'connecting')
