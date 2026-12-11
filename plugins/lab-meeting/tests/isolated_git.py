"""Keep fixture repositories independent of the developer's Git configuration.

Importing this module points Git at an empty global configuration for the test
process and every command it starts. A personal setting such as commit signing
or a URL rewrite would otherwise change what the fixtures do.
"""

import os

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
