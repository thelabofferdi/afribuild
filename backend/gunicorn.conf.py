"""
Gunicorn configuration for AfiBuild API production.

Optimisé pour VPS 8GB RAM avec autre projet.
Workers Uvicorn pour async FastAPI.

Usage:
    gunicorn app.main:app -c gunicorn.conf.py
"""

import multiprocessing
import os

# ============================================================
# SERVER SOCKET
# ============================================================

bind = os.getenv("GUNICORN_BIND", "0.0.0.0:8000")
backlog = 2048

# ============================================================
# WORKERS
# ============================================================

# Nombre de workers
# Formule recommandée: (2 × CPU) + 1
# Mais avec 8GB RAM partagé, on limite à 3-4 workers
workers = int(os.getenv("GUNICORN_WORKERS", "3"))

# Type de worker - Uvicorn pour async
worker_class = "uvicorn.workers.UvicornWorker"

# Threads par worker (pour uvicorn, 1 suffit car async)
threads = 1

# Connexions max par worker
worker_connections = 1000

# ============================================================
# TIMEOUTS
# ============================================================

# Timeout pour une requête (secondes)
timeout = 120

# Timeout graceful shutdown
graceful_timeout = 30

# Keepalive (secondes)
keepalive = 5

# ============================================================
# PROCESS NAMING
# ============================================================

proc_name = "afribuild-api"

# ============================================================
# LOGGING
# ============================================================

# Log level
loglevel = os.getenv("GUNICORN_LOG_LEVEL", "info")

# Access log format
accesslog = "-"  # stdout
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(D)s'

# Error log
errorlog = "-"  # stderr

# Log to stdout for Docker
capture_output = True
enable_stdio_inheritance = True

# ============================================================
# PERFORMANCE
# ============================================================

# Preload app pour économiser RAM (workers partagent le code)
preload_app = True

# Limite de requêtes avant restart worker (évite memory leaks)
max_requests = 10000
max_requests_jitter = 1000

# ============================================================
# SECURITY
# ============================================================

# Limite taille headers
limit_request_line = 4094
limit_request_fields = 100
limit_request_field_size = 8190

# ============================================================
# SERVER MECHANICS
# ============================================================

# Daemon mode (False pour Docker)
daemon = False

# PID file
pidfile = None

# User/group (déjà géré par Docker USER)
# user = "appuser"
# group = "appuser"

# Temp dir pour workers
worker_tmp_dir = "/dev/shm"

# ============================================================
# HOOKS
# ============================================================

def on_starting(server):
    """Called just before the master process is initialized."""
    pass

def on_reload(server):
    """Called before reloading the application."""
    pass

def when_ready(server):
    """Called just after the server is started."""
    print(f"[Gunicorn] Server ready. Workers: {workers}, Bind: {bind}")

def worker_int(worker):
    """Called when a worker receives SIGINT/SIGQUIT."""
    pass

def worker_abort(worker):
    """Called when a worker receives SIGABRT."""
    pass

def pre_fork(server, worker):
    """Called just before a worker is forked."""
    pass

def post_fork(server, worker):
    """Called just after a worker has been forked."""
    print(f"[Gunicorn] Worker {worker.pid} spawned")

def post_worker_init(worker):
    """Called just after a worker has initialized."""
    pass

def worker_exit(server, worker):
    """Called just after a worker has been exited."""
    print(f"[Gunicorn] Worker {worker.pid} exited")

def nworkers_changed(server, new_value, old_value):
    """Called when number of workers changes."""
    pass

def child_exit(server, worker):
    """Called when a worker has been exited."""
    pass
