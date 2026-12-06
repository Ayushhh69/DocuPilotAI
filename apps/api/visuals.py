"""Public decoration configuration. Never pass account or invoice data to scenes."""
import os
import re


def unicorn_project_id():
    value=os.environ.get('UNICORN_PROJECT_ID','').strip()
    return value if re.fullmatch(r'[A-Za-z0-9_-]{12,100}',value) else None


UNICORN_ORIGINS='https://assets.unicorn.studio https://storage.googleapis.com/unicornstudio-production/'
