FROM python:3.14-slim
WORKDIR /lab
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY services.py control.py ./
USER 1000:1000
