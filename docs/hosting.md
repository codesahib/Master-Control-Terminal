# Combined hosting on a laptop

The personal website remains an independent GitHub Pages project. This repository includes it as the `personal-website` submodule and builds both React frontends into an Nginx gateway. The hosted Compose configuration uses Cloudflare Tunnel and Access on their free plans. Your existing development Compose configuration remains available separately.

## 1. Prepare the hosting laptop

Install Git and Docker with Compose, then clone the repository recursively, or initialize the submodule in an existing checkout.

```powershell
git clone --recurse-submodules https://github.com/codesahib/Master-Control-Terminal.git
cd Master-Control-Terminal
# Existing checkout: git pull, then git submodule update --init --recursive
```

### Environment variables

Create `.env` in the repository root from [`.env.hosted.example`](../.env.hosted.example). If `.env` already exists, add the required values to that file.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.hosted.example .env }
notepad .env
```

The template includes every setting needed for the hosted deployment:

| Variable | Required | Value / where to find it |
| --- | --- | --- |
| `DATABASE_URL` | If the pooler is blank | PostgreSQL connection URI from Supabase **Connect → Direct connection**. |
| `DATABASE_POOLER_URL` | If the direct URL is blank | URI from Supabase **Connect → Session pooler** (port 5432). Recommended for an IPv4-only home network. Takes precedence when both URLs are set. |
| `CF_ACCESS_TEAM_DOMAIN` | Yes | The Zero Trust team domain, including `https://`, e.g. `https://YOUR-TEAM.cloudflareaccess.com`. |
| `CF_ACCESS_AUDIENCE` | Yes | The Application Audience (AUD) tag of the terminal Access application (see step 2). |
| `CF_ACCESS_EMAIL` | Yes | Your own email address, matching the sole allowed email in Cloudflare Access. |
| `HOSTED_PORT` | Optional | Defaults to `8080`. If changed, use the same port in your tunnel origin URL. |

The website revision is managed automatically by the synchronization script. `API_TOKEN`, `CORS_ORIGINS`, `ALLOWED_HOSTS`, `API_PORT`, `WEB_PORT`, and `DB_PORT` are needed only for the separate development configuration or already configured internally by hosted Compose. The hosted deployment also sets `CF_ACCESS_REQUIRED=1` internally, so there is no authentication switch to set in `.env`. No Supabase anon key, service-role key, Cloudflare API token, or tunnel credential is required by the application. The existing Cloudflare connector manages its own credentials.

### Obtain the database connection URL

