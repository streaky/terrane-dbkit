"""Exercise the real runner with isolated command stand-ins, never Docker data."""
from pathlib import Path
import fcntl
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest


TESTS = Path(__file__).resolve().parent
STANDIN = r'''#!/usr/bin/env python3
from pathlib import Path
import os
import signal
import subprocess
import sys
import time

root = Path(os.environ['RUNNER_PROBE'])
name = Path(sys.argv[0]).name
backend = 'postgres'
if name == 'docker':
    phase = next((part for part in ('down', 'up', 'port') if part in sys.argv), 'reset')
    for candidate in ('mysql', 'oracle-mysql'):
        if any(part.endswith((f'/compose.{candidate}.yaml', f'/.state/{candidate}:/data'))
               for part in sys.argv):
            backend = candidate
            phase = f'{backend}-{phase}'
            break
    if backend == 'oracle-mysql' and phase != 'oracle-mysql-reset':
        project = sys.argv[sys.argv.index('-p') + 1]
        if not project.startswith('dbkit-oracle-mysql-'):
            raise SystemExit('Oracle MySQL needs its own Compose project')
else:
    if name == 'test_mysql.py':
        phases = (root / 'events').read_text().splitlines()
        backend = 'oracle-mysql' if 'oracle-mysql-port' in phases else 'mysql'
        phase = f'{backend}-suite'
    else:
        phase = 'compiler' if name == 'compiler' else 'suite'
with (root / 'events').open('a') as output:
    output.write(phase + '\n')
state = root / 'package' / 'tests' / '.state' / backend
if phase in ('reset', 'mysql-reset', 'oracle-mysql-reset'):
    for item in state.iterdir():
        if item.is_dir():
            import shutil
            shutil.rmtree(item)
        else:
            item.unlink()
if phase in ('up', 'mysql-up', 'oracle-mysql-up'):
    if (state / 'inspection').exists():
        raise SystemExit('reset did not precede up')
if phase == 'suite':
    if name == 'test_postgres.py' and os.environ.get('DBKIT_POSTGRES_DSN') != 'postgres://dbkit_test:dbkit_test@127.0.0.1:5432/dbkit_test':
        raise SystemExit('incorrect PostgreSQL DSN')
    (state / 'inspection').write_text('generated')
    if os.environ.get('FAIL_SUITE'):
        sys.exit(19)
if phase in ('mysql-suite', 'oracle-mysql-suite'):
    port = 43306 if backend == 'mysql' else 53306
    if os.environ.get('DBKIT_MYSQL_DSN') != f'mysql://dbkit_test:dbkit_test@127.0.0.1:{port}/dbkit_test':
        raise SystemExit('incorrect MySQL DSN')
    (state / 'inspection').write_text('generated')
if phase in ('mysql-up', 'oracle-mysql-up') and os.environ.get('FAIL_MYSQL_START'):
    sys.exit(23)
if phase == 'down' and os.environ.get('BLOCK_CLEANUP') and 'up' in (root / 'events').read_text().splitlines():
    (root / 'cleanup-ready').write_text(str(os.getpid()))
    while not (root / 'cleanup-release').exists():
        time.sleep(0.01)
    with (root / 'events').open('a') as output:
        output.write('cleanup-finished\n')
if phase == 'down' and os.environ.get('STUBBORN') and (root / 'ready').exists():
    try:
        os.kill(int((root / 'ready').read_text()), 0)
    except ProcessLookupError:
        pass
    else:
        raise SystemExit('cleanup started before descendant reaping')
if phase == 'down' and os.environ.get('FAIL_STOP'):
    sys.exit(11)
if phase == os.environ.get('BLOCK_PHASE'):
    if os.environ.get('STUBBORN'):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    subprocess.Popen([sys.executable, str(root / 'descendant.py')],
                     start_new_session=bool(os.environ.get('DETACHED')))
    while not (root / 'ready').exists():
        time.sleep(0.01)
    if os.environ.get('BLOCK_MODE') == 'normal-exit':
        sys.exit(0)
    while True:
        time.sleep(1)
if phase == 'port':
    print('127.0.0.1:5432')
if phase in ('mysql-port', 'oracle-mysql-port'):
    if sys.argv[-2:] != [backend, '3306']:
        raise SystemExit('incorrect MySQL port lookup')
    print('127.0.0.1:43306' if backend == 'mysql' else '127.0.0.1:53306')
if phase == 'compiler':
    sys.exit(int(os.environ.get('COMPILER_EXIT', '0')))
'''
DESCENDANT = r'''from pathlib import Path
import fcntl
import os
import signal
import time

root = Path(os.environ['RUNNER_PROBE'])
def terminate(_signal, _frame):
    time.sleep(0.2)
    with (root / 'package/tests/.state/postgres-test.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            state = 'lock-released-early'
        except BlockingIOError:
            state = 'lock-held'
    with (root / 'events').open('a') as output:
        output.write(state + '\ndescendant-finished\n')
    raise SystemExit(0)
signal.signal(signal.SIGTERM, signal.SIG_IGN if os.environ.get('STUBBORN') else terminate)
(root / 'ready').write_text(str(os.getpid()))
while True:
    time.sleep(1)
'''


