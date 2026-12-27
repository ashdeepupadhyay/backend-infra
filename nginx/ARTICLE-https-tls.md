# Local Production-Like HTTPS: `mkcert`, TLS Termination, and Reading a `curl -v` Handshake Line by Line

**Alternate Titles:**
- *No More `-k`: Setting Up Real Trusted HTTPS on macOS With `mkcert`, `/etc/hosts`, and Nginx*
- *What Actually Happens During a TLS 1.3 Handshake? Tracing Every Line of `curl -v` Against Nginx*

*Subtitle: Turning a local Docker Compose + Nginx stack into a browser-trusted HTTPS site with HTTP/2—and catching two sneaky macOS and HTTP/2 gotchas along the way.*

---

In the previous labs, I built a zero-dependency Python backend, wired two replicas behind Nginx with Docker Compose, tuned failover, and added edge rate limiting and caching.

One thing was still missing from production reality: **HTTPS**.

Instead of passing `curl -k` or clicking through scary browser warnings on self-signed certificates, I set up a **locally trusted Certificate Authority** with `mkcert`, added **TLS termination** to Nginx, and traced the entire TLS 1.3 handshake line by line.

---

## 1. Why `mkcert` (Instead of a Self-Signed Cert)?

A raw self-signed cert encrypts traffic, **but your OS and browser don't trust it**—so Chrome shows *"Your connection is not private"* and `curl` fails without `-k`.

`mkcert` solves that cleanly in two steps:
1. Generates a **local Root CA** and installs it into your macOS system trust store (`mkcert -install`).
2. Issues certificates signed by that CA for your local domains (`demo.local`, `localhost`, `127.0.0.1`, `::1`).

Important security rule: **never commit private keys to git.** My `.gitignore` already excludes `certs/`, `*.pem`, `*.key`, and `*.crt`.

```sh
# 1. Trust mkcert's local Root CA (one-time)
mkcert -install

# 2. Generate cert + key into gitignored certs/
mkdir -p certs
mkcert -cert-file certs/demo.local.pem \
       -key-file certs/demo.local-key.pem \
       demo.local localhost 127.0.0.1 ::1

# 3. Map demo.local -> 127.0.0.1 in /etc/hosts
echo "127.0.0.1 demo.local" | sudo tee -a /etc/hosts
```

---

## 2. TLS Termination in Docker Compose & Nginx

In `docker-compose.yml`, Nginx exposes port `8443:443` (avoiding host port conflicts with `443`) and mounts `./certs` read-only:

```yaml
nginx:
  image: nginx:1.27-alpine
  ports:
    - "8080:80"
    - "8443:443"
  volumes:
    - ./nginx/nginx.conf:/etc/nginx/conf.d/default.conf:ro
    - ./certs:/etc/nginx/certs:ro
```

In `nginx/nginx.conf`, port `80` redirects plain HTTP to HTTPS, and port `443` terminates TLS:

```nginx
# Redirect plain HTTP to HTTPS
server {
    listen 80;
    server_name demo.local localhost 127.0.0.1;
    return 301 https://$host:8443$request_uri;
}

# TLS termination at the edge (Nginx decrypts HTTPS, speaks plain HTTP internally)
server {
    listen 443 ssl;
    http2 on;
    server_name demo.local localhost 127.0.0.1;

    ssl_certificate /etc/nginx/certs/demo.local.pem;
    ssl_certificate_key /etc/nginx/certs/demo.local-key.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers off;

    proxy_set_header X-Forwarded-Proto $scheme;
    # ... existing proxy headers, timeouts, failover, rate limit, cache ...
}
```

Two small modern details:
- **`http2 on;`** — modern Nginx 1.27 syntax (replaces the deprecated `listen 443 ssl http2;`).
- **`X-Forwarded-Proto $scheme`** — Nginx decrypts HTTPS at the edge and speaks **plain HTTP** to `backend1:8000` and `backend2:8000` inside `backend-net`. This header tells the backend the original caller used `https`.

---

## 3. Step 1: Verifying Setup & the `301` Redirect

```sh
docker compose up -d
docker compose exec nginx nginx -t
curl -i http://demo.local:8080/health
```

Plain HTTP immediately returned:
```text
HTTP/1.1 301 Moved Permanently
Server: nginx/1.27.5
Location: https://demo.local:8443/health
```

![Output of mkcert -install, certificate generation, /etc/hosts, docker compose up -d, nginx -t, and 301 redirect to HTTPS](./tls-setup-redirect.jpg)

---

## 4. Reading the `curl -v` TLS 1.3 Handshake Line by Line

Next, I ran `curl -v https://demo.local:8443/health`—**no `-k` flag**:

![Output of curl -v showing TLSv1.3 handshake, AEAD-CHACHA20-POLY1305-SHA256 cipher, ALPN h2 negotiation, and SSL certificate verify ok](./tls-handshake.jpg)

Here's what each step actually means:

