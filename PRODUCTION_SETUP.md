# UIMS Production Setup

## 1. Provision PostgreSQL

- Create a production database.
- Create a dedicated database role with application and migration privileges.
- Enforce TLS with `UIMS_DB_SSLMODE=require`.
- Restrict network access to the application host.
- Configure automated managed backups and a restoration alert.

Do not copy live development accounts or payment records into production.

## 2. Configure Secrets

Generate a Django secret with a cryptographically secure generator, not the
shell default:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

Store the result in the hosting platform's secret manager.

Required variables are documented in `.env.example`.

## 3. Configure Email

Set:

- `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`
- `EMAIL_HOST`
- `EMAIL_PORT`
- `EMAIL_HOST_USER`
- `EMAIL_HOST_PASSWORD`
- `EMAIL_USE_TLS` or `EMAIL_USE_SSL`
- `DEFAULT_FROM_EMAIL`

Test password-reset OTP delivery using a controlled test account before
announcing the service. Never paste credentials into chat or source control.

## 4. Configure Static Files

Set the production settings module and collect static files:

```text
DJANGO_SETTINGS_MODULE=config.settings_production
```

```powershell
python manage.py collectstatic --noinput
```

## 5. Configure M-Pesa

Sandbox defaults must remain sandbox until approval.

Configure:

- `DARAJA_ENVIRONMENT`
- `DARAJA_CONSUMER_KEY`
- `DARAJA_CONSUMER_SECRET`
- `DARAJA_PASSKEY`
- `DARAJA_BUSINESS_SHORTCODE`
- `DARAJA_CALLBACK_URL`
- `DARAJA_TIMEOUT_SECONDS`
- `DARAJA_SIMULATION_MODE=false`

Only a verified callback with `ResultCode=0` and a matching initiated amount
creates a settled student ledger payment.

## 6. Run and Verify

```powershell
python manage.py check --deploy
python manage.py makemigrations --check --dry-run
python manage.py migrate --plan
python manage.py test --keepdb
```

`migrate --plan` is read-only. Applying migrations requires explicit approval.

## 7. Custom Domain and TLS

Configure the domain at the hosting platform, provision HTTPS automatically
if available, set `DJANGO_ALLOWED_HOSTS`, and set
`DJANGO_CSRF_TRUSTED_ORIGINS=https://<domain>`.

## 8. Release

1. Deploy application code.
2. Collect static files.
3. Complete approved migrations.
4. Start Gunicorn.
5. Verify `/health/`.
6. Verify login and password reset in HTTPS.
7. Verify role dashboards.
8. Verify callback and email endpoints without activating live payments.
