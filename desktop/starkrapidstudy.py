#!/usr/bin/python3
"""StarkRapidStudy for Ubuntu.

Normal run: the app in its own window, with a button that starts a locked session.
With --locked: the same app inside cage on its own virtual terminal, where nothing else can be
reached until the time is up. starkrapidstudy-lock@.service starts it that way.

The server is a systemd user service, so lectures go on being prepared when the window is closed.
"""
import argparse
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

# A system service has no session bus address of its own; use the user's, so settings are shared.
os.environ.setdefault('DBUS_SESSION_BUS_ADDRESS', f'unix:path=/run/user/{os.getuid()}/bus')

import gi

gi.require_version('Gdk', '3.0')
gi.require_version('Gtk', '3.0')
gi.require_version('WebKit2', '4.1')
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2  # noqa: E402

APP_ID = 'com.stark.StarkRapidStudy'
CODE = pathlib.Path(os.environ.get('STARKRAPIDSTUDY_CODE', '/usr/share/starkrapidstudy'))
HOME = pathlib.Path(GLib.get_user_data_dir()) / 'starkrapidstudy'
DATA = HOME / 'data'
VENV = HOME / 'venv'
CACHE = pathlib.Path(GLib.get_user_cache_dir()) / 'starkrapidstudy'
STATE = pathlib.Path(GLib.get_user_state_dir()) / 'starkrapidstudy'
LOG = STATE / 'server.log'
REQUEST = STATE / 'lock.json'
BANNERS = STATE / 'banners-were-on'
UNIT = 'starkrapidstudy'
LENGTHS = [25, 50, 90, 120, 180]
MAX_MINUTES = 180
SENTENCE = 'I am choosing to stop studying before my time is up'
NOTE = """<!doctype html><meta charset="utf-8"><style>
body {{ margin: 0; height: 100vh; display: grid; place-content: center; text-align: center; gap: 8px;
  background: #0b141c; color: #e9e2cf; font: 17px/1.5 system-ui, sans-serif }}
h1 {{ margin: 0; font-size: 24px; color: #e6b84c }} p {{ margin: 0; max-width: 34em; white-space: pre-line }}
</style><h1>{title}</h1><p>{text}</p>"""


class StartError(Exception):
    """The server could not be started. The message is shown in the window."""


def search_path():
    """Where the teachers' command line tools are; the desktop does not always know these folders."""
    home = pathlib.Path.home()
    extra = [home / '.local/bin', home / '.opencode/bin', home / '.bun/bin', pathlib.Path('/usr/local/bin')]
    return os.pathsep.join(dict.fromkeys([*map(str, extra), *os.environ.get('PATH', '/usr/bin:/bin').split(os.pathsep)]))


def prepare():
    """Installs the Python packages, the first time and after an update that changed them."""
    wanted = hashlib.sha256((CODE / 'uv.lock').read_bytes()).hexdigest()
    stamp = VENV / 'starkrapidstudy.lock'
    if stamp.exists() and stamp.read_text() == wanted and (VENV / 'bin/python').exists():
        return
    uv = shutil.which('uv', path=search_path())
    if not uv:
        raise StartError('uv is needed to install the Python packages.\nInstall it from docs.astral.sh/uv, then open the app again.')
    HOME.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(
        [uv, 'sync', '--project', str(CODE), '--python', '3.12', '--no-dev', '--frozen'],
        env={**os.environ, 'UV_PROJECT_ENVIRONMENT': str(VENV)}, capture_output=True, text=True,
    )
    if done.returncode:
        raise StartError('The Python packages could not be installed.\n' + done.stderr.strip()[-600:])
    stamp.write_text(wanted)


def running():
    """The address of the server that is using this data, or None."""
    try:
        origin = f'http://127.0.0.1:{int((DATA / "server.lock").read_text())}'
        with urllib.request.urlopen(origin + '/api/alive', timeout=10) as answer:
            return origin if json.load(answer).get('app') == 'StarkRapidStudy' else None
    except (OSError, ValueError, AttributeError):
        return None


def start_server():
    """The address of the server, which is started if needed."""
    if origin := running():
        return origin
    prepare()
    DATA.mkdir(parents=True, exist_ok=True)
    settings = {'PATH': search_path(), 'PYTHONPATH': '', 'PYTHONUNBUFFERED': '1',
                'STARKTTS_DIR': os.environ.get('STARKTTS_DIR') or str(HOME / 'StarkTTS')}
    done = subprocess.run(
        ['systemd-run', '--user', '--collect', f'--unit={UNIT}', '--description=StarkRapidStudy server',
         f'--working-directory={CODE}', f'--property=StandardOutput=append:{LOG}', f'--property=StandardError=append:{LOG}',
         *(f'--setenv={k}={v}' for k, v in settings.items()),
         str(VENV / 'bin/python'), '-m', 'app.server', '--data', str(DATA.resolve())],
        capture_output=True, text=True,
    )
    # A unit that exists already is a server that is still starting: wait for it as well.
    for _ in range(120):
        if origin := running():
            return origin
        if subprocess.run(['systemctl', '--user', '--quiet', 'is-active', UNIT]).returncode:
            break
        time.sleep(0.5)
    raise StartError(f'The server did not start.\n{done.stderr.strip() if done.returncode else ""}\nDetails: {LOG}')


