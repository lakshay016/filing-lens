# filing-lens

A new project.

## Container

The read-only MCP server (`fl mcp serve`, [brief R3a](docs/briefs/R3a-mcp.md)) has a Docker
image. It holds the runtime dependencies and the source only: no `.env`, no `data/`, no
tests, no `eval/`, no development packages. The build context is an allowlist
(`.dockerignore`), the base image and `uv` are pinned by digest, and the container runs as
the non-root user `filinglens` (uid 10001). The image is built locally and in CI; it is not
published (see `docs/reviews/R3a-container-publishing.md`).

```bash
docker build -t filinglens-mcp .
scripts/check_image.sh filinglens-mcp          # non-root; no .env, data/, tests or dev packages
```

The server reads the local database and refuses any other host on purpose (the hosted
database is never served), so the container shares the host's network and reaches the
Docker Postgres on `localhost:5433`. Do not replace `localhost` with `host.docker.internal`
or an address: the server will refuse it. `--network host` works natively on Linux; on
Docker Desktop for Mac or Windows it needs host networking enabled in Docker Desktop's
settings (a local smoke run of this image succeeded that way).

```bash
docker compose up -d                                   # local Postgres on 127.0.0.1:5433
docker run --rm -i --network host \
  -e FL_DATABASE_URL=postgresql://filinglens:filinglens@localhost:5433/filinglens \
  filinglens-mcp                                       # MCP over stdio, universe t1_rag
```

An MCP client starts that same command as its server (for example `docker` with the
arguments above). Extra arguments go to `fl mcp serve`: `--universe NAME`,
`--transport http --port 8766` (listens on 127.0.0.1 only, which with host networking is
the host's loopback). To run another command, override the entrypoint:
`docker run --rm --entrypoint fl filinglens-mcp version`.

### Smoke test

`scripts/mcp_smoke.py` starts a server command, lists the tools (exactly `search_filings`,
`get_passage`, `compare_sections`, `get_paragraph_history`), calls each once, checks that
every passage carries a complete citation with an SEC URL, that a missing year is reported
as ineligible and that bad input is a tool error. It runs against a fictional company that
`scripts/mcp_smoke_seed.py` writes into an **empty** throwaway database (the seed refuses a
database that already holds filings or companies, and any non-local host). Never seed the
`filinglens` database that holds real data.

```bash
docker exec filinglens-db-1 psql -U filinglens -d postgres -c "CREATE DATABASE filinglens_smoke"
export FL_DATABASE_URL=postgresql://filinglens:filinglens@localhost:5433/filinglens_smoke
uv run alembic upgrade head
uv run python scripts/mcp_smoke_seed.py
uv run python scripts/mcp_smoke.py -- \
  docker run --rm -i --network host -e FL_DATABASE_URL filinglens-mcp --universe smoke
uv run python scripts/mcp_smoke.py --mode default-universe -- \
  docker run --rm -i --network host -e FL_DATABASE_URL filinglens-mcp   # t1_rag refuses WDGT
docker exec filinglens-db-1 psql -U filinglens -d postgres -c "DROP DATABASE filinglens_smoke WITH (FORCE)"
```

Without Docker, run the first check with `-- uv run fl mcp serve --universe smoke`. The
`Container` workflow (`.github/workflows/container.yml`) does the same on pull requests that
touch the image or the server, against a pgvector service container on port 5433.
