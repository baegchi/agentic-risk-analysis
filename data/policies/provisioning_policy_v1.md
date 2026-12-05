# Provisioning & Delinquency Buckets Policy

- Version: 1.0
- Effective: 2024-03-01
- Status: CURRENT

## 1. Past-due buckets

- Current: 0 days past due (DPD).
- Early arrears: 1–30 DPD, standard collections.
- Delinquent: 31–90 DPD, counts toward the 30+ DPD delinquency rate.
- Non-performing: 91+ DPD, counts toward the 30+ DPD rate and attracts lifetime-ECL provisioning.

## 2. Delinquency rate definition

30+ DPD delinquency rate = delinquent exposure (DPD > 30) / total quarterly
exposure, expressed as a percentage. The quarter-over-quarter spike is measured
in percentage points (pp).

## 3. Provisioning overlays

Management overlays apply when the QoQ delinquency spike exceeds the limit set
in the current Credit Risk Appetite Policy (credit_risk_policy_v2.md).
