# Deploying the family fridge board on TrueNAS

The board runs as one container image, started twice from `compose.yaml`: `web` (the site) and `ticker` (overdue
notes, deadline warnings, the nightly backup). A third container, `ts`, is the board's own Tailscale machine: it
holds the HTTPS certificate, publishes the board on the internet with Funnel on port 443, and hands requests to `web`
on `127.0.0.1:8000`. No NAS port is published.

Placeholders used below: `<owner>` (the GitHub account that owns the repository), `<ts-name>` (the board's Tailscale
machine name), `<funnel-host>` (its public name, `<ts-name>.<tailnet>.ts.net`), `<contact-email>` (the address pushed
notifications identify the board with), `<data-path>` and `<ts-path>` (two folders on the NAS).

## 1. What the build produces

Pushing a tag that starts with `v.` (for example `v.0.2`) makes GitHub Actions build the image, run the whole test
suite inside the build (a failing test means no image), and publish it as:

    ghcr.io/<owner>/family-fridge-board:v.0.2

GitHub publishes a new package as private. A private image needs registry credentials to pull. TrueNAS SCALE
24.10 keeps none for apps: its API has no registry settings (`app/registry` answers 404), only a one-time pull,
`app/image/pull`, which takes credentials for that pull alone. So choose one:

- make the package public on GitHub (permanent: GitHub's documentation says a public package can never be made
  private again; the image holds code only, no secret and no personal data);
- or copy the tagged source to the NAS and build the image there with `docker build -t family-fridge-board:<tag> .`
  (a root shell on the NAS); the same tests run inside the build.

## 2. Prepare the folders

1. `<data-path>`: a dataset owned by the `apps` user (UID 568), which the board's containers run as. It will hold
   `db.sqlite3`, the secret key, the push keys and `backups/` (the nightly backup at 03:00 keeps the newest 14
   files). Include it in your snapshots; it is never committed.
2. `<ts-path>`: a folder owned by root holding `serve.json` (copy `deploy/serve.json` from the repository as is;
   Tailscale fills in `${TS_CERT_DOMAIN}` itself) and an empty `state/` folder, where the Tailscale machine keeps
   its identity.

## 3. A Tailscale auth key

In the Tailscale admin console, Settings, Keys, generate a single-use auth key. It is used once, at the first start;
afterwards the machine lives on its `state/` folder and the key can be removed from the app's settings. After the
first start, turn off key expiry for the new machine, or the board goes offline when the key expires. Funnel must
be allowed for it by the tailnet's policy.

## 4. Create the custom app

In TrueNAS, Apps, Discover Apps, Custom App, Install via YAML. Paste the content of `compose.yaml` and replace each
`${...}` placeholder in the pasted text with its value ("Install via YAML" has no `.env` file):

| Variable | Value |
|---|---|
| `FRIDGE_IMAGE` | the image, for example `ghcr.io/<owner>/family-fridge-board:v.0.2`, best pinned with `@sha256:...` |
| `FRIDGE_DATA_PATH` | `<data-path>` |
| `FRIDGE_TS_PATH` | `<ts-path>` |
| `FRIDGE_TS_HOSTNAME` | `<ts-name>` |
| `FRIDGE_TS_AUTHKEY` | the auth key, first start only |
| `FRIDGE_PUBLIC_HOST` | `<funnel-host>` (name only, no `https://`, no port) |
| `FRIDGE_PUSH_CONTACT` | `<contact-email>` (the board adds `mailto:` itself) |

Leave `${TS_CERT_DOMAIN}` in `serve.json` as is: it is Tailscale's own placeholder, not one of these.
On first start whichever of `web` or `ticker` starts first creates the secret key and the push keys in the data
folder. The image is built for linux/amd64 only, so the NAS must be x86-64. Start the app; `ts`, `web` and `ticker`
should show as running, and the board answers at `https://<funnel-host>`. Phones need this public address for sign-in
with a passkey and for push notifications. The address must never change once passkeys exist.

Lockout counts failures per username and client address (an IPv6 address counts as its /64). The address is the `X-Forwarded-For` header, which
Tailscale's proxy sets itself; that is safe only because nothing but that proxy reaches gunicorn.

## 5. Create the first parent and the other accounts

1. In TrueNAS, open the `web` container's shell and run:

       python manage.py createsuperuser

   Choose a password of at least 8 characters with an uppercase letter, a lowercase letter, a digit and a special
   character. A first name is fine as the user name: the sign-in lockout counts user name and address together.
2. Sign in at `https://<funnel-host>/admin/` with it, then create the members and the other accounts
   there (parents and kids). A member without an account (the youngest) is created as a member only.
3. Give each member a colour, and each kid four shades (Nouveau, Accepté, Fait, Refusé et échu), in
   « Moi » → « Réglages » → « Couleurs ». For the whole family at once, upload a file shaped like

       {"parents": [{"username": "…", "color": "#rrggbb"}],
        "kids": [{"username": "…", "color": "#rrggbb",
                  "shades": {"new": "#rrggbb", "yes": "#rrggbb", "done": "#rrggbb", "no": "#rrggbb"}}]}

   (a kid without an account: `"name"` instead of `"username"`), run `python manage.py set_colors <file>` in the
   `web` container, and delete the file. It saves all or nothing.

## 6. Add the board to an iPhone's Home Screen

Open the address in Safari, tap Share, then "Add to Home Screen". Open the board from that icon, sign in, and accept
notifications when asked (iPhone only delivers pushes to a Home Screen app).

## 7. Update to a new version

1. With the owner's word, push a new tag, for example `v.0.3`; wait for the GitHub Actions run to finish green.
2. In TrueNAS, edit the custom app and change `FRIDGE_IMAGE` to the new tag, then save. The data folder is
   untouched; `web` applies database migrations at start.
3. To go back, set `FRIDGE_IMAGE` to the previous tag (restore the newest file in `backups/` if the new version had
   changed the database).
