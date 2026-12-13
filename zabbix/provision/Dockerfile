FROM python:3.12-alpine
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY provision.py /app/provision.py
USER 10001:10001
CMD ["python", "-u", "/app/provision.py"]