- **`Host demo.local:8443 was resolved. IPv4: 127.0.0.1`** — `/etc/hosts` mapped `demo.local` to loopback.
- **`ALPN: curl offers h2,http/1.1`** — Application-Layer Protocol Negotiation: during the TLS handshake, `curl` tells Nginx it supports both HTTP/2 (`h2`) and HTTP/1.1.
- **`TLS handshake, Client hello (1)` → `Server hello (2)`** — both sides agree on TLS version and cipher suite.
- **`Certificate (11)` → `CERT verify (15)`** — Nginx sends `demo.local.pem` and proves it owns the matching private key (`demo.local-key.pem`).
- **`Finished (20)` (both directions)** — symmetric session keys are derived; everything from here is encrypted.
- **`SSL connection using TLSv1.3 / AEAD-CHACHA20-POLY1305-SHA256`** — modern TLS 1.3 with authenticated encryption (ChaCha20-Poly1305, great on ARM/mobile CPUs without AES-NI).
- **`ALPN: server accepted h2`** — upgraded to **HTTP/2** automatically.
- **`subjectAltName: host "demo.local" matched cert's "demo.local"`** — modern clients check SAN (Subject Alternative Name), not the legacy Common Name.
- **`SSL certificate verify ok.`** — macOS trusted `mkcert`'s CA with zero warnings and zero `-k` bypass.

![Output of HTTP/2 200 response on /health, /slow timing showing the 5s macOS .local mDNS delay, and docker compose down](./tls-http2-response.jpg)

And notice the response protocol: **`< HTTP/2 200`** with `{"status": "ok", "host": "c36abd0eac28"}`.

---

## 5. Browser Proof: Insecure HTTP vs. Trusted HTTPS

Opening `http://localhost:8001/slow` (plain HTTP direct to a container) vs. `https://demo.local:8443/health` (through Nginx TLS termination):

![Chrome showing Your connection to this site is not secure on plain HTTP localhost:8001/slow](./tls-browser-insecure.jpg)

![Chrome showing Connection is secure padlock on https://demo.local:8443/health](./tls-browser-secure.jpg)

Same backend Python code, zero changes to `server.py`—Nginx handles all encryption and gives Chrome a real **Connection is secure** padlock.

### What Actually Changed (Before vs. After)
- **Browser/`curl` → Nginx:** went from plain `HTTP/1.1` on `:8080` (**Not secure**) to encrypted **`TLSv1.3` + `HTTP/2`** on `:8443` (**Connection is secure**).
- **Plain `http://:8080`:** now redirects with `301` to `https://demo.local:8443/...`.
- **Nginx → `backend1`/`backend2`:** **unchanged**—still plain `HTTP/1.0` inside `backend-net`, with `server.py` untouched.
- **Headers sent upstream:** adds **`X-Forwarded-Proto: https`** so backends know the caller originally used HTTPS.

That split is literally **TLS termination**: HTTPS ends at `server: nginx/1.27.5` (proven by `curl -v`), while backends still log plain `"GET /health HTTP/1.0" 200`.

---

## 6. Two Real-World Gotchas I Caught in the Test

Looking closely at the `/slow` output in the third terminal screenshot (`7.057142s` then `5.043484s`, with no `X-Cache-Status` line printed):

1. **HTTP/2 lowercases every header name:**
   - My `grep` looked for `X-Cache-Status`, but over HTTP/2 Nginx sends **`x-cache-status`** (lowercase). Use **`grep -i`** when grepping HTTP/2 headers!
2. **macOS `.local` mDNS 5-second delay:**
   - Notice the math:
     - Call 1: **`7.057s`** = **`5.0s` (DNS timeout) + `2.0s` (`/slow` backend sleep)**
     - Call 2: **`5.043s`** = **`5.0s` (DNS timeout) + `0.04s` (Nginx cache `HIT`!)** — returning the **exact same `host: "6e4509d2a448"`**!
   - Why? On macOS, **`.local`** is reserved for **mDNS (Bonjour)**. `curl` waits ~5s on the `.local` lookup before falling back to IPv4 `/etc/hosts`.
   - **Fix:** use **`.test`** or **`.localhost`** (e.g., `demo.test` or `demo.localhost`) instead of `.local`, or pass `--resolve demo.local:8443:127.0.0.1` / `-4` to `curl`.

---

## 7. How This Maps to AWS

- **`mkcert` local CA & certs** → **AWS Certificate Manager (ACM)** (issues & auto-renews free public TLS certs)
- **Nginx `listen 443 ssl` (TLS termination)** → **AWS ALB HTTPS listener** (decrypts TLS at the load balancer, talks plain HTTP to private ECS tasks in the VPC, sets `X-Forwarded-Proto: https`)
- **Nginx `listen 80` → `301` redirect** → **ALB HTTP listener redirect rule** (`HTTP:80` → `HTTPS:443`)
- **Never commit `certs/` or `.pem`/`.key`** → **ACM / AWS Secrets Manager** manages private keys automatically

*(Publishing note for Medium: Medium renders these bullets cleanly—just delete the `Alternate Titles:` block before publishing, and consider trimming personal browser tabs from the two Chrome screenshots before uploading.)*
