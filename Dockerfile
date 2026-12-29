FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PORT=2222
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py fixer.py schema.py ai.py ./
COPY static ./static

RUN useradd --system --no-create-home medic
USER medic

EXPOSE 2222
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','2222')+'/health',timeout=2)"

CMD ["python", "app.py"]
