FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /app
RUN python -m pip install --no-cache-dir --only-binary=:all: "cryptography>=46,<51" "Pillow>=12.2,<14"
COPY main.py /app/main.py
RUN python -c "import main; assert main.PRICE == 200 and 'Ş' in main.ABC"
CMD ["python", "-u", "/app/main.py"]
