FROM python:3.12-slim
WORKDIR /app
COPY scanner.py app.py ./
ENV PYTHONUNBUFFERED=1
CMD ["python", "app.py"]
