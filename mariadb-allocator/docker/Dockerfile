# MariaDB 공식 이미지 + tcmalloc(gperftools) + jemalloc + gdb
# 빌드: docker build --build-arg VER=10.11.7 -t mdb-alloc:10.11.7 docker/
ARG VER=10.11.7
FROM mariadb:${VER}
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends libgoogle-perftools4 libjemalloc2 gdb procps time >/dev/null \
 && rm -rf /var/lib/apt/lists/*
