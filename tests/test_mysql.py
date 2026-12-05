"""Real MySQL-protocol scenarios against a dedicated MariaDB or Oracle MySQL database.

Requires DBKIT_MYSQL_DSN. Scenarios overwrite tables in the dbkit_mysql_*
namespace. Use run_tests.sh --mysql-only or --oracle-mysql-only for managed servers.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from select import select
import socket
from tempfile import TemporaryDirectory
from threading import Event
from urllib.parse import parse_qsl, urlencode, urlsplit
import unittest

from database_fixture import DatabaseFixture, ServerFixture


def relay_until_cancelled(listener, dsn, ready, stop):
    while not stop.is_set():
        if select([listener], [], [], 0.1)[0]:
            break
    else:
        return
    client, _ = listener.accept()
    with client:
        upstream_path = dict(parse_qsl(dsn.query, keep_blank_values=True)).get("socket")
        if upstream_path is None:
            server = socket.create_connection((dsn.hostname or "localhost", dsn.port or 3306),
                                              timeout=5)
        else:
            server = socket.socket(socket.AF_UNIX)
        with server:
            if upstream_path is not None:
                server.settimeout(5)
                server.connect(upstream_path)
            client.settimeout(5)
            sources = [client, server]
            while not stop.is_set():
                readable, _, _ = select(sources, [], [], 0.1)
                for source in readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    if source is client:
                        server.sendall(data)
                    elif ready.exists():
                        # Hold this reply and stop reading the server. Continue
                        # to watch for the client's disconnect to close upstream.
                        sources.remove(server)
                        ready.with_suffix(".paused").touch()
                    else:
                        client.sendall(data)


class MysqlIntegration(ServerFixture):
    dsn_variable = "DBKIT_MYSQL_DSN"

    def test_values_rebinding_and_empty_result_metadata(self):
        self.assertEqual(self.run_app("mysql-values"), ["mysql-values=true"])

    def test_native_column_types(self):
        self.assertEqual(self.run_app("mysql-native-types"), ["mysql-native-types=true"])

    def test_mysql_schema_columns_and_statement_cache(self):
        self.assertEqual(self.run_app("mysql-schema-cache"), ["mysql-schema-cache=true"])

    def test_native_and_local_errors_allow_transaction_reuse(self):
        self.assertEqual(self.run_app("mysql-errors"), ["mysql-errors=true"])

    def test_raw_and_implicit_transaction_state_and_buffering(self):
        self.assertEqual(self.run_app("mysql-transactions"), ["mysql-transactions=true"])

    def test_cancelled_query_retires_connection_and_rolls_back(self):
        self.assertEqual(self.run_app("mysql-cancel"), ["mysql-cancel=true"])

    def test_same_statement_busy_and_reuse(self):
        self.assertEqual(self.run_app("mysql-wrapper-busy"), ["mysql-wrapper-busy=true"])

    def assert_control_cancelled(self, mode):
        dsn = urlsplit(self.dsn)
        with TemporaryDirectory(prefix="dbkit-mysql-") as directory:
            relay_path = str(Path(directory) / "relay.sock")
            ready = Path(directory) / "ready"
            # Override transport without changing credentials, hostname, or
            # TLS settings. The relay forwards bytes without inspecting them.
            socket_option = urlencode({"socket": relay_path})
            query = f"{dsn.query}&{socket_option}" if dsn.query else socket_option
            relay_dsn = dsn._replace(query=query).geturl()
            stop = Event()
            with socket.socket(socket.AF_UNIX) as listener, ThreadPoolExecutor(1) as workers:
                listener.bind(relay_path)
                listener.listen(1)
                relay = workers.submit(relay_until_cancelled, listener, dsn, ready, stop)
                try:
                    result = DatabaseFixture.run_app(self, mode, self.dsn, relay_dsn, ready,
                                                     timeout=60)
                finally:
                    stop.set()
                    relay.result()
            self.assertEqual(result, [f"{mode}=true"])

    def test_cancelled_commit_preflight_retires_connection_and_rolls_back(self):
        self.assert_control_cancelled("mysql-control-cancel")

    def test_cancelled_raw_commit_retires_connection_after_commit(self):
        self.assert_control_cancelled("mysql-raw-control-cancel")


if __name__ == "__main__":
    unittest.main()
