FROM python:3.12-alpine

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY otel_setup.py gateway.py backend.py ./

EXPOSE 8000
CMD ["python", "-u", "backend.py"]
