#!/usr/bin/env python3
# File: scripts/make_seedlings.py

"""Invent the seedling heights that scripts/compare_seedlings.py compares.

Run it from the project root:

    python scripts/make_seedlings.py

Nothing was grown or measured. The heights are random numbers from the normal
distributions in config/COMPARISON.yaml, drawn with the seed written there, so
the same table comes out every time. It is saved as data/seedlings.csv, one row
per seedling.
"""

import numpy as np
import pandas as pd
import scitex_io as sio
import scitex_session as sess


def draw_seedlings(cfg):
    """One row per invented seedling: its number, its lamp and its height."""
    rng = np.random.default_rng(cfg.SEED)
    groups = [
        pd.DataFrame(
            {
                "lamp": group["LAMP"],
                "height_mm": rng.normal(
                    group["MEAN_MM"], group["SD_MM"], cfg.N_PER_GROUP
                ).round(1),
            }
        )
        for group in cfg.GROUPS
    ]
    table = pd.concat(groups, ignore_index=True)
    table.insert(0, "seedling", table.index + 1)
    return table


@sess.session
def main(
    CONFIG=sess.INJECTED,
    plt=sess.INJECTED,
    COLORS=sess.INJECTED,
    rngg=sess.INJECTED,
    logger=sess.INJECTED,
):
    """Draw the invented seedling heights and save them as a table."""
    path = eval(CONFIG.PATH.DATA.SEEDLINGS)
    table = draw_seedlings(CONFIG.COMPARISON)
    sio.save(table, path, symlink_from_cwd=True, index=False)
    logger.info(f"{len(table)} invented seedlings -> {path}")
    return 0


if __name__ == "__main__":
    main()

# EOF
