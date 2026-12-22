# Model limitations

Known limitations of the model, kept as in the R tool during the migration. They are to
be reviewed after the migration and listed in the run report (phase 6).

| Topic | Limitation | Consequence | Possible improvement (post-migration) |
|---|---|---|---|
| Dependence between perils | Perils are modelled independently: each peril is simulated on its own random stream and written to its own catfile, with no dependence with the other perils. (The R tool reused the same seed for every peril, which made its full-size simulations dependent by construction; the downsizing removed that dependence from the ReMetrica catfiles by side effect: BUG-007, fixed, see docs/r_bugs.md.) | A common event hitting several perils (e.g. an explosion causing property, liability and workers' compensation losses filed under different perils) is not represented; the diversification between perils in ReMetrica may be overstated | dependence modelled explicitly (common shock, copula between perils) or in ReMetrica |
| Dependence between entities | The same peril modelled by two entities is simulated independently (the entity code is part of the seed of each peril; the R tool, with one seed per target year, made the full-size simulations of two entities with the same frequency identical in their event years: BUG-007) | A real event hitting several entities (e.g. a plane crash with French and Belgian exposure) is not represented; the group view of a peril may understate its tail | common events between entities, or dependence set at group level in ReMetrica |
