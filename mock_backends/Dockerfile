FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backends ./backends
EXPOSE 8000
CMD ["python", "-m", "backends.server"]
