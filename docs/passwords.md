# Passwords

**Never write the password into a file of your project,** and leave it out of `DATABASE_URL`. Such files often end up in Git, where others can read them. Use one of these instead.

## For one terminal window

These commands ask for the password, so it is not kept in your command history. Nothing readable is shown while you type.

macOS, Linux:

```
read -rs PGPASSWORD; export PGPASSWORD
```

Windows PowerShell:

```
$env:PGPASSWORD = [System.Net.NetworkCredential]::new("", (Read-Host "Password" -AsSecureString)).Password
```

## So that you do not have to type it each time

PostgreSQL can read a password file in your own user folder:

- macOS, Linux: `~/.pgpass`. Run `chmod 600 ~/.pgpass`, or PostgreSQL ignores the file.
- Windows: `%APPDATA%\postgresql\pgpass.conf`

It has one line for each database:

```
localhost:5432:app:user:your-password
```

Write the host the same way as in `DATABASE_URL`: `localhost` and `127.0.0.1` do not match each other.

## On a build server

Keep the password in the server's secret store and pass it as `PGPASSWORD`.
