# Amendment: L2b horizon-aware model and corridor risk config v2

Spec frozen at v0.8; this note records new versioned additions only.
No existing method, threshold, or behaviour was altered.

- `TRAIN1_L2B_HORIZON_AWARE_V1` (`forecast.train1_l2b`): arrival
  prediction = current delay + bucket-median delay change, spread
  from the bucket; buckets (0-2, 3-5, 6-10, 11+); buckets below 8
  runs fall back to L1 with reason `l2b_bucket_below_support`.
- `L2B_PRECISION_BLEND_V1` (`forecast.l2b_precision_blend`):
  precision-weighted live/prior blend whose live-side variance grows
  1.0 min per remaining stop (documented assumption).
- L0, L1 and the exp(-age/25min) L2 are unchanged and remain the
  accepted path; L2b awaits per-stop run histories for corridor
  fitting (current history has one KPD row per run).
- `TRAIN2_FITTED_SIGMA_MINUTES_V2` = 8.26 (69 reported departures).
- `CORRIDOR_RISK_CONFIG_V2`: corridor default PAIRED_EMPIRICAL;
  engine default INDEPENDENT unchanged.
