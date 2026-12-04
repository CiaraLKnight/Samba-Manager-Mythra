# Mythra Storage Manager Architecture

## Project status

Mythra Storage Manager is a Mythra-specific adaptation of the upstream Samba Manager project. The first milestone is a read-only dashboard. It is not yet ready for installation on the production Mythra VM.

Do not run the upstream installation scripts on Mythra. The upstream application assumes it can manage Linux accounts, filesystem ownership, share directories, Samba configuration, and service state directly. Those assumptions are not appropriate for this home-lab architecture.

## System responsibilities

### Mythra: identity and SMB access

Mythra is the network-facing Samba gateway. It is responsible for:
- Linux user identities used by SMB authentication.
- Samba password database and account enable/disable state.
- Samba share definitions and SMB access policy.
- Read-only visibility into SMB service health and active sessions.
- The Mythra Storage Manager web application.

New human accounts should use a non-interactive shell and should not automatically receive administrative privileges.

### Hexfire: storage authority

Hexfire owns the physical disks, ZFS datasets, NFS exports, and filesystem ownership. It is responsible for:
- Creating and retiring private user directories.
- Assigning numeric UID/GID ownership on storage.
- Applying filesystem permissions and ACL policy.
- Reporting storage capacity and NFS export health.

Mythra must not recursively change ownership or permissions on NFS-backed storage. NFS exports use root squashing, so Mythra's root account is not a storage-administration identity.

## Identity and storage model

NFS AUTH_SYS permissions are evaluated using numeric user and group IDs. The username displayed by Mythra is not sufficient on its own: the numeric UID/GID presented by Mythra must match the ownership assigned by Hexfire.

The intended new-user workflow is:
1. Validate a new username and allocate a unique UID and private primary GID on Mythra.
2. Create the Linux account with a non-interactive shell and no local home-directory creation.
3. Assign only the requested access groups; household membership is the default for household users.
4. Send a narrowly scoped provisioning request to a future Hexfire helper.
5. Have Hexfire create the private directory and apply numeric ownership and permissions locally.
6. Create and enable the Samba account on Mythra.
7. Add a private SMB share and verify the configuration before activation.

Disabling a Samba account must not delete a Linux account or storage data. Deleting an account, archiving data, and deleting data must be separate, explicitly confirmed operations.

## Privileged-operation boundary

The web application must run as an unprivileged service account.

It must not receive unrestricted sudo access or a generic command-execution interface. Future privileged operations should be exposed through small, root-owned helpers with:
- Fixed executable paths and fixed operation names.
- Strict input validation and allowlisted directories.
- No arbitrary shell, command strings, or user-supplied filesystem paths.
- Bounded execution time and useful audit records.
- Explicit backup, validation, and rollback behavior where applicable.

The future Hexfire helper must be restricted to the user-storage subtree. It must not accept arbitrary paths or become a general remote root shell.

## Dashboard first milestone

The initial dashboard is read-only. It collects:
- Mythra hostname and uptime.
- Samba daemon service state.
- Configured share names and paths from known Samba configuration files.
- Active SMB session count, when the unprivileged service can read it.
- NFS mount type, source, and capacity for the seven known Mythra mountpoints:
  - Parent exports: users, shared, public, and family.
  - Nested exports: Cici's private directory, David's private directory, and shared photos.
- A clear placeholder until application audit logging is implemented.

NFS capacity is reported per export and must not be summed across parent and nested exports. Different exports may expose the same underlying storage or quota scope.

All system commands use argument arrays, fixed arguments, and a short timeout. The collector does not call sudo or perform writes. Missing permissions, unsupported command output, and collection failures must be represented as unknown or unavailable—not as healthy status or zero usage.

## Dashboard application isolation

The active Flask application factory registers only these application routes:
- `GET /`: authenticated system and storage dashboard.
- `GET /shares`: authenticated, read-only Samba share inventory.
- `GET/POST /login`: dashboard login.
- `POST /logout`: dashboard logout.
- Flask's static-file route for application assets.

The inherited Samba Manager administration and account-registration blueprints are
not imported or registered by the active application. The old route and utility
modules remain in the repository for later refactoring, but are not part of the
runtime route map. The dashboard must not gain sudo access.

Dashboard login records are read from
`/var/lib/mythra-storage-manager/users.json`. The web process can read this
file but does not manage accounts. The root-run
`scripts/create_dashboard_user.py` utility provisions password hashes; there
is no public registration endpoint.

The application requires a dashboard signing key at startup. In production,
systemd supplies this key through `LoadCredential=` from the root-only
`/etc/mythra-storage-manager/flask-secret` file. The application reads it
from the system-provided `CREDENTIALS_DIRECTORY`; the key is not placed in
the service environment. Local development may use
`MYTHRA_STORAGE_MANAGER_SECRET_KEY` as an environment-variable fallback.
HTML responses are marked no-store, logout uses a CSRF-protected POST, and the
inherited Samba Manager service worker is unregistered and its old cache
removed by the page shell.

Rate-limit counters use the local Redis service at
`redis://127.0.0.1:6379/0` by default. The deployment must not use the
in-memory backend or silently fall back to it: Redis errors are not swallowed,
and in-memory fallback is disabled. The sliding-window-counter strategy is
used for the application defaults and the tighter login limit. Redis is bound
to Mythra loopback only. Gunicorn must run only after Redis is available.

The development runner binds to loopback by default. Production WSGI uses
Gunicorn through the top-level `wsgi.py` entry point. The proposed systemd
unit binds Gunicorn to `127.0.0.1:8080`, requires the local Redis service,
and uses a dedicated unprivileged `mythra-dashboard` identity. Its filesystem
sandbox is read-only, hides home directories, uses private temporary/device
namespaces, drops all Linux capabilities, and restricts address families to
Unix and IP sockets. Gunicorn's optional local control socket is disabled
because operational control is provided by systemd signals and logs, and the
service has no writable home directory. The service is not exposed to the LAN directly. Version 1.0 uses a Caddy
reverse proxy bound only to Mythra's LAN IPv4 address `10.0.0.251:443`,
with Caddy's internal CA and a reverse proxy to Gunicorn on loopback.
Flask trusts exactly one local proxy hop for the client IP and HTTPS scheme,
but does not trust forwarded host values or longer proxy chains. Automatic
HTTP redirects are disabled, so Caddy does not need a port-80 listener.
Clients must trust Caddy's public root certificate. The Caddy root
private key remains on Mythra. Remote access and VPN integration are deferred
to Version 2.0.

## Development rules

- Keep Mythra-specific work on the `mythra-integration` branch.
- Preserve the upstream remote and keep upstream changes separate from local adaptations.
- Do not test against production Samba configuration until a dedicated safe test environment and rollback plan exist.
- Add tests for parsing, error handling, and privilege boundaries alongside new functionality.
- Do not commit real passwords, secret keys, private keys, or host-specific secrets.
