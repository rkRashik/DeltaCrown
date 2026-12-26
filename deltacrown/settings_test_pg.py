# deltacrown/settings_test_pg.py
from .settings import *

# Force Django to use the precreated DB name for tests
DATABASES["default"]["TEST"] = {"NAME": "deltacrown_test"}

# Staff two-step sign-in is tested on its own; other tests sign staff in directly.
CONTROL_REQUIRE_2FA = False
