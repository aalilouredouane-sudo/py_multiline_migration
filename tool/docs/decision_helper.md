# Decision helper: which severity law for each LoB

Status: **first draft** (December 2026). The default law, the flags and their thresholds are
proposals to be validated.

## 1. Purpose

Each scenario LoB needs a severity law in `Distributions_LoB.csv`: Lognormal, Weibull,
Generalized Pareto (GPD) or Pareto Right Truncated. The decision helper helps the entity choose
it. It reads the same input folder as the model, fits every law on the two scenarios of every
LoB, **without simulation** (a few seconds for a whole input folder), and shows what each law
implies. It proposes a law for every LoB and writes a `Distributions_LoB.csv` ready to copy into
the inputs.

```
python main.py path\to\inputs --mode decision-helper
```

**Default choice rule**, for an entity that does not know how to choose (shown at the top of
the page and in the workbook):

1. Flag `DH-GPD-HEAVY` or `DH-GPD-BOUNDED` (section 6): review the scenarios first; no law fixes
   inconsistent scenarios.
2. Otherwise take the Lognormal (the proposed law, section 4).
3. Change it only with a reason: a tail heavier than the Lognormal one is expected beyond the
   second scenario (risk known for extreme losses, Lognormal loss at RP 1000 judged too low
   against the PML) → Generalized Pareto, if its shape ξ is between 0 and 1; a lighter tail is
   expected → Weibull.

The entity chooses its laws; a change of law shows in the year-on-year analysis at the step of
the laws (step 7, `docs/yoy.md`), nothing else is needed.

`Distributions_LoB.csv` is optional for this run: when it is there, its laws are shown as the
current choice of the entity. Custom LoBs (`Multiline_loss_custom.csv`) have no law to choose and
are only listed.

## 2. Why the fitting error cannot choose

The decision helper of the R tool (`severity choice/PS6_multiline_severity_choice_eframe_Local.R`)
fitted the four laws, wrote their fitting error (sum of the squared gaps between the fitted and
the scenario return periods) with two charts per LoB, and proposed the law with the smallest
error.

The Lognormal, the Weibull and the GPD have **two parameters for two scenario points**: each of
them goes exactly through both scenarios. On the sample folder (24 perils of 6 entities, 285
scenario LoBs), the three laws reproduce both scenarios for **285 LoBs out of 285**, with a
fitting error of 0. The Pareto Right Truncated (one free parameter: the threshold and the PML
are imposed) reproduces them for none. The smallest error is therefore always a tie between
three laws, which the R tool broke by the order of the laws: it always proposed the Lognormal,
without telling the laws apart. The entities of the sample folder chose 109 GPD, 87 Lognormal,
88 Weibull and 1 Pareto Right Truncated: the choice was not driven by the data.

With two points, the data cannot choose the law: the choice is an **extrapolation of the
tail**, a judgement. The decision helper makes this judgement informed and traceable.

## 3. Where the laws differ

The three laws differ outside the two scenario points: below RP1, between the two points and
beyond RP2 (RP2 is 75 to 225 years for half of the LoBs, 150 years at the median), and on the
mean. Spread = (largest − smallest) / smallest OEP loss of the three laws, capped at the PML, on
the 285 LoBs of the sample folder:

| Spread between the three laws | Median | 90th percentile | Max | LoBs below 5 % |
|---|---|---|---|---|
| OEP loss at RP 200 | 6.8 % | 24 % | 131 % | 117 / 285 |
| OEP loss at RP 1000 | 25 % | 63 % | 119 % | 37 / 285 |
| Mean event loss (capped at the PML) | 6.6 % | 13 % | 25 % | |

No law is always the most prudent: at RP 200, the highest loss is the GPD one for 123 LoBs, the
Lognormal one for 94 and the Weibull one for 68 (the curves cross, depending on where the
scenarios are). A rule "always the law X to be prudent" has no meaning.

### Effect of the frequency

The scenarios are points of the OEP of the LoB (largest loss of the year), not of the severity
of one event. The frequency of the LoB (peril frequency × (1 − miss factor)) decides which share
of its events exceeds each scenario loss: with a Poisson frequency λ, one event in N exceeds the
loss at return period RP, with 1 / N = −ln(1 − 1/RP) / λ. Example: λ = 0.21 a year, Loss1 at RP 15
and Loss2 at RP 50: one event in 3.0 exceeds Loss1, one in 10.4 exceeds Loss2. The same
scenarios with another frequency ask for another severity, hence another tail.

