"""Takes the alarms out of the chart, as Prometheus wants them. For the tests."""

import re
import sys

[rule] = [part for part in sys.stdin.read().split("\n---\n") if "\nkind: PrometheusRule\n" in part]
spec = rule.split("\nspec:\n")[1]
print(re.sub(r"(?m)^  ", "", spec))
