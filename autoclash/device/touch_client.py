"""Build, deploy, and communicate with the persistent Android Touch daemon."""

import atexit
import hashlib
import logging
import os
from pathlib import Path
import select
import subprocess
import tempfile
import threading
import time
import weakref


TOUCH_SOURCE_DIR = Path(__file__).with_name('touch')
TOUCH_STARTUP_TIMEOUT = 10.0
TOUCH_COMMAND_TIMEOUT = 15.0
VALID_TOUCH_ENGINES = ('auto', 'inject', 'input')
logger = logging.getLogger(__name__)


def _run(*args, timeout=15):
    result = subprocess.run(args, capture_output=True, timeout=timeout)
    if result.returncode:
        detail = (result.stderr or result.stdout).decode(errors='replace').strip()
        raise RuntimeError(f'{args[0]} 失败 ({result.returncode}): {detail}')
    return result.stdout


def _sdk_tool(sdk, pattern):
    tools = sorted(sdk.glob(pattern))
    if not tools:
        raise FileNotFoundError(f'未找到 {sdk / pattern}，请配置 ANDROID_HOME')
    return tools[-1]


def _touch_sources(source_dir=TOUCH_SOURCE_DIR):
    sources = sorted(Path(source_dir).glob('*.java'))
    if not sources:
        raise FileNotFoundError(f'未找到触控源码目录：{source_dir}')
    return sources


def build_touch_jar(source_dir=TOUCH_SOURCE_DIR):
    """Compile `autoclash/device/touch/*.java` into a cached DEX jar."""
    sources = _touch_sources(source_dir)
    hasher = hashlib.sha256()
    for path in sources:
        hasher.update(path.name.encode('utf-8'))
        hasher.update(b'\0')
        hasher.update(path.read_bytes())
        hasher.update(b'\0')
    digest = hasher.hexdigest()[:16]
    cache = Path.home() / '.cache' / 'autoclash'
    output = cache / f'touch-{digest}.jar'
    if output.is_file():
        return output
    sdk = Path(os.getenv('ANDROID_HOME') or os.getenv('ANDROID_SDK_ROOT') or
               Path.home() / 'Library/Android/sdk')
    platform = _sdk_tool(sdk, 'platforms/android-*/android.jar')
    compiler = _sdk_tool(sdk, 'build-tools/*/d8')
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as directory:
        work = Path(directory)
        _run('javac', '--release', '8', '-classpath', platform, '-d', work, *sources, timeout=60)
        classes = sorted(work.glob('*.class'))
        if not classes:
            raise RuntimeError('编译触控模块后未生成 class 文件')
        _run(compiler, '--lib', platform, '--min-api', '26', '--output', work / output.name,
             *classes, timeout=60)
        (work / output.name).replace(output)
    return output


def _readline_timeout(stream, timeout):
    deadline = time.monotonic() + timeout
    try:
        fileno = stream.fileno()
    except (AttributeError, OSError, ValueError):
        return stream.readline()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f'等待触控守护进程响应超时（{timeout:.1f}s）')
        ready, _, _ = select.select([fileno], [], [], remaining)
        if ready:
            return stream.readline()


def _cleanup_client(client_ref):
    client = client_ref()
    if client is not None:
        client.close()


class TouchClient:
    """Manages the persistent `Touch --daemon` process and optional fallback to `adb input`."""

    def __init__(self, serial, adb_run, *, engine='auto'):
        if engine not in VALID_TOUCH_ENGINES:
            raise ValueError(f'不支持的触控引擎：{engine}，可选：{", ".join(VALID_TOUCH_ENGINES)}')
        self.serial = serial
        self._adb = adb_run
        self.engine = engine
        self.fallback_active = engine == 'input'
        self._remote = None
        self._proc = None
        self._lock = threading.Lock()
        atexit.register(_cleanup_client, weakref.ref(self))

    def close(self):
        with self._lock:
            self._stop_locked()

    def _ensure_jar_locked(self):
        if self._remote:
            return self._remote
        jar = build_touch_jar()
        remote = f'/data/local/tmp/autoclash-{jar.name}'
        self._adb('push', jar, remote)
        self._adb('shell', 'chmod', '444', remote)
        self._remote = remote
        return remote

    def _stop_locked(self):
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                try:
                    proc.stdin.write('quit\n')
                    proc.stdin.flush()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=1.0)
        finally:
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass

    def _spawn(self, remote):
        return subprocess.Popen(
            ['adb', '-s', self.serial, 'shell', f'CLASSPATH={remote}',
             'app_process', '/system/bin', 'Touch', '--daemon'],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',
            bufsize=1,
        )

    def _ensure_daemon_locked(self):
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        self._stop_locked()
        remote = self._ensure_jar_locked()
        proc = self._spawn(remote)
        self._proc = proc
        try:
            ready = _readline_timeout(proc.stdout, TOUCH_STARTUP_TIMEOUT).strip()
        except Exception:
            self._stop_locked()
            raise
        if ready != 'READY':
            detail = ''
            if proc.stderr is not None and proc.poll() is not None:
                try:
                    detail = proc.stderr.read().strip()
                except OSError:
                    detail = ''
            self._stop_locked()
            raise RuntimeError(f'触控守护进程启动失败: {ready or detail or "未收到 READY"}')
        return proc

    def send(self, command, *, timeout=TOUCH_COMMAND_TIMEOUT):
        """Send a command to the daemon, respawning once on unexpected disconnect."""
        with self._lock:
            last_error = None
            for attempt in range(2):
                try:
                    proc = self._ensure_daemon_locked()
                    proc.stdin.write(command + '\n')
                    proc.stdin.flush()
                    reply = _readline_timeout(proc.stdout, timeout).strip()
                    if reply == 'OK':
                        return
                    if command == 'clipboard-tag' and reply.startswith('CLIP '):
                        return reply
                    if reply.startswith('ERR'):
                        raise RuntimeError(f'触控注入失败: {reply}')
                    raise RuntimeError(f'触控守护进程异常退出或返回无效响应: {reply!r}')
                except Exception as error:
                    last_error = error
                    self._stop_locked()
                    if attempt == 0 and not isinstance(error, FileNotFoundError):
                        continue
                    raise last_error

    def execute(self, command, fallback_args, *, timeout=TOUCH_COMMAND_TIMEOUT):
        """Run via the touch daemon, falling back to `adb shell input` when engine='auto'."""
        if self.fallback_active:
            self._adb(*fallback_args)
            return
        try:
            self.send(command, timeout=timeout)
        except Exception as error:
            if self.engine == 'inject':
                raise
            logger.warning('自定义触控注入不可用，回退至 adb input：%s', error)
            self.fallback_active = True
            self._adb(*fallback_args)
