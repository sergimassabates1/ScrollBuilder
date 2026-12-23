FROM debian:bookworm-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends curl ca-certificates >/dev/null && rm -rf /var/lib/apt/lists/*
RUN useradd -m tester
COPY uv /usr/local/bin/uv
COPY prueba.sh /home/tester/prueba.sh
COPY bandeja-*.whl /home/tester/
RUN chown -R tester /home/tester && chmod +x /home/tester/prueba.sh
USER tester
WORKDIR /home/tester
CMD ["./prueba.sh"]
