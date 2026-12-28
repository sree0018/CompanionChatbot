# Hosting Companion on AWS EC2 with Docker: a step-by-step guide

You'll go from "it runs on my laptop" to "it's live on the internet with HTTPS", and you'll learn *why*
each piece exists. Docker is the centre of the guide, so Part 0 explains it before you use it.
To learn how the **agent** itself works (ADK, tools, knowledge base, memory), read [docs/AGENTS.md](docs/AGENTS.md).

> AWS and Docker UIs change now and then. If a button is named slightly differently, look for the closest match.
> I wrote this without being able to run Docker on my own machine; the CI workflow in `.github/workflows/ci.yml`
> builds and starts the image on GitHub's servers, and your first local build (Part 8) is the real confirmation.
> If something fails, copy the error to me and we'll fix the guide.

**Contents:** 0 Concepts · 1 Before you start · 2 AWS account · 3 Launch EC2 · 4 Fixed IP · 5 Domain ·
6 Database access · 7 Docker on your Mac (hands-on) · 8 Set up the server · 9 Go live · 10 Experiments ·
11 Day-to-day · 12 Costs & shutdown · 13 Where next

---

## Part 0: Concepts

### 0.1 AWS vocabulary

| Term | What it really is |
|---|---|
| **EC2 instance** | One rented *virtual machine* in an Amazon data centre: a blank Linux computer you control. |
| **AMI** | The installer image the instance starts from. We pick *Ubuntu Server 24.04 LTS*. |
| **Instance type** | CPU + RAM size. `t3.small` = 2 vCPU, 2 GB. |
| **EBS volume** | The instance's hard disk. Deleted when you *terminate* the instance. |
| **Key pair** | Your login. AWS keeps the public half; you download the private `.pem`. No password exists; anyone holding the `.pem` can get in. |
| **Security group** | A firewall around the instance. Everything is blocked until you open a port: 22 (SSH, your IP only), 80, 443. |
| **Elastic IP** | A fixed public address. A normal public IP changes whenever you stop/start the instance. |
| **Region** | Which Amazon data-centre location. Choose one near your users (e.g. `ap-south-1` Mumbai). |
| **DNS / domain** | A name (`mychatbot.duckdns.org`) that points at an IP. HTTPS certificates are issued to names. |
| **SSH** | A secure remote terminal: how you type commands on the server from your Mac. |

### 0.2 The problem Docker solves

Your app needs: Python 3.12, specific package versions, NLTK language data, a non-root user, a web server,
a process manager… On a bare server you install all of it **by hand**, and the result is slightly different from
your laptop. ("It works on my machine.") The manual version of this guide
([docs/MANUAL_DEPLOYMENT.md](docs/MANUAL_DEPLOYMENT.md)) needs ~15 setup steps for exactly that reason.

**Docker packages the app together with everything it needs into one sealed bundle that runs identically anywhere
Docker is installed**: your Mac, an EC2 server, a colleague's laptop.

### 0.3 Core Docker ideas

| Concept | Explanation | In this project |
|---|---|---|
| **Container** | An *isolated process* that believes it has its own little computer (own filesystem, own network), but shares the host's operating-system kernel. Starts in about a second and costs little memory. | The running chatbot; the running Caddy proxy |
| **Container vs VM** | A VM (like your EC2 instance) runs a whole OS with its own kernel: heavy and slow to start. A container is just an isolated process. **Here you use both**: EC2 is the VM, and containers run *inside* it. | |
| **Image** | A read-only package: the app, Python, libraries, all frozen. Think *installer* or *class*. You **build** it once and can start many containers from it. | `companion` image (built from our Dockerfile) |
| **Container ↔ image** | Image = recipe result; container = a running instance of it (like a class vs an object). Containers are **disposable**: delete one and start a fresh one from the image. | |
| **Dockerfile** | The text recipe for building an image, one instruction per line. | `Dockerfile` |
| **Layers & cache** | Each Dockerfile line creates a *layer*. Unchanged lines are reused from cache, so rebuilds take seconds. Order matters: put rarely-changing things (installing packages) before often-changing things (your code). | Dockerfile copies `requirements.txt` *before* the code |
| **Registry** | A store for images. **Docker Hub** is the public one (`caddy:2` comes from there). Companies use private ones: AWS **ECR**, GitHub **GHCR**. | We pull Caddy from Docker Hub and build ours on the server |
| **Port publishing** | A container's ports are private. `-p 80:80` ("host:container") connects a *server* port to a container port. Unpublished = unreachable from outside. | Only Caddy publishes (80, 443); the app does not |
| **Environment variables** | How you configure a container *without* baking secrets into the image. | `.env` → `env_file` in compose |
| **Volume** | A container's own filesystem is **thrown away** when the container is recreated. A *volume* is storage that outlives it. | Caddy's `caddy_data` keeps HTTPS certificates. The app needs none: its data is in Atlas |
| **Network** | Docker gives containers a private network where they find each other **by name**. | Caddy forwards to `app:8000` |
| **Docker Compose** | One file (`docker-compose.yml`) describing several containers and how they connect, started with one command. | `docker-compose.yml` |
| **Restart policy** | What Docker does when a container dies or the server reboots. | `restart: unless-stopped` (replaces *systemd*) |
| **Health check** | A command Docker runs regularly to see whether the app is really working, not just running. | `HEALTHCHECK` calls `/health` |
| **`.dockerignore`** | Files that must never be copied into the image: especially `.env` secrets. | `.dockerignore` |

