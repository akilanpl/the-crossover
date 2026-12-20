# Why precision/recall are n/a on the real pair

Labelling uses fixed assumed transfer 20 min and cutoff 180 s:
a day is a MISS when Train 1 actual arrival + 20 min exceeds Train 2
actual departure − 3 min. Labels come from actuals, so they do not
vary with the swept scheduled buffer. Across all 59 usable corridor
days the largest observed (Train 1 delay − Train 2 delay) gap is
10.0 min, while a MISS needs a gap above 29 min (52-min scheduled
buffer − 20-min transfer − 3-min cutoff). Zero days qualify at every
buffer, so there are no positive labels: precision and recall are
undefined (n/a), not zero. The sweep's real signal on this pair is
the false-alarm rate versus buffer (11 false alarms at 15 min,
4 at 20 min, none at ≥25 min) and the falling Brier score.
