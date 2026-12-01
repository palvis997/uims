# UIMS Backup and Recovery

## Development or Staging Database Backup

Run a PostgreSQL custom-format dump. `pg_dump` will request the password
interactively, so do not place it in the command line.

```powershell
New-Item -ItemType Directory -Force .\backups
pg_dump -U uims_user -h localhost -p 5432 -F c `
    -f .\backups\uims-before-deploy.dump uims_db
```

Restrict access to `backups/` with operating-system permissions and never add
dumps to source control. Rotate and test backups regularly.

Verify the archive:

```powershell
pg_restore --list .\backups\uims-before-deploy.dump
```

## Restore Test

Never restore over the live database.

Create an isolated disposable database only with explicit database-owner
approval, restore the dump, run Django checks, and verify representative
accounts and reports.

```powershell
pg_restore --clean --if-exists --no-owner `
    -d uims_restore_test `
    .\backups\uims-before-deploy.dump
```

The restore role must have permissions for the isolated database. The
`--no-owner` option avoids copying ownership to an unsuitable role.

## Migration Backup

Before any migration:

1. Record the migration plan.
2. Create a verified PostgreSQL dump.
3. Confirm an isolated restore succeeds.
4. Obtain database-owner approval.
5. Execute migrations in a maintenance window.
6. Verify application checks and focused smoke tests.

## Recovery Procedure

1. Stop application traffic or place the application in maintenance mode.
2. Preserve the failed database state as a forensic dump.
3. Restore the latest verified backup into an isolated recovery database.
4. Verify migration state and representative records.
5. Switch the application to the recovery database.
6. Run health, authentication, finance, and library smoke tests.
7. Investigate before restoring traffic.
8. Document the incident and restore result.

Do not use `DROP DATABASE`, `RESET DATABASE`, migration deletion, or migration
faking as recovery shortcuts.
