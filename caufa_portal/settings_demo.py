"""Demo-mode settings: imports all of caufa_portal.settings, then swaps
the email backend to DemoEmailBackend.

Does NOT edit caufa_portal/settings.py. Use with::

    DJANGO_SETTINGS_MODULE=caufa_portal.settings_demo python manage.py runserver
or via the wrapper::

    python manage_demo.py runserver
"""

from caufa_portal.settings import *  # noqa: F401, F403

EMAIL_BACKEND = "core_system.email_demo_backend.DemoEmailBackend"
