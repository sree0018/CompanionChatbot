# Deploying Companion on AWS EC2 *without* Docker (manual / appendix)

> The main guide is [`DEPLOYMENT.md`](../DEPLOYMENT.md) (Docker). This older version installs everything by hand
> (Nginx, Uvicorn, systemd, Certbot). Reading both is the best way to see what Docker actually does for you.

This guide takes you from "it runs on my laptop" to "it's live on the internet with HTTPS".
Each step says **what** you're doing and **why**, so you learn the concepts and not just the commands.

> AWS's console changes its layout occasionally. If a button is named slightly differently,
> look for the closest match: the concepts stay the same.

---

## Part 0: The concepts (read this first)

| Term | What it really is |
|---|---|
| **Cloud / AWS** | Amazon rents out computers, storage and networking by the hour. You pay for what you use. |
| **EC2 instance** | One rented virtual computer in an Amazon data centre. You get a blank Linux machine and install your own software. |
| **AMI** | The "installer image" the instance starts from. We choose *Ubuntu Server 24.04 LTS*. |
| **Instance type** | The size: CPU and RAM. `t3.small` = 2 vCPU, 2 GB RAM. Bigger costs more per hour. |
| **EBS volume** | The instance's hard disk. It survives a stop, and it is deleted when you *terminate* the instance. |
| **Key pair** | Your login. AWS keeps the public half, you download the private half (`.pem` file). There is no password; anyone with the `.pem` can log in, so guard it. |
| **Security group** | A firewall around the instance. Everything is blocked unless you open a port. We open 22 (SSH, only for your IP), 80 (HTTP) and 443 (HTTPS). |
| **Public IP / Elastic IP** | The instance's internet address. A normal public IP **changes when you stop/start**. An *Elastic IP* is a fixed one you keep. |
| **Domain / DNS** | A human name (`mychatbot.duckdns.org`) that points to the IP. HTTPS certificates are issued to names, not bare IPs. |
| **Region** | Which Amazon data-centre location. Pick one close to your users (e.g. `ap-south-1` Mumbai for India). |
| **SSH** | Secure remote terminal: how you type commands on the server from your Mac. |

### What runs on the server, and why there are 3 layers

```
 Browser ──HTTPS──▶  Nginx (ports 80/443)  ──▶  Uvicorn (127.0.0.1:8000)   ──▶  FastAPI + ADK agent
                      │ handles HTTPS,           │ runs the Python app,              │ tools + knowledge,
                      │ serves CSS/JS,           │ several requests at once,         │ Gemini API call,
                      │ is the public door       │ not reachable from outside        │ talks to MongoDB Atlas
                      ▼
                  systemd keeps Nginx + Uvicorn running, restarts them on crash/reboot
```

* `python app.py` is for development (it reloads on code changes). In production **Uvicorn** runs the app directly.
* **Nginx** sits in front: it terminates HTTPS, serves static files fast, and shields Uvicorn from the internet.
* **systemd** is Ubuntu's service manager. It starts the app at boot and restarts it if it dies.
* **Certbot** gets a free HTTPS certificate from Let's Encrypt and renews it automatically.
* **MongoDB Atlas** (your database) is a *separate* cloud service. The server connects out to it; Atlas only accepts connections from IPs you allow, which is why we need the fixed Elastic IP.

### What it costs