1. Sign in to the [Supabase dashboard](https://supabase.com/dashboard) and open the existing project containing your terminal data. To start with an empty database, create a new project on the free plan instead.
2. Click **Connect** at the top of the project dashboard. Select **Session pooler** and copy the full PostgreSQL connection URI (port 5432).
3. Replace the password placeholder with your project's database password. If the password contains reserved URL characters, percent-encode those characters (for example, `@` becomes `%40`, `#` becomes `%23`). Add `?sslmode=require` if the copied URI has no query string, or append `&sslmode=require` if it already has other query parameters and no SSL mode.
4. Paste that complete URI into `DATABASE_POOLER_URL` in `.env`. You can leave `DATABASE_URL` blank, or use the direct connection URI from the same Connect dialog if the network supports direct connectivity.

The following example shows the format only. Copy the actual username, project reference and pooler hostname from Supabase instead of using these illustrative placeholders.

```dotenv
DATABASE_URL=
DATABASE_POOLER_URL=postgresql://postgres.PROJECT_REF:ENCODED_PASSWORD@POOLER_HOST:5432/postgres?sslmode=require
CF_ACCESS_TEAM_DOMAIN=https://YOUR-TEAM.cloudflareaccess.com
CF_ACCESS_AUDIENCE=YOUR-APPLICATION-AUD-TAG
CF_ACCESS_EMAIL=YOUR-EMAIL-ADDRESS
HOSTED_PORT=8080
```

If the current terminal installation already connects to Supabase, you can also securely copy the database connection values from its existing `.env` to the hosting laptop. Using the same database preserves your existing portfolio and transactions. Avoid resetting a forgotten database password unless necessary, because a reset requires updating every existing connection.

Keep the actual `.env` private. It is excluded from Git and the frontend Docker build. Only the example files are committed. See [Supabase's connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres) for direct and session pooler options.

## 2. Create the Cloudflare Access application

In your Cloudflare Zero Trust dashboard, create **one** self-hosted Access application with both application paths on `codesahib.com`:

- `/master-control-terminal` (exact root)
- `/master-control-terminal/*` (all descendants, including API and assets)

Use an Allow policy containing only your actual email address. Enable one-time PIN authentication or your preferred identity provider. Copy the application AUD tag from its settings and your team domain from Zero Trust settings. The root website and blog remain public. `/login` redirects to the protected application URL, which triggers the Cloudflare login page.

In the Access application's **Additional settings**, copy its **Application Audience (AUD) Tag**. In Zero Trust settings, find your team domain. Enter the values in the `.env` created in step 1:

```dotenv
HOSTED_PORT=8080
CF_ACCESS_TEAM_DOMAIN=https://YOUR-TEAM.cloudflareaccess.com
CF_ACCESS_AUDIENCE=YOUR-APPLICATION-AUD-TAG
CF_ACCESS_EMAIL=YOUR-EMAIL-ADDRESS
```

The API verifies Cloudflare's JWT signature, audience, issuer, expiry and email. Nginx checks authentication before serving terminal files, and the API also verifies authentication on its own endpoints. The browser bundle contains no API token. Direct requests to the origin without a valid assertion fail closed.

## 3. Start the combined deployment

First validate the Compose configuration without printing credentials:

```powershell
docker compose -f docker-compose.hosted.yml config --quiet
```

Then check the database migration status from a one-off API container:

```powershell
docker compose -f docker-compose.hosted.yml run --rm --build api alembic current
docker compose -f docker-compose.hosted.yml run --rm api alembic heads
```

If the database is brand new, or it is behind the repository's migration head, apply the migrations before starting the server. Back up an existing database first. A new database starts empty; if you intend to preserve existing financial data, use your existing project's connection string or restore a backup.

```powershell
docker compose -f docker-compose.hosted.yml run --rm api alembic upgrade head
```

Start the deployment:

```powershell
docker compose -f docker-compose.hosted.yml up -d --build
docker compose -f docker-compose.hosted.yml ps
```

With the host-based `cloudflared` connector, the only published port is `127.0.0.1:8080`. Before changing DNS, visit `http://127.0.0.1:8080/` and `/projects` to verify the public website. Requests to `/master-control-terminal/` and its API should return 401 locally without a signed Access assertion. The actual login page appears through Cloudflare.

## 4. Point the existing tunnel at the gateway

Record the existing GitHub Pages DNS records first. In your existing named tunnel, configure the published application route `codesahib.com` to `http://localhost:8080` (use `http://127.0.0.1:8080` if IPv6 localhost causes a connection error). Replace the GitHub Pages DNS record with the tunnel's proxied DNS record as prompted by Cloudflare. Configure `www` separately as appropriate, preferably a redirect to `codesahib.com`. Do not publish the backend separately or enable a tunnel-wide Access JWT requirement that would also block the public site.

If cloudflared runs in Docker, put its container on the hosted Compose network and target `http://gateway:8080` instead of the connector container's localhost. Keep the gateway's host binding loopback-only.

Create a Cloudflare Cache Rule to bypass cache for `/master-control-terminal` and all its descendants. From a private browser window, verify the public homepage and a blog deep link, then open `/login`. Sign in, verify a portfolio read, refresh the terminal page, and sign out using **More → Sign out**. In a fresh unauthenticated window verify that the terminal, an asset URL, and `/master-control-terminal/api/platforms` require login. Do not expose private data through a separate public hostname.

Cloudflare configuration references: [Access application paths](https://developers.cloudflare.com/cloudflare-one/access-controls/policies/app-paths/), [JWT validation](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/), [tunnel routing](https://developers.cloudflare.com/tunnel/concepts/routing/).

## 5. Synchronize the personal website

Continue making changes in the original `gursahibsingh` repository, commit and push to `master`, then run on the hosting laptop:

```powershell
powershell -NoProfile -File scripts/update-website.ps1
```

On an Ubuntu or other Linux hosting laptop, run `bash scripts/update-website.sh` instead.

The script fetches `origin/master`, checks out the latest website revision, and builds and replaces the running gateway only when the deployed website revision differs. A failed build leaves the previous gateway running and is retried on the next scheduled run. The script leaves the checked-out deployment submodule at the latest revision without committing or pushing changes to either project. The parent repository pins a reproducible initial website version; a newer deployment revision may appear as a modified submodule in Git status.

For automatic updates, run the following in PowerShell from the terminal repo on the hosting laptop while signed in as the user running Docker Desktop. It registers a Windows Task Scheduler job every 15 minutes (with overlapping runs disabled).

```powershell
$scriptPath = (Resolve-Path scripts/update-website.ps1).Path
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$scriptPath`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 15)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'MasterTerminalWebsiteSync' -Action $action -Trigger $trigger -Settings $settings -Description 'Fetch and rebuild the personal website' -User $env:USERNAME
```

The hosting laptop must be awake with Docker running and able to reach GitHub. Website edits are reflected after the next successful scheduled run. GitHub Pages deployment continues to be managed in the original website repository.

On Ubuntu, run `crontab -e` as the hosting user and add the following line (replace `/home/gursahib/Master-Control-Terminal` with the actual checkout path). The user must be able to run Docker without an interactive password.

```cron
*/15 * * * * /usr/bin/bash /home/gursahib/Master-Control-Terminal/scripts/update-website.sh >> "$HOME/master-terminal-website-sync.log" 2>&1
```

## 6. Switch back to website-only hosting

Restore the saved GitHub Pages DNS records and ensure the custom domain is configured in the original website repository. Check that GitHub Pages HTTPS works and disable the tunnel's published route for this hostname. The Cloudflare Access application can be disabled or removed when the terminal is no longer hosted.

Stop the website synchronization job and hosted stack:

```powershell
Disable-ScheduledTask -TaskName 'MasterTerminalWebsiteSync'
docker compose -f docker-compose.hosted.yml down
```

The personal site can be served directly by GitHub Pages again. No code migration is required.

On Ubuntu, remove the website synchronization line from `crontab -e` instead of disabling the Windows scheduled task.