### 0.4 What runs on your server

```
 Browser ──HTTPS──▶ ┌─────────────── EC2 instance (Ubuntu VM) ────────────────────────────┐
                    │  Docker                                                              │
                    │   ┌──────────────┐  private Docker network   ┌───────────────────┐   │
   :80 / :443  ───▶ │   │ caddy        │ ───────────────────────▶  │ app               │   │
                    │   │ container    │      http://app:8000      │ container         │   │
                    │   │ HTTPS + proxy│                           │ uvicorn + FastAPI │   │──▶ MongoDB Atlas
                    │   └──────────────┘                           │ ADK agent         │   │──▶ Gemini API + File Search
                    │    volume: caddy_data (certificates)         └───────────────────┘   │
                    └──────────────────────────────────────────────────────────────────────┘
```

* **Uvicorn** is the web server that runs the FastAPI app. It is *asynchronous*: one process can wait on many Gemini replies at once.
* **Caddy** is a *reverse proxy*: the public front door. It terminates HTTPS, gets and renews **free Let's Encrypt
  certificates automatically**, and forwards requests to the app. (In the manual guide this took Nginx + Certbot + config.)
* **MongoDB Atlas** and **Gemini** are cloud services *outside* your server; the app calls them over the internet.

### 0.5 CI (Continuous Integration)

`.github/workflows/ci.yml` makes GitHub run your tests, **build the Docker image, start it, and call `/health`** on every
push. A broken change is caught before it reaches the server. That's CI: automated checks on every change.

### 0.6 Costs

