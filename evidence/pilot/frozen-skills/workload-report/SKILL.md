---
name: workload-report
description: Calculate study workload hours and identify missing estimates. Use for reports about the number of open tasks and their total estimated study time.
metadata:
  author: Inna
  version: '1.0.0'
---
1. Read the actual task data from the source specified by the user.
2. Count only tasks with status open. Closed tasks do not contribute to hours or count.
3. Check estimate_hours on each selected task. Null or absent estimates are unknown, never zero.
4. If all estimates are known, sum their numeric values. If any estimate is missing, total_hours must be null; list the missing task IDs in missing_estimates.
5. Save the requested JSON report, then read it back and compare the count, total and missing IDs to the source. Never change the source data.
