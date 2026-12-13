"""Подготовить локальный .env после установки зависимостей."""

from pathlib import Path
from secrets import token_urlsafe
from shutil import copyfile

from dotenv import dotenv_values, set_key


def main():
    path = Path(__file__).with_name('.env')
    if not path.exists():
        copyfile(path.with_name('.env.example'), path)

    values = dotenv_values(path, interpolate=False)
    if not (values.get('SECRET_KEY') or '').strip():
        set_key(path, 'SECRET_KEY', token_urlsafe(48))
    if 'DEBUG' not in values:
        set_key(path, 'DEBUG', 'True')


if __name__ == '__main__':
    main()
