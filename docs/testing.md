# Testing dbkit

Run these commands from the **dbkit package root** with the current `terrane` on `PATH`. The Python suites use the standard library.

## Without a database server

```sh
export TERRANE="$(command -v terrane)"
terrane test .
python tests/test_database.py -v
python tests/test_runner.py -v
```

The database suite exercises SQLite; the runner-lifecycle suite checks cleanup without starting Docker. To try SQLite in a service, see the [HTTP example](../examples/http/README.md): each request opens its own connection and reads the seeded note from the same file.

## Live PostgreSQL and MySQL

On Linux with Docker Engine and Compose, the managed runner runs the local checks and starts disposable servers for PostgreSQL and MySQL (MariaDB). **It resets the selected stacks’ dedicated data directories before running.** Never point the direct server suites at a database you need to keep.

```sh
export TERRANE="$(command -v terrane)"
tests/run_tests.sh -v
```

The runner stops its stacks but retains their files for inspection. It reaps owned processes before releasing its lock; cleanup escalates from TERM to KILL after a one-second grace period without imposing a timeout on normal test work. Repeated terminal signals do not interrupt exit cleanup. See the [PostgreSQL](src/records/drivers/postgresql.yaml) and [MySQL](src/records/drivers/mysql.yaml) references for backend-specific commands and storage details.

### Oracle MySQL release gate

Run the Oracle MySQL gate when changing the MySQL driver and before releasing dbkit. It runs the same `tests/test_mysql.py` scenarios as `--mysql-only` (MariaDB), but against the Oracle MySQL 9.x line (`mysql:9`). It is not part of the default run.

```sh
tests/run_tests.sh --oracle-mysql-only --terrane "$(command -v terrane)" -v
```

The gate uses a separate Compose project and resets only `tests/.state/oracle-mysql`, retaining its files after shutdown for inspection. It shares the managed runner lock and discovers a loopback port at startup. Record the exact server version used for each release gate: `docker run --rm --entrypoint mysqld mysql:9 --version`.

The first 9.x gate passed on MySQL Community Server **9.7.4**. Because `mysql:9` tracks the major line, that result identifies the tested release, not a patch pin.