Measured on the 248 LoBs of the sample folder whose scenarios stay feasible, the frequency of
every peril multiplied by a factor, the scenarios unchanged:

| Frequency | Median GPD shape ξ | GPD bounded (ξ < 0) | GPD with infinite mean (ξ ≥ 1) | Spread at RP 200 (median) |
|---|---|---|---|---|
| × 0.5 | −0.26 | 168 LoBs | 1 | 11.0 % |
| × 1 (as given) | 0.46 | 23 | 10 | 6.4 % |
| × 2 | 0.63 | 1 | 21 | 6.3 % |
| × 5 | 0.70 | 0 | 36 | 6.2 % |

- With the same scenarios, a lower frequency implies a shorter tail, a higher one a heavier tail;
  the GPD reacts the most (one more reason for the Lognormal as default, section 4).
- A low frequency makes the choice of law matter more: the scenarios get close to the smallest
  return period of the LoB and the laws diverge more.
- After a change of frequency or miss factor, run the decision helper again: the best law can
  change (README, "Frequency and severity of a fitted LoB").

The frequency of rare man-made events is itself uncertain (few observations). With the scenarios
fixed, the frequency × 0.5 or × 2 (same 248 LoBs):

| Frequency | OEP 200 Lognormal (median, range) | OEP 200 GPD (median, range) | OEP 1000 Lognormal / GPD (median) | Flags changed | Highest law at RP 200 changed |
|---|---|---|---|---|---|
| × 0.5 | −2.0 % (−42 % to +34 %) | −6.3 % (−67 % to +154 %) | −11 % / −34 % | 156 LoBs | 134 LoBs |
| × 2 | +0.9 % (−6 % to +18 %) | +2.1 % (−12 % to +42 %) | +5 % / +12 % | 42 LoBs | 53 LoBs |

A lower frequency moves the tail and the diagnosis much more than a higher one, and the GPD
moves about three times more than the Lognormal (one more reason for the Lognormal as default).
The decision helper does not show this sensitivity (limit, section 9).

The page shows on each LoB its frequency and the share of its events beyond Loss1 and Loss2.

## 4. The law proposed by default: Lognormal

| Criterion (285 LoBs of the sample folder) | Lognormal | Weibull | GPD |
|---|---|---|---|
| Reproduces both scenarios | 285 | 285 | 285 |
| Degenerate cases (bounded below the PML, infinite mean) | 0 | 0 | 33 with ξ < 0, 10 with ξ ≥ 1 |
| Loss2 + 5 % → change of the OEP loss at RP 1000 (median / max) | +7.7 % / +12 % | +7.2 % / +11 % | +9.0 % / +19 % |
| Middle law of the three at RP 200 / at RP 1000 | 152 / 148 LoBs | | |

The Lognormal is proposed because:

- it is the **middle law** of the three in about half of the LoBs, the natural compromise
  when the data cannot choose;
- it **never degenerates**: no upper bound, finite mean, whatever the scenarios;
- it is **robust**: its tail moves less than the GPD one when a scenario moves, so the results
  are more stable from one year to the next;
- it is simple and known by the entities and the reviewers.

Why not the GPD: extreme value theory (Pickands–Balkema–de Haan theorem) says that the losses
above a high threshold are close to a GPD, which is an argument for it. But the theorem needs a
high threshold and a shape ξ **estimated** on many losses. Here ξ is imposed by the ratio of the
two scenarios, hence the 43 degenerate cases. The Lognormal is consistent with the theory: its
tail is the limit case ξ = 0. The GPD remains useful as a **diagnostic**: its ξ says what tail the
scenarios imply (flags DH-GPD-HEAVY and DH-GPD-BOUNDED).

Why not the Weibull: it has the lightest tail of the three: lowest loss at RP 200 for 161 LoBs and
at RP 1000 for 225 LoBs (out of the LoBs where the laws differ); proposing it by default would be
the least prudent choice.

The proposal is a default, not a verdict. Another law is possible with a justification
(knowledge of the risk, loss history, expert view).

## 5. What is shown for each LoB and law

