# Deploying to an Oracle Cloud Always Free VM

This runs the whole stack on one free VM: MySQL, Redis, Django (Gunicorn), the Celery worker and beat, and Caddy. Caddy serves the React app, serves uploaded images, proxies the API, and gets the HTTPS certificate on its own.

```
https://your-domain
 ├── /api/*, /admin/*, /static/*  → Django (Gunicorn + WhiteNoise)
 ├── /media/*                     → uploaded files (shared volume)
 └── everything else              → React build (index.html fallback)
```

The frontend calls the API on the same domain (`/api/v1`), so CORS is not needed.

## 1. Create the Oracle Cloud account

1. Sign up at <https://www.oracle.com/cloud/free/>.
2. A Visa or Mastercard **debit** card usually works. Before signing up, turn on **international / online payments** for the card in your banking app. Keep a few dollars in the account for a temporary verification hold of about $1, which is released afterwards.
3. Use your name and billing address exactly as your bank has them. Turn off VPN and ad blockers during signup.
4. Choose your **home region** carefully, because it can't be changed later. Pick one near you.
5. Stay on the free account. Don't upgrade to Pay As You Go unless you understand the billing.

## 2. Create the VM

In the console, go to **Compute → Instances → Create instance**:

- **Image:** Canonical Ubuntu 24.04 (aarch64)
- **Shape:** Ampere `VM.Standard.A1.Flex`, with 2 OCPU and 12 GB RAM. The Always Free allowance is up to 4 OCPU and 24 GB in total.
- **Networking:** keep "Assign a public IPv4 address" on.
- **SSH keys:** upload your public key, or download the generated private key and keep it safe.

If you get **"Out of capacity"**, try again later or pick another availability domain. Free ARM capacity comes and goes.

Note the VM's **public IP address**.

> Oracle may reclaim Always Free VMs that sit almost idle for 7 days. An app in real use, with the Celery worker and beat running, normally stays above that threshold.

## 3. Open ports 80 and 443

Ports must be opened in **two** places.

**a. Oracle's firewall.** Go to Instance → Subnet → Default Security List → **Add Ingress Rules** and add:

| Source CIDR | Protocol | Destination port |
|---|---|---|
| 0.0.0.0/0 | TCP | 80 |
| 0.0.0.0/0 | TCP | 443 |
| 0.0.0.0/0 | UDP | 443 |

**b. The VM's own firewall.** Oracle's Ubuntu images block these ports by default. SSH in and run:

```bash
ssh -i path/to/private.key ubuntu@YOUR_VM_IP

sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p udp --dport 443 -j ACCEPT
sudo netfilter-persistent save
```

## 4. Get a free domain

HTTPS needs a domain name. A free option is **DuckDNS**:

1. Sign in at <https://www.duckdns.org>.
2. Create a subdomain, for example `myinventory`, which gives you `myinventory.duckdns.org`.
3. Set its IP to your VM's public IP.

If you own a domain, add an `A` record pointing to the VM's IP instead.

## 5. Install Docker on the VM

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
exit   # log out and SSH back in so the group change applies
```

Check that it works with `docker compose version`.

## 6. Get the code and configure it

```bash
git clone YOUR_REPOSITORY_URL inventory
cd inventory
cp .env.prod.example .env.prod
nano .env.prod
```

Fill in every value. Generate each secret separately:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(50))"
```

Example, using `myinventory.duckdns.org`:

```env
DOMAIN=myinventory.duckdns.org
SECRET_KEY=<generated>
JWT_SIGNING_KEY=<a different generated value>
ALLOWED_HOSTS=myinventory.duckdns.org
CSRF_TRUSTED_ORIGINS=https://myinventory.duckdns.org
DB_PASSWORD=<generated>
MYSQL_ROOT_PASSWORD=<a different generated value>
```

Don't commit `.env.prod`. It is already in `.gitignore`.

## 7. Start it

```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
```

The first build takes several minutes. Then create the admin user:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod run --rm web python manage.py createsuperuser
docker compose -f docker-compose.prod.yml --env-file .env.prod run --rm web python manage.py seed_roles
```

`seed_roles` gives the new superuser the Super Admin role, which the app needs.

Open `https://myinventory.duckdns.org`. Caddy gets the certificate on the first request, which can take a few seconds.

- App: `https://your-domain/`
- API docs: `https://your-domain/api/docs/`
- Admin: `https://your-domain/<ADMIN_URL>` (the path you set in `.env.prod`)

To save typing, add an alias to `~/.bashrc`:

```bash
alias dc='docker compose -f docker-compose.prod.yml --env-file .env.prod'
```

The commands below use this alias.

## Everyday tasks

| Task | Command |
|---|---|
| See running services | `dc ps` |
| Follow logs | `dc logs -f web` (or `worker`, `beat`, `caddy`, `db`) |
| Deploy new code | `git pull && dc up -d --build` |
| Restart one service | `dc restart web` |
| Stop everything | `dc down` (data stays in volumes) |

Migrations run automatically on every `up`, through the `migrate` service.

## Backups

The database and uploaded images live in Docker volumes on the VM. Back up the database regularly:

```bash
dc exec db sh -c 'mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"' > backup-$(date +%F).sql
```

Copy the file off the VM, for example with `scp ubuntu@YOUR_VM_IP:inventory/backup-*.sql .` run from your own computer.

To restore a backup:

```bash
dc exec -T db sh -c 'mysql -uroot -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"' < backup-YYYY-MM-DD.sql
```

## Troubleshooting

- **Site doesn't load at all:** check both firewalls from step 3. Make sure the domain points to the VM's IP: `ping your-domain`.
- **Certificate errors in `dc logs caddy`:** ports 80 and 443 must be reachable from the internet, and DNS must already point to the VM.
- **Admin login fails with "CSRF verification failed":** `CSRF_TRUSTED_ORIGINS` must be exactly `https://your-domain`.
- **"Bad Request (400)":** `ALLOWED_HOSTS` doesn't match the domain.
- **Emails:** `EMAIL_BACKEND` is the console backend, so notification emails only appear in `dc logs worker`. Configure an SMTP provider before relying on email.
