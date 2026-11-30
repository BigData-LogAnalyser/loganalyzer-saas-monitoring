FROM python:3.11-slim
WORKDIR /worker
COPY live_worker/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY live_worker/main.py ./
COPY generator/generate.py ./generate.py
CMD ["python", "-u", "main.py"]