def quiet_desktop():
    """Turns desktop notification banners (and their sounds) off for the locked session."""
    settings = Gio.Settings.new('org.gnome.desktop.notifications')
    if settings.get_boolean('show-banners'):
        BANNERS.touch()
        settings.set_boolean('show-banners', False)
        Gio.Settings.sync()


def restore_desktop():
    if BANNERS.exists():
        Gio.Settings.new('org.gnome.desktop.notifications').set_boolean('show-banners', True)
        Gio.Settings.sync()
        BANNERS.unlink()


def requested_end():
    """When the locked session ends; a missing, stale or odd request ends it at once."""
    try:
        end = float(json.loads(REQUEST.read_text())['end'])
    except (OSError, ValueError, KeyError, TypeError):
        return 0
    return min(end, time.time() + MAX_MINUTES * 60)


def unused(folder, name):
    """A path in the folder that is free, so that saving notes again keeps the notes already edited."""
    path = pathlib.Path(folder) / os.path.basename(name)
    number = 1
    while path.exists():
        number += 1
        path = path.with_name(f'{pathlib.Path(name).stem} ({number}){pathlib.Path(name).suffix}')
    return path


class Window(Gtk.ApplicationWindow):
    def __init__(self, app, end):
        super().__init__(application=app, title='StarkRapidStudy')
        self.locked = end is not None
        self.origin = None
        self.set_default_size(1280, 860)
        self.set_icon_name(APP_ID)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(box)
        if self.locked:
            # Monotonic, so changing the clock does not change the session.
            self.end = time.monotonic() + end - time.time()
            box.pack_start(self.lock_bar(), False, False, 0)
            # cage fills the screen by itself, and crashes if asked for full screen this early.
            self.set_decorated(False)
        else:
            self.set_titlebar(self.header())
        self.view = self.web_view()
        box.pack_start(self.view, True, True, 0)
        self.note('StarkRapidStudy', 'Starting. The first time takes a few minutes, to install what it needs.'
                  if not VENV.exists() else 'Starting…')
        threading.Thread(target=self.connect_server, daemon=True).start()

    def connect_server(self):
        try:
            origin = start_server()
        except Exception as problem:  # whatever went wrong, the window has to say so
            GLib.idle_add(self.note, 'StarkRapidStudy could not start', str(problem))
        else:
            GLib.idle_add(self.open, origin)

    def open(self, origin):
        self.origin = origin
        self.view.load_uri(origin + '/')
        self.view.grab_focus()

    def note(self, title, text):
        self.view.load_html(NOTE.format(title=GLib.markup_escape_text(title), text=GLib.markup_escape_text(text)), None)

    def web_view(self):
        store = WebKit2.WebsiteDataManager(base_data_directory=str(HOME / 'web'), base_cache_directory=str(CACHE))
        context = WebKit2.WebContext.new_with_website_data_manager(store)
        context.connect('download-started', self.on_download)
        # The next step of a lecture has to speak by itself, without a click for each recording.
        view = WebKit2.WebView(web_context=context, website_policies=WebKit2.WebsitePolicies(autoplay=WebKit2.AutoplayPolicy.ALLOW))
        view.get_settings().set_media_playback_requires_user_gesture(False)
        view.connect('context-menu', lambda *_: True)
        view.connect('decide-policy', self.on_navigate)
        view.connect('web-process-terminated', lambda v, _reason: v.reload())
        if self.locked:
            view.connect('run-file-chooser', self.on_file_chooser)
            # The locked window fills the screen already, and the time left must stay in view.
            view.connect('enter-fullscreen', lambda _v: True)
        return view

    def on_navigate(self, _view, decision, kind):
        if kind == WebKit2.PolicyDecisionType.RESPONSE:
            return False
        uri = decision.get_navigation_action().get_request().get_uri()
        if uri.startswith('about:') or (self.origin and uri.startswith((self.origin + '/', 'blob:' + self.origin))):
            return False
        decision.ignore()
        if not self.locked and uri.startswith('https://'):
            Gtk.show_uri_on_window(self, uri, Gdk.CURRENT_TIME)
        return True

    def on_file_chooser(self, _view, request):
        request.cancel()
        return True

    def on_download(self, _context, download):
        download.connect('decide-destination', self.on_destination)
        download.connect('finished', self.on_saved)

    def on_destination(self, download, name):
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or str(pathlib.Path.home())
        download.set_destination(GLib.filename_to_uri(str(unused(folder, name)), None))
        return True

    def on_saved(self, download):
        uri = download.get_destination()
        if uri and not self.locked:
            note = Gio.Notification.new('Saved')
            note.set_body(GLib.filename_from_uri(uri)[0])
            self.get_application().send_notification('saved', note)

    def header(self):
        bar = Gtk.HeaderBar(show_close_button=True, title='StarkRapidStudy')
        button = Gtk.MenuButton(label='Lock me in')
        menu = Gtk.Menu()
        for minutes in LENGTHS:
            item = Gtk.MenuItem(label=f'{minutes} minutes')
            item.connect('activate', lambda _i, m=minutes: self.lock(m))
            menu.append(item)
        menu.show_all()
        button.set_popup(menu)
        bar.pack_end(button)
        return bar

    def lock(self, minutes):
        ask = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text=f'Lock this computer to StarkRapidStudy for {minutes} minutes?',
            secondary_text='You will not be able to reach any other app, window or notification. '
            'Your open work stays as it is. To leave early you have to type a sentence.',
        )
        answer = ask.run()
        ask.destroy()
        if answer != Gtk.ResponseType.OK:
            return
        REQUEST.write_text(json.dumps({'end': time.time() + minutes * 60}))
        unit = f'starkrapidstudy-lock@{GLib.get_user_name()}.service'
        done = subprocess.run(
            ['systemctl', 'start', '--no-block', '--no-ask-password', unit], capture_output=True, text=True
        )
        if done.returncode:
            REQUEST.unlink()
            fail = Gtk.MessageDialog(
                transient_for=self,
                modal=True,
                message_type=Gtk.MessageType.ERROR,
                buttons=Gtk.ButtonsType.CLOSE,
                text='The locked session did not start.',
                secondary_text=done.stderr.strip(),
            )
            fail.run()
            fail.destroy()
            return
        # Two windows would speak at once, and disagree about where you are.
        self.destroy()

    def lock_bar(self):
        bar = Gtk.Box(spacing=12, margin=6)
        self.clock = Gtk.Label()
        self.entry = Gtk.Entry(placeholder_text=f'Type: {SENTENCE}', no_show_all=True)
        self.entry.connect('changed', self.on_typed)
        # Pasting would make leaving too easy.
        self.entry.connect('paste-clipboard', lambda e: e.stop_emission_by_name('paste-clipboard'))
        leave = Gtk.Button(label='Leave early', relief=Gtk.ReliefStyle.NONE)
        leave.connect('clicked', self.on_leave)
        bar.pack_start(self.clock, False, False, 0)
        bar.pack_end(leave, False, False, 0)
        bar.pack_end(self.entry, True, True, 0)
        self.tick()
        GLib.timeout_add_seconds(1, self.tick)
        return bar

    def on_leave(self, _button):
        self.entry.set_visible(not self.entry.get_visible())
        self.entry.set_text('')
        if self.entry.get_visible():
            self.entry.grab_focus()

    def on_typed(self, entry):
        if entry.get_text().strip().rstrip('.').lower() == SENTENCE.lower():
            self.finish()

    def tick(self):
        left = int(self.end - time.monotonic())
        if left <= 0:
            self.finish()
            return False
        hours, rest = divmod(left, 3600)
        self.clock.set_text(f'Locked in: {hours}:{rest // 60:02}:{rest % 60:02} left')
        return True

    def finish(self):
        # Let the page save where you are first.
        GLib.timeout_add(800, self.get_application().quit)


