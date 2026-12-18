# Production configuration

Set these environment variables in the hosting platform; do not deploy a `.env` file:

- `DJANGO_ENV=production`
- `DJANGO_SECRET_KEY` — long, random secret
- `DJANGO_ALLOWED_HOSTS` — comma-separated API hosts
- `CORS_ALLOWED_ORIGINS` — comma-separated HTTPS frontend origins
- `DJANGO_BEHIND_PROXY=True` when TLS terminates at a reverse proxy
- `DJANGO_SECURE_SSL_REDIRECT=True`
- `DJANGO_SECURE_HSTS_SECONDS=31536000`
- `DJANGO_EMAIL_BACKEND` — production SMTP backend if email is enabled
- Optional limits: `EXTERNAL_API_TIMEOUT_SECONDS`, `ROUTE_ANALYSIS_THROTTLE`, and `CORRIDOR_FORECAST_THROTTLE`

Install `backend/requirements.txt`, run `python manage.py collectstatic --noinput`, and serve `STATIC_ROOT` (`backend/staticfiles`) through the host or reverse proxy. Run the API with:

```sh
gunicorn config.wsgi:application
```

Build the Vite frontend separately with `VITE_API_BASE_URL` set to the public API origin when it is hosted on another origin.
