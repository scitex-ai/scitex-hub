Bootstrap 5.2.3, MIT (see LICENSE). Byte-identical copies of the npm release files.
Fetched 2026-12-13 from https://cdn.jsdelivr.net/npm/bootstrap@5.2.3/dist/

- bootstrap-5.2.3.min.css (dist/css/bootstrap.min.css)
  sha384-rbsA2VBKQhggwzxH7pPCaAqO46MgnOM80zW1RWuH61DGLwZJEdK2Kadq2F9CUG65
- bootstrap-5.2.3.bundle.min.js (dist/js/bootstrap.bundle.min.js)
  sha384-kenU1KFdBIe4zVF0s0G1M5b4hcpxyD9F7jL+jjXkk+Q2h455rYXK/7HAuoJl+0I4

The hashes are the ones the pages pin as `integrity`, so the files must stay
unchanged (the CSS has no url() other than data: URIs and no @import, so
collectstatic's hashing storage leaves it as is; its sourceMappingURL comment is
not rewritten either, config/storage.py).

Self-hosted because a phone that could not reach cdn.jsdelivr.net lost the page
layout and saw the "Something on this page failed to load" banner on every page.
Used by templates/global_base_partials/global_head_styles.html (CSS) and
global_body_scripts.html -> static/shared/ts/utils/bootstrap-loader.ts (JS).
