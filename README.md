# sina.bio

Personal website and scientific-index interface. The repository contains a static
frontend and a small read-only website backend. It does not run the scientific
indexing or agent pipeline.

## Runtime boundary

`db/resource-index.json` is the accepted public graph snapshot. The Docker build
combines it with the site's already-public posts, links, and quotes in a
site-specific SQLite database, stages public frontend assets, and packages both
with the website API. Local papers, extracted text, and index generation tools
are not part of the image.

## Public object contract

Every public item is an object. Scientific objects, published posts, curated
links, and quotes use the same two read-only operations:

```text
GET /api/search?q=<query>&kind=<optional-kind>&limit=<limit>&offset=<offset>
GET /api/search?kind=<kind>&limit=<limit>&offset=<offset>
GET /api/fetch?id=<object-id>&limit=<connection-limit>&offset=<connection-offset>
```

Search returns only `id`, `kind`, `title`, `description`, and `url` per result,
plus page-level `limit`, `offset`, and `total`. A kind without a query enumerates
that collection. Fetch returns the same object envelope with full `text`, a
safe public `metadata` projection, public `identifiers`, and paginated grounded
connections. The `url` is the preferred human or citation location and may be
an external source for a curated link or quote.

JSON is the default representation. Send `Accept: text/markdown` or add
`format=markdown` to either operation for compact Markdown with direct fetch and
pagination links. The supported kinds are `work`, `publication`, `person`,
`result`, `claim`, `software`, `source_document`, `post`, `link`, and `quote`.

`llms.txt` links directly to each Markdown collection. HTTP `Link` headers point
agents from responses to that description and, where available, to the
Markdown representation of the same indexed object. `sitemap.xml` contains the
internal human-readable URLs from the same database.

## Local development

Python 3.13 is required.

```sh
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
.venv/bin/python scripts/build-site-db.py
SITE_ROOT=. SITE_DATABASE=build/site-index.sqlite \
  .venv/bin/gunicorn --bind 127.0.0.1:8770 backend.app:app
```

Run tests with:

```sh
.venv/bin/python -m unittest discover -s tests -v
```

## Docker deployment

The container publishes only to the host loopback interface. Apache remains the
public TLS endpoint and reverse proxies `sina.bio` to that private port.
The complete agent-safe deployment and rollback procedure is in
[`deploy/README.md`](deploy/README.md).

```sh
git clone https://github.com/sbooeshaghi/sbooeshaghi.github.io.git
cd sbooeshaghi.github.io
docker compose build --pull
docker compose up --detach --no-build --wait --wait-timeout 60
curl --fail http://127.0.0.1:8780/healthz
```

Enable the required Apache modules once:

```sh
sudo a2enmod proxy proxy_http headers ssl
sudo systemctl reload apache2
```

Adapt `deploy/apache/sina.bio.conf.example` to the existing Certbot-managed TLS
virtual host, enable it, verify the configuration, and reload Apache:

```sh
sudo apache2ctl configtest
sudo systemctl reload apache2
```

To deploy an update:

```sh
git pull --ff-only
docker compose build --pull
docker compose up --detach --no-build --wait --wait-timeout 60
curl --fail http://127.0.0.1:8780/healthz
```

The accepted graph snapshot is deployed, not regenerated, on the web server.
