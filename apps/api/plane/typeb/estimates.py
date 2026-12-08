# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Time estimates: a project can estimate its work items in time instead of points or categories.

A time estimate's values are whole minutes, kept as text like every estimate value ("90" is 1h 30m). The web app
shows them as hours and minutes. Cycle and module analytics sum them as they sum points, so a time estimate's totals,
progress and burn-down are minutes too.

Plane's `EstimateType` choices stay as upstream has them (categories and points), so there's no migration on Plane's
own tables: the column is plain text, and the web app's estimate views store the type without checking it against
those choices. The one place that does check them is the v1 API's model serializer, and our v1 view gives it
`ESTIMATE_TYPES` instead (`plane/typeb/api/estimates.py`).
"""

import re

from plane.utils.estimate import NON_NUMERIC_ESTIMATE_ERROR, is_numeric_estimate

CATEGORIES = "categories"
POINTS = "points"
TIME = "time"

# Every estimate type: Plane's (EstimateType) and ours.
ESTIMATE_TYPES = (CATEGORIES, POINTS, TIME)

# Estimate types whose values are numbers, and that cycle and module analytics sum.
NUMERIC_ESTIMATE_TYPES = (POINTS, TIME)

TIME_ESTIMATE_ERROR = "Value must be a whole number of minutes, more than 0, for a time estimate"


def is_time_estimate(value) -> bool:
    """A whole number of minutes, more than 0, in ASCII digits: "90" is, "1.5", "1h", " 90" and "0" aren't."""
    # str() mirrors what the CharField column stores for a non-string payload value
    text = str(value)
    return re.fullmatch(r"[0-9]+", text) is not None and int(text) > 0


def estimate_value_error(estimate_type, value):
    """Why value can't be a point of an estimate of estimate_type, or None if it can."""
    if estimate_type == POINTS and not is_numeric_estimate(value):
        return NON_NUMERIC_ESTIMATE_ERROR
    if estimate_type == TIME and not is_time_estimate(value):
        return TIME_ESTIMATE_ERROR
    return None
