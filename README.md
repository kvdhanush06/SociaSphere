# SociaSphere

## Short Description

SociaSphere is a server-rendered Django social platform for profiles, feeds, posts, messaging, communities, discovery, and moderation.

## Main Features

- Create profiles, publish rich posts, and interact through comments, likes, polls, reposts, and scheduled posts.
- Browse following, discovery, trending, and personalized feeds with cursor-based pagination.
- Communicate through real-time direct and group messaging, presence, read receipts, and notifications.
- Build social relationships with follows, private accounts, blocks, mutes, and close friends.
- Create communities with member roles, rules, events, and resource libraries.
- Use moderation, privacy controls, account export and deletion, and public-content SEO support.

## Project Layout

~~~
sociasphere/
├── manage.py                 Django management entry point
├── sociasphere/              Settings, URLs, ASGI and WSGI
├── accounts/                 Authentication, profiles and settings
├── posts/                    Posts, comments, polls and scheduling
├── feeds/                    Feed services and pagination
├── messaging/                Conversations and WebSocket consumers
├── notifications/            Notifications and WebSocket consumer
├── communities/               Community features
├── discovery/                Search, hashtags and trending
├── moderation/               Reports and staff actions
├── privacy/                  Data export and account deletion
├── templates/                Django templates
└── static/                   CSS, JavaScript and images
requirements.txt               Python dependencies
~~~

## Local Development

From the repository root:

~~~sh
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
cd sociasphere
python manage.py migrate
python manage.py runserver
~~~

The development server serves HTTP and WebSocket routes. Configure the environment variables needed for local settings before running.

## Production Builds

Django does not require a separate frontend bundle build. Configure production environment values, then prepare static assets and database schema from the sociasphere/ directory:

~~~sh
python manage.py collectstatic --noinput
python manage.py migrate
python -m daphne -b 0.0.0.0 -p 8000 sociasphere.asgi:application
~~~

## License

MIT. See the LICENSE file.

## Live Links

- Hosted app: [sociasphere.onrender.com](https://sociasphere.onrender.com/)
- Demo video: [YouTube](https://youtu.be/pIHj1mT5XzU)

## Creator

- GitHub: [kvdhanush06](https://github.com/kvdhanush06)
- Personal portfolio: [portfolio.allkvd.dev](https://portfolio.allkvd.dev/)
- AllKVD landing page: [allkvd.dev](https://allkvd.dev/)
