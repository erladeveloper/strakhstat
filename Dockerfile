FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn
COPY . .
ENV HOST=0.0.0.0 PORT=5000 STRAKHSTAT_DB=/data/strakhstat.db
VOLUME ["/data"]
EXPOSE 5000
# один процесс: состояние фоновой загрузки хранится в памяти процесса
CMD ["gunicorn", "-w", "1", "--threads", "8", "-b", "0.0.0.0:5000", "--timeout", "120", "app:app"]