| Figure | Definition |
|---|---|
| Scenarios | the law reproduces both scenarios: its OEP loss at RP1 and RP2 equals Loss1 and Loss2 within 1e-6 |
| Mean event loss | mean loss of an event, capped at the PML as in the simulation: E[min(X, PML)] = threshold + ∫ P(X > x) dx from the threshold to the PML |
| Mean annual loss | frequency of the LoB (peril frequency thinned by the miss factor) × mean event loss: what the LoB adds to the mean annual loss of the peril |
| OEP at RP | loss of the OEP curve of the LoB (largest event loss of the year) at RP 2, 3 and the return periods of the reports (5 to 2000), capped at the PML; computed exactly from the frequency and the severity, without simulation; empty below the smallest return period of the LoB |
| Events per exceedance | for the LoB (same for every law through the scenarios): one event in N exceeds Loss1, Loss2 (section 3) |
| PML reached at RP | return period from which the OEP of the LoB equals the PML (never: the law ends below the PML) |
| GPD shape ξ | tail index of the GPD through the scenarios: ξ ≥ 1 infinite mean, 0 ≤ ξ < 1 heavy tail, ξ < 0 bounded tail |
| Spread RP 200, RP 1000 | (largest − smallest) / smallest OEP loss of the Lognormal, Weibull and GPD that reproduce the scenarios |

The chart of each LoB draws the OEP of every fitted law from the smallest feasible return period
to RP 2000, the two scenario points, the PML and RP 200.

Note on the spread: it is 0 at the return period of a scenario (every law goes through it, e.g.
RP2 = 200) and where every law is capped at the PML. A spread of 0 at RP 200 with RP2 = 200 is
correct: the choice of law does not move the OEP at RP 200, it moves the tail beyond (spread at
RP 1000) and the mean.

## 6. Flags

The flags are warnings of the peril (location: the LoB), in the page, in the workbook and in
`logs/input_checks.csv` (in `run.log` only, not on the console, to keep it short).

| Code | When | What to do |
|---|---|---|
| `DH-LAW-MATTERS` | the three laws differ by more than 10 % at RP 200 | the choice changes the result (the STEC is driven by RP 200): look at the curves and justify the law chosen |
| `DH-GPD-HEAVY` | the GPD through the scenarios has ξ ≥ 1 (infinite mean) | the scenarios imply an extremely heavy tail: check Loss2 against Loss1 (Loss2 too large or RP2 too short?) |
| `DH-GPD-BOUNDED` | ξ < 0 and the GPD ends below the PML | the scenarios imply that losses stop before the PML: check the PML and the scenarios (Loss2 close to Loss1?) |
| `DH-PML-REACHED` | the proposed law or the current law reaches the PML at or before RP 200 | a very bad sign: the cap at the PML acts in the STEC, the PML looks too low for the scenarios; is it really reached that often? |
| `DH-NO-PROPOSAL` | the Lognormal does not reproduce the scenarios | no law proposed (the current law is kept in the proposed file): choose among the laws that reproduce them, or review the scenarios |
| `DH-CURRENT-LAW` | `Distributions_LoB.csv` has an unknown law or misses a LoB | the current law is not shown for that LoB; the decision helper proposes one |

A LoB without flag: the three laws give close results at RP 200, the proposed law can be kept
without further analysis. On the sample folder: 115 LoBs flagged out of 285 (93
`DH-LAW-MATTERS`, 24 `DH-GPD-BOUNDED`, 10 `DH-GPD-HEAVY`, 7 `DH-PML-REACHED`: 5 by the proposed
Lognormal, 2 more by the current GPD).

The 10 % threshold of `DH-LAW-MATTERS` is a proposal: about a third of the LoBs exceed it at RP
200 on the sample folder.

## 7. Outputs

```
<run name>_decision_helper_<date>_<time>/
├── decision_helper.html                        open it first
├── decision_helper.xlsx                        sheets Read me, LoBs, Laws
├── proposed_inputs/<peril>/Distributions_LoB.csv   law proposed for each scenario LoB
├── details/decision_helper_lobs.csv            one row per LoB
├── details/decision_helper_laws.csv            one row per LoB and law
└── logs/run.log, logs/input_checks.csv
```

