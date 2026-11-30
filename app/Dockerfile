FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py import_reader.py validation.py api_docs.py search.py search_docs.py log_actions.py log_export.py files.py files_docs.py search_history.py search_history_docs.py stats.py stats_docs.py stats_cache.py service_health.py kibana.py live.py ./

COPY templates/ ./templates/
COPY static/ ./static/

EXPOSE 8000

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "24", "--timeout", "60", "--access-logfile", "-", "main:app"]
