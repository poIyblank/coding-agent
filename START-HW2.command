#!/bin/bash
set -e
cd -- "$(dirname -- "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements.lock
fi
if .venv/bin/python - <<'PY_CHECK'
import json
from urllib.request import urlopen
try:
    with urlopen('http://127.0.0.1:8765/api/state',timeout=1) as response:
        value=json.load(response)
    raise SystemExit(0 if {'sessions','config','evals'} <= value.keys() else 1)
except Exception:
    raise SystemExit(1)
PY_CHECK
then
  echo 'Интерфейс уже работает: http://127.0.0.1:8765'
  if [ -x /usr/bin/open ]; then /usr/bin/open 'http://127.0.0.1:8765'; fi
  exit 0
fi
if [ -f .env.local ]; then
  settings_file=.env.local
elif [ -f .env.defense ]; then
  settings_file=.env.defense
else
  echo 'Ключ не настроен. Можно просмотреть сохранённый пример без запросов к модели.'
  echo 'Для новых задач создай .env.local по .env.example и впиши свой ключ.'
  exec .venv/bin/python -m workbench ui
fi
.venv/bin/python -m workbench --env-file "$settings_file" check
printf '\nИнтерфейс: http://127.0.0.1:8765\nОставь это окно терминала открытым.\n'
exec .venv/bin/python -m workbench --env-file "$settings_file" ui
