# The load client runs beside MySQL, on the same Docker network, as the app does
# in production. From a Windows or macOS host every call would also cross into
# Docker's virtual machine, and that delay varies more than what is measured.
FROM python:3.13-slim
COPY requirements.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt
WORKDIR /repo
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python"]
