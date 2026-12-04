"""Actual Tauri/WebKit window smoke test, isolated from customer data.

Requires tauri-driver and the matching WebKitWebDriver on Linux. Set DISPLAY /
WAYLAND_DISPLAY and GDK_BACKEND for the compositor being tested. No app test deps.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import socket
import signal
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

parser = argparse.ArgumentParser()
parser.add_argument('--application', type=Path, required=True)
parser.add_argument('--native-driver', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--critical', action='store_true', help='Verify returns, automatic backups and offline recovery in the native app')
parser.add_argument('--workspace', action='store_true', help='Run the durable workspace scenario instead of window-control checks')
parser.add_argument('--invoice-portrait', action='store_true', help='Check the POS invoice preview in the native desktop app')
parser.add_argument('--pos-quantity', action='store_true', help='Verify that editing a POS quantity keeps the cart item')
args = parser.parse_args()


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def _ready(base):
    try:
        with urllib.request.urlopen(base + '/status', timeout=1):
            return True
    except OSError:
        return False


with tempfile.TemporaryDirectory(prefix='billflow-window-test-') as directory:
    environment = os.environ.copy()
    for key in ('DATA', 'CONFIG', 'CACHE'):
        environment[f'XDG_{key}_HOME'] = str(Path(directory) / key.lower())
    port, native_port = free_port(), free_port()
    with (Path(directory) / 'driver.log').open('w+') as log:
        process = subprocess.Popen(['tauri-driver', '--port', str(port), '--native-port', str(native_port), '--native-driver', str(args.native_driver.resolve())], env=environment, stdout=log, stderr=log)
        base = f'http://127.0.0.1:{port}'
        session = None

        def call(method, path, body=None):
            request = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={'Content-Type': 'application/json'})
            try:
                with urllib.request.urlopen(request, timeout=45) as response:
                    value = json.load(response).get('value')
            except urllib.error.HTTPError as error:
                raise RuntimeError(error.read().decode()) from None
            if isinstance(value, dict) and value.get('error'):
                raise RuntimeError(str(value))
            return value

        def wait(check, label):
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if check():
                    return
                time.sleep(0.1)
            raise AssertionError(label)

        def js(script):
            return call('POST', f'/session/{session}/execute/sync', {'script': script, 'args': []})

        def native(command):
            return call('POST', f'/session/{session}/execute/async', {'script': "const done=arguments[arguments.length-1];window.__TAURI_INTERNALS__.invoke('plugin:window|" + command + "',{label:'main'}).then(done,e=>done({error:String(e)}));", 'args': []})

        def click(selector):
            element = call('POST', f'/session/{session}/element', {'using': 'css selector', 'value': selector})
            call('POST', f'/session/{session}/element/{element["element-6066-11e4-a52e-4f735466cecf"]}/click', {})

        def app_pids():
            matches = []
            for entry in Path('/proc').iterdir():
                if not entry.name.isdigit(): continue
                try:
                    if f'XDG_DATA_HOME={environment["XDG_DATA_HOME"]}'.encode() + b'\0' in (entry / 'environ').read_bytes() and (entry / 'exe').resolve() == args.application.resolve():
                        matches.append(int(entry.name))
                except OSError: pass
            return matches

        def pointer(actions):
            call('POST', f'/session/{session}/actions', {'actions': [{'type': 'pointer', 'id': 'mouse', 'parameters': {'pointerType': 'mouse'}, 'actions': actions}]})

        try:
            wait(lambda: process.poll() is None and _ready(base), 'WebDriver did not start')
            created = call('POST', '/session', {'capabilities': {'alwaysMatch': {'tauri:options': {'application': str(args.application.resolve())}}}})
            session = created['sessionId']
            wait(lambda: js('return document.querySelectorAll(".window-controls button").length===3'), 'Missing fallback controls')
            assert native('is_decorated') is False
            assert js('return document.querySelectorAll(".desktop-titlebar").length') == 1
            # Use a fixture account in the isolated store, without handling real credentials.
            setup = call('POST', f'/session/{session}/execute/async', {'script': """
                const done=arguments[arguments.length-1];
                (async()=>{
                  const c=await window.__TAURI_INTERNALS__.invoke('get_backend_connection');
                  const response=await fetch(c.url+'/auth/register',{method:'POST',headers:{'Content-Type':'application/json','X-BillFlow-Desktop':c.token},body:JSON.stringify({business_name:'Window test',owner_name:'Test Owner',email:'window@example.com',password:'WindowTest@1234'})});
                  const data=await response.json();if(!response.ok)throw Error(JSON.stringify(data));
                  localStorage.setItem('bf_access_token',data.access_token);localStorage.setItem('bf_refresh_token',data.refresh_token);done(true);
                })().catch(e=>done({error:String(e)}));
            """, 'args': []})
            assert setup is True
            call('POST', f'/session/{session}/url', {'url': 'tauri://localhost/admin'})
            wait(lambda: js('return !!document.querySelector(".topbar .window-controls")'), 'Controls did not integrate into owner header')
            assert js('return document.querySelectorAll(".desktop-titlebar").length') == 0
            assert js('return document.querySelectorAll(".window-controls").length') == 1
            if args.pos_quantity:
                from test_pos_quantity_desktop import verify_quantity
                verify_quantity(call, js, click, wait, session, args.output)
                raise SystemExit(0)
            if args.invoice_portrait:
                from test_invoice_portrait_desktop import verify_portrait
                verify_portrait(call, js, click, wait, session, args.output)
                raise SystemExit(0)
            if args.critical:
                from test_critical_desktop import verify_critical
                verify_critical(call,js,click,wait,session,args.output)
                raise SystemExit(0)
            if args.workspace:
                from test_workspace_desktop import verify_workspace
                verify_workspace(call, js, click, wait, session, args.output)
                raise SystemExit(0)
            for width in (1440, 1150, 1024):
                call('POST', f'/session/{session}/window/rect', {'width': width, 'height': 850})
                wait(lambda: js('return document.querySelector(".window-controls").getBoundingClientRect().right<=innerWidth'), 'Window controls overflow at minimum width')
                assert js('return document.querySelector(".topbar__right").getBoundingClientRect().right<=document.querySelector(".window-controls").getBoundingClientRect().left'), 'Header actions overlap controls'
            call('POST', f'/session/{session}/window/rect', {'width': 1200, 'height': 750})
            click('[aria-label="Maximize window"]')
            wait(lambda: native('is_maximized'), 'Maximize failed')
            wait(lambda: js('return document.querySelector(".window-controls button[aria-pressed=true]")?.getAttribute("aria-label")==="Restore window"'), 'Restore icon state did not update')
            assert js('return document.querySelectorAll(".window-resize").length') == 0
            click('[aria-label="Restore window"]')
            wait(lambda: not native('is_maximized'), 'Restore failed')
            wait(lambda: js('return document.querySelectorAll(".window-resize").length===8'), 'Resize edges missing')
            # WebDriver double-click reaches the real native maximize command.
            pointer([{'type': 'pointerMove', 'origin': 'viewport', 'x': 360, 'y': 5}, {'type': 'pointerDown', 'button': 0}, {'type': 'pointerUp', 'button': 0}, {'type': 'pause', 'duration': 80}, {'type': 'pointerDown', 'button': 0}, {'type': 'pointerUp', 'button': 0}])
            wait(lambda: native('is_maximized'), 'Header double-click did not maximize')
            click('[aria-label="Restore window"]')
            wait(lambda: not native('is_maximized'), 'Restore after double-click failed')
            call('POST', f'/session/{session}/window/rect', {'width': 1440, 'height': 850})
            colors = {}
            for theme in ('light', 'dark'):
                js(f"document.documentElement.dataset.theme='{theme}'")
                colors[theme] = js('return getComputedStyle(document.querySelector(".window-controls")).color')
            assert colors['light'] != colors['dark'], colors
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.with_suffix('.png').write_bytes(base64.b64decode(call('GET', f'/session/{session}/screenshot')))
            click('[aria-label="Open POS"]')
            wait(lambda: js('return !!document.querySelector(".pos-topbar .window-controls")'), 'POS controls missing')
            assert js('return document.querySelectorAll(".window-controls").length') == 1
            evidence = {'backend': os.environ.get('GDK_BACKEND'), 'native_decorations': False, 'controls': 'minimize/maximize/restore/double-click/close', 'owner_and_pos': True, 'themes': colors, 'data_isolated': True, 'compositor_drag_resize_snap': 'Requires physical pointer verification; not proven by WebDriver'}
            click('[aria-label="Minimize window"]')
            if environment.get('GDK_BACKEND') == 'wayland':
                time.sleep(0.5)
                evidence['minimize_state'] = 'Minimize clicked; compositor did not report minimized state in the earlier run; physical check required'
            else:
                wait(lambda: native('is_minimized'), 'Minimize failed')
                evidence['minimize_state'] = 'Native minimized state verified'
            assert app_pids(), 'Native app process was not identified'
            try:
                click('[aria-label="Close window"]')
            except RuntimeError as error:
                if 'Session terminated without a reply' not in str(error): raise
            wait(lambda: not app_pids(), 'Close button did not terminate native application')
            args.output.write_text(json.dumps(evidence, indent=2) + '\n')
            print(args.output.read_text())
        finally:
            if session:
                try: js('setTimeout(()=>window.__TAURI_INTERNALS__.invoke("plugin:window|close",{label:"main"}),0);return true')
                except (OSError, RuntimeError): pass
                try: call('DELETE', f'/session/{session}')
                except (OSError, RuntimeError): pass
            process.terminate()
            process.wait(timeout=10)
            # Driver teardown may detach a surviving test app; never touch real data/processes.
            for attempt in range(100):
                remaining = []
                for entry in Path('/proc').iterdir():
                    if not entry.name.isdigit(): continue
                    try:
                        env = (entry / 'environ').read_bytes()
                        if f'XDG_DATA_HOME={environment["XDG_DATA_HOME"]}'.encode() + b'\0' in env and int(entry.name) != os.getpid():
                            remaining.append(int(entry.name))
                    except (OSError, PermissionError): pass
                if not remaining: break
                if attempt == 5:
                    for pid in remaining:
                        try: os.kill(pid, signal.SIGTERM)
                        except ProcessLookupError: pass
                time.sleep(0.1)

