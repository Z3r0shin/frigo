# Deploying the family fridge board on TrueNAS

The board runs as one private container image, started twice from `compose.yaml`: `web` (the site) and `ticker`
(overdue notes, deadline warnings, the nightly backup). Both share one data folder.

Placeholders used below: `<owner>` (the GitHub account that owns the repository), `<funnel-host>` (the public name
Tailscale gives the NAS), `<contact-email>` (the address pushed notifications identify the board with),
`<dataset-path>` (a TrueNAS dataset for the board's data).

## 1. What the build produces

Pushing a tag that starts with `v.` (for example `v.0.1`) makes GitHub Actions build the image, run the whole test
suite inside the build (a failing test means no image), and publish it as a private package:

    ghcr.io/<owner>/family-fridge-board:v.0.1

## 2. Prepare the data folder

1. In TrueNAS, create a dataset for the board, `<dataset-path>`, and make the `apps` user (UID 568) its owner. The
   container runs as that user.
2. The folder will hold `db.sqlite3`, the secret key, the push keys and `backups/` (the nightly backup at 03:00 keeps
   the newest 14 files). Include it in your own snapshots; it is never committed.

## 3. Let the NAS pull the private image

1. On GitHub, create a personal access token (classic) with only the `read:packages` scope. It is a password: keep
   it in your password manager.
2. In TrueNAS, Apps, Settings, Docker Registry Configuration (wording varies by version), add `ghcr.io` with your
   GitHub user name and the token.

## 4. Create the custom app

In TrueNAS, Apps, Discover Apps, Custom App, Install via YAML. Paste the content of `compose.yaml` and replace each
`${...}` placeholder in the pasted text with its value from the table ("Install via YAML" has no `.env` file, so
the values go directly in the text):

| Variable | Value |
|---|---|
| `FRIDGE_IMAGE` | `ghcr.io/<owner>/family-fridge-board:v.0.1` |
| `FRIDGE_DATA_PATH` | `<dataset-path>` |
| `FRIDGE_HOST_PORT` | a free port on the NAS, for example `8000` |
| `FRIDGE_PUBLIC_HOST` | `<funnel-host>` (name only, no `https://`, no port) |
| `FRIDGE_PUSH_CONTACT` | `<contact-email>` (the board adds `mailto:` itself) |

No secret is in the file: on first start whichever of `web` or `ticker` starts first creates the secret key and the push keys in the data folder.
The image is built for linux/amd64 only, so the NAS must be x86-64.
Start the app; both `web` and `ticker` should show as running.

## 5. Publish it on the internet with Funnel

In the NAS's `tailscale` app shell:

    tailscale funnel --bg --https=8443 <host port>

`<host port>` is the `FRIDGE_HOST_PORT` you chose. The board is then at `https://<funnel-host>:8443`. The Funnel
must be enabled for the tailnet in Tailscale's admin console first. Phones need this public address for sign-in
with a passkey and for push notifications.

## 6. Create the first parent and the other accounts

1. In TrueNAS, open the `web` container's shell and run:

       python manage.py createsuperuser

   Choose a user name that is not the person's first name, and a password of at least 8 characters with an
   uppercase letter, a lowercase letter, a digit and a special character.
2. Sign in at `https://<funnel-host>:8443/admin/` with it, then create the members and the other accounts
   there (parents and kids), again with user names that are not first names. A member without an account
   (the youngest) is created as a member only.

## 7. Add the board to an iPhone's Home Screen

Open the address in Safari, tap Share, then "Add to Home Screen". Open the board from that icon, sign in, and accept
notifications when asked (iPhone only delivers pushes to a Home Screen app).

## 8. Update to a new version

1. With the owner's word, push a new tag, for example `v.0.2`; wait for the GitHub Actions run to finish green.
2. In TrueNAS, edit the custom app and change `FRIDGE_IMAGE` to the new tag, then save. The data folder is
   untouched; `web` applies database migrations at start.
3. To go back, set `FRIDGE_IMAGE` to the previous tag (restore the newest file in `backups/` if the new version had
   changed the database).
