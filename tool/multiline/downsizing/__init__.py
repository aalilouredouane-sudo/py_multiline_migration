"""Downsizing of the simulation to the ReMetrica catfile, and its backtests.

Port of 3-random_loss_generator.R (downsizing step) and of
create_STEC_AEP_OEP_per_lob (3-random_loss_generatorfunctions.R):

  1. the simulated years are sorted by total AEP (ties kept in year order, as R's
     order()); one year in k is kept, k = simulated years / catfile years, starting with
     the k-th smallest and ending with the largest;
  2. the kept years are renumbered 1 to catfile years in their simulated order;
  3. the catfile holds the events of the kept years with a loss on at least one LoB,
     numbered from the first event ID of the peril; columns: Model_ID, YEAR, EVENTID,
     then the LoBs in the order of the correlation matrix file;
  4. backtests: total AEP before / after downsizing at R's return periods (R "Catfile
     downsizing step - AEP check"), and the STEC of the catfile: AEP at RP 200 minus the
     mean annual loss, the AEP / OEP at a return period RP being the ceiling(years / RP)-th
     largest annual loss of the catfile.

Differences with R, on purpose:
  * the STEC uses the number of catfile years of the run; R used 50,000 whatever the
    setting (BUG-009);
  * the downsizing backtest also covers the OEP and every LoB (R: total AEP only);
  * the number of events is checked against the event ID range of the peril (R had the
    check commented out).

Modules: catfile (selection of the kept years, Catfile), backtest (full simulation against
catfile, STEC).
"""
