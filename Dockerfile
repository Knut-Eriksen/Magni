FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY magni.py demo.py index.html sw.js mountains.jpg mountains-phone.jpg ./
ENV PYTHONUNBUFFERED=1 MAGNI_DATA=/data MAGNI_LISTEN=0.0.0.0
# Not root: files written to data/ belong to the first normal user on the host (uid 1000 on a Pi)
USER 1000:1000
EXPOSE 4747
HEALTHCHECK --interval=1m --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:4747/', timeout=4)"
CMD ["python", "magni.py", "--no-open"]
