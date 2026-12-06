"""Password generator: the Hub's URLs for it.

The generator, its rule set (alphabets, defaults, limits), the request checks
and the reference code live in ``scitex_security.password``; this package keeps
only what is web-specific, the three paths:

* the page ``/apps/tools/generate-password/``, which generates in the browser
  and sends nothing;
* ``GET /api/v1/hub/password-rules``, which returns the rules and the reference
  code as text, for a program that wants to generate on its own machine;
* ``POST /api/v1/hub/passwords/generate``, which generates on the server and
  returns the values once. They are never stored or logged.
"""

PAGE_PATH = "/apps/tools/generate-password/"
GENERATE_PATH = "/api/v1/hub/passwords/generate"
RULES_PATH = "/api/v1/hub/password-rules"
