FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# DejaVu Sans for rank cards and charts (bot/render.py): accents, Greek, Cyrillic.
# Inter for the /user dashboard (cogs/profile/draw.py).
# ffmpeg and libopus play TTS through discord.py's own voice connection.
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core fonts-inter ffmpeg libopus0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot bot
COPY cogs cogs
COPY migrations migrations
COPY locales locales

RUN useradd --system --uid 10001 alfred \
    && mkdir -p /app/var && chown alfred /app/var  # music sessions (compose volume)
USER alfred

CMD ["python", "-m", "bot.main"]
