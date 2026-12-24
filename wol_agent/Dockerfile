FROM docker.1ms.run/library/python:3.12.10
RUN set -eu; \
    for file in /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources; do \
        [ -f "$file" ] || continue; \
        sed -Ei 's#https?://(deb|security)\.debian\.org/#https://mirrors.tuna.tsinghua.edu.cn/#g' "$file"; \
    done; \
    apt-get update && \
    apt-get install -y --no-install-recommends iputils-ping ca-certificates tzdata && \
    rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
COPY main.py ./
COPY core/ core/
COPY tasks/ tasks/
COPY managements/ managements/
COPY models/ models/
CMD ["python","-Bu","main.py"]

