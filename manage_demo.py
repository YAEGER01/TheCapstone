#!/usr/bin/env python
"""Django admin entry point that uses the demo email settings module.

Run the server with demo email routing::

    python manage_demo.py runserver

Normal (non-demo) operation continues to use::

    python manage.py runserver
"""

import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "caufa_portal.settings_demo")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