* New AWS accounts get a **Free plan**: about **$100 credit at sign-up plus up to $100 more** for trying services, valid for **6 months** or until used up. `t3.micro`, `t3.small`, `t4g.micro`, `t4g.small` are eligible. ([AWS Free Tier](https://aws.amazon.com/free/compute/))
* Rough on-demand price afterwards: `t3.small` ≈ **$15/month**, plus ≈ $3.65/month for the public IPv4 address, plus a little for the disk.
* DuckDNS, Let's Encrypt and MongoDB Atlas's free cluster are free. Gemini has a free tier too (limits and terms are on [Google's pricing page](https://aistudio.google.com/docs/pricing); free-tier prompts may be used to improve Google's products. Consider that for a chatbot where people share feelings, and use a paid key if privacy matters).
* **Set a budget alert in Step 2** so you're never surprised.

---

## Part 1: Before you touch AWS

1. **Rotate the leaked secrets.** The old Gemini key and MongoDB password were in your public GitHub repo. Create a new Gemini key at <https://aistudio.google.com/apikey> (delete the old one) and change the Atlas database-user password (Atlas → Database Access → Edit).
2. Make sure the new code is pushed to GitHub (`git push`), because the server will `git clone` it.
3. Run it locally once to see that it works (see `README.md`).

## Part 2: Create the AWS account (≈10 min)

1. Go to <https://aws.amazon.com/free> → **Create a Free Account**. You'll need an email, a card (for identity; the Free plan won't charge you until you upgrade to the Paid plan) and a phone for verification.
2. Choose the **Free plan** when asked.
3. **Turn on MFA for the root user** (top-right menu → Security credentials → Assign MFA device). This account can spend money; protect it.
4. **Set a budget alert:** search "Budgets" → *Create budget* → *Zero spend* or a $5 monthly budget → enter your email.
5. Pick your **region** in the top-right dropdown (e.g. Asia Pacific (Mumbai)). Stay in the same region for everything below.

## Part 3: Launch the EC2 instance (≈10 min)

Search **EC2** → **Launch instance**.

1. **Name:** `companion`
2. **Application and OS Images:** *Ubuntu* → **Ubuntu Server 24.04 LTS** (64-bit x86).
3. **Instance type:** **`t3.small`** (look for the "Free tier eligible" label).
   *Why not t3.micro (1 GB)?* Measured on this app: one warmed-up worker uses ~340 MB. A micro fits only if you add swap; a small is comfortable.
4. **Key pair → Create new key pair:** name `companion-key`, type RSA, format `.pem`. It downloads once. **Keep it safe** and never commit it to git.
5. **Network settings → Edit:**
   * *Auto-assign public IP:* Enable
   * *Create security group* with rules:
     * SSH (22): Source **My IP** (only you can attempt to log in)
     * HTTP (80): Anywhere
     * HTTPS (443): Anywhere
6. **Storage:** 16 GiB **gp3** (the 8 GB default is a bit tight with Python packages).
7. Click **Launch instance**, then wait until *Instance state: Running*.

## Part 4: Give it a fixed address: Elastic IP (≈2 min)

EC2 → **Elastic IPs** → *Allocate Elastic IP address* → *Allocate*. Then select it → *Actions → Associate Elastic IP address* → choose your `companion` instance → *Associate*.

Write the address down (say `3.110.x.x`). Everything below calls it `ELASTIC_IP`.

> An Elastic IP you've allocated but not attached still costs money. If you ever delete the server, release the IP too (Part 10).

## Part 5: A free domain name (≈3 min)

HTTPS certificates need a name. [DuckDNS](https://www.duckdns.org) gives free subdomains:

1. Sign in (GitHub/Google), type a subdomain, e.g. `mychatbot` → *add domain*.
2. In the **current ip** box paste `ELASTIC_IP` → *update ip*.
3. Your site name is now `mychatbot.duckdns.org`. Check it with `nslookup mychatbot.duckdns.org` on your Mac: it should print your Elastic IP.

(If you later buy a domain, you do the same thing: an **A record** pointing at the Elastic IP.)

## Part 6: Let the server reach MongoDB Atlas (≈2 min)

Atlas → **Network Access** → *Add IP Address* → paste `ELASTIC_IP` → comment `ec2` → Confirm.
If an entry `0.0.0.0/0` ("allow from anywhere") exists, **delete it**. That is why the fixed IP matters.

Copy your connection string from Atlas → *Connect → Drivers* and put the **new** password in it. Keep the `/users` database name in it if you want existing accounts to keep working (users are upgraded to hashed passwords on their next login).

## Part 7: Log in to the server (≈2 min)

On your Mac:

```bash
chmod 400 ~/Downloads/companion-key.pem          # SSH refuses keys that other users could read
ssh -i ~/Downloads/companion-key.pem ubuntu@ELASTIC_IP
```
Type `yes` to the fingerprint question. The prompt changes to `ubuntu@ip-…`: you're now typing on the server.

*Can't connect?* Check the instance is running, the security group allows port 22 from **your current IP** (home IPs change; edit the rule), and the key path is right. Fallback: EC2 console → select instance → **Connect → EC2 Instance Connect**.

## Part 8: Install and start the app (≈15 min)

All commands run **on the server**.

**8.1 Update the OS and install what we need**
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3-venv python3-pip git nginx certbot python3-certbot-nginx
```
*Why:* `apt` is Ubuntu's app store. We need Python tooling, git (to get your code), Nginx and Certbot.

**8.2 A dedicated, low-privilege user for the app**
```bash
sudo useradd --system --create-home --home-dir /home/companion --shell /usr/sbin/nologin companion
```
*Why:* if someone ever exploits the app, they get a user with no power over the rest of the server, not full control.

**8.3 Get the code**
```bash
sudo git clone https://github.com/sree0018/CompanionChatbot /opt/companion
sudo chown -R companion:companion /opt/companion
```

**8.4 Python environment + dependencies**
```bash
sudo -u companion python3 -m venv /opt/companion/.venv
sudo -u companion /opt/companion/.venv/bin/pip install -r /opt/companion/requirements.txt
sudo -u companion /opt/companion/.venv/bin/python /opt/companion/scripts/setup_nltk.py
sudo -u companion /opt/companion/.venv/bin/python /opt/companion/scripts/download_emotion_model.py   # 125 MB, checksum-verified
```
*Why a venv:* an isolated folder of packages so the app can't clash with the system's Python. The last line downloads the language data (tokenizer, WordNet).

**8.5 Secrets file**
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"      # prints a random key; copy it
sudo -u companion nano /opt/companion/.env
```
Paste (with your real values), then save with `Ctrl+O`, `Enter`, `Ctrl+X`:
```
SECRET_KEY=<the random key>
MONGO_URI=<your Atlas connection string with the NEW password>
GEMINI_API_KEY=<your NEW Gemini key>
SESSION_COOKIE_SECURE=true
KNOWLEDGE_STORE=
```
```bash
sudo chmod 600 /opt/companion/.env       # only the companion user can read it
```
*Why a file on the server and not in git:* secrets must never be in the repository. That's exactly how the old key leaked.

**8.6 Try uvicorn by hand first (smoke test)**
```bash
cd /opt/companion
sudo -u companion .venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000
```
Leave it running, open a **second** terminal window, SSH in again, and run `curl localhost:8000/health`. You should see `{"status":"ok","agent":true,"knowledge":"local"}`. Go back to the first window and press `Ctrl+C`.
If it crashes, the error message says what's missing (`SECRET_KEY`, `MONGO_URI`, NLTK data…).

**8.7 Make it a service (starts at boot, restarts on crash)**
```bash
sudo cp /opt/companion/deploy/companion.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now companion
systemctl status companion          # should say "active (running)"; press q to exit
curl localhost:8000/health
```

To use the managed knowledge base, run `sudo -u companion .venv/bin/python scripts/build_knowledge_base.py`,
add the printed `KNOWLEDGE_STORE=…` line to `.env`, then `sudo systemctl restart companion`.

## Part 9: Nginx and HTTPS (≈5 min)

```bash
sudo cp /opt/companion/deploy/nginx-companion.conf /etc/nginx/sites-available/companion
sudo sed -i 's/YOUR_DOMAIN/mychatbot.duckdns.org/' /etc/nginx/sites-available/companion   # use YOUR name
sudo ln -s /etc/nginx/sites-available/companion /etc/nginx/sites-enabled/
sudo rm /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx        # -t checks the config first
```
Visit `http://mychatbot.duckdns.org/health` from your Mac. If you see JSON, DNS + firewall + Nginx + app all work.

Now HTTPS:
```bash
sudo certbot --nginx -d mychatbot.duckdns.org
```
Give an email, accept the terms, and choose to **redirect HTTP to HTTPS** if asked. Certbot proves you own the name by answering a challenge over port 80, installs the certificate, edits the Nginx config, and sets up automatic renewal. Check it with `sudo certbot renew --dry-run`.

🎉 Open **`https://mychatbot.duckdns.org`**, sign up, chat.

## Part 10: Running it day to day

| I want to… | Command (on the server) |
|---|---|
| See live logs | `sudo journalctl -u companion -f` (Ctrl+C to stop) |
| Restart the app | `sudo systemctl restart companion` |
| Deploy new code | push to GitHub, then `sudo bash /opt/companion/deploy/update.sh` |
| Check Nginx errors | `sudo tail -n 50 /var/log/nginx/error.log` |
| Check memory/disk | `free -m` · `df -h` |

**Troubleshooting**

| Symptom | Likely cause |
|---|---|
| Browser times out | Security group is missing port 80/443, or DNS points at the wrong IP |
| `502 Bad Gateway` | Uvicorn isn't running: `systemctl status companion`, `journalctl -u companion -n 50` |
| Basic replies, not AI | `GEMINI_API_KEY` wrong or Gemini quota hit. `/health` shows `"agent": true/false`; logs show the error |
| App can't reach database | Elastic IP not in Atlas Network Access, or wrong password in `MONGO_URI` |
| Can log in over http but not https (or the reverse) | `SESSION_COOKIE_SECURE=true` requires HTTPS; always use the https URL |
| Server runs out of memory (`t3.micro`) | Add swap: `sudo fallocate -l 1G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile` |

**Switching it off (so you stop paying)**

* **Stop** the instance: the disk is kept, the compute charge stops. The Elastic IP is kept, so you still pay a little for it.
* **Terminate** it to delete it for good, **then release the Elastic IP** (EC2 → Elastic IPs → Actions → Release).
* Check *Billing → Bills* now and then.

## Part 11: Good habits

* **Never** put keys or passwords in code or git (`.env` is git-ignored).
* Keep SSH limited to your IP. Ubuntu installs security updates automatically; reboot occasionally: `sudo reboot`.
* Your data lives in Atlas, your code in GitHub; the server is disposable, and you can rebuild it from Part 3.
* This chatbot isn't a medical or crisis service. The footer and the crisis reply say so; keep them.

## Where to go next (optional upgrades)

* Backups/alerts: a CloudWatch alarm on CPU or status checks, plus the free [UptimeRobot](https://uptimerobot.com) pinging `/health`.
* A real domain (~$10/year) instead of DuckDNS.
* Automatic deploys from GitHub Actions on every push.
* Containers (Docker) or a managed platform (App Runner, Elastic Beanstalk) once you're comfortable with the basics. They hide the steps you just learned.
