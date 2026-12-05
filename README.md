# SociaSphere — Social Networking & Feed Platform

**SociaSphere** is a full-featured, server-rendered social platform built with Django 5: realtime feeds, rich posts, private messaging, communities, moderation, privacy tooling, and SEO — no frontend framework required (htmx + Django templates).

**Live:** https://sociasphere.onrender.com/

**Demo:** https://youtu.be/pIHj1mT5XzU

**Repository:** https://github.com/kvdhanush06/SociaSphere

## Features

### Feed
- Following feed honoring post visibility and per-user block/mute filters
- Explore feed, trending posts (cached), and a ranked "For you" feed blending interests + social graph + engagement + recency, with infinite scroll
- Infinite scroll via htmx keyset (cursor) pagination on every feed

### Posts
- 2,000-char posts with up to 4 images, video (MP4/WebM, 50 MB), Tenor GIFs, polls, drafts, and scheduled publishing
- Reposts, edit history (with viewer page), hashtags, and @mentions rendered as rich links (XSS-safe)
- Rich text: `**bold**`, `*italic*`, `` `inline code` ``, code fences, and blockquotes
- Comments (2-level nesting) with likes, soft deletion, top/newest sorting, and pending-approval moderation
- Per-author analytics (deduplicated view counter) and a drafts page with publish-now actions
- Per-user rate limits on posting, commenting, and likes; spam heuristics auto-flag link floods and duplicate content

### Profiles
- Customizable profiles: avatar, cover, bio, location, skills, pinned post, up to 5 featured posts, and per-user theme
- Post / media / likes / activity tabs
- Privacy controls: private accounts, and who can follow / message / mention / comment (all enforced end-to-end)

### Social graph
- Follow, follow requests (for private accounts), close friends, blocks (symmetric), mutes, and restricts
- Denormalized follower/following counters kept consistent in service layer

### Messaging
- Realtime DMs over WebSockets (Django Channels) with typing indicators (debounced), read receipts, presence, reactions, replies, validated attachments, and message search
- Group conversations with create / add-member / remove-member / leave, plus realtime DOM updates (no full-page reloads) and an unread badge in the navbar
- Report abusive messages directly from the thread

### Notifications
- Generic notification model with unread badge, cached unread counter, and realtime push over WebSocket
- Per-verb opt-outs (comments, likes, mentions, messages) respected at delivery time; delete individual notifications

### Discovery
- Unified, paginated search across posts, users, hashtags, and communities (blocked/muted authors filtered out)
- Hashtag pages with per-user interest tracking (visits, likes, authored tags) that feeds recommendations
- Trending topics, recommended users (friend-of-friend), and suggested communities based on who you follow

### Communities
- Communities with owners/moderators/members, rules, events (edit + delete), and resource libraries
- Community-scoped posting and per-community feeds
- Private communities with join-request approval by owners/moderators

### Moderation
- Report posts/comments/users/communities/messages with 24-hour report deduplication
- Staff panel: remove content to an audited `REMOVED` state (`ModAction`), suspend for custom durations, unsuspend, grant verification, repeat-offender report counts
- Suspension middleware blocks all writes while keeping read access; spam heuristics file auto-reports

### Privacy
- Full JSON account data export (streamed, rate-limited)
- Account deletion with a 14-day grace period and explicit `confirm=DELETE` step

### SEO
- `robots.txt` with dynamic disallow rules for private profiles
- XML sitemaps (profiles, communities, public posts)
- Canonical URLs, Open Graph / Twitter cards, and JSON-LD structured data

## Tech Stack

- Python 3.12+, Django 5.2, SQLite (WAL mode) or any Django-supported DB
- htmx + Django templates (no SPA), plain CSS
- Django Channels + daphne (ASGI) for realtime; Redis channel layer when `REDIS_URL` is set (in-memory fallback otherwise)
- WhiteNoise for static files, Pillow for image handling

## Architecture