class App(Gtk.Application):
    def __init__(self, end):
        # A second click on the icon brings the open window forward. A locked session is always its own.
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE if end else Gio.ApplicationFlags.FLAGS_NONE)
        self.end = end

    def do_activate(self):
        window = self.get_active_window()
        if not window:
            window = Window(self, self.end)
            window.show_all()
        window.present()


def main():
    parser = argparse.ArgumentParser(prog='starkrapidstudy')
    parser.add_argument('--setup', action='store_true', help='install the Python packages now, without opening the app')
    parser.add_argument('--stop', action='store_true', help='stop the server, which otherwise goes on preparing lectures')
    parser.add_argument('--locked', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--restore', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    STATE.mkdir(parents=True, exist_ok=True)
    GLib.set_prgname(APP_ID)
    GLib.set_application_name('StarkRapidStudy')

    if args.restore:
        restore_desktop()
        return
    if args.stop:
        subprocess.run(['systemctl', '--user', 'stop', UNIT], stderr=subprocess.DEVNULL)
        return
    if args.setup:
        try:
            prepare()
        except StartError as problem:
            sys.exit(str(problem))
        return
    end = None
    if args.locked:
        end = requested_end()
        REQUEST.unlink(missing_ok=True)
        if end <= time.time():
            sys.exit('No locked session was asked for.')
        quiet_desktop()
    else:
        # Repairs the setting if a locked session was cut off, for example by a power cut.
        restore_desktop()
    App(end).run(None)


if __name__ == '__main__':
    main()