| Output | Content |
|---|---|
| `decision_helper.html` | the method, a summary of every scenario LoB (current and proposed law, spread at RP 200 and 1000, flags; filter on the flagged LoBs, link to the card of the LoB), then one section per peril (grouped by entity) with a card per LoB: chart of the OEP of every law against the scenarios and the PML, flags, table of what each law implies (millions), OEP of every law at every return period |
| `decision_helper.xlsx` | Read me (method, how to use it), LoBs and Laws: the two tables below, with filters |
| `proposed_inputs/<peril>/Distributions_LoB.csv` | `LoBName,Distribution`: the proposed law of each scenario LoB (the current law when none is proposed, empty when there is none: the model run then asks for one); `<peril>` is the peril folder in the input folder |
| `details/decision_helper_lobs.csv` | entity, peril, lob, type (scenarios / custom), frequency (of the LoB), events_per_exceedance_loss_1, events_per_exceedance_loss_2, current_law, proposed_law, change, spread_rp_200, spread_rp_1000, flags |
| `details/decision_helper_laws.csv` | entity, peril, lob, law, fitted, reproduces_scenarios, current, proposed, mean_event_loss, mean_annual_loss, pml_return_period, gpd_shape, message, oep_2 … oep_2000 |

The output folder is `<output folder>/<run name>_decision_helper_<date>_<time>`, the output folder
of the Run sheet of `parameters.xlsx` (by default `outputs` next to the input folder). The
year-on-year settings are ignored. Exit code: 0 done, 1 a peril or `parameters.xlsx` has errors.

## 8. How to use it

1. Run the decision helper on the input folder.
2. Open `decision_helper.html`: look first at the flagged LoBs (summary), then at their cards.
3. Copy `proposed_inputs/<peril>/Distributions_LoB.csv` into the peril folder of the inputs, or
   edit the `Distributions_LoB.csv` of the inputs, and change a law where there is a reason to.
4. Run the model: the Calibration tab of `report.html` shows the law used.

A change of law shows in the year-on-year analysis at the step of the laws (step 7,
`docs/yoy.md`).

## 9. Limits and next steps

- **Two points cannot choose the law.** The decision helper makes the choice informed, not
  objective. What would make it objective is more information per LoB: a third scenario, a return
  period for the PML, or the losses of the history above the threshold. With it, goodness-of-fit
  measures tell the laws apart (fitting error on three points or more; with a loss history:
  Kolmogorov-Smirnov, Anderson-Darling, likelihood and AIC). Planned after the migration.
- **Effect on the STEC.** The spread is measured on the OEP of the LoB alone. The effect of a
  law on the STEC of the peril (AEP, correlation, other LoBs) needs a simulation per law; it
  could be an option of the decision helper.
- **Uncertainty of the frequency.** The laws are compared at the frequency given. For rare
  events the frequency is uncertain and, the scenarios fixed, it moves the tail and the flags
  (section 3: frequency × 0.5 changes the flags of 156 LoBs out of 248). The page does not show
  this sensitivity: an entity unsure of its frequency can run the decision helper again with the
  frequency × 0.5 and × 2 and check that its choice of law holds.
- **Thresholds.** The 10 % of `DH-LAW-MATTERS` and RP 200 of `DH-PML-REACHED` are proposals.
- **Pareto Right Truncated.** Shown for completeness (it reproduces no scenario pair of the
  sample folder), never proposed; it is kept for compatibility and will be removed.
- **The study figures** (sections 2 to 4) come from the sample folder; they can be recomputed
  from `details/decision_helper_laws.csv` of a decision helper run (spreads, middle law, shapes).
  The robustness figures (Loss2 + 5 %) come from a one-off study: each law refitted with Loss2
  increased by 5 % (capped at the PML).

## 10. Code and tests

- `multiline/decision/analysis.py`: what each law implies, spread, flags, law proposed
  (`DEFAULT_LAW`, `SPREAD_LIMIT`, `KEY_RETURN_PERIOD`).
- `multiline/decision/outputs.py`: content of the page and the workbook, tables, proposed files.
- `multiline/decision/run.py`: the run (called by `multiline.run.orchestration.run` with
  `mode="decision-helper"`).
- `multiline/inputs/reading.py`: in a decision helper run, `Distributions_LoB.csv` is optional,
  its problems are warnings, and every scenario LoB is fitted with every law.
- `multiline/reporting/assets/decision_helper.js`: the page (with `common.js`, shared with
  `report.html`).
- `tests/test_decision_helper.py`: DH-01 to DH-08 (the three laws reproduce the scenarios of the
  test inputs; outputs; run without `Distributions_LoB.csv`; proposed file read by the model;
  spread and flags; capped mean against the exact mean; unknown current law; run report page
  unchanged).