Server-rendered Django with htmx for partial updates and Channels for WebSockets. Business logic lives in per-app `services.py` modules; views stay thin. Cross-app concerns (rate limiting, rich-text rendering, sqlite tuning, template helpers) live in the `core` app.

### Project structure

```text
SociaSphere/
├── sociasphere/            # Django project root
│   ├── sociasphere/        # settings, urls, asgi/wsgi entrypoints
│   ├── core/               # rate limits, rich text, sqlite tuning, template tags
│   ├── accounts/           # auth, profiles, settings
│   ├── posts/              # posts, comments, polls, hashtags, scheduling
│   ├── graphs/             # follows, requests, blocks, mutes
│   ├── notifications/      # notifications + websocket consumer
│   ├── messaging/          # conversations, messages + websocket consumer
│   ├── feeds/              # feed services + pagination
│   ├── discovery/          # search, hashtags, trending
│   ├── communities/        # communities, events, resources
│   ├── moderation/         # reports, staff actions
│   ├── privacy/            # data export, account deletion
│   ├── seo/                # robots.txt, sitemaps, meta tags
│   ├── dashboard/          # legacy placeholder package
│   ├── templates/          # base layout, shared includes
│   └── static/             # css, js (websocket client), images
├── requirements.txt
└── manage.py (inside sociasphere/)
```

## Local Development

```bash
git clone https://github.com/kvdhanush06/SociaSphere.git
cd SociaSphere
pip install -r requirements.txt

cd sociasphere
python manage.py migrate
python manage.py runserver
```

`runserver` serves both HTTP and WebSockets (the `daphne` app is installed). For a production-style ASGI server:

```bash
SECRET_KEY=change-me DEBUG=true python -m daphne -p 8000 sociasphere.asgi:application
```

`SECRET_KEY` is optional in `DEBUG`/test mode but **required** in production.

## Environment Variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | — (required unless `DEBUG=true`) | Django signing key |
| `DEBUG` | `False` | Enable debug mode |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated hosts |
| `CSRF_TRUSTED_ORIGINS` | `https://sociasphere.onrender.com` | Comma-separated origins |
| `SITE_URL` | `https://sociasphere.onrender.com` | Canonical base URL for sitemaps, meta tags, links |
| `REDIS_URL` | — (in-memory fallback) | Redis connection for the Channels layer |
| `TENOR_API_KEY` | — (GIF picker hidden) | Enables the Tenor GIF search proxy at `/posts/gifs/search/` |
| `EMAIL_BACKEND` | console backend | Set to `django.core.mail.backends.smtp.EmailBackend` in production |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL` | — | SMTP settings |

## Background Jobs

Two management commands should run on a schedule (cron, Render cron jobs, etc.):

```bash
python manage.py publish_scheduled_posts   # publish posts whose scheduled time has passed
python manage.py process_deletions         # finalize account deletions after the 14-day grace period
```

## Testing

```bash
cd sociasphere
SECRET_KEY=dev-secret-key python manage.py test
```

The suite covers auth, posting, social graph, feeds, messaging, notifications, communities, moderation, privacy, discovery, and SEO.

## Security Highlights

- CSRF protection on all state-changing routes; XSS-safe rich-text rendering (no raw HTML from users)
- Per-user rate limits on writes via a cache-backed limiter
- Upload validation (type/size), secure headers (HSTS, nosniff, DENY framing, strict referrer policy)
- `SECRET_KEY` required when `DEBUG=False`; SSL redirect and secure cookies enforced outside development

---

## Product & Creator

SociaSphere is a software product published by **Venkata Dhanush Kakarlamudi** under the AllKVD project portfolio.

- **Product:** https://sociasphere.onrender.com/
- **Creator:** https://allkvd.dev/
- **Portfolio:** https://portfolio.allkvd.dev/
- **GitHub:** https://github.com/kvdhanush06
- **Resume:** https://drive.google.com/file/d/1NCT6ZCa_HfxCdScqI-1Q2yA6y2c7O-qA/view