class RunnerLifecycle(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='dbkit-runner-test-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.tests = self.root / 'package/tests'
        self.tests.mkdir(parents=True)
        (self.root / 'bin').mkdir()
        for name in ('run_tests.sh', 'run_owned.py'):
            shutil.copy2(TESTS / name, self.tests / name)
        for path in (self.root / 'bin/docker', self.root / 'compiler',
                     self.tests / 'test_database.py', self.tests / 'test_postgres.py',
                     self.tests / 'test_mysql.py'):
            path.write_text(STANDIN)
            path.chmod(0o755)
        (self.root / 'descendant.py').write_text(DESCENDANT)
        self.environment = dict(os.environ, RUNNER_PROBE=str(self.root),
                                PATH=str(self.root / 'bin') + ':' + os.environ['PATH'])
        self.command = ['bash', str(self.tests / 'run_tests.sh'),
                        '--terrane', str(self.root / 'compiler')]

    def events(self):
        return (self.root / 'events').read_text().splitlines()

    def test_reset_and_inspection_retention(self):
        for environment, expected in (({}, 0), ({'FAIL_SUITE': '1'}, 19)):
            with self.subTest(environment=environment):
                (self.root / 'events').unlink(missing_ok=True)
                states = [self.tests / '.state' / backend for backend in ('postgres', 'mysql')]
                for state in states:
                    state.mkdir(parents=True, exist_ok=True)
                    (state / 'inspection').write_text('pre-run')
                oracle = self.tests / '.state/oracle-mysql'
                oracle.mkdir(parents=True, exist_ok=True)
                sentinel = oracle / 'inspection'
                sentinel.write_text('preserved')
                result = subprocess.run(self.command, env=dict(self.environment, **environment),
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertEqual((states[0] / 'inspection').read_text(), 'generated')
                self.assertEqual(sentinel.read_text(), 'preserved')
                events = self.events()
                self.assertFalse(any(event.startswith('oracle-mysql-') for event in events), events)
                self.assertLess(events.index('reset'), events.index('up'))
                self.assertLess(events.index('mysql-reset'), events.index('mysql-up'))
                self.assertEqual(events[-2:], ['mysql-down', 'down'])
                if expected:
                    self.assertFalse((states[1] / 'inspection').exists())
                    self.assertEqual(events[-3], 'suite')
                else:
                    self.assertEqual((states[1] / 'inspection').read_text(), 'generated')
                    self.assertEqual(events[-3], 'mysql-suite')

    def test_failed_initial_stop_prevents_reset(self):
        result = subprocess.run(self.command, env=dict(self.environment, FAIL_STOP='1'),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 11, result.stderr)
        self.assertNotIn('reset', self.events())
        self.assertNotIn('up', self.events())

    def test_server_only_resets_and_retains_only_its_database(self):
        for selected, expected in (
            ('mysql', [
                'mysql-down', 'mysql-reset', 'mysql-up', 'mysql-port', 'mysql-suite', 'mysql-down',
            ]),
            ('oracle-mysql', [
                'oracle-mysql-down', 'oracle-mysql-reset', 'oracle-mysql-up',
                'oracle-mysql-port', 'oracle-mysql-suite', 'oracle-mysql-down',
            ]),
            ('postgres', ['down', 'reset', 'up', 'port', 'suite', 'down']),
        ):
            with self.subTest(selected=selected):
                (self.root / 'events').unlink(missing_ok=True)
                backends = ('postgres', 'mysql', 'oracle-mysql')
                for backend in backends:
                    state = self.tests / '.state' / backend
                    state.mkdir(parents=True, exist_ok=True)
                    (state / 'inspection').write_text('pre-run')
                result = subprocess.run([*self.command, f'--{selected}-only'], env=self.environment,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                for backend in backends:
                    sentinel = self.tests / '.state' / backend / 'inspection'
                    self.assertEqual(sentinel.read_text(), 'generated' if backend == selected else 'pre-run')
                self.assertEqual(self.events(), expected)

    def test_oracle_mode_conflicts_with_each_other_server_mode(self):
        for conflicting in ('--postgres-only', '--mysql-only'):
            with self.subTest(conflicting=conflicting):
                result = subprocess.run([*self.command, '--oracle-mysql-only', conflicting],
                                        env=self.environment, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('mutually exclusive', result.stderr)
                self.assertFalse((self.root / 'events').exists())

    def test_oracle_mode_respects_shared_runner_lock(self):
        state = self.tests / '.state'
        state.mkdir()
        with (state / 'postgres-test.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = subprocess.run([*self.command, '--oracle-mysql-only'], env=self.environment,
                                    capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('dbkit tests already running', result.stderr)
        self.assertFalse((self.root / 'events').exists())

    def test_failed_mysql_start_cleans_up_both_projects(self):
        result = subprocess.run(self.command, env=dict(self.environment, FAIL_MYSQL_START='1'),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assertEqual(self.events()[-3:], ['mysql-up', 'mysql-down', 'down'])

    def test_failed_oracle_start_cleans_up_only_its_project(self):
        result = subprocess.run([*self.command, '--oracle-mysql-only'],
                                env=dict(self.environment, FAIL_MYSQL_START='1'),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assertEqual(self.events(), [
            'oracle-mysql-down', 'oracle-mysql-reset', 'oracle-mysql-up', 'oracle-mysql-down',
        ])

    def test_pid_signals_reap_descendants_before_cleanup_and_unlock(self):
        for phase in ('compiler', 'port'):
            for number, expected in ((signal.SIGTERM, 143), (signal.SIGINT, 130)):
                with self.subTest(phase=phase, signal=number):
                    (self.root / 'ready').unlink(missing_ok=True)
                    (self.root / 'events').unlink(missing_ok=True)
                    process = subprocess.Popen(self.command,
                                               env=dict(self.environment, BLOCK_PHASE=phase),
                                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                               text=True, start_new_session=True)
                    try:
                        deadline = time.monotonic() + 5
                        while not (self.root / 'ready').exists() and time.monotonic() < deadline:
                            if process.poll() is not None:
                                break
                            time.sleep(0.01)
                        self.assertTrue((self.root / 'ready').exists(), 'owned descendant did not start')
                        descendant = int((self.root / 'ready').read_text())
                        process.send_signal(number)
                        _, stderr = process.communicate(timeout=5)
                        self.assertEqual(process.returncode, expected, stderr)
                        events = self.events()
                        self.assertIn('lock-held', events)
                        self.assertNotIn('lock-released-early', events)
                        expected_tail = ['descendant-finished', 'down']
                        if phase == 'compiler':
                            expected_tail.insert(1, 'mysql-down')
                        self.assertEqual(events[-len(expected_tail):], expected_tail)
                        with self.assertRaises(ProcessLookupError):
                            os.kill(descendant, 0)
                        with (self.tests / '.state/postgres-test.lock').open('w') as lock:
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    finally:
                        if process.poll() is None:
                            os.killpg(process.pid, signal.SIGTERM)
                            process.communicate(timeout=5)

    def wait_ready(self, process, name):
        marker = self.root / name
        deadline = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < deadline and process.poll() is None:
            time.sleep(0.01)
        self.assertTrue(marker.exists(), f'{name} was not reached')
        return int(marker.read_text())

    def test_stubborn_descendants_are_bounded_after_cancel_or_parent_exit(self):
        for mode in ('cancel', 'normal-exit'):
            with self.subTest(mode=mode):
                (self.root / 'ready').unlink(missing_ok=True)
                (self.root / 'events').unlink(missing_ok=True)
                process = subprocess.Popen(
                    self.command,
                    env=dict(self.environment, BLOCK_PHASE='compiler', BLOCK_MODE=mode,
                             STUBBORN='1', DETACHED='1'),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                    start_new_session=True)
                try:
                    descendant = self.wait_ready(process, 'ready')
                    if mode == 'cancel':
                        process.send_signal(signal.SIGTERM)
                    _, stderr = process.communicate(timeout=5)
                    self.assertEqual(process.returncode, 143 if mode == 'cancel' else 0, stderr)
                    self.assertNotIn('cleanup started before descendant reaping', stderr)
                    with self.assertRaises(ProcessLookupError):
                        os.kill(descendant, 0)
                    with (self.tests / '.state/postgres-test.lock').open('w') as lock:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    if process.poll() is None:
                        process.send_signal(signal.SIGTERM)
                        process.communicate(timeout=5)

    def test_repeated_group_signals_do_not_interrupt_cleanup(self):
        process = subprocess.Popen(
            self.command, env=dict(self.environment, BLOCK_CLEANUP='1'),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            cleanup_pid = self.wait_ready(process, 'cleanup-ready')
            for number in (signal.SIGINT, signal.SIGINT, signal.SIGTERM):
                os.killpg(process.pid, number)
                time.sleep(0.03)
            self.assertIsNone(process.poll())
            with (self.tests / '.state/postgres-test.lock').open('w') as lock:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            (self.root / 'cleanup-release').touch()
            _, stderr = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, stderr)
            self.assertEqual(self.events()[-1], 'cleanup-finished')
            with self.assertRaises(ProcessLookupError):
                os.kill(cleanup_pid, 0)
        finally:
            (self.root / 'cleanup-release').touch()
            if process.poll() is None:
                process.communicate(timeout=5)

    def test_live_command_is_not_subject_to_shutdown_deadline(self):
        result = subprocess.run(
            [sys.executable, str(self.tests / 'run_owned.py'), sys.executable, '-c',
             'import time; time.sleep(1.4); raise SystemExit(9)'],
            capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 9, result.stderr)


if __name__ == '__main__':
    unittest.main()
