FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot bot
COPY cogs cogs
COPY migrations migrations
COPY locales locales

RUN useradd --system --uid 10001 alfred
USER alfred

CMD ["python", "-m", "bot.main"]
