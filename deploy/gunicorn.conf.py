"""Gunicorn configuration for production (Linux). Not used by the Django app itself.

Requires `gunicorn` on the server (pip install gunicorn) — pending project-owner approval
to add it to requirements.txt. Windows cannot run gunicorn; development stays on runserver.

Start (behind nginx, see INSTALLATION.md):
    DJANGO_DEBUG=0 gunicorn -c deploy/gunicorn.conf.py config.wsgi:application

Notes:
- workers share the file-based cache (default), so rate limits hold across workers.
- Logs go to stdout/stderr: run with DJANGO_LOG_FILE=0 and collect via systemd/journald
  or `docker logs` instead of rotating files from many processes.
"""

bind = "127.0.0.1:8000"        # nginx proxies here (or a unix socket owned by the app user)
workers = 3                    # (2 * CPU cores) + 1 is the usual starting point — tune per host
timeout = 60
graceful_timeout = 30
accesslog = "-"                # stdout
errorlog = "-"                 # stderr
capture_output = True
