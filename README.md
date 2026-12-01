# Redline Cloud Storage

Solo Advanced Web Programming / Cloud project — Ganbayar Khuslen (202339448).

A monolithic Python web application for private file storage, packaged as a Docker image. The app supports account registration, authentication, file upload/download/deletion, per-user isolation, a 250 MiB quota, a 50 MiB per-file limit, storage metrics, and a health endpoint. NGINX forwards requests to one or more identical app containers. SQLite and uploaded files live in a named Docker volume, shared by app replicas on the same Docker host.

## Start on Windows

1. Install/open Docker Desktop and ensure Linux containers are running.
2. Extract the ZIP, open the `redline-cloud` folder in VS Code, and open its PowerShell terminal.
3. Run `powershell -ExecutionPolicy Bypass -File .\setup.ps1` (this policy bypass is for that PowerShell process only). The script generates a random session secret in `.env` if missing, then builds and starts the containers.
4. Run `docker compose ps` to check container status. Open <http://localhost:8080> and select **Create account**. There is no predefined account.
5. To stop without deleting data: `docker compose down`. To start again: `docker compose up -d`.

If 8080 is occupied, change `127.0.0.1:8080:80` in `compose.yaml` to `127.0.0.1:8081:80` and use port 8081 instead. Use `docker compose logs --tail=80` for errors. Do not use `docker compose down -v` unless you intentionally want to erase the database and all uploads.

## Architecture

```mermaid
flowchart TD
    U[Browser on localhost:8080] --> N[NGINX reverse proxy]
    subgraph Docker network
      N --> A[Redline app 1]
      N -. scaling demo .-> B[Redline app 2]
      A --> V[(Named volume: SQLite + files)]
      B --> V
    end
```

- Compute: app containers execute FastAPI and Uvicorn.
- Network: Docker Compose's default bridge network, service discovery through Docker DNS; only the proxy is published to the host, bound to localhost.
- Storage: `redline_storage` named volume. Files are saved under `/data/files` and metadata/accounts in `/data/redline.sqlite3`.
- Deployment: Dockerfile builds the application image; Compose declares the services, shared volume, health check and restart policy.
- Security: salted PBKDF2 password hashes, signed session cookies, CSRF checks for forms, parameterized SQL, per-user authorization, random storage filenames and quotas. `.env` is ignored by Git. Cookies are HTTP-only; HTTPS-only mode is available via `REDLINE_HTTPS=1` when a real HTTPS proxy is configured. The local demo uses HTTP.

## Live demo (PowerShell)

1. **Functionality:** Create Alice and Bob accounts using two browser sessions (normal and incognito). Upload a harmless text file under Alice, download it and compare content, and verify Bob cannot see it. Delete an extra file. Leave at least one file uploaded for the next steps.
2. **Infrastructure:** `docker compose ps`; `docker network ls`; `docker volume ls`. Show Docker Desktop's Containers and Volumes views. Check health: `Invoke-RestMethod http://localhost:8080/health`.
3. **Persistence / container recreation:** `docker compose down` then `docker compose up -d`. Once healthy, sign in and verify the file remains. `down` without `-v` preserves the named volume.
4. **Scale out:** `docker compose up -d --scale app=2`. Check `docker compose ps`. After both app containers are healthy and DNS has refreshed, run `1..12 | ForEach-Object { (Invoke-RestMethod http://localhost:8080/health).instance }`. Look for two different instance IDs. Refresh the dashboard and check the same account and uploaded files remain available through both replicas.
5. **Failure simulation:** `$victim = docker compose ps -q app | Select-Object -First 1` then `docker stop $victim`. After Docker DNS refreshes (allow several seconds), repeat the health request and verify the surviving replica serves the same data. Brief errors during failover are possible. Restore with `docker compose up -d --scale app=2`; verify both containers are healthy again.
6. **Return to one replica:** `docker compose up -d --scale app=1`.
7. **Monitoring:** `docker stats --no-stream` shows resource usage; `docker compose logs --tail=30 app` shows app requests and logs.

## Assessment talking points

- Extra solo effort: password-protected individual accounts, quota and storage dashboard, health check, replication and failover scenario.
- Cloud concepts: containerization, Docker networking, persistent volumes, service discovery, load balancing and horizontal scaling on one host.
- Reliability: data survives recreation of the application container. A surviving application replica can serve the same local volume; the proxy and Docker host remain single points of failure.
- Limitations: SQLite and the volume are shared only within one Docker host, so this is not a distributed multi-host storage system. SQLite has a single writer; throughput is limited under heavy writes. NGINX, Docker host and disk are not redundant. There are no backups, production TLS, malware scanning or public-service protections such as rate limiting. Not intended for public Internet exposure or sensitive/important files. A crash during upload/delete can leave an orphan file; no automatic orphan cleanup is implemented.
- Do not claim measured performance improvements or working failover until you have verified the Docker demo locally.

## Local application tests (optional)

With Python installed, from the project folder:

```powershell
python -m pip install -r requirements.txt pytest httpx
python -m pytest -q
```

The test suite covers login/registration, uploads/downloads/deletion, access isolation, CSRF rejection, storage limits, persistence across app restarts and concurrent uploads from separate accounts. It does not run Docker or NGINX.

## GitHub

The original registration lists `https://github.com/Khuslen1219/Gachon`. The guidance says no GitHub updates after Nov 18, 2026 at 23:55. Obtain instructor permission for late updates and the solo change before publishing changes to the registered repository. If permitted, copy the project files into the existing repository, commit them normally, and push; do not overwrite existing history or commit `.env` or `data/`.
