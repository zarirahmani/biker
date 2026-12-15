FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY biker/ biker/
COPY mapbox_app.html manifest.json sw.js privacy.html ./
COPY icons/ icons/

EXPOSE 8000

CMD ["uvicorn", "biker.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
