# UIMS Deployment

This guide prepares UIMS for deployment but does not deploy or modify DNS,
production databases, payment credentials, or live infrastructure.

## Recommended Architecture

Use a managed PostgreSQL service and a Python application platform with HTTPS,
persistent application releases, and environment secret storage.

- **Render**: Practical managed option. Use a Web Service and a Render
  PostgreSQL database. Configure `PYTHONPATH`, a build command, and the
  `Procfile` or Gunicorn command. Static files can be served by WhiteNoise.
- **Railway**: Suitable alternative. Add PostgreSQL and configure environment
  variables and the Gunicorn start command.
- **VPS**: Best control and potentially lowest cost at moderate scale. Run
  PostgreSQL and Gunicorn locally or with managed PostgreSQL, place Nginx in
  front of Gunicorn, and terminate TLS in Nginx or a load balancer.

For this project, the recommended small-production architecture is a
Render/Railway application plus managed PostgreSQL. Use a VPS when persistent
file storage, custom network controls, or lower monthly bandwidth costs are
required.

## Build and Start

Install dependencies:

```powershell
python -m pip install -r requirements.txt
python manage.py collectstatic --noinput
```

Start with Gunicorn:

```powershell
gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3 --timeout 120
```

Procfile-compatible platforms can use:

```text
web: gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 3 --timeout 120
```

Worker count should be adjusted after load testing; 2-3 workers is a suitable
starting point for a small VPS or managed application instance.

## Required Production Environment

Use `.env.example` as a placeholder-only template. Never commit real values.

```text
DJANGO_SETTINGS_MODULE=config.settings_production
DJANGO_DEBUG=false
DJANGO_SECRET_KEY=<64-character-or-longer-random-secret>
DJANGO_ALLOWED_HOSTS=<comma-separated-domain-names>
DJANGO_CSRF_TRUSTED_ORIGINS=https://<domain>
UIMS_DB_NAME=<database-name>
UIMS_DB_USER=<database-user>
UIMS_DB_PASSWORD=<database-password>
UIMS_DB_HOST=<database-host>
UIMS_DB_PORT=5432
UIMS_DB_SSLMODE=require
```

The production settings module rejects `DEBUG=true` and missing secrets/hosts.

## Static and Media Files

Run `collectstatic` during every application release. WhiteNoise serves
collected static files on Render/Railway.

Media storage currently uses local filesystem storage in `media/`. Managed
platform filesystems are not persistent unless the platform provides a mounted
volume or object storage integration. The application has no model-level file
uploads in the reviewed state, but a persistent object store should be prepared
before uploads are enabled.

## Database

Create a new production database and dedicated least-privilege application
role. Do not copy development records automatically.

Before the first migration:

1. Back up the live development database.
2. Restore-test the backup on an isolated PostgreSQL instance.
3. Review `python manage.py migrate --plan`.
4. Obtain database-owner approval.
5. Apply migrations in a maintenance window.

Do not run `migrate` against an existing live database until approved.

## HTTPS and Security

Terminate HTTPS before Django or configure a trusted reverse proxy.

- Set `DJANGO_TRUST_PROXY_SSL=true` only when the platform/load balancer is
  trusted and forwards `X-Forwarded-Proto`.
- Set `DJANGO_SECURE_SSL_REDIRECT=true`.
- Set secure session and CSRF cookies.
- Start with `DJANGO_SECURE_HSTS_SECONDS=0`.
- Enable HSTS only after confirming the domain and all subdomains support HTTPS.
- Configure CSRF trusted origins using full HTTPS origins.

## Health and Release Checks

Public health endpoint:

```text
GET /health/
```

It returns JSON and does not expose database or secret state.

Run before release:

```powershell
python manage.py check --deploy
python manage.py makemigrations --check --dry-run
python manage.py test --keepdb
```

## Administrator Setup

After migrations and before exposing the application publicly:

```powershell
python manage.py createsuperuser
```

Confirm the account has only the required role and staff privileges.

## Payment and Email

Keep `DARAJA_SIMULATION_MODE=false` until live credentials are approved.
Keep `DARAJA_ENVIRONMENT=sandbox` until production activation is explicitly
approved. Configure SMTP credentials only through environment variables.

## Deployment Blocker

Deployment is not complete until real domains, secrets, PostgreSQL, HTTPS,
SMTP, media persistence, and the production deployment platform are configured.