* New AWS accounts: **$100 credit at sign-up + up to $100 more** for exploring services, for up to **6 months**, whichever ends first
  ([AWS](https://aws.amazon.com/free/)). The account **closes at 6 months** unless you upgrade to Paid.
* Afterwards about **$20/month** (`t3.small` ≈ $15 + public IPv4 ≈ $3.65 + disk ≈ $1.30; US prices, check your region).
* Free: Docker, Caddy, Let's Encrypt, DuckDNS, MongoDB Atlas free cluster.
* **Gemini API: use a paid key for real users.** Google's [terms](https://aistudio.google.com/docs/terms) say not to send sensitive or
  personal information to the free tier (it may be used to improve products and read by reviewers), users must be 18+, and apps
  offered in the EEA, UK or Switzerland must use the paid service. The free tier is fine for your own testing with made-up messages.
  Paid usage for light traffic should be small; set a budget alert in Google Cloud too.
* **Each chat message makes about three small Gemini calls** (a risk check, the reply, a reply check). The free tier allows
  only 15 requests per minute, so it cannot serve real traffic (the app then falls back to basic offline replies). That is
  another reason to enable billing. Expect well under a cent per message with `gemini-3.5-flash-lite`; measure it with your own
  usage and set a budget alert.
* File Search (the knowledge base): storage is free; indexing our few documents costs a fraction of a cent.
* The 125 MB emotion model is downloaded (and checksum-verified) while the image is built, so the first build takes a little longer.
* **Set a budget alert (Part 2).**

---

## Part 1: Before you start

1. **Rotate the leaked secrets** (they were in your public repo). New Gemini key: <https://aistudio.google.com/apikey> (delete the old one).
   New Atlas database-user password: Atlas → Database Access → Edit.
2. **Push the new code to GitHub**, because the server will `git clone` it (and CI will run).
3. Make sure `.env` is **not** committed: `git status` must not list it (it's in `.gitignore`).

## Part 2: AWS account (≈10 min)

1. <https://aws.amazon.com/free> → **Create a Free Account** → choose the **Free plan**. Card and phone are needed for identity verification.
2. **MFA on the root user:** top-right menu → *Security credentials* → *Assign MFA device*. This account can spend money.
3. **Budget alert:** search *Budgets* → *Create budget* → a $5 monthly budget → your email.
4. Choose your **region** (top-right), e.g. Asia Pacific (Mumbai), and stay in it.

## Part 3: Launch the EC2 instance (≈10 min)

Search **EC2** → **Launch instance**.

1. **Name:** `companion`
2. **OS image:** *Ubuntu* → **Ubuntu Server 24.04 LTS**, 64-bit (x86).
3. **Instance type:** **`t3.small`** ("Free tier eligible"). *Why not micro?* Measured: ~270 MB of libraries, ~500 MB once the emotion model is loaded, ~700 MB at peak (the offline fallback also loads language data). With Docker, Caddy, the OS and image builds, 1 GB is too tight; 2 GB is comfortable.
4. **Key pair → Create new:** `companion-key`, RSA, `.pem`. It downloads **once**; keep it safe; never commit it.
5. **Network settings → Edit:** auto-assign public IP *Enable*; new security group with
   SSH (22) from **My IP**, HTTP (80) from Anywhere, HTTPS (443) from Anywhere.
6. **Storage:** 20 GiB **gp3** (Docker images take space).
7. **Launch instance**; wait for *Running*.

## Part 4: Fixed IP: Elastic IP (≈2 min)

EC2 → **Elastic IPs** → *Allocate Elastic IP address* → *Allocate*. Select it → *Actions → Associate Elastic IP address* → your instance → *Associate*.
Note the address; below it's `ELASTIC_IP`. (An allocated-but-unattached Elastic IP still costs money.)

## Part 5: Free domain name (≈3 min)

[DuckDNS](https://www.duckdns.org): sign in → type a subdomain (e.g. `mychatbot`) → *add domain* → paste `ELASTIC_IP` in **current ip** → *update ip*.
Check on your Mac: `nslookup mychatbot.duckdns.org` should print your Elastic IP. Caddy needs this to prove to Let's Encrypt that the name is yours.

## Part 6: Let the server reach MongoDB Atlas (≈2 min)

Atlas → **Network Access** → *Add IP Address* → `ELASTIC_IP` → Confirm. **Delete** any `0.0.0.0/0` entry.
Copy your connection string (*Connect → Drivers*) with the **new** password. Keep `/users` as the database name if you want old accounts to keep working
(they get upgraded to hashed passwords at their next login).

## Part 7: Docker on your Mac: hands-on (≈20 min, recommended)

Learning Docker on your laptop first is far cheaper than debugging on a server.

1. Install **Docker Desktop** for Mac (<https://www.docker.com/products/docker-desktop/>) and start it. Check: `docker --version`.
2. **Build the image** (from the project folder):
   ```bash
   docker build -t companion .
   ```
   Watch the output: each `Step`/layer from the Dockerfile runs in turn. The pip install and NLTK download take a minute. Run the same command again: every layer says **CACHED** and it finishes in seconds. Now edit any file in `templates/` and rebuild: only the last layers re-run.
   ```bash
   docker images            # your image and its size
   ```
3. **Run it with a throw-away database, using a Docker network.** The app needs MongoDB; we'll run Mongo as another container:
   ```bash
   docker network create devnet
   docker run -d --name mongo --network devnet mongo:7
   docker run --rm --name companion --network devnet -p 8000:8000 \
     -e SECRET_KEY=dev-secret -e MONGO_URI=mongodb://mongo:27017/companion \
     -e GEMINI_API_KEY=your-new-key \
     companion
   ```
   * `--network devnet`: both containers join the same private network, so the app reaches the database at the hostname **`mongo`**.
   * `-p 8000:8000`: publish container port 8000 on your Mac. Open <http://localhost:8000>.
   * `-e …`: environment variables (leave out `GEMINI_API_KEY` to test the basic offline replies).
4. In a second terminal, look around:
   ```bash
   docker ps                          # running containers (STATUS shows "healthy" after ~20 s)
   docker logs -f companion           # the app's logs
   docker exec -it companion sh       # open a shell *inside* the container; try: whoami (not root!), ls, exit
   docker stats                       # live CPU/RAM per container
   ```
5. Clean up: `Ctrl+C` in the first terminal, then `docker rm -f mongo && docker network rm devnet`.

## Part 8: Set up the server (≈15 min)

**8.1 Log in**
```bash
chmod 400 ~/Downloads/companion-key.pem        # SSH refuses keys other users could read
ssh -i ~/Downloads/companion-key.pem ubuntu@ELASTIC_IP
```
*Can't connect?* Instance running? Security group allows port 22 from *your current* IP (home IPs change)? Fallback: EC2 console → *Connect → EC2 Instance Connect*.

**8.2 Install Docker**
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y docker.io docker-compose-v2 git
sudo usermod -aG docker ubuntu        # let the ubuntu user run docker without sudo
exit                                  # log out and back in so the group change applies
```
Log in again with the same `ssh` command, then check `docker --version && docker compose version`.
*(If the package isn't found, follow Docker's official Ubuntu instructions: <https://docs.docker.com/engine/install/ubuntu/>.)*
*Good to know:* membership of the `docker` group is effectively root access, so only give it to people you trust.

**8.3 Get the code**
```bash
sudo mkdir /opt/companion && sudo chown ubuntu:ubuntu /opt/companion
git clone https://github.com/sree0018/CompanionChatbot /opt/companion
cd /opt/companion
```

**8.4 Create the secrets file**
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"     # copy the output
nano .env
```
Paste, with your real values; save with `Ctrl+O`, `Enter`, `Ctrl+X`:
```
DOMAIN=mychatbot.duckdns.org
SECRET_KEY=<the random key>
MONGO_URI=<Atlas connection string with the NEW password>
GEMINI_API_KEY=<your NEW Gemini key>
KNOWLEDGE_STORE=
METRICS_TOKEN=<optional random string: turns on /metrics for monitoring>
SESSION_COOKIE_SECURE=true
```
```bash
chmod 600 .env
```
No quotes around values. If a password contains `$`, write it as `$$` (Compose treats `$` specially).
*Why a file on the server, not in the image or git:* anything baked into an image or committed to git can leak, exactly how the old key did.

## Part 9: Go live (≈5 min)

**9.1 Create the knowledge base** (once, and again whenever you change files in `knowledge/`):
```bash
docker compose build                                                             # build the app image
docker compose run --rm --no-deps app python scripts/build_knowledge_base.py     # one-off container
```
It uploads the documents to Gemini File Search and prints a `KNOWLEDGE_STORE=…` line. Put it in `.env` (`nano .env`).
(`run --rm` starts a temporary container from the same image, runs one command and throws the container away.)

**9.2 Start everything**
```bash
docker compose up -d --build
```
* `up` creates and starts everything in `docker-compose.yml`; `-d` = in the background; `--build` builds the app image first (about 2 minutes the first time).
* Order: build `app` → start it → wait for its health check → start `caddy` → Caddy requests a certificate.

Check it:
```bash
docker compose ps                    # both "running"; app "healthy"
docker compose logs app              # the app's logs
docker compose logs caddy            # look for "certificate obtained successfully"
curl https://mychatbot.duckdns.org/health
```
🎉 Open **`https://mychatbot.duckdns.org`**, sign up, chat.

*If the certificate doesn't come:* DNS must point at the Elastic IP and the security group must allow ports 80 and 443. Caddy retries by itself, so fix the cause and check `docker compose logs caddy` again.

## Part 10: Experiments (this is where it clicks)

On the server, in `/opt/companion`:

1. **Self-healing:** `docker kill companion-app-1` → within seconds `docker compose ps` shows it restarted (`restart: unless-stopped`).
   (Name differs? `docker compose ps` shows it.)
2. **Survives reboots:** `sudo reboot`, wait a minute, reload the site. Docker starts at boot and brings both containers back.
3. **Containers are disposable:** `docker compose down` then `docker compose up -d`: everything returns, **and HTTPS still works instantly**, because the certificate lives in the `caddy_data` volume. (Try `docker compose down -v` only if you want to destroy volumes; it deletes the certificate.)
4. **Peek inside:** `docker compose exec app sh`, then `whoami` (it's `app`, not root), `ls /app`, `echo $BIND`, `exit`.
5. **Nothing is exposed that shouldn't be:** from your Mac, `curl http://ELASTIC_IP:8000` fails/times out. The app container's port is private.
6. **Resources:** `docker stats --no-stream` shows memory use per container.

## Part 11: Day-to-day

| I want to… | Command (on the server, in `/opt/companion`) |
|---|---|
| Deploy new code | push to GitHub, then `bash deploy/docker-update.sh` |
| See live logs | `docker compose logs -f app` (Ctrl+C to stop) |
| Restart the app | `docker compose restart app` |
| Is everything healthy? | `docker compose ps` |
| Free disk space | `docker image prune -f` (the update script does this) |
| Memory / disk | `docker stats --no-stream` · `free -m` · `df -h` |

**Troubleshooting**

| Symptom | Likely cause |
|---|---|
| Browser times out | Security group lacks 80/443, or DNS isn't pointing at the Elastic IP |
| Browser says certificate error | Caddy hasn't got a certificate yet: `docker compose logs caddy` |
| `app` keeps restarting | `docker compose logs app`: usually a wrong `MONGO_URI`/password, the Elastic IP missing in Atlas Network Access, or no `SECRET_KEY` |
| "Basic reply: the AI assistant is unavailable" | Wrong/missing `GEMINI_API_KEY` or quota hit. `/health` shows `"agent": true/false`; the reason is in `docker compose logs app` |
| Replies never cite the knowledge base | `/health` shows `"knowledge": "local"` until `KNOWLEDGE_STORE` is set |
| Can't log in / session lost | `SESSION_COOKIE_SECURE=true` needs the **https** URL |
| `permission denied` on docker | You didn't log out and in again after `usermod` |
| `no space left on device` | `docker system df`, then `docker image prune -a -f` |
| Changed `.env` but nothing changed | `docker compose up -d` again so containers are recreated with the new values |

**Good habits:** never put secrets in code, images or git · keep SSH limited to your IP · Ubuntu applies security updates itself; `sudo reboot` occasionally ·
your data lives in Atlas and code in GitHub, so the server is disposable. Note that Docker *published* ports bypass host firewalls such as `ufw`, which is why the AWS security group is the real firewall here.

## Part 12: Costs and shutting down

* **Stop** the instance: compute billing stops; disk and Elastic IP still cost a little.
* **Terminate** the instance to delete it, **then release the Elastic IP** (EC2 → Elastic IPs → Actions → Release).
* Delete the DuckDNS domain, Atlas cluster and Gemini key if you no longer need them. Check *Billing → Bills* a day later.
* Free plan: the account closes 6 months after creation unless you upgrade. Set a calendar reminder for month 5.

## Part 13: Where this goes next (optional)

| Idea | What you'd learn |
|---|---|
| **Build in CI, pull on the server.** CI builds the image and pushes it to a **registry** (GHCR or AWS **ECR**); the server only does `docker compose pull`. Faster deploys, identical image everywhere, no build tools on the server. | Registries, CI/CD |
| **Google's managed agent hosting** (Agent Runtime, on Gemini Enterprise Agent Platform): see [docs/AGENTS.md](docs/AGENTS.md) | Agent platforms |
| **Managed container services:** AWS **App Runner** or **ECS Fargate** run your image without you managing a VM. They cost more than a small EC2 box. | Orchestration |
| **Kubernetes** | The industry standard for many containers across many servers. Far more than this app needs. |
| **A local dev stack with `docker compose`** (app + a Mongo container), so a teammate runs everything with one command | Compose for development |
| **Monitoring:** [UptimeRobot](https://uptimerobot.com) pinging `/health` (free), CloudWatch alarms | Observability |
| **A real domain** (~$10/year) instead of DuckDNS | DNS |
