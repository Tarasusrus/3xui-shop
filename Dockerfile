FROM python:3.12-slim-bullseye

ENV PYTHONPATH=/

COPY pyproject.toml poetry.lock /
RUN pip install poetry && poetry install

COPY ./app /app

# Смоук-скрипты гоняются внутри контейнера (нужны зависимости бота и его БД).
# Кладём рядом с /app, а не внутрь: /scripts не должен стать пакетом app.scripts.
COPY ./scripts /scripts
