FROM docker.1ms.run/library/python:3.12.10
RUN apt-get update && apt-get install -y --no-install-recommends iputils-ping ca-certificates tzdata && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
COPY main.py config.py ./
COPY services/ services/
COPY core/ core/
COPY models/ models/
CMD ["python","-Bu","main.py"]

