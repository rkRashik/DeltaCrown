# Integrations

Purpose: how OwnLobby talks to external services (database, Redis, email, OAuth providers, media storage, Discord) and what is verified versus assumed. **"Unverified" means the repository cannot prove the production configuration**; check the Render dashboard or the provider console. Related: [deployment](deployment.md), [security](security.md), [environment reference](../reference/environment.md).

## Supabase PostgreSQL

* `DATABASES` is built from `DATABASE_URL` in `deltacrown/settings.py` with `sslmode=require`. Django connects directly to PostgreSQL (the owner's setup uses the Supabase pooler, normally the transaction pooler on port 6543); there is no Supabase client library, RLS identity mapping or Data API use. The Supabase Data API was disabled by the owner on 2026-10-29 as containment and must stay off (OL-01 in `Documents/Development/BACKLOG.md`). Storage APIs are a separate surface.
* Pooler-aware connection tuning: `DB_CONN_MAX_AGE_*`, `DB_CONN_HEALTH_CHECKS`, `DB_DISABLE_SERVER_SIDE_CURSORS`. Use the session pooler (port 5432) with the Supabase CA certificate for `pg_dump`; the transaction pooler is not suitable for dumps.
* Never use the production database for development or tests ([setup](../getting-started/setup.md#2-create-the-local-databases)).

## Redis

`REDIS_URL` provides database 0 (Django cache, key prefix `dc`), 1/2 (Celery) and 3 (Channels layer). Without it the cache is in-process memory and, in development, the channel layer is in-memory (single process only, no cross-instance coordination). In production the channel layer is Redis (`channels_redis`). Whether production has `REDIS_URL` set, and its behaviour under load, are unverified.

## Email

Selection happens in `deltacrown/settings.py` ("Email" block), first match wins:

1. `RESEND_API_KEY` set and `DEBUG` off: Resend SMTP (`smtp.resend.com`, port 2587, STARTTLS, user `resend`, password = the API key).
2. `DEBUG` on (and `USE_SMTP_EMAIL_IN_DEBUG` not `1`): console backend, mail is printed.
3. `DeltaCrownEmailAppPassword` set: Gmail SMTP (`smtp.gmail.com:587`, user `EMAIL_HOST_USER`, default `deltacrownhq@gmail.com`).
4. Otherwise: console backend (nothing is delivered, also in production).

`DEFAULT_FROM_EMAIL` defaults to `noreply@deltacrown.xyz` and is overridden by the environment variable of the same name; `normalize_from_email` (`apps/accounts/emails.py`) formats it with the brand name. The sender domain must be verified at the provider (Resend rejects unverified domains). Which backend and sender production uses is **unverified here**; confirm with a real OTP email after a deploy. Contact addresses: `BRAND_SUPPORT_EMAIL` (code default `support@ownlobby.com`, which the registrar forwards; forwarding is not an authenticated sending identity). Add provider SPF/DKIM exactly as issued and avoid two SPF records on one hostname.

## OAuth and game identity providers

| Provider | Purpose | Callback (route) |
|---|---|---|
| Google | Sign-in | `account/google/callback/`. Redirect URI = `SITE_URL` + path (`_build_google_redirect_uri` in `apps/accounts/views.py`; localhost and tunnel hosts use the request host). Scopes `openid email profile`, `access_type=offline`, `prompt=consent`. The state value is stored in the session, checked and consumed before the token exchange |
| Discord | Account linking | `account/discord/callback/` |
| Riot RSO | Game identity | `api/oauth/riot/callback/` (and `profile/api/oauth/...` alias); `RIOT_REDIRECT_URI`, `RIOT_OAUTH_SCOPES` |
| Epic | Game identity | `api/oauth/epic/callback/` |
| Steam OpenID | Game identity | `api/oauth/steam/callback/` |

Data model: `ProviderAccount(provider, provider_account_id)` is the unique external identity and `GameOAuthConnection` links a game profile to it (`apps/user_profile/models/oauth.py`); tokens are stored encrypted (`FIELD_ENCRYPTION_KEY`, `reencrypt_oauth_tokens`). Existing callback paths and client identities must not change; when adding a new domain register the new callback next to the old one. Google sign-in keeps the validated `next` parameter. Whether the Google client, Riot RSO approval and the other provider applications are correctly configured in production is **unverified here**; a live Google redirect reaching `accounts.google.com` shows the client id exists, not that the redirect URI is authorised.

## Share Clips (Google Drive)

Players upload match videos to a private Google Drive folder owned by the organizer. Videos never touch OwnLobby storage.

* Setup: the organizer opens TOC -> Event page -> Media Submissions, authorizes Google Drive (scope `drive.file` only, so OwnLobby sees only files it creates), presses **New folder**, then turns on **Accept uploads** and creates the player link. There is no default folder; uploads stay off until Drive and a folder exist.
* Environment: reuses `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. The redirect `SITE_URL` + `/tournaments/clips/oauth/callback/` must be an authorised redirect in the Google console. Tokens are encrypted with `FIELD_ENCRYPTION_KEY` (or the key derived from `DJANGO_SECRET_KEY`); do not change either while connections exist. Optional: `CLIPS_TRUSTED_PROXY_HOPS` (default 2 = Cloudflare + Render as in production; 1 if Render only; a wrong value merges or splits rate-limit buckets), `GOOGLE_DRIVE_CLIPS_SESSION_TTL_HOURS` (6), `GOOGLE_DRIVE_CLIPS_PROXY_CHUNK_BYTES` (2 MiB), `GOOGLE_DRIVE_CLIPS_DIRECT_DEFAULT` (1).
* Upload paths: the browser uploads straight to Google (CSP allows `https://www.googleapis.com` for `connect-src`); browsers that block it fall back to 2 MiB chunks relayed through OwnLobby.
* Access: "Anyone with the link" or "Registered players only", enforced on every chunk and on completion. Turning uploads off, revoking or regenerating the link, tightening access or disconnecting Drive deletes the Google upload URLs of in-flight sessions and trashes any file that had already finished.
* Cleanup: abandoned sessions expire after 6 hours; a finished but unconfirmed file is verified and kept, anything else is aborted or trashed the next time that tournament's dashboard or an upload starts.
* Limits: per-file size, uploads per hour (plus a tournament-wide cap of 20 times that), total GB, and the Drive account's real free space are checked before each upload starts.

### Organizer media library

- Needs Review includes completed videos without a human review, including earlier uploads that already have a match. Save & Confirm Review records who reviewed the clip and when. Publication is a separate confirmed action. To move a public video, unpublish it, confirm the match change, and publish from the new assignment if intended.
- The original filename is kept. The display title is local to OwnLobby. Drive names and video duration are read when Google has them. Use Refresh Drive details for external renames or delayed metadata. Each clip has a five-minute refresh cooldown and cached values survive Drive errors.
- A placeholder and authorized playback remain available when there is no preview image. A future Drive thumbnail should use a lazy, authenticated first-party proxy with bounded image responses and private caching. Google thumbnail links are short-lived and may require credentials. Keep them out of page payloads.
- A custom poster can be a separate, size-limited image in OwnLobby storage, with access checks based on the clip and its publication state. Review storage limits and image validation separately.
- Optional playback ranges can be timestamps in OwnLobby, enforced by a player that supports seeking and an end boundary. Google Drive iframe preview may ignore them. The underlying file and its full contents remain accessible to viewers with file or stream access. Playback ranges do not redact anything.

### Import a Drive reference

Configure Google Picker in the same Google Cloud project as the existing Drive OAuth client. Enable the Picker API, authorize the OwnLobby JavaScript origin, and set `GOOGLE_DRIVE_PICKER_APP_ID` to the Cloud project number and `GOOGLE_DRIVE_PICKER_API_KEY` to a browser key restricted to Google Picker and approved website referrers. Follow Google's Picker referrer requirements for the Google-hosted dialog. The popup grants the existing `drive.file` scope for a selected video. The OAuth token used by the popup stays in browser memory. The server uses its existing connected account to verify the chosen video and tournament folder before recording a reference.

The organizer can also paste a Drive link or file ID for a video already accessible to the connected account in that folder. Pasting a link does not grant access. Imports retain the original filename and file creation time when Drive provides them. Each file ID is reusable only once per tournament library.

### Library release order

1. Confirm a recoverable database backup and the approved ISO-01 production migration path. Use the release artifact to review `python manage.py migrate tournaments 0073_clip_review --plan`. Stop on unexpected operations.
2. Apply `python manage.py migrate tournaments 0073_clip_review --noinput` before routing traffic to the new application. Verify the migration ledger, nullable new columns and preservation of existing assignment and publication counts. Leave the additive schema in place if rolling back the application.
3. If releasing the import PR, record its choices-only migration `0074_clip_import_source` before enabling that code.
4. After deployment, review queue counts, a known assignment and a known published match with organizer approval. Use isolated fixtures for functional smoke tests that could expire or reap Drive sessions. The production dashboard GET retains its existing cleanup behavior.

## Media storage

The mode and flags below are **code defaults**. The values actually set in production (mode, `*_VERIFIED` flags, `OWNLOBBY_PUBLIC_DERIVATIVES`, `OWNLOBBY_PUBLIC_CDN`) are unverified in this repository; read the Render environment before assuming a mode.

`OWNLOBBY_MEDIA_MODE` selects the backend (`apps/common/media/configuration.py`, called from `deltacrown/settings.py`):

| Mode | Behaviour |
|---|---|
| `legacy` (code default) | Existing storage (local files / Cloudinary default). Blocked by the release gate when persistent media is required |
| `local` | Local filesystem roots (development and QA) |
| `s3` | S3-compatible private storage |
| `hybrid` | Cloudinary CDN only for explicitly public organization logo/banner/badge; everything else (profiles, team artwork, draft tournaments, KYC, payments, disputes, certificates) in private S3-compatible storage (Supabase Storage S3 endpoint) with record-authorized delivery, no raw private URLs and no public fallback |

Rules for the non-legacy modes (`legacy` keeps public and confidential uploads on the same default backend, with no separate private delivery, which is why the release gate blocks it for persistent media): confidential files are served only through record-authorized Django routes; public/private buckets are distinct; Supabase S3 keys bypass RLS across all buckets (keep server-only); unbound rich-text uploads are rejected in hybrid mode. There are 53 upload fields plus editor content (inventory in `branding/media-storage-inventory.json`). Verification flags (`MEDIA_STORAGE_VERIFIED`, `MEDIA_RESTORE_VERIFIED`, `MEDIA_LEGACY_PRIVACY_VERIFIED`) are owner attestations: never set them to silence a build check. Switching modes needs a verified copy of existing objects first; no deletion is part of any mode change. See the runbooks for derivatives, CDN delivery and origin throttling:

* [Public image derivatives](../runbooks/public-image-derivatives.md): resized WebP variants (128/320/640/960/1280 px, never upscaled) next to originals, behind `OWNLOBBY_PUBLIC_DERIVATIVES` (off by default).
* [Public CDN delivery](../runbooks/public-cdn-delivery.md): Cloudinary delivery of reviewed public artwork (off by default).
* [Media origin governor](../runbooks/media-origin-governor.md): admission control for media origin reads so image bursts cannot starve the 512 MB service.
* [Signing-key rotation](../runbooks/signing-key-rotation.md): `DJANGO_SECRET_KEY` rotation foundation (no key has been rotated).

## Certificates and S3

Tournament certificates are generated as PDFs (CairoSVG/ReportLab) and can be stored in S3 (`AWS_STORAGE_BUCKET_NAME`, `AWS_S3_REGION_NAME`, keys from environment); S3 tests are opt-in (`S3_TESTS=1`).

## Discord

Webhooks (`DiscordWebhookLog`) post tournament events; the optional Discord bot is enabled with `ENABLE_DISCORD_BOT` and is off by default.
