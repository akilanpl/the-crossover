# A. Product Brief

## What The CrossOver does

The CrossOver watches a booked two-leg rail connection through one
transfer station (demonstration corridor: Chennai Central → Katpadi
Jn → KSR Bengaluru, trains 12243 → 12639) and tells the passenger,
in plain language, whether the connection is fine, at risk, needs
action now, has recovered, cannot be judged from current data, or
has been missed — with the evidence behind each statement and, when
useful, the next feasible onward service.

## The passenger problem

A cross-platform or cross-station interchange with a tight buffer
fails silently today: the passenger learns the first train is late
only when the second train is already gone. The CrossOver converts
live train-delay estimates plus transfer-time reality into one
honest-about-calibration risk read, confirmed over two consecutive checks
before it escalates, and explains itself. "Honest about calibration" means
the read is always labelled NOT_CALIBRATED unless genuine outcome evidence
says otherwise — it is not a calibrated probability.

## Target user and primary goal

A passenger holding a two-leg booking through Katpadi Jn whose
primary goal is: *will I make my second train, and if not, what do
I do next?* The demo journey is one registered connection followed
from on-time through delay, alert, recovery or miss.

## What the system can claim (and cannot)

Can claim: the current deterministic state (FINE / WATCH / ACT_NOW /
CLEARED / NOT_SURE / MISSED), the evidence and its freshness, the
raw simulation miss rate explicitly labelled uncalibrated, and a
timetable-only next service where one feasibly exists.

Cannot claim: any calibrated real-world probability ("30% chance
you miss it" is forbidden — the number is a simulation output, not
a measured rate); certainty from zero simulated misses; platform
numbers unless verified; recovery after a hard-fact disruption.

## In-scope capabilities

Registration with route/schedule validation; shared per-train-run
monitoring; two-update confirmation; hysteresis and cooldown;
stale-data presentation; hard-fact overrides with audit; idempotent
logical notifications and claim/ack grouping; conservative
alternatives; deterministic replay fixtures.

## Explicit non-goals

Live provider polling in the demo (all inputs are synthetic);
production push/email/SMS transport; user accounts and auth;
payment, rebooking execution, and refunds; platform-level indoor
navigation; ML-based personalization.
